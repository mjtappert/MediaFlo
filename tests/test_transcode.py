from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, QProcess, QSettings, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import automation
from mediaflo.core import guess
from mediaflo.frames import ffmpeg_executable
from mediaflo.icons import ICONS
from mediaflo.plugins import Plugin, load_plugin, load_plugins
from mediaflo.tools import bundled_or_installed
from mediaflo.plugin_destination import load_destination
from mediaflo.properties import ffprobe_executable, probe_media
from mediaflo.transcode import (Encoding, TranscoderDialog, chapter_metadata, crop_detector, disc_chapters, encode_args,
                                encoding_depth, grab_previews, interlaced_source, output_filename, parse_advanced_options,
                                parse_chapter_text, scan_inputs, select_encoder, subtitle_plan, video_depth,
                                video_filters, watched_output)
from mediaflo.workers import TaskControl, WorkerSignals


class PluginTests(unittest.TestCase):
    def test_plugin_destination_manifest_path_must_stay_inside_its_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Example.qml").touch()
            (root / "destination.py").write_text("def transfer(*args): pass\n", encoding="utf-8")
            manifest = root / "plugin.json"
            manifest.write_text(json.dumps({"api": 1, "id": "example", "name": "Example", "entry": "Example.qml",
                                            "destination": "destination.py"}), encoding="utf-8")
            self.assertEqual(load_plugin(root).destination, root / "destination.py")
            manifest.write_text(json.dumps({"api": 1, "id": "example", "name": "Example", "entry": "Example.qml",
                                            "destination": "../outside.py"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_plugin(root)

    def test_worker_plugin_runs_actions_and_queries_without_becoming_an_upload_target(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (root / "worker.py").write_text(
                "def action(name, options, host):\n"
                "    host.report('Reading', 0.5)\n"
                "    return name + ':' + options['file']\n"
                "def query(name, options, host):\n"
                "    if name == 'kind':\n"
                "        kind = host.subtitle_kind(**options)\n"
                "        import json\n"
                "        return json.dumps([kind, host.subtitle_suffix('eng', kind['captions'], kind['forced']),\n"
                "                           sorted(host.subtitle_settings())])\n"
                "    if name == 'slow':\n"
                "        import time\n"
                "        time.sleep(1)\n"
                "    return host.tool('ffprobe') + '|' + host.tool('sh') if name == 'tools' else 'idle'\n",
                encoding="utf-8")
            (root / "upload.py").write_text("def upload(files, options, host):\n    return None\n", encoding="utf-8")
            manifest = {"api": 1, "id": "reader", "name": "Reader", "entry": "Example.qml", "worker": "worker.py"}
            (root / "plugin.json").write_text(json.dumps({**manifest, "upload": "upload.py"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_plugin(root)
            (root / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
            plugin = load_plugin(root)
            self.assertEqual(plugin.worker, (root / "worker.py").resolve())
            dialog = TranscoderDialog(plugin, QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            progress = []
            dialog.changed.connect(lambda: progress.append(dialog.state["uploadAction"]["progress"]))
            try:
                self.assertFalse(dialog.state["canUpload"])
                self.assertTrue(dialog.state["canRunActions"])
                self.assertEqual(dialog.queryAction("state", {}), "idle")
                # A plugin slow to answer is not waited for, so MediaFlo's window never freezes on it.
                import time
                from mediaflo import plugin_upload
                with patch.object(plugin_upload, "QUERY_TIMEOUT", 0.2):
                    started = time.monotonic()
                    self.assertEqual(dialog.queryAction("slow", {}), "")
                    self.assertLess(time.monotonic() - started, 0.9)
                self.assertIn("did not answer in time", dialog.state["status"])
                self.assertEqual(dialog.queryAction("tools", {}), (bundled_or_installed("ffprobe") or "") + "|")
                keys = ["defaultLanguage", "renameCaptions", "renameStandard"]

                def query(name, options):
                    return json.loads(dialog.queryAction(name, options))
                self.assertEqual(query("kind", {"name": "English SDH"}),
                                 [{"captions": True, "forced": False, "guessed": False}, ".en.cc.srt", keys])
                self.assertEqual(query("kind", {"name": "Closed Captions"})[0]["captions"], True)
                captions = root / "track.srt"
                captions.write_text("".join(f"{n}\n00:00:{n:02},000 --> 00:00:{n:02},900\n[door slams]\n\n" for n in range(1, 9)),
                                    encoding="utf-8")
                self.assertEqual(query("kind", {"path": str(captions), "name": "English"}),
                                 [{"captions": True, "forced": False, "guessed": True}, ".en.cc.srt", keys])
                self.assertEqual(query("kind", {"path": str(captions), "name": "Forced"})[1], ".en.forced.srt")
                self.assertTrue(dialog.runAction("read", {"file": "a.sup"}))
                for _ in range(300):
                    app.processEvents()
                    if not dialog.state["uploadAction"]["running"]:
                        break
                    QTest.qWait(10)
                self.assertEqual(dialog.state["uploadAction"]["text"], "read:a.sup")
                self.assertTrue(dialog.state["uploadAction"]["ok"])
                self.assertIn(0.5, progress)
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_a_closed_plugin_window_unloads_its_qml_before_it_goes(self):
        from PySide6.QtCore import QCoreApplication, QEvent, qInstallMessageHandler
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem { property string name: transcoder.state.pluginName || '' }", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Example", entry, "example"), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            messages = []
            previous = qInstallMessageHandler(lambda _kind, _context, message: messages.append(message))
            try:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
            finally:
                qInstallMessageHandler(previous)
            self.assertEqual([message for message in messages if "null" in message], [])

    def test_plugin_notifications_and_settings_are_exposed_to_the_host(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            dialog = TranscoderDialog(Plugin("Example", entry, "example"), settings)
            notifications = []
            dialog.owner = type("NotificationHost", (), {
                "notify_plugin": lambda _self, title, message, sound=False:
                    notifications.append((title, message, sound)) or True
            })()
            try:
                self.assertEqual(dialog.state["subtitleSettings"],
                                 {"defaultLanguage": "", "renameStandard": True, "renameCaptions": True})
                settings.setValue("subtitles/rename_captions", False)
                settings.setValue("subtitles/default_language", "fr")
                dialog._refresh_subtitle_settings()
                self.assertEqual(dialog.state["subtitleSettings"],
                                 {"defaultLanguage": "fr", "renameStandard": True, "renameCaptions": False})
                self.assertTrue(dialog.savePluginSettings({"notifyQueueComplete": True, "playQueueChime": True}))
                self.assertEqual(settings.value("plugins/example/settings", {}),
                                 {"notifyQueueComplete": True, "playQueueChime": True})
                self.assertTrue(dialog.notify("Plugin event", "Transfer finished", True))
                dialog._next()
                self.assertEqual(notifications, [
                    ("Plugin event", "Transfer finished", True),
                    ("Example queue complete", "All queued transcodes have finished.", True),
                ])
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_files_dropped_on_a_plugin_window_join_its_queue(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            video = root / "Dropped.mkv"
            video.write_bytes(b"video")
            entry = root / "Plugin.qml"
            entry.write_text(
                "import QtQuick\n"
                "Item {\n"
                "    objectName: 'dropPlugin'\n"
                "    property bool queued: false\n"
                "    DropArea {\n"
                "        anchors.fill: parent\n"
                "        onDropped: drop => { parent.queued = transcoder.queueFiles(drop.urls); drop.acceptProposedAction() }\n"
                "    }\n"
                "}\n", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Example", entry, "example"),
                                      QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            scanned = []
            dialog._scan = lambda paths: (scanned.append(paths), setattr(dialog, "scan", object()))
            try:
                dialog.resize(400, 300)
                dialog.show()
                app.processEvents()
                data = QMimeData()
                data.setUrls([QUrl.fromLocalFile(str(video)), QUrl("https://example.com/remote.mkv"),
                              QUrl.fromLocalFile(str(root / "missing.mkv"))])
                point = QPointF(dialog.view.width() / 2, dialog.view.height() / 2)
                buttons, modifiers = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
                enter = QDragEnterEvent(point.toPoint(), Qt.DropAction.CopyAction, data, buttons, modifiers)
                QApplication.sendEvent(dialog.view, enter)
                QApplication.sendEvent(dialog.view, QDragMoveEvent(point.toPoint(), Qt.DropAction.CopyAction, data,
                                                                   buttons, modifiers))
                QApplication.sendEvent(dialog.view, QDropEvent(point, Qt.DropAction.CopyAction, data, buttons, modifiers))
                app.processEvents()
                self.assertTrue(dialog.view.rootObject().property("queued"))
                self.assertEqual(scanned, [[str(video)]])
                self.assertEqual(dialog.localPaths([str(video), str(root / "missing.mkv"), "relative.mkv"]),
                                 [str(video)])
                self.assertFalse(dialog.queueFiles([str(video)]), "a scan is already running")
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_destination_adapter_gets_verified_file_options_and_reports_status(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            adapter = root / "destination.py"
            adapter.write_text(
                "from pathlib import Path\n"
                "def transfer(file_path, filename, options, report, cancelled):\n"
                "    assert Path(file_path).read_bytes() == b'encoded'\n"
                "    assert filename == 'output.mkv' and options == {'server': 'example'}\n"
                "    report('Uploaded', 1, '8 MB/s')\n",
                encoding="utf-8")
            plugin = Plugin("Destination", entry, "destination", destination=adapter)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            dialog = TranscoderDialog(plugin, settings)
            self.assertTrue(dialog.saveDestinationOptions({"server": "example"}))
            stage = root / "stage"
            stage.mkdir()
            target = stage / "output.mkv"
            target.write_bytes(b"encoded")
            dialog.destination_plugin = plugin
            dialog.destination_transfer = load_destination(plugin)
            dialog.destination_options = settings.value("plugins/destination/destination_options", {})
            dialog.destination_staging = stage
            dialog.target = target
            dialog.row = {"path": "/input.mkv", "name": "input.mkv"}
            dialog.set_state(inputs=[{"path": "/input.mkv"}], busy=True, encoding=True)
            reported = []
            dialog.changed.connect(lambda: reported.append(dialog.state["status"]))
            try:
                dialog._send_to_destination()
                for _ in range(300):
                    app.processEvents()
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(10)
                self.assertFalse(dialog.state["busy"])
                self.assertFalse(target.exists())
                self.assertFalse(stage.exists())
                self.assertTrue(any("Uploaded" in status and "8 MB/s" in status for status in reported))
                self.assertEqual(dialog.state["status"], "Encoding and destination transfer complete.")
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_failed_destination_transfer_keeps_verified_file_for_recovery(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            adapter = root / "destination.py"
            adapter.write_text("def transfer(*args):\n    raise RuntimeError('offline')\n", encoding="utf-8")
            plugin = Plugin("Destination", entry, "destination", destination=adapter)
            dialog = TranscoderDialog(plugin, QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            stage = root / "stage"
            stage.mkdir()
            target = stage / "output.mkv"
            target.write_bytes(b"encoded")
            dialog.destination_plugin = plugin
            dialog.destination_transfer = load_destination(plugin)
            dialog.destination_options = {}
            dialog.destination_staging = stage
            dialog.target = target
            dialog.row = {"path": "/input.mkv", "name": "input.mkv"}
            dialog.set_state(inputs=[{"path": "/input.mkv"}], busy=True, encoding=True)
            try:
                dialog._send_to_destination()
                for _ in range(300):
                    app.processEvents()
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(10)
                self.assertFalse(dialog.state["busy"])
                self.assertEqual(target.read_bytes(), b"encoded")
                self.assertIn(str(target), dialog.state["status"])
                self.assertIn("offline", dialog.state["status"])
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_plugin_full_screen_toggles_and_escape_restores_the_window(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                dialog.resize(640, 480)
                dialog.show()
                app.processEvents()
                normal_size = dialog.size()
                dialog.toggleFullScreen()
                self.assertTrue(dialog.isFullScreen())
                self.assertTrue(dialog.state["fullScreen"])
                QTest.keyClick(dialog, Qt.Key.Key_Escape)
                app.processEvents()
                self.assertFalse(dialog.state["fullScreen"])
                self.assertTrue(dialog.isVisible())
                self.assertEqual(dialog.size(), normal_size)
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_plugin_qml_initial_size_is_used_and_fits_the_screen(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            for dimensions in ("implicitWidth: 620; implicitHeight: 420", "implicitWidth: 10000; implicitHeight: 10000"):
                with self.subTest(dimensions=dimensions):
                    entry.write_text(f"import QtQuick\nItem {{ {dimensions} }}", encoding="utf-8")
                    dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
                    try:
                        available = dialog.screen().availableGeometry()
                        self.assertEqual(dialog.width(), min(int(dialog.view.root.implicitWidth()), available.width()))
                        self.assertEqual(dialog.height(), min(int(dialog.view.root.implicitHeight()), available.height()))
                    finally:
                        dialog.close_for_shutdown()
                        dialog.deleteLater()
                        app.processEvents()

    def test_plugin_window_sizes_are_named_and_the_size_is_remembered(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem { implicitWidth: 500; implicitHeight: 400 }", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                dialog.show()
                app.processEvents()
                self.assertEqual(dialog.state["windowSize"], "standard")
                dialog.setWindowSize("small")
                app.processEvents()
                self.assertLess(dialog.width(), 500)
                self.assertEqual(dialog.state["windowSize"], "small")
                dialog.resize(560, 380)
                app.processEvents()
                self.assertEqual(dialog.state["windowSize"], "custom")
                dialog.setWindowSize("fullScreen")
                app.processEvents()
                self.assertTrue(dialog.state["fullScreen"])
                dialog.setWindowSize("standard")
                app.processEvents()
                dialog.resize(560, 380)
                app.processEvents()
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()
            reopened = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                self.assertEqual((reopened.width(), reopened.height()), (560, 380))
                self.assertFalse(reopened.isFullScreen())
            finally:
                reopened.close_for_shutdown()
                reopened.deleteLater()
                app.processEvents()

    def test_plugins_get_mediaflos_controls_about_popup_and_messages(self):
        app = QApplication.instance() or QApplication([])
        from PySide6.QtQuick import QQuickItem
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            entry.write_text("""import QtQuick
import QtQuick.Layouts
import MediaFlo.PluginControls 1.0
Item {
    implicitWidth: 600; implicitHeight: 400
    property int messageInset: 40
    ColumnLayout {
        anchors.fill: parent
        AboutButton { objectName: "about"; license: "MIT." }
        StatusPill { label: "Ready"; level: "good" }
        HistoryList {
            objectName: "history"
            Layout.fillWidth: true; Layout.preferredHeight: 200
            entries: [{ time: new Date().toISOString(), title: "Today", level: "bad" },
                      { time: new Date(Date.now() - 3 * 86400000).toISOString(), title: "Earlier" },
                      { time: new Date(Date.now() - 60000).toISOString(), title: "Also today" }]
        }
        SplitPane {
            Layout.fillWidth: true; Layout.fillHeight: true
            first: Card { title: "One"; FormTextField {} FormSelect { model: ["a", "b"] } FormSwitch {} Hint { text: "x" } }
            second: EmptyState { title: "Nothing yet"; ActionButton { text: "Add" } StatusDot { level: "bad" } }
        }
    }
}
""", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Example", entry, identifier="example", version="1.2.0",
                                             updates="owner/example"), settings)
            offered = []
            dialog.owner = type("Owner", (), {"offer_plugin_updates": lambda _self, found: offered.extend(found)})()
            try:
                self.assertEqual([error.toString() for error in dialog.view.errors()], [])
                dialog.show()
                app.processEvents()
                popup = dialog.view.root.findChild(QQuickItem, "about")
                self.assertIsNotNone(popup)
                self.assertEqual(dialog.state["pluginRepository"], "https://github.com/owner/example")
                dialog.set_state(pluginUpdate={"id": "example", "version": "1.3.0"})
                dialog.offerPluginUpdate()
                self.assertEqual(offered, [{"id": "example", "version": "1.3.0"}])
                history = dialog.view.root.findChild(QQuickItem, "history")
                rows = history.findChild(QQuickItem, "historyListView")
                # Today opens with its two entries; the older day stays a collapsed heading.
                self.assertEqual((history.property("dayCount"), rows.property("count")), (2, 4))
                earlier = (date.today() - timedelta(days=3)).isoformat()
                history.setProperty("expandedDays", {earlier: True})
                app.processEvents()
                self.assertEqual(rows.property("count"), 5)
                dialog.showMessage("Uploaded   3 files.", "nonsense")
                toast = dialog.view.root.findChild(QQuickItem, "pluginMessage")
                # It fades in and hides itself 1.5 seconds later, so look as soon as it shows rather than after a set wait.
                for _ in range(100):
                    if toast.property("visible"):
                        break
                    QTest.qWait(10)
                self.assertEqual(dialog.state["message"]["text"], "Uploaded 3 files.")
                self.assertEqual(dialog.state["message"]["level"], "info")
                self.assertTrue(toast.property("visible"))
                # The note floats above the plugin's 40-pixel footer bar.
                self.assertEqual(dialog.view.root.height() - toast.y() - toast.height(), 58)
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_plugin_tabs_report_the_chosen_tab_and_skip_disabled_ones(self):
        app = QApplication.instance() or QApplication([])
        from PySide6.QtQuick import QQuickItem
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            entry.write_text("""import QtQuick
import MediaFlo.PluginControls 1.0
Item {
    implicitWidth: 600; implicitHeight: 200
    property var chosen: []
    TabStrip {
        objectName: "tabs"
        width: 600
        model: [{ text: "Queue", count: 4 }, "Video", { text: "Audio", enabled: false }, "Chapters"]
        onActivated: index => parent.chosen = parent.chosen.concat([index])
    }
}
""", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Example", entry), settings)
            try:
                self.assertEqual([error.toString() for error in dialog.view.errors()], [])
                dialog.show()
                app.processEvents()
                tabs = dialog.view.root.findChild(QQuickItem, "tabs")
                plugin = tabs.parentItem()
                def walk(item):
                    yield item
                    for child in item.childItems():
                        yield from walk(child)
                named = {item.objectName(): item for item in walk(tabs)}
                second = named["tabsTab1"]
                self.assertEqual(second.width(), 150)
                QTest.mouseClick(dialog.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 second.mapToScene(second.boundingRect().center()).toPoint())
                # The plugin owns the current tab, so a click only reports it.
                self.assertEqual(plugin.property("chosen").toVariant(), [1])
                self.assertEqual(tabs.property("currentIndex"), 0)
                tabs.setProperty("currentIndex", 1)
                tabs.forceActiveFocus()
                for key in (Qt.Key.Key_Right, Qt.Key.Key_End, Qt.Key.Key_Home):
                    QTest.keyClick(dialog.view, key)
                tabs.setProperty("currentIndex", 0)
                QTest.keyClick(dialog.view, Qt.Key.Key_Left)
                # Right skips the disabled Audio tab, and Left from the first tab wraps to the last.
                self.assertEqual(plugin.property("chosen").toVariant(), [1, 3, 3, 0, 3])
                self.assertIn("4", [item.property("text") for item in walk(named["tabsTab0"])])
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_a_plugin_can_resize_its_window_and_set_its_smallest_size(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem { implicitWidth: 500; implicitHeight: 400 }", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                dialog.show()
                app.processEvents()
                available = dialog.screen().availableGeometry()
                dialog.setWindowSize("fullScreen")
                app.processEvents()
                dialog.resizeWindow(640, 420)
                app.processEvents()
                geometry = dialog.windowGeometry()
                self.assertFalse(dialog.isFullScreen())
                self.assertEqual((geometry["width"], geometry["height"], geometry["state"]), (640, 420, "custom"))
                self.assertEqual(geometry["availableWidth"], available.width())
                dialog.resizeWindow(available.width() * 3, 420)
                app.processEvents()
                self.assertEqual(dialog.width(), available.width())
                self.assertTrue(available.contains(dialog.geometry()))
                dialog.resizeWindow(500, 400)
                dialog.setMinimumWindowSize(600, 450)
                app.processEvents()
                geometry = dialog.windowGeometry()
                self.assertEqual((geometry["minimumWidth"], geometry["minimumHeight"]), (600, 450))
                self.assertEqual((dialog.width(), dialog.height()), (600, 450))
                dialog.resizeWindow(300, 300)
                self.assertEqual((dialog.width(), dialog.height()), (600, 450))
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_a_window_closed_at_a_preset_reopens_at_that_presets_current_size(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem { implicitWidth: 500; implicitHeight: 400 }", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            dialog.show()
            app.processEvents()
            dialog.close_for_shutdown()
            dialog.deleteLater()
            app.processEvents()
            entry.write_text("import QtQuick\nItem { implicitWidth: 540; implicitHeight: 420 }", encoding="utf-8")
            updated = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                self.assertEqual(updated.state["windowSize"], "standard")
                self.assertEqual(updated.size(), updated._preset_size("standard"))
            finally:
                updated.close_for_shutdown()
                updated.deleteLater()
                app.processEvents()

    def test_plugin_window_sizes_are_asked_of_hyprland_which_ignores_app_geometry(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem { implicitWidth: 500; implicitHeight: 400 }", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            window = {"address": "0x1", "floating": False, "fullscreen": 0}
            try:
                with patch("mediaflo.hyprland.client", return_value=window), \
                        patch("mediaflo.hyprland.resize") as resize, \
                        patch("mediaflo.hyprland.maximize") as maximize:
                    dialog.setWindowSize("small")
                    size = dialog._preset_size("small")
                    resize.assert_called_once_with(window, size.width(), size.height())
                    dialog.setWindowSize("maximized")
                    maximize.assert_called_once_with(window)
                    window["fullscreen"] = 1
                    dialog._sync_window_state()
                    self.assertEqual(dialog.state["windowSize"], "maximized")
                    self.assertTrue(dialog.state["maximized"])
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_preview_frames_are_reused_per_queued_file(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            frame = root / "frame.png"
            image = QImage(4, 4, QImage.Format.Format_RGB32)
            image.fill(0)
            self.assertTrue(image.save(str(frame)))
            frames = [("00:00:00.000", frame.read_bytes())]
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                dialog.set_state(inputs=[{"path": path} for path in ("first", "second", "third")])
                with patch("mediaflo.transcode.Worker.start") as start:
                    dialog.previewFile("first")
                    dialog.preview_worker.signals.finished.emit(frames)
                    first = dialog.previews
                    dialog.previewFile("second")
                    self.assertEqual(dialog.previews, [])
                    dialog.preview_worker.signals.finished.emit(frames)
                    second = dialog.previews
                    self.assertNotEqual(first, second)
                    dialog.previewFile("third")
                    worker = dialog.preview_worker
                    dialog.previewFile("first")
                    self.assertEqual(dialog.previews, first)
                    self.assertTrue(worker.control.cancelled)
                    worker.signals.finished.emit(frames)
                    dialog.previewFile("second")
                    self.assertEqual(dialog.previews, second)
                    self.assertEqual(dialog.state["previewStatus"], "")
                    self.assertEqual(start.call_count, 3)

                    dialog.remove(0)
                    self.assertNotIn(first[0]["source"].rsplit("/", 1)[-1], dialog.view.images.images)
                    self.assertEqual(dialog.previews, second)
                    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                        self.assertTrue(dialog.clearQueue())
                    self.assertEqual(dialog.previews, [])
                    self.assertEqual(dialog.view.images.images, {})
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_clear_queue_requires_idle_confirmation_and_keeps_source_files(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            source = root / "source.mkv"
            source.touch()
            dialog = TranscoderDialog(Plugin("Video Example", entry, "video-example"), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                inputs = [{"path": str(source), "outputStem": "Edited name"}]
                dialog.set_state(inputs=inputs, busy=True, output=str(root))
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as confirm:
                    self.assertFalse(dialog.clearQueue())
                    confirm.assert_not_called()
                    dialog.set_state(busy=False)
                    self.assertFalse(dialog.clearQueue())
                    self.assertEqual(dialog.state["inputs"], inputs)
                    self.assertEqual(confirm.call_args.args[-1], QMessageBox.StandardButton.No)
                    confirm.return_value = QMessageBox.StandardButton.Yes
                    self.assertTrue(dialog.clearQueue())
                self.assertEqual(dialog.state["inputs"], [])
                self.assertEqual(dialog.state["output"], str(root))
                self.assertTrue(source.exists())
            finally:
                dialog.deleteLater()
                app.processEvents()

    def test_explicit_defaults_survive_reopening_without_saving_the_queue(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text(
                "import QtQuick\nimport QtQuick.Controls\nimport MediaFlo.PluginControls 1.0\n"
                "Flickable { FastWheel {} ScrollBar.vertical: MediaScrollBar {} }",
                encoding="utf-8",
            )
            plugin = Plugin("Video Example", entry, "video-example")
            library = root / "Library"
            inbox = root / "Inbox"
            selected = inbox / "Encoded"
            library.mkdir()
            selected.mkdir(parents=True)
            path = str(root / "test.ini")
            settings = QSettings(path, QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(library))
            automation.save_options(settings, automation.Options(enabled=True, folders=(str(inbox),)))

            dialog = TranscoderDialog(plugin, settings)
            self.assertEqual(dialog.state["defaults"], {})
            defaults = asdict(Encoding("mkv", "hevc", 29, 1080, "copy-best", False, "software",
                                       frame_rate="24000/1001", preset="slow", bit_depth=10, tune="animation",
                                       level="5.1", keep_chapters=False))
            dialog.set_state(output=str(selected), inputs=[{"path": "source.mkv"}])
            dialog.saveDefaults(defaults)
            self.assertEqual(dialog.state["defaultsNotice"], "Defaults saved.")
            dialog.set_state(output=str(inbox))
            try:
                reopened = TranscoderDialog(plugin, QSettings(path, QSettings.Format.IniFormat))
                try:
                    self.assertEqual(reopened.state["defaults"], defaults)
                    self.assertEqual(reopened.state["output"], str(selected))
                    self.assertEqual(reopened.state["inputs"], [])
                finally:
                    reopened.deleteLater()
            finally:
                dialog.deleteLater()
                app.processEvents()

    def test_user_presets_rename_and_delete_without_changing_defaults(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            plugin = Plugin("Video Example", entry, "video-example")
            path = str(root / "test.ini")
            options = asdict(Encoding("mkv", "hevc", 29, 1080, "copy-best", False, "software", subtitle_mode="forced"))
            dialog = TranscoderDialog(plugin, QSettings(path, QSettings.Format.IniFormat))
            try:
                dialog.set_state(inputs=[{"path": "source.mkv"}])
                self.assertTrue(dialog.saveUserPreset(" Archive ", options))
                self.assertFalse(dialog.saveUserPreset("archive", {**options, "quality": 12}))
                self.assertIn("already exists", dialog.state["presetNotice"])
                self.assertTrue(dialog.updateUserPreset("Archive", {**options, "quality": 12}))
                self.assertEqual(dialog.state["userPresets"]["Archive"]["quality"], 12)
                self.assertFalse(dialog.updateUserPreset("Missing", options))
                self.assertTrue(dialog.updateUserPreset("Archive", options))
                self.assertTrue(dialog.renameUserPreset("Archive", "Film archive"))
                self.assertEqual(dialog.state["userPresets"], {"Film archive": options})
                self.assertEqual(dialog.state["defaults"], {})
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

            reopened = TranscoderDialog(plugin, QSettings(path, QSettings.Format.IniFormat))
            try:
                self.assertEqual(reopened.state["userPresets"], {"Film archive": options})
                self.assertEqual(reopened.state["inputs"], [])
                self.assertTrue(reopened.deleteUserPreset("Film archive"))
                self.assertEqual(QSettings(path, QSettings.Format.IniFormat).value(reopened.presets_key), {})
                self.assertEqual(reopened.state["defaults"], {})
            finally:
                reopened.close_for_shutdown()
                reopened.deleteLater()
                app.processEvents()

    def test_presets_and_defaults_keep_a_plugins_own_options(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            plugin = Plugin("Video Example", entry, "video-example")
            path = str(root / "test.ini")
            options = {**asdict(Encoding("mkv", "hevc", 29, 1080, "copy-best", False, "software")),
                       "plugin_options": {"send_on_start": True, "languages": ["eng"]}}
            dialog = TranscoderDialog(plugin, QSettings(path, QSettings.Format.IniFormat))
            try:
                self.assertTrue(dialog.state["pluginOptions"])
                self.assertTrue(dialog.saveUserPreset("Archive", options))
                dialog.saveDefaults(options)
                self.assertFalse(dialog.saveUserPreset("Broken", {**options, "plugin_options": ["not", "a", "map"]}))
                self.assertEqual(dialog.state["presetNotice"], "Invalid plugin options.")
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

            reopened = TranscoderDialog(plugin, QSettings(path, QSettings.Format.IniFormat))
            try:
                self.assertEqual(reopened.state["userPresets"], {"Archive": options})
                self.assertEqual(reopened.state["defaults"]["plugin_options"], options["plugin_options"])
            finally:
                reopened.close_for_shutdown()
                reopened.deleteLater()
                app.processEvents()

    def test_subtitles_can_follow_the_audio_languages_as_best_they_can(self):
        track = lambda index, language="", **extra: {"index": index, "tags": {"language": language} if language else {},
                                                     "codec_name": "subrip", **extra}
        row = {"path": "film.mkv", "audio": [track(1, "fre", channels=6), track(2, "eng", channels=2)],
               "subtitleTracks": [track(3, "en"), track(4, "fre"), track(5, "spa"), track(6)]}
        encoding = Encoding("mkv", "hevc", 24, 0, "copy", False, "software", subtitle_mode="copy",
                            subtitle_match_audio=True)
        kept = lambda encoding, row=row: [track["index"] for track, _codec, _flags in subtitle_plan(row, encoding)]
        self.assertEqual(kept(encoding), [3, 4, 6])
        self.assertEqual(kept(replace(encoding, audio_languages=["fre"])), [4, 6])
        self.assertEqual(kept(replace(encoding, subtitle_match_audio=False)), [3, 4, 5, 6])
        # With no audio language known, every subtitle stays; a file's own track choice is never filtered.
        unknown = {**row, "audio": [track(1)]}
        self.assertEqual(kept(encoding, unknown), [3, 4, 5, 6])
        chosen = {**row, "selectedSubtitles": {"5": {}}}
        self.assertEqual(kept(encoding, chosen), [5])

    def test_a_plugin_queue_is_remembered_and_restored_with_its_edits(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            kept, changed, gone = (root / name for name in ("kept.mkv", "changed.mkv", "gone.mkv"))
            for video in (kept, changed, gone):
                video.write_bytes(b"video")
            rows = [{"path": str(video), "name": video.name, "duration": 60} for video in (kept, changed, gone)]
            rows[0]["selectedAudio"] = [2]
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            with patch("mediaflo.appsettings.state_root", return_value=root / "state"):
                dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
                try:
                    dialog.set_state(inputs=rows)
                    self.assertTrue(dialog.saveQueue({"overrides": {str(kept): {"quality": 20}}}))
                finally:
                    dialog.close_for_shutdown()
                changed.write_bytes(b"a longer video")
                gone.unlink()
                dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
                try:
                    with patch.object(dialog, "_scan") as scan:
                        self.assertEqual(dialog.restoreQueue(), {"overrides": {str(kept): {"quality": 20}}})
                    self.assertEqual(dialog.state["inputs"], [rows[0]])
                    scan.assert_called_once_with([str(changed)])
                    self.assertIn("Restored 2 videos", dialog.state["status"])
                    self.assertIn("gone.mkv", dialog.state["status"])
                    # A queue that isn't empty is never replaced, and an emptied one forgets what was saved.
                    self.assertEqual(dialog.restoreQueue(), {})
                    dialog.set_state(inputs=[])
                    self.assertTrue(dialog.saveQueue({}))
                    self.assertEqual(dialog.restoreQueue(), {})
                finally:
                    dialog.close_for_shutdown()
                app.processEvents()

    def test_import_preset_validates_the_file_and_never_replaces_a_name(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Plugin.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            source = root / "preset.json"
            options = asdict(Encoding("mp4", "h264", 22, 720, "aac", False, "software"))
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                with patch("mediaflo.transcode.pickers.file", return_value=str(source)):
                    source.write_text("{", encoding="utf-8")
                    self.assertFalse(dialog.importUserPreset())
                    self.assertIn("not valid", dialog.state["presetNotice"])
                    source.write_text(json.dumps({"version": 1, "name": "Small", "encoding": options}), encoding="utf-8")
                    self.assertTrue(dialog.importUserPreset())
                    source.write_text(json.dumps({"version": 1, "name": "small",
                                                  "encoding": {**options, "quality": 30}}), encoding="utf-8")
                    self.assertFalse(dialog.importUserPreset())
                    self.assertIn("already exists", dialog.state["presetNotice"])
                self.assertEqual(dialog.state["userPresets"], {"Small": options})
                self.assertEqual(dialog.state["defaults"], {})
                exported = root / "out.json"
                with patch("mediaflo.transcode.pickers.save_file", return_value=str(exported)) as picker:
                    self.assertFalse(dialog.exportUserPreset("Missing"))
                    picker.assert_not_called()
                    self.assertTrue(dialog.exportUserPreset("Small"))
                self.assertEqual(json.loads(exported.read_text(encoding="utf-8")),
                                 {"version": 1, "name": "Small", "encoding": options})
                self.assertTrue(dialog.deleteUserPreset("Small"))
                with patch("mediaflo.transcode.pickers.file", return_value=str(exported)):
                    self.assertTrue(dialog.importUserPreset())
                self.assertEqual(dialog.state["userPresets"], {"Small": options})
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_a_plugin_that_needs_a_newer_mediaflo_is_refused_and_left_out_of_its_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for identifier, requires in (("current", "1.0"), ("future", "999.0.0")):
                (root / identifier).mkdir()
                (root / identifier / "Plugin.qml").touch()
                (root / identifier / "plugin.json").write_text(json.dumps(dict(
                    api=1, id=identifier, name=identifier.title(), entry="Plugin.qml", version="2.0", mediaflo=requires)),
                    encoding="utf-8")
            self.assertEqual(load_plugin(root / "current").requires, "1.0")
            with self.assertRaisesRegex(ValueError, "Future 2.0 needs MediaFlo 999.0.0 or later"):
                load_plugin(root / "future")
            self.assertEqual([item.identifier for item in load_plugins(root)], ["current"])

    def test_a_plugin_for_a_newer_plugin_api_is_told_to_update_mediaflo(self):
        from mediaflo.plugins import NeedsNewerMediaFlo
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Plugin.qml").touch()
            (root / "plugin.json").write_text(json.dumps(dict(api=2, id="later", name="Later", entry="Plugin.qml")), encoding="utf-8")
            with self.assertRaisesRegex(NeedsNewerMediaFlo, "Later uses plugin API 2"):
                load_plugin(root)
            (root / "plugin.json").write_text(json.dumps(dict(api=0, id="older", name="Older", entry="Plugin.qml")), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsupported API version"):
                load_plugin(root)

    def test_a_plugin_window_is_told_which_mediaflo_and_plugin_api_it_runs_in(self):
        from mediaflo import __version__
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Plugin.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (root / "plugin.json").write_text(json.dumps(dict(api=1, id="told", name="Told", entry="Plugin.qml")), encoding="utf-8")
            dialog = TranscoderDialog(load_plugin(root), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                self.assertEqual((dialog.state["mediafloVersion"], dialog.state["pluginApi"]), (__version__, 1))
            finally:
                dialog.close()
                dialog.deleteLater()

    def test_manifest_loads_only_an_entry_inside_the_plugin_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            plugin = root / "plugin"
            plugin.mkdir()
            entry = plugin / "Example.qml"
            entry.touch()
            manifest = dict(api=1, id="video-example", name="Video Example", entry=entry.name, version="0.1.0")
            config = plugin / "plugin.json"
            config.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).entry, entry.resolve())
            self.assertEqual(load_plugin(plugin).version, "0.1.0")
            self.assertEqual(load_plugin(plugin).icon, "")
            other = root / "other"
            other.mkdir()
            (other / entry.name).touch()
            (other / "plugin.json").write_text(json.dumps({**manifest, "id": "second", "name": "Second"}), encoding="utf-8")
            self.assertEqual([item.identifier for item in load_plugins(root)], ["second", "video-example"])
            (root / "Outside.qml").touch()
            config.write_text(json.dumps({**manifest, "updates": "someone/example-plugin"}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).updates, "someone/example-plugin")
            logo = plugin / "logo.svg"
            logo.touch()
            config.write_text(json.dumps({**manifest, "logo": logo.name}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).logo, logo.resolve())
            (plugin / "symbol.svg").write_text('<svg viewBox="0 0 16 16" stroke="currentColor"><path d="M2 2h12"/></svg>',
                                               encoding="utf-8")
            config.write_text(json.dumps({**manifest, "icon": "video", "symbol": "symbol.svg"}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).icon, "plugin-video-example")
            self.assertIn('stroke="COLOR"', ICONS["plugin-video-example"])
            config.write_text(json.dumps({**manifest, "color": "#1FB85A"}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).color, "#1fb85a")
            config.write_text(json.dumps({**manifest, "menu": [{"id": "browse", "text": " Browse ", "icon": "folder",
                                                                 "when": "uploadReady"}]}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).menu, (("browse", "Browse", "folder", "uploadReady"),))
            config.write_text(json.dumps({**manifest, "stage": "beta"}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).stage, "beta")
            config.write_text(json.dumps({**manifest, "stage": "rc"}), encoding="utf-8")
            self.assertEqual(load_plugin(plugin).stage, "rc")
            logo.write_text('<svg viewBox="0 0 16 16" stroke="#000"/>', encoding="utf-8")
            for change in (dict(entry="../Outside.qml"), dict(api=2), dict(icon="unknown-icon"), dict(icon=[]),
                           dict(updates="https://github.com/someone/example-plugin"), dict(updates=1),
                           dict(logo="../Outside.qml"), dict(logo="missing.png"), dict(tray="yes"), dict(upload="../outside.py"),
                           dict(symbol="../Outside.qml"), dict(symbol="logo.svg"), dict(symbol=1),
                           dict(color="green"), dict(color="#1fb85"), dict(color=1),
                           dict(menu={}), dict(menu=[{"id": "Browse", "text": "x"}]), dict(menu=[{"id": "a", "text": ""}]),
                           dict(menu=[{"id": "a", "text": "x", "when": "always"}]), dict(menu=[{"id": "a", "text": "x", "icon": "nope"}]),
                           dict(menu=[{"id": "a", "text": "x"}] * 2), dict(menu=[{"id": f"a{n}", "text": "x"} for n in range(5)]),
                           dict(stage="stable"), dict(stage="Beta"), dict(stage=1)):
                config.write_text(json.dumps({**manifest, **change}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_plugin(plugin)

    def test_only_outputs_visible_to_automation_are_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save = root / "Library"
            output = root / "Inbox"
            for directory in (save, output):
                directory.mkdir()
            self.assertFalse(watched_output(output, automation.Options(folders=(str(root),)), str(save)))
            chosen = automation.Options(enabled=True, folders=(str(root),))
            self.assertTrue(watched_output(output, chosen, str(save)))
            self.assertFalse(watched_output(save, chosen, str(save)))
            nested = save / "Inbox"
            nested.mkdir()
            chosen.folders = (str(nested),)
            self.assertTrue(watched_output(nested, chosen, str(save)))

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_software_encoders_create_playable_outputs_from_the_scanned_stream(self):
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "Source.mkv"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-vf", "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=limited",
                            "-t", "1", "-c:v", "ffv1", str(source)], check=True, capture_output=True, timeout=30)
            data = probe_media(source)
            row = dict(path=str(source), video=data["streams"][0], audio=[])
            for codec, container, depth in (("h264", "mp4", 8), ("hevc", "mkv", 8), ("av1", "mkv", 8),
                                            ("av1", "mkv", 10), ("av1", "mkv", 12)):
                with self.subTest(codec=codec, depth=depth):
                    output = Path(folder) / f"{codec}-{depth}.part"
                    executable, encoder, pixel = select_encoder(codec, "software", depth=depth)
                    encoding = Encoding(container, codec, 25, 480, "copy-best", False, "software")
                    args = encode_args(row, output, encoding, encoder, pixel)
                    result = subprocess.run([executable, *args], capture_output=True, timeout=45)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    stream = probe_media(output)["streams"][0]
                    self.assertEqual((stream["codec_name"], stream["height"]), (codec, 128))
                    self.assertEqual(video_depth(stream), depth)
                    self.assertEqual([stream.get(key) for key in ("color_space", "color_transfer", "color_primaries")],
                                     ["bt709"] * 3)

    def test_hardware_choices_use_the_requested_encoder_without_cpu_fallback(self):
        for backend, suffix, quality_flag, level in (("intel", "qsv", "-global_quality", "41"),
                                                      ("nvidia", "nvenc", "-cq", "4.1")):
            with self.subTest(backend=backend):
                encoding = Encoding("mkv", "av1", 25, 720, "copy", True, backend, level="4.1")
                args = encode_args(dict(path="input.mkv", video={"index": 1}, audio=[]), "output.part",
                                   encoding, f"av1_{suffix}", "p010le")
                self.assertEqual(args[args.index("-c:v") + 1], f"av1_{suffix}")
                self.assertEqual(args[args.index(quality_flag) + 1], "25")
                self.assertEqual(args[args.index("-level:v") + 1], level)

    def test_extreme_speed_presets_reach_the_selected_encoder(self):
        row = dict(path="input.mkv", video={"index": 0}, audio=[])
        for codec, backend, encoder, flag, fastest, slowest in (
            ("h264", "software", "libx264", "-preset", "veryfast", "veryslow"),
            ("hevc", "software", "libkvazaar", "-kvazaar-params", "preset=veryfast,qp=25", "preset=veryslow,qp=25"),
            ("av1", "software", "libsvtav1", "-preset", "12", "2"),
            ("av1", "software", "libaom-av1", "-cpu-used", "8", "2"),
            ("hevc", "intel", "hevc_qsv", "-preset", "veryfast", "veryslow"),
            ("av1", "nvidia", "av1_nvenc", "-preset", "p1", "p7"),
        ):
            for preset, expected in (("veryfast", fastest), ("veryslow", slowest)):
                with self.subTest(encoder=encoder, preset=preset):
                    encoding = Encoding("mkv", codec, 25, 0, "copy-best", False, backend, preset=preset)
                    args = encode_args(row, "output.part", encoding, encoder, "yuv420p")
                    self.assertEqual(args[args.index(flag) + 1], expected)

    def test_best_audio_maps_lossless_dts_hd_without_stripping_core(self):
        row = dict(path="input.mkv", video={"index": 0, "avg_frame_rate": "24000/1001"}, audio=[
            {"index": 1, "codec_name": "dts", "profile": "DTS", "channels": 6, "bit_rate": "1500000"},
            {"index": 2, "codec_name": "dts", "profile": "DTS-HD MA", "channels": 6},
            {"index": 3, "codec_name": "aac", "profile": "LC", "channels": 8},
        ])
        for container in ("mkv", "mp4"):
            with self.subTest(container=container):
                encoding = Encoding(container, "hevc", 20, 0, "copy-best", False, "software",
                                    frame_rate="cfr", preset="slow")
                args = encode_args(row, "output.part", encoding, "libx265", "yuv420p")
                self.assertEqual([args[index + 1] for index, value in enumerate(args) if value == "-map"], ["0:0", "0:2"])
                self.assertEqual(args[args.index("-c:a") + 1], "copy")
                self.assertEqual(args[args.index("-r") + 1], "24000/1001")
                self.assertNotIn("-bsf:a", args)
        truehd = dict(row, audio=[{"index": 1, "codec_name": "truehd", "channels": 8}])
        with self.assertRaisesRegex(ValueError, "Use MKV to pass through TrueHD"):
            encode_args(truehd, "output.part", Encoding("mp4", "hevc", 20, 0, "copy-best", False, "software"),
                        "libx265", "yuv420p")

    def test_queue_audio_languages_filter_before_ranking_but_not_manual_tracks(self):
        row = dict(path="input.mkv", video={"index": 0}, audio=[
            {"index": 1, "codec_name": "flac", "channels": 6, "tags": {"language": "jpn"}},
            {"index": 2, "codec_name": "ac3", "channels": 6, "tags": {"language": "fra"}},
            {"index": 3, "codec_name": "aac", "channels": 2, "tags": {"language": "en"}},
            {"index": 4, "codec_name": "aac", "channels": 2},
        ])

        def tracks(mode, languages, source=row):
            encoding = Encoding("mkv", "h264", 25, 480, mode, False, "software", audio_languages=languages)
            args = encode_args(source, "output.part", encoding, "libx264", "yuv420p")
            return [args[index + 1] for index, value in enumerate(args) if value == "-map"]

        self.assertEqual(tracks("copy", ["eng", "fre"]), ["0:0", "0:2", "0:3"])
        self.assertEqual(tracks("copy-best", ["eng", "fre"]), ["0:0", "0:2"])
        self.assertEqual(tracks("copy", ["und"]), ["0:0", "0:4"])
        self.assertEqual(tracks("aac", ["fre"]), ["0:0", "0:1", "0:2", "0:3", "0:4"])
        with self.assertRaisesRegex(ValueError, "No audio tracks match"):
            tracks("copy", ["ita"])
        manual = dict(row, selectedAudio={"1": {"codec": "default", "language": "", "title": ""}})
        self.assertEqual(tracks("copy-best", ["fre"], manual), ["0:0", "0:1"])

    def test_explicit_bit_depth_never_selects_an_encoder_that_cannot_produce_it(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value="system"), \
             patch("mediaflo.transcode.available_encoders", side_effect=[{"libkvazaar"}, {"libx265"}]), \
             patch("mediaflo.transcode.pixel_formats", side_effect=[{"yuv420p"}, {"yuv420p12le"}]):
            self.assertEqual(select_encoder("hevc", "software", depth=12), ("system", "libx265", "yuv420p12le"))
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value=None), \
             patch("mediaflo.transcode.available_encoders", return_value={"libopenh264"}), \
             patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            with self.assertRaisesRegex(ValueError, "12-bit"):
                select_encoder("h264", "software", depth=12)

    def test_animation_tune_selects_x264_instead_of_ignoring_the_tune(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value="system"), \
             patch("mediaflo.transcode.available_encoders", side_effect=[{"libopenh264"}, {"libx264"}]), \
             patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            _, encoder, pixel = select_encoder("h264", "software", tune="animation")
        self.assertEqual(encoder, "libx264")
        settings = Encoding("mkv", "h264", 25, 0, "aac", False, "software", tune="animation")
        args = encode_args(dict(path="input.mkv", video={"index": 0}, audio=[]), "output.part", settings, encoder, pixel)
        self.assertEqual(args[args.index("-tune") + 1], "animation")
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value=None), \
             patch("mediaflo.transcode.available_encoders", return_value={"libopenh264"}):
            with self.assertRaisesRegex(ValueError, "requires FFmpeg with libx264"):
                select_encoder("h264", "software", tune="animation")

    def test_auto_level_prefers_the_bundled_encoder_but_manual_level_requires_support(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
             patch("mediaflo.transcode.find_installed", return_value="system"), \
             patch("mediaflo.transcode.available_encoders", side_effect=[{"libopenh264"}, {"libopenh264"}, {"libx264"}]), \
             patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            self.assertEqual(select_encoder("h264", "software"), ("bundled", "libopenh264", "yuv420p"))
            self.assertEqual(select_encoder("h264", "software", level="4.1"), ("system", "libx264", "yuv420p"))
        with self.assertRaisesRegex(ValueError, "not valid for this codec"):
            Encoding("mkv", "h264", 25, 0, "copy-best", False, "software", level="5.3")

    def test_scan_summary_shows_input_size_and_clock_runtime_when_available(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "Source.mkv"
            source.write_bytes(b"\0" * 1_500_000)
            metadata = {"format": {"duration": "3723.8", "size": "1000"},
                        "streams": [{"codec_type": "video", "width": 1920, "height": 1080, "codec_name": "h264"}]}
            with patch("mediaflo.transcode.probe_media", return_value=metadata):
                control = TaskControl(WorkerSignals())
                rows, errors = scan_inputs([source], control, "decimal")
                self.assertEqual(errors, [])
                self.assertEqual(rows[0]["summary"], "1920 × 1080 · h264 · 1.5 MB · 01:02:03")
                self.assertEqual(rows[0]["duration"], 3723.8)
                metadata["format"]["duration"] = "N/A"
                rows, errors = scan_inputs([source], control)
                self.assertEqual(errors, [])
                self.assertEqual(rows[0]["summary"], "1920 × 1080 · h264 · 1.4 MiB")

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_previews_back_off_when_audio_outlasts_the_video(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.mkv"
            subprocess.run([ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=24:duration=2",
                            "-f", "lavfi", "-i", "sine=duration=2.5", "-c:v", "mpeg4", "-c:a", "aac", str(source)],
                           check=True, capture_output=True, timeout=30)
            rows, errors = scan_inputs([source], TaskControl(WorkerSignals()))
            self.assertEqual(errors, [])
            frames = grab_previews(rows[0], TaskControl(WorkerSignals()))
            self.assertEqual(len(frames), 10)
            self.assertTrue(all(data.startswith(b"\xff\xd8") for _, data in frames))

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_blu_ray_folders_give_main_clips_named_from_the_disc_and_pcm_becomes_flac(self):
        executable, encoder, pixel = select_encoder("h264", "software")
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stream = root / "Library" / "Blue.2026.1080p.BluRay" / "BDMV" / "STREAM"
            season = root / "Library" / "HARBOR_LIGHTS_S1_D1" / "BDMV" / "STREAM"
            stream.mkdir(parents=True)
            season.mkdir(parents=True)
            for folder, name, seconds in ((stream, "00001.m2ts", 1), (stream, "00800.m2ts", 3),
                                          (season, "00004.m2ts", 3), (season, "00005.m2ts", 3)):
                subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=128x128:rate=5:duration={seconds}",
                                "-f", "lavfi", "-i", f"sine=duration={seconds}:sample_rate=48000",
                                "-c:v", "mpeg2video", "-c:a", "pcm_bluray", "-streamid", "0:0x1011", "-streamid", "1:0x1100",
                                "-f", "mpegts", str(folder / name)],
                               check=True, capture_output=True, timeout=30)
            # The disc keeps the audio language in CLIPINF and the chapter marks in a PLAYLIST, not in the .m2ts.
            (stream.parent / "CLIPINF").mkdir()
            program = (bytes(4) + b"\x10\x01\x02\x00" + b"\x10\x11\x05\x02\x41\x00\x00\x00"
                       + b"\x11\x00\x05\x80\x31jpn")
            (stream.parent / "CLIPINF" / "00800.clpi").write_bytes(
                b"HDMV0200" + bytes(4) + (20).to_bytes(4, "big") + bytes(4) + bytes(4) + b"\x00\x01" + program)
            (stream.parent / "PLAYLIST").mkdir()
            start = 27_000_000
            item = b"00800M2TS" + bytes(3) + start.to_bytes(4, "big") + (start + 135_000).to_bytes(4, "big")
            marks = b"".join(b"\x00\x01\x00\x00" + (start + offset).to_bytes(4, "big") + b"\xff\xff" + bytes(4)
                             for offset in (0, 45_000, 90_000))
            playlist = bytes(6) + b"\x00\x01\x00\x00" + len(item).to_bytes(2, "big") + item
            (stream.parent / "PLAYLIST" / "00000.mpls").write_bytes(
                b"MPLS0200" + (20).to_bytes(4, "big") + (20 + len(playlist)).to_bytes(4, "big") + bytes(4)
                + playlist + bytes(4) + b"\x00\x03" + marks)
            loose = root / "Library" / "recording.ts"
            loose.write_bytes((stream / "00001.m2ts").read_bytes())
            # A plugin that made the backup named one of its clips, and a small one it would otherwise leave out.
            (season / "00006.m2ts").write_bytes((stream / "00001.m2ts").read_bytes())
            (season.parent.parent / "mediaflo-names.json").write_text(
                '{"names": {"00005": "Harbor Lights: Pier - S01E02", "00006": "Harbor Lights - S01E03", "1": 7}}')

            rows, errors = scan_inputs([root / "Library"], TaskControl(WorkerSignals()))
            self.assertEqual(errors, [])
            encoding = Encoding("mkv", "h264", 25, 0, "copy-best", False, "software")
            self.assertEqual([(row["name"], output_filename(row, encoding)) for row in rows], [
                ("Blue.2026.1080p.BluRay · 00800.m2ts", "Blue (2026) - 00800.mkv"),
                ("HARBOR_LIGHTS_S1_D1 · 00004.m2ts", "Harbor Lights - S01 - 00004.mkv"),
                ("HARBOR_LIGHTS_S1_D1 · 00005.m2ts", "Harbor Lights Pier - S01E02.mkv"),
                ("HARBOR_LIGHTS_S1_D1 · 00006.m2ts", "Harbor Lights - S01E03.mkv"),
                ("recording.ts", "recording.mkv")])
            self.assertEqual(rows[0]["audio"][0]["codec_name"], "pcm_bluray")
            output = root / "output.mkv"
            result = subprocess.run([executable, *encode_args(rows[0], output, encoding, encoder, pixel)],
                                    input=chapter_metadata(rows[0]["chapters"]), capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            audio = [stream for stream in probe_media(output)["streams"] if stream["codec_type"] == "audio"]
            self.assertEqual([(track["codec_name"], track["tags"]["language"]) for track in audio], [("flac", "jpn")])
            self.assertEqual([round(chapter["start"] / 1_000_000) for chapter in rows[0]["chapters"]], [0, 1, 2])
            self.assertEqual(len(probe_media(output, chapters=True)["chapters"]), 3)
            self.assertEqual(rows[1]["chapters"], [])
            titled = disc_chapters(stream / "00800.m2ts", 3, [
                {"start": 0, "end": 1_000_000, "tags": {"title": "Opening"}, "title": "Opening"},
                {"start": 1_000_000, "end": 2_000_000, "tags": {"title": "The journey"}, "title": "The journey"},
            ])
            self.assertEqual([chapter["title"] for chapter in titled], ["Opening", "The journey", "Chapter 3"])

            def language(row, **override):
                options = Encoding("mkv", "h264", 25, 0, "copy-best", False, "software", **override)
                args = encode_args(row, output, options, encoder, pixel)
                return [args[index + 1] for index, arg in enumerate(args) if arg == "-metadata:s:a:0"]

            self.assertEqual(language(rows[0], audio_language="eng"), ["language=jpn"])
            self.assertEqual(language(rows[0], audio_language="eng", audio_language_mode="all"), ["language=eng"])
            self.assertEqual(language(rows[1]), [])
            self.assertEqual(language(rows[1], audio_language="eng"), ["language=eng"])
            with self.assertRaises(ValueError):
                Encoding("mkv", "h264", 25, 0, "copy", False, "software", audio_language="English")

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_forced_subtitle_selection_and_manual_flags_survive_encoding(self):
        app = QApplication.instance() or QApplication([])
        executable, encoder, pixel = select_encoder("h264", "software")
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, captions, entry = (root / name for name in ("source.mkv", "lines.srt", "Test.qml"))
            captions.write_text("1\n00:00:00,000 --> 00:00:00,800\nA line\n", encoding="utf-8")
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5:duration=1",
                            "-i", str(captions), "-map", "0:v", "-map", "1:s", "-map", "1:s", "-c:v", "ffv1",
                            "-metadata:s:s:0", "language=eng", "-metadata:s:s:1", "language=fra",
                            "-disposition:s:0", "default", "-disposition:s:1", "forced", str(source)],
                           check=True, capture_output=True, timeout=30)
            rows, errors = scan_inputs([source], TaskControl(WorkerSignals()))
            self.assertEqual(errors, [])
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            try:
                dialog.set_state(inputs=rows)
                self.assertEqual(len(rows[0]["subtitleTracks"]), 2)

                def encode(container, mode, subtitle_language="", subtitle_language_mode="missing"):
                    encoding = Encoding(container, "h264", 25, 0, "copy-best", False, "software", subtitle_mode=mode,
                                        subtitle_language=subtitle_language,
                                        subtitle_language_mode=subtitle_language_mode)
                    output = root / f"output.{container}"
                    result = subprocess.run([executable, *encode_args(dialog.state["inputs"][0], output, encoding, encoder, pixel)],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    tracks = [stream for stream in probe_media(output)["streams"] if stream["codec_type"] == "subtitle"]
                    self.assertEqual(dialog.outputSummary(0, asdict(encoding))["subtitles"], len(tracks))
                    return tracks

                (forced,) = encode("mkv", "forced")
                self.assertEqual(forced["tags"]["language"], "fra")
                self.assertEqual(forced["disposition"]["forced"], 1)
                (forced_override,) = encode("mkv", "forced", "eng", "all")
                self.assertEqual(forced_override["tags"]["language"], "eng")

                dialog.chooseSubtitleTracks(0, True, "none")
                dialog.setSubtitleTrack(0, rows[0]["subtitleTracks"][0]["index"], True, True, True)
                (manual,) = encode("mkv", "none")
                self.assertEqual(manual["tags"]["language"], "eng")
                self.assertEqual((manual["disposition"]["default"], manual["disposition"]["forced"]), (1, 1))
                (mp4,) = encode("mp4", "none")
                self.assertEqual((mp4["codec_name"], mp4["tags"]["language"]), ("mov_text", "eng"))

                dialog.chooseSubtitleTracks(0, False, "none")
                bitmap = {**rows[0]["subtitleTracks"][0], "codec_name": "hdmv_pgs_subtitle"}
                dialog.set_state(inputs=[{**rows[0], "subtitleTracks": [bitmap]}])
                encoding = Encoding("mp4", "h264", 25, 0, "copy-best", False, "software", subtitle_mode="copy")
                self.assertIn("Choose MKV", dialog.outputSummary(0, asdict(encoding))["subtitleError"])
                with self.assertRaisesRegex(ValueError, "Choose MKV"):
                    encode_args(dialog.state["inputs"][0], root / "invalid.mp4", encoding, encoder, pixel)
                with self.assertRaisesRegex(ValueError, "valid subtitle language"):
                    Encoding("mkv", "h264", 25, 0, "copy-best", False, "software", subtitle_language="English")
                untagged = {**rows[0]["subtitleTracks"][0], "tags": {}}
                source = {**rows[0], "subtitleTracks": [untagged], "selectedSubtitles": None}
                language_args = encode_args(
                    source, root / "language.mkv",
                    Encoding("mkv", "h264", 25, 0, "copy-best", False, "software", subtitle_mode="copy",
                             subtitle_language="spa"), encoder, pixel)
                self.assertEqual(language_args[language_args.index("-metadata:s:s:0") + 1], "language=spa")
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_mixed_audio_codecs_languages_and_chapters_survive_mp4_and_mkv_encoding(self):
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            metadata = root / "chapters.txt"
            metadata.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=800\ntitle=Intro\n",
                                encoding="utf-8")
            source = root / "source.mkv"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-f", "ffmetadata", "-i", str(metadata),
                            "-map", "0:v", "-map", "1:a", "-map", "1:a", "-map", "1:a", "-map_chapters", "2",
                            "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=deu",
                            "-metadata:s:a:2", "language=fra", "-t", "1", "-c:v", "ffv1", "-c:a", "ac3",
                            str(source)], check=True, capture_output=True, timeout=30)
            streams = probe_media(source)["streams"]
            row = dict(path=str(source), video=streams[0], audio=streams[1:], selectedAudio={
                "1": {"language": "", "codec": "copy"}, "3": {"language": "jpn", "codec": "aac", "title": "Commentary"},
            })
            executable, encoder, pixel = select_encoder("h264", "software")
            for container in ("mp4", "mkv"):
                with self.subTest(container=container):
                    output = root / f"output.{container}"
                    encoding = Encoding(container, "h264", 25, 0, "aac", False, "software")
                    result = subprocess.run([executable, *encode_args(row, output, encoding, encoder, pixel)],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    audio = [stream for stream in probe_media(output)["streams"] if stream["codec_type"] == "audio"]
                    self.assertEqual([(stream["codec_name"], stream["tags"]["language"]) for stream in audio],
                                     [("ac3", "eng"), ("aac", "jpn")])
                    self.assertEqual(audio[1]["tags"]["handler_name" if container == "mp4" else "title"], "Commentary")
                    chapters = probe_media(output, chapters=True)["chapters"]
                    self.assertEqual([(ch["tags"]["title"], float(ch["start_time"]), float(ch["end_time"]))
                                      for ch in chapters], [("Intro", 0.0, 0.8)])
                    disabled = Encoding(container, "h264", 25, 0, "copy-best", False, "software", keep_chapters=False)
                    result = subprocess.run([executable, *encode_args(row, output, disabled, encoder, pixel)],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
                    self.assertEqual(probe_media(output, chapters=True)["chapters"], [])

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_new_audio_codecs_mux_in_both_containers_with_queue_defaults_and_track_overrides(self):
        codecs = {"flac": "flac", "alac": "alac", "pcm_s16le": "pcm_s16le",
                  "pcm_s24le": "pcm_s24le", "opus": "opus", "mp3": "mp3", "eac3": "eac3"}
        executable, encoder, pixel = select_encoder(
            "h264", "software", audio_encoders=frozenset({"flac", "alac", "pcm_s16le", "pcm_s24le",
                                                         "libopus", "libmp3lame", "eac3"}))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.mkv"
            subprocess.run([executable, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-f", "lavfi", "-i", "anullsrc=cl=5.1(side)", "-map", "0:v", "-map", "1:a", "-map", "1:a",
                            "-t", "0.4", "-c:v", "ffv1", "-c:a", "ac3", "-metadata:s:a:0", "language=jpn",
                            str(source)], check=True, capture_output=True, timeout=30)
            streams = probe_media(source)["streams"]
            row = dict(path=str(source), video=streams[0], audio=streams[1:])
            choices = list(codecs)
            for container in ("mp4", "mkv"):
                for index, codec in enumerate(choices):
                    with self.subTest(container=container, codec=codec):
                        override = choices[(index + 1) % len(choices)]
                        output = root / f"output.{container}"
                        encoding = Encoding(container, "h264", 25, 0, codec, False, "software", audio_languages=["fre"],
                                            audio_channels=2 if codec == "eac3" else 0,
                                            audio_bitrate=192 if codec == "eac3" else 0)
                        args = encode_args(row, output, encoding, encoder, pixel)
                        subprocess.run([executable, *args], check=True, capture_output=True, timeout=30)
                        audio = [stream for stream in probe_media(output)["streams"] if stream["codec_type"] == "audio"]
                        self.assertEqual([stream["codec_name"] for stream in audio], [codecs[codec]] * 2)

                        manual = dict(row, selectedAudio={
                            "1": {"language": "", "codec": "default"},
                            "2": {"language": "eng", "codec": override, "title": "Alternate",
                                  "channels": 6 if override == "eac3" else 8 if override == "opus" else 0,
                                  "bitrate": 640 if override == "eac3" else 0},
                        })
                        args = encode_args(manual, output, encoding, encoder, pixel)
                        subprocess.run([executable, *args], check=True, capture_output=True, timeout=30)
                        audio = [stream for stream in probe_media(output)["streams"] if stream["codec_type"] == "audio"]
                        for i, (track, chosen) in enumerate(zip(audio, (codec, override), strict=True)):
                            self.assertEqual(track["codec_name"], codecs[chosen])
                            expected_channels = 2 if chosen == "mp3" or (chosen == "eac3" and i == 0) else 6
                            self.assertEqual(track["channels"], 8 if chosen == "opus" and i == 1 else expected_channels)
                            if chosen == "eac3" and container == "mp4":
                                self.assertAlmostEqual(int(track["bit_rate"]), 192_000 if i == 0 else 640_000, delta=1_000)
                            if chosen.startswith("pcm_"):
                                self.assertEqual(track["bits_per_sample"], int(chosen[5:7]))
                        self.assertEqual([stream["tags"]["language"] for stream in audio], ["jpn", "eng"])
                        self.assertEqual(audio[1]["tags"]["handler_name" if container == "mp4" else "title"], "Alternate")

    def test_encode_stats_leave_out_paused_time(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            output = []

            class Process:
                def readAllStandardOutput(self):
                    return output.pop(0)

            def report(clock, frame, seconds):
                output.append(f"frame={frame}\nfps=1.0\nout_time_us={seconds * 1_000_000}\nprogress=continue\n".encode())
                with patch("mediaflo.transcode.time.monotonic", return_value=clock):
                    dialog._progress()
                return dialog.state["encodeStats"]

            try:
                self.assertEqual(dialog.state["encodeStats"]["elapsed"], -1)
                dialog.row, dialog.stdout, dialog.file_progress = {"name": "Film.mkv", "duration": 100}, b"", 0.0
                dialog.active_time, dialog.resumed_at = 0.0, 1000.0
                dialog.process = Process()
                dialog.set_state(paused=False)
                self.assertEqual(report(1001, 10, 1)["remaining"], -1)
                stats = report(1010, 240, 25)
                self.assertEqual((stats["file"], stats["elapsed"], stats["remaining"], stats["fps"]),
                                 ("Film.mkv", 10, 30, 24))
                self.assertEqual(dialog.state["progress"], 25)
                # Thirty seconds paused, then ten more encoding: only twenty seconds of work count.
                dialog.active_time, dialog.resumed_at = 10.0, 1040.0
                stats = report(1050, 480, 50)
                self.assertEqual((stats["elapsed"], stats["remaining"], stats["fps"]), (20, 20, 24))
                # Progress bookkeeping must not shadow QDialog.done(), or the window can no longer close.
                dialog.process = QProcess(dialog)
                dialog.show()
                dialog.close_for_shutdown()
                self.assertFalse(dialog.isVisible())
            finally:
                dialog.process = QProcess(dialog)
                dialog.deleteLater()
                app.processEvents()

    def test_selected_file_output_preview_uses_the_encode_plan(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            first = dict(name="A.mkv", path="A.mkv", outputStem="New A", video={"index": 0, "pix_fmt": "yuv420p10le"},
                         chapters=[{}], subtitleCount=2, audio=[{"index": 1, "channels": 8, "tags": {"language": "jpn"}}])
            second = dict(first, name="B.mkv", path="B.mkv", outputStem="", selectedAudio={
                "1": {"codec": "opus", "channels": 8, "bitrate": 448, "language": "eng", "title": "Main"},
            })
            try:
                dialog.set_state(inputs=[first, second])
                queue = Encoding("mkv", "h264", 25, 480, "eac3", True, "software")
                summary = dialog.outputSummary(0, asdict(queue))
                self.assertEqual((summary["filename"], summary["bitDepth"], summary["chapters"], summary["subtitles"]),
                                 ("New A.mkv", 10, 1, 2))
                self.assertEqual([(track["codec"], track["channels"], track["bitrate"]) for track in summary["audio"]],
                                 [("eac3", 6, 640)])
                summary = dialog.outputSummary(1, {**asdict(queue), "container": "mp4", "subtitles": False})
                self.assertEqual(summary["filename"], "B.mp4")
                self.assertEqual([(track["codec"], track["channels"], track["bitrate"], track["title"])
                                  for track in summary["audio"]], [("opus", 8, 448, "Main")])
                self.assertEqual(summary["subtitles"], 0)
                self.assertIn("supported channel layout", dialog.outputSummary(0, {**asdict(queue), "audio_channels": 8})["error"])
            finally:
                dialog.deleteLater()
                app.processEvents()

    def test_automatic_deinterlacing_reaches_only_interlaced_sources_left_at_off(self):
        self.assertTrue(interlaced_source({"field_order": "tt", "height": 1080}))
        self.assertTrue(interlaced_source({"height": 576, "r_frame_rate": "25/1"}))
        self.assertFalse(interlaced_source({"field_order": "progressive", "height": 576, "r_frame_rate": "25/1"}))
        self.assertFalse(interlaced_source({"height": 1080, "r_frame_rate": "24000/1001"}))
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            dialog = TranscoderDialog(Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            base = dict(audio=[], chapters=[], subtitleTracks=[])
            rows = [dict(base, name=f"{name}.mkv", path=str(root / f"{name}.mkv"), video={"index": 0, **video})
                    for name, video in (("pal", {"height": 576, "r_frame_rate": "25/1"}),
                                        ("film", {"field_order": "progressive", "height": 1080}),
                                        ("chosen", {"field_order": "bb", "height": 480}))]
            try:
                with patch("mediaflo.transcode.select_encoder", return_value=("ffmpeg", "libx264", "yuv420p")):
                    def planned(encoding):
                        pending, _ = dialog._plan(rows, encoding, {rows[2]["path"]: {"deinterlace": "all"}},
                                                  folder + "/out", set(), rows)
                        return [job[7].deinterlace for job in pending]
                    queue = Encoding("mkv", "h264", 22, 0, "copy", False, "software")
                    self.assertEqual(planned(queue), ["off", "off", "all"])
                    self.assertEqual(planned(replace(queue, auto_deinterlace=True)), ["interlaced", "off", "all"])
            finally:
                dialog.deleteLater()
                app.processEvents()

    def test_encoder_selection_requires_requested_audio_encoders(self):
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
                patch("mediaflo.transcode.find_installed", return_value="installed"), \
                patch("mediaflo.transcode.available_encoders", side_effect=[{"libx264"}, {"libx264", "libopus"}]), \
                patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            self.assertEqual(select_encoder("h264", "software", audio_encoders=frozenset({"libopus"})),
                             ("installed", "libx264", "yuv420p"))
        with patch("mediaflo.transcode.ffmpeg_executable", return_value="bundled"), \
                patch("mediaflo.transcode.find_installed", return_value=None), \
                patch("mediaflo.transcode.available_encoders", return_value={"libx264"}), \
                patch("mediaflo.transcode.pixel_formats", return_value={"yuv420p"}):
            with self.assertRaisesRegex(ValueError, "required audio encoders: libmp3lame"):
                select_encoder("h264", "software", audio_encoders=frozenset({"libmp3lame"}))

    def test_timestamped_chapter_text_creates_ordered_markers_and_rejects_bad_times(self):
        text = "CHAPTER01=00:00:00.000\nCHAPTER01NAME=Opening\nCHAPTER02=00:01:23.456\nCHAPTER02NAME=Main feature\n"
        chapters = parse_chapter_text(text, [], 120)
        self.assertEqual([(chapter["startLabel"], chapter["endLabel"], chapter["title"]) for chapter in chapters], [
            ("00:00:00.000", "00:01:23.456", "Opening"),
            ("00:01:23.456", "00:02:00.000", "Main feature"),
        ])
        for bad_time in ("00:00:00.000", "00:02:00.000"):
            with self.subTest(bad_time=bad_time), self.assertRaisesRegex(ValueError, "must increase"):
                parse_chapter_text(text.replace("00:01:23.456", bad_time), [], 120)

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_picture_options_build_the_filter_chain_in_order_and_defaults_keep_the_old_scale(self):
        row = dict(path="input.mkv", video={"index": 0}, audio=[], autoCrop=[60, 60, 0, 0])
        self.assertEqual(video_filters(row, Encoding("mkv", "h264", 22, 720, "copy", False, "software")),
                         "scale=-2:trunc(min(ih\\,720)/2)*2")
        encoding = Encoding("mkv", "h264", 22, 720, "copy", False, "software", crop="auto", detelecine=True,
                            deinterlace="interlaced", denoise="light", denoise_method="nlmeans", rotate=270,
                            max_width=1280, scaler="lanczos", anamorphic="none", grayscale=True)
        chain = video_filters(row, encoding).split(",")
        names = [part.split("=")[0] for part in chain if "=" in part or part in ("pullup", "hflip")]
        self.assertEqual(names[:5], ["pullup", "bwdif", "crop", "nlmeans", "transpose"])
        self.assertEqual(chain[2], "crop=iw-0:ih-120:0:60")
        self.assertIn("deint=interlaced", chain[1])
        self.assertIn("min(iw\\,1280)", video_filters(row, encoding))
        self.assertTrue(chain[-1] == "hue=s=0" and "flags=lanczos" in chain[-2])
        with self.assertRaises(ValueError):
            video_filters(dict(row, autoCrop=[0, 0, 300, 300], video={"index": 0, "width": 620, "height": 480}),
                          encoding)
        for invalid in (dict(crop_top=3), dict(max_width=10), dict(rate_control="bitrate"), dict(two_pass=True),
                        dict(audio_passthrough=["ac3"]), dict(audio_gain=21), dict(denoise="extreme")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Encoding("mkv", "h264", 22, 0, "copy", False, "software", crop="custom", **invalid)

    def test_bitrate_and_two_pass_reach_each_encoder_and_pass_one_only_analyses_video(self):
        row = dict(path="input.mkv", video={"index": 0},
                   audio=[{"index": 1, "codec_name": "aac", "channels": 2}], chapters=[])
        base = Encoding("mkv", "h264", 22, 0, "copy", False, "software", rate_control="bitrate", video_bitrate=2500,
                        two_pass=True)
        first = encode_args(row, "output.part", base, "libx264", "yuv420p", 1, "/tmp/log")
        self.assertEqual(first[first.index("-b:v") + 1], "2500k")
        self.assertEqual(first[first.index("-pass") + 1], "1")
        self.assertEqual(first[first.index("-passlogfile") + 1], "/tmp/log")
        self.assertEqual(first[first.index("-map_chapters") + 1], "-1")
        self.assertEqual(first[-5:], ["-an", "-sn", "-f", "null", os.devnull])
        self.assertNotIn("-c:a", first)
        second = encode_args(row, "output.part", base, "libx264", "yuv420p", 2, "/tmp/log")
        self.assertEqual(second[second.index("-pass") + 1], "2")
        self.assertEqual(second[-1], "output.part")
        hevc = replace(base, codec="hevc", level="4.1")
        args = encode_args(row, "output.part", hevc, "libx265", "yuv420p", 2, "/tmp/log")
        self.assertEqual(args[args.index("-x265-params") + 1], "level-idc=4.1:pass=2:stats=/tmp/log.log")
        self.assertNotIn("-pass", args)
        nvidia = replace(base, backend="nvidia")
        args = encode_args(row, "output.part", nvidia, "h264_nvenc", "yuv420p")
        self.assertEqual(args[args.index("-multipass") + 1], "fullres")
        self.assertNotIn("-cq", args)
        with self.assertRaises(ValueError):
            select_encoder("h264", "intel", two_pass=True)

    def test_profiles_advanced_options_and_hdr_metadata_are_applied_to_the_encode_plan(self):
        row = dict(path="input.mkv", video={"index": 0, "pix_fmt": "yuv420p10le",
                                             "color_primaries": "bt2020", "color_transfer": "smpte2084",
                                             "color_space": "bt2020nc"}, audio=[], chapters=[])
        h264 = Encoding("mkv", "h264", 22, 0, "copy", False, "software", profile="high",
                        advanced_options="aq-mode=2:psy-rd=1.0")
        args = encode_args(row, "output.part", h264, "libx264", "yuv420p")
        self.assertEqual(args[args.index("-profile:v") + 1], "high")
        self.assertEqual(args[args.index("-x264-params") + 1], "aq-mode=2:psy-rd=1.0")
        self.assertIn("-map_metadata:s:v:0", args)
        self.assertEqual(args[args.index("-map_metadata:s:v:0") + 1], "0:s:v:0")
        self.assertEqual([args[args.index(option) + 1] for option in
                          ("-color_primaries", "-color_trc", "-colorspace")],
                         ["bt2020", "smpte2084", "bt2020nc"])

        hevc = replace(h264, codec="hevc", profile="main10", advanced_options="aq-mode=3", level="4.1",
                       rate_control="bitrate", video_bitrate=2500, two_pass=True)
        self.assertEqual(encoding_depth(hevc, row["video"]), 10)
        args = encode_args(row, "output.part", hevc, "libx265", "yuv420p10le", 2, "/tmp/log")
        self.assertEqual(args[args.index("-profile:v") + 1], "main10")
        self.assertEqual(args.count("-x265-params"), 1)
        self.assertEqual(args[args.index("-x265-params") + 1],
                         "aq-mode=3:level-idc=4.1:pass=2:stats=/tmp/log.log")

        with self.assertRaisesRegex(ValueError, "unique key=value"):
            parse_advanced_options("h264", "software", "aq-mode=2:aq-mode=3")
        for options in ("profile=high", "stats=/tmp/file", "nope", "aq-mode=2\n-pix_fmt=yuv420p"):
            with self.subTest(options=options), self.assertRaises(ValueError):
                parse_advanced_options("h264", "software", options)
        with self.assertRaisesRegex(ValueError, "8-bit output"):
            encoding_depth(h264, row["video"])
        with self.assertRaisesRegex(ValueError, "software encoder"):
            Encoding("mkv", "h264", 22, 0, "copy", False, "nvidia", profile="high10")
        with self.assertRaisesRegex(ValueError, "HEVC"):
            Encoding("mkv", "h264", 22, 0, "copy", False, "software", profile="main10")

    def test_passthrough_falls_back_per_track_and_gain_and_drc_skip_copied_audio(self):
        row = dict(path="input.mkv", video={"index": 0}, chapters=[],
                   audio=[{"index": 1, "codec_name": "ac3", "channels": 6},
                          {"index": 2, "codec_name": "aac", "channels": 2}])
        encoding = Encoding("mkv", "h264", 22, 0, "copy", False, "software", audio_passthrough=["ac3"],
                            audio_fallback="opus", audio_gain=4, audio_drc="medium")
        args = encode_args(row, "output.part", encoding, "libx264", "yuv420p")
        self.assertNotIn("-c:a", args)
        self.assertEqual(args[args.index("-c:a:0") + 1], "copy")
        self.assertEqual(args[args.index("-c:a:1") + 1], "libopus")
        self.assertNotIn("-filter:a:0", args)
        self.assertTrue(args[args.index("-filter:a:1") + 1].startswith("acompressor="))
        self.assertTrue(args[args.index("-filter:a:1") + 1].endswith(",volume=4dB"))

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_start_encoding_crops_black_bars_and_makes_two_passes_from_plugin_options(self):
        try:
            crop_detector()
            select_encoder("h264", "software", two_pass=True)
        except ValueError as error:
            self.skipTest(str(error))
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, watched, library = root / "Letterboxed.mkv", root / "Inbox", root / "Library"
            watched.mkdir()
            library.mkdir()
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(library))
            automation.save_options(settings, automation.Options(enabled=True, folders=(str(watched),)))
            subprocess.run([ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=160x96:rate=10,pad=160:128:0:16:black", "-t", "2", "-c:v", "ffv1",
                            str(source)], check=True, capture_output=True, timeout=30)
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                self.assertTrue(dialog.state["pictureFilters"])
                dialog._scan([str(source)])
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                dialog.startEncoding({"container": "mkv", "codec": "h264", "quality": 22.0, "max_height": 0,
                                      "audio": "copy", "subtitles": False, "backend": "software", "bogus": 1}, {})
                self.assertEqual(dialog.state["statusLevel"], "error")
                dialog.startEncoding({"container": "mkv", "codec": "h264", "quality": 22.0, "max_height": 0.0,
                                      "audio": "copy", "subtitles": False, "backend": "software", "crop": "auto",
                                      "rate_control": "bitrate", "video_bitrate": 300.0, "two_pass": True,
                                      "profile": "high", "advanced_options": "aq-mode=1"}, {})
                for _ in range(1500):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                output = watched / source.name
                self.assertTrue(output.is_file(), dialog.state["status"])
                stream = probe_media(output)["streams"][0]
                self.assertEqual((stream["width"], stream["height"]), (160, 96))
                self.assertEqual(stream["profile"], "High")
                self.assertEqual([path.name for path in watched.iterdir()], [source.name])
            finally:
                dialog.cancel()
                dialog.process.waitForFinished(3000)
                dialog.deleteLater()
                app.processEvents()

    def test_pause_resume_and_stop_preserve_completed_outputs_and_pending_sources(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "First.mkv"
            second = root / "Second.mkv"
            watched = root / "Inbox"
            library = root / "Library"
            watched.mkdir()
            library.mkdir()
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(library))
            automation.save_options(settings, automation.Options(enabled=True, folders=(str(watched),)))
            subprocess.run([ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-t", "1.5", "-c:v", "ffv1", str(source)], check=True, capture_output=True, timeout=30)
            second.write_bytes(source.read_bytes())
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)

            def wait_for(predicate):
                for _ in range(300):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.fail(dialog.state["status"])

            def realtime_args(*args):
                result = encode_args(*args)
                result.insert(result.index("-i"), "-re")
                return result

            try:
                dialog._scan([str(source), str(second)])
                wait_for(lambda: not dialog.state["busy"])
                with patch("mediaflo.transcode.encode_args", side_effect=realtime_args):
                    dialog.start("mkv", "h264", 25, 480, "copy-best", False, "software", True, True, "vfr", "medium", 0)
                    wait_for(lambda: dialog.state["canPause"])
                    pid = dialog.process.processId()
                    with patch.dict(sys.modules, {"psutil": None}):
                        dialog.pauseEncoding()
                    self.assertFalse(dialog.state["paused"])
                    self.assertIn("Pause requires psutil", dialog.state["status"])
                    dialog.pauseEncoding()
                    self.assertTrue(dialog.state["paused"], dialog.state["status"])
                    progress = dialog.state["progress"]
                    QTest.qWait(1800)
                    self.assertEqual(dialog.state["progress"], progress)
                    self.assertTrue(dialog.partial.is_file())
                    self.assertEqual(dialog.process.processId(), pid)
                    self.assertFalse((watched / source.name).exists())
                    dialog.resumeEncoding()
                    self.assertFalse(dialog.state["paused"], dialog.state["status"])
                    self.assertEqual(dialog.process.processId(), pid)
                    wait_for(lambda: dialog.state["batchIndex"] == 2 and dialog.state["canPause"])
                    self.assertEqual(probe_media(watched / source.name)["streams"][0]["codec_name"], "h264")
                    dialog.pauseEncoding()
                    self.assertTrue(dialog.state["paused"], dialog.state["status"])
                    dialog.stopEncoding()
                    wait_for(lambda: not dialog.state["busy"])
                self.assertFalse(dialog.state["paused"])
                self.assertEqual([row["name"] for row in dialog.state["inputs"]], [second.name])
                self.assertEqual(list(watched.iterdir()), [watched / source.name])
                self.assertTrue(source.is_file() and second.is_file())
            finally:
                dialog.cancel()
                dialog.process.waitForFinished(3000)
                dialog.deleteLater()
                app.processEvents()

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_videos_join_and_leave_a_running_encode(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first, second, third = (root / name for name in ("First.mkv", "Second.mkv", "Third.mkv"))
            watched = root / "Inbox"
            library = root / "Library"
            watched.mkdir()
            library.mkdir()
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(library))
            automation.save_options(settings, automation.Options(enabled=True, folders=(str(watched),)))
            captions = root / "captions.srt"
            captions.write_text("1\n00:00:00,000 --> 00:00:00,800\nA line\n", encoding="utf-8")
            subprocess.run([ffmpeg_executable(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-f", "lavfi", "-i", "sine=duration=1.5", "-i", str(captions), "-t", "1.5",
                            "-map", "0:v", "-map", "1:a", "-map", "2:s", "-c:v", "ffv1", "-c:a", "pcm_s16le",
                            "-c:s", "srt", "-metadata:s:s:0", "language=fra", str(first)],
                           check=True, capture_output=True, timeout=30)
            second.write_bytes(first.read_bytes())
            third.write_bytes(first.read_bytes())
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)

            def wait_for(predicate):
                for _ in range(400):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.fail(dialog.state["status"])

            def realtime_args(*args):
                result = encode_args(*args)
                result.insert(result.index("-i"), "-re")
                return result

            try:
                dialog._scan([str(first)])
                wait_for(lambda: not dialog.state["busy"])
                with patch("mediaflo.transcode.encode_args", side_effect=realtime_args):
                    dialog.start("mkv", "h264", 25, 480, "copy-best", False, "software", True, True, "vfr", "medium", 0)
                    wait_for(lambda: dialog.state["canPause"])
                    dialog.pauseEncoding()
                    self.assertTrue(dialog.state["paused"])
                    dialog._scan([str(second), str(third)])
                    self.assertTrue(dialog.state["scanning"] and dialog.state["encoding"])
                    wait_for(lambda: not dialog.state["scanning"])
                    self.assertEqual(dialog.state["batchTotal"], 3)
                    self.assertIn("Added 2 videos", dialog.state["status"])
                    self.assertFalse(dialog.canEditInput(0))
                    self.assertTrue(dialog.canEditInput(1))
                    audio = dialog.state["inputs"][1]["audio"][0]
                    subtitle = dialog.state["inputs"][1]["subtitleTracks"][0]
                    dialog.chooseAudioTracks(1, True, "copy-best")
                    dialog.setAudioTrack(1, audio["index"], True, "eng", "copy", "Selected while waiting")
                    dialog.chooseSubtitleTracks(1, True, "copy")
                    waiting = next(job[0] for job in dialog.pending if job[0]["path"] == str(second))
                    self.assertEqual(waiting["selectedAudio"][str(audio["index"])]["language"], "eng")
                    self.assertIn(str(subtitle["index"]), waiting["selectedSubtitles"])
                    self.assertEqual(dialog.state["activePath"], str(first))
                    self.assertEqual(dialog.state["queuedPaths"], [str(second), str(third)])

                    dialog._scan([str(second)])
                    wait_for(lambda: not dialog.state["scanning"])
                    self.assertIn(f"Skipped {second.name} because it is already in the queue.", dialog.state["status"])
                    self.assertEqual(dialog.state["batchTotal"], 3)

                    dialog.nameEpisodes("Show", 1, 1)
                    self.assertNotIn("outputStem", dialog.state["inputs"][0])
                    self.assertEqual([job[1].name for job in dialog.pending], ["Show - S01E01.mkv", "Show - S01E02.mkv"])
                    self.assertEqual(dialog.nameMovie(0, "Active", ""), "This file is no longer available for editing.")
                    dialog.nameSelectedEpisodes("Selected", 3, 5, [str(first), str(third)])
                    self.assertNotIn("outputStem", dialog.state["inputs"][0])
                    self.assertEqual([job[1].name for job in dialog.pending],
                                     ["Show - S01E01.mkv", "Selected - S03E05.mkv"])
                    dialog.resetNames()
                    self.assertEqual([job[1].name for job in dialog.pending], [second.name, third.name])

                    self.assertFalse(dialog.setWaitingVideo({str(first): {"quality": 30}}))
                    self.assertFalse(dialog.setWaitingVideo({str(second): {"unknown": 1}}))
                    self.assertTrue(dialog.setWaitingVideo({str(second): {"quality": 30}}))
                    self.assertEqual([job[7].quality for job in dialog.pending], [30, 25])

                    third_output = watched / third.name
                    third_output.write_bytes(b"approved output")
                    with patch.object(dialog, "_confirm_replacements", return_value=True) as confirm:
                        self.assertTrue(dialog.setWaitingVideo({str(third): {"quality": 27}}))
                    confirm.assert_called_once_with([str(third_output.resolve())])
                    approved_stamp = dialog.pending[1][6]
                    third_output.write_bytes(b"changed after confirmation")
                    self.assertEqual(dialog.addChapter(2, "00:00:00.500", "Waiting"), "")
                    self.assertEqual(dialog.pending[1][6], approved_stamp)
                    with patch.object(dialog, "_confirm_replacements", return_value=False) as confirm:
                        self.assertFalse(dialog.setWaitingVideo({str(third): {"quality": 28}}))
                    confirm.assert_called_once_with([str(third_output.resolve())])
                    self.assertEqual(dialog.pending[1][7].quality, 27)
                    self.assertEqual(third_output.read_bytes(), b"changed after confirmation")

                    self.assertEqual(dialog.addChapter(1, "00:00:00.500", "Waiting"), "")
                    self.assertEqual(dialog.addChapter(0, "00:00:00.500", "Active"),
                                     "This file is no longer available for editing.")
                    waiting = next(job[0] for job in dialog.pending if job[0]["path"] == str(second))
                    self.assertIn("Waiting", [chapter["title"] for chapter in waiting["chapters"]])
                    self.assertFalse(dialog.moveInput(0, 2))
                    self.assertTrue(dialog.moveInput(2, 1))
                    self.assertEqual([row["name"] for row in dialog.state["inputs"]], [first.name, third.name, second.name])
                    self.assertEqual([job[0]["path"] for job in dialog.pending], [str(third), str(second)])
                    dialog.remove(0)
                    self.assertEqual(len(dialog.state["inputs"]), 3)
                    dialog.remove(1)
                    self.assertEqual(dialog.state["batchTotal"], 2)
                    self.assertNotIn(str(third), dialog.batch_video_overrides)
                    third_output.unlink()
                    dialog.resumeEncoding()
                    wait_for(lambda: not dialog.state["busy"])
                self.assertEqual(sorted(path.name for path in watched.iterdir()), [first.name, second.name])
                self.assertEqual(dialog.state["inputs"], [])
            finally:
                dialog.cancel()
                dialog.process.waitForFinished(3000)
                dialog.deleteLater()
                app.processEvents()

    def test_episode_names_apply_only_to_selected_files_in_queue_order(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            dialog = TranscoderDialog(
                Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            rows = [{"path": str(root / f"{name}.mkv"), "name": f"{name}.mkv", "outputStem": f"Keep {name}"}
                    for name in "ABCD"]
            try:
                dialog.set_state(inputs=rows)
                dialog.nameSelectedEpisodes("Show", 2, 4, [rows[3]["path"], rows[1]["path"], rows[3]["path"]])
                self.assertEqual([row["outputStem"] for row in dialog.state["inputs"]],
                                 ["Keep A", "Show - S02E04", "Keep C", "Show - S02E05"])
                for paths in ([], [str(root / "Removed.mkv")]):
                    with self.subTest(paths=paths):
                        dialog.nameSelectedEpisodes("Other", 1, 1, paths)
                        self.assertEqual(dialog.state["statusLevel"], "error")
                        self.assertEqual([row["outputStem"] for row in dialog.state["inputs"]],
                                         ["Keep A", "Show - S02E04", "Keep C", "Show - S02E05"])
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    def test_waiting_queue_items_move_as_a_group(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem {}", encoding="utf-8")
            dialog = TranscoderDialog(
                Plugin("Video Example", entry), QSettings(str(root / "test.ini"), QSettings.Format.IniFormat))
            rows = [{"path": f"/{name}", "name": name} for name in "ABCD"]
            try:
                dialog.start("mkv", "h264", 25, 0, "copy-best", False, "software", True, True, "vfr", "medium", 0,
                             "none", "auto", True, [], {}, 0, 0, "copy", "eng", "all", "spa", "missing")
                dialog.row = rows[0]
                dialog.pending = [(row, None) for row in rows[1:]]
                dialog.set_state(inputs=rows, busy=True, encoding=True)
                self.assertFalse(dialog.moveInputs([0, 2], 1))
                self.assertTrue(dialog.moveInputs([1, 2], 3))
                self.assertEqual([row["name"] for row in dialog.state["inputs"]], ["A", "D", "B", "C"])
                self.assertEqual([job[0]["name"] for job in dialog.pending], ["D", "B", "C"])
            finally:
                dialog.close_for_shutdown()
                dialog.deleteLater()
                app.processEvents()

    @unittest.skipUnless(ffmpeg_executable() and ffprobe_executable(), "FFmpeg and FFprobe are required")
    def test_completed_encode_becomes_an_automation_candidate(self):
        app = QApplication.instance() or QApplication([])
        ffmpeg = ffmpeg_executable()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "Source.mkv"
            watched = root / "Inbox"
            saved = root / "Library"
            watched.mkdir()
            saved.mkdir()
            entry = root / "Example.qml"
            entry.write_text("import QtQuick\nItem { property var job: transcoder.state }", encoding="utf-8")
            settings = QSettings(str(root / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/directory", str(saved))
            chosen = automation.Options(enabled=True, folders=(str(watched),), settle=0)
            automation.save_options(settings, chosen)
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x128:rate=5",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "1", "-c:v", "ffv1", "-c:a", "ac3",
                            str(source)], check=True, capture_output=True, timeout=30)
            dialog = TranscoderDialog(Plugin("Video Example", entry), settings)
            try:
                self.assertEqual(dialog.view.root.property("job")["output"], str(watched))
                with patch("mediaflo.transcode.pickers.folder", return_value=str(root)):
                    dialog.pickFolder()
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                self.assertEqual([row["name"] for row in dialog.state["inputs"]], [source.name], dialog.state["status"])
                dialog.previewFile(str(source))
                for _ in range(300):
                    if not dialog.preview_worker:
                        break
                    QTest.qWait(20)
                self.assertEqual(len(dialog.previews), 10, dialog.state["previewStatus"])
                self.assertEqual(dialog.previews[0]["time"], "00:00:00.000")
                self.assertEqual(len({entry["source"] for entry in dialog.previews}), 10)
                previews = dialog.previews
                dialog.nameEpisodes("Example Show", 2, 4)
                tv_row = dialog.state["inputs"][0]
                dialog.start("mp4", "h264", 25, 480, "copy-best", False, "software", True, True, "24000/1001", "medium", 0)
                self.assertEqual(dialog.previews, previews)
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                output = watched / "Example Show - S02E04.mp4"
                self.assertEqual(dialog.previews, [])
                self.assertEqual(dialog.view.images.images, {})
                self.assertEqual(list(watched.iterdir()), [output], dialog.state["status"])
                self.assertEqual(probe_media(output)["streams"][0]["avg_frame_rate"], "24000/1001")
                self.assertEqual(dialog.state["statusLevel"], "ready")
                memory = automation.Memory(root / "automation.json")
                candidates, _ = automation.candidates(chosen, saved, (), memory, output.stat().st_mtime)
                self.assertEqual(candidates, [output])
                parsed = guess(output)
                self.assertEqual((parsed.kind, parsed.season, parsed.episode), ("tv", 2, 4))

                dialog.set_state(inputs=[tv_row])
                output.write_bytes(b"existing output")
                options = ("mp4", "h264", 25, 480, "copy-best", False, "software", True, True, "24000/1001", "medium", 0)
                decisions = []

                def decline(prompt):
                    decisions.append((prompt.standardButton(prompt.defaultButton()), prompt.informativeText()))
                    return QMessageBox.StandardButton.No

                with patch.object(QMessageBox, "exec", new=decline):
                    dialog.start(*options)
                self.assertEqual(decisions, [(QMessageBox.StandardButton.No, str(output))])
                self.assertFalse(dialog.state["busy"])
                self.assertEqual(output.read_bytes(), b"existing output")

                with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
                    dialog.start(*options)
                output.write_bytes(b"changed after confirmation")
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                self.assertEqual(output.read_bytes(), b"changed after confirmation")
                self.assertIn("changed during encoding", dialog.state["status"])
                self.assertEqual(dialog.state["statusLevel"], "error")
                self.assertEqual(list(watched.iterdir()), [output])

                with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
                    dialog.start(*options)
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                self.assertEqual(probe_media(output)["streams"][0]["codec_name"], "h264", dialog.state["status"])

                dialog.set_state(inputs=[tv_row])
                self.assertIn("release year", dialog.nameMovie(0, "Blade Runner 2049", "2"))
                self.assertEqual(dialog.state["inputs"][0]["outputStem"], "Example Show - S02E04")
                dialog.resetName(0)
                self.assertNotIn("outputStem", dialog.state["inputs"][0])
                self.assertEqual(dialog.nameMovie(0, "Blade Runner 2049", "2017"), "")
                self.assertEqual(dialog.movieNameFields(0), {"title": "Blade Runner 2049", "year": "2017"})
                self.assertEqual(dialog.addChapter(0, "00:00:00", "Intro"), "")
                self.assertEqual(dialog.addChapter(0, "00:00:00.600", "Second"), "")
                self.assertIn("already starts", dialog.addChapter(0, "00:00:00.600", "Duplicate"))
                self.assertIn("before the end", dialog.addChapter(0, "00:00:02", "Too late"))
                chapter_name = "Part #2; the A=B \\ cut"
                chapter_text = root / "Chapter names.txt"
                with patch("mediaflo.transcode.pickers.file", return_value=str(chapter_text)):
                    chapter_text.write_text("Wrong count\n", encoding="utf-8-sig")
                    self.assertIn("name count (1) must match the marker count (2)", dialog.importChapters(0))
                    self.assertEqual([chapter["title"] for chapter in dialog.state["inputs"][0]["chapters"]],
                                     ["Intro", "Second"])
                    chapter_text.write_text(f"Opening\n{chapter_name}\n", encoding="utf-8-sig")
                    self.assertEqual(dialog.importChapters(0), "")
                dialog.start("mp4", "hevc", 25, 480, "copy-best", False, "software", True, True, "vfr", "medium", 0,
                             "none", "4.1", True)
                for _ in range(300):
                    if not dialog.state["busy"]:
                        break
                    QTest.qWait(20)
                movie = watched / "Blade Runner 2049 (2017).mp4"
                self.assertTrue(movie.is_file(), dialog.state["status"])
                data = probe_media(movie, chapters=True)
                self.assertEqual(data["streams"][0]["level"], 123)
                self.assertEqual([(float(chapter["start_time"]), chapter["tags"]["title"]) for chapter in data["chapters"]],
                                 [(0.0, "Opening"), (0.6, chapter_name)])
                candidates, _ = automation.candidates(chosen, saved, (), memory, movie.stat().st_mtime)
                self.assertCountEqual(candidates, [output, movie])
                parsed = guess(movie)
                self.assertEqual((parsed.kind, parsed.query), ("movie", "Blade Runner 2049"))
                self.assertTrue(source.is_file())
            finally:
                dialog.cancel()
                dialog.process.waitForFinished(3000)
                dialog.deleteLater()
                app.processEvents()


class HostAdditionsTests(unittest.TestCase):
    """MediaFlo 1.19.2: AMD and Apple GPUs, sample encodes, and what to do with outputs already there."""

    def test_audio_codec_label_uses_everyday_names(self):
        from mediaflo.transcode import audio_codec_label as label
        self.assertEqual(label({"codec_name": "aac", "profile": "LC"}), "AAC")
        self.assertEqual(label({"codec_name": "ac3"}), "Dolby Digital (AC-3)")
        self.assertEqual(label({"codec_name": "dts", "profile": "DTS-HD MA"}), "DTS-HD Master Audio")
        self.assertEqual(label({"codec_name": "pcm_s24le"}), "PCM")
        self.assertEqual(label({"codec_name": "wmapro", "profile": ""}), "wmapro")

    def test_gpu_backends_name_their_encoders(self):
        from mediaflo import transcode
        self.assertEqual(transcode.hardware_encoders("hevc", "nvidia"), ("hevc_nvenc",))
        self.assertEqual(transcode.hardware_encoders("h264", "apple"), ("h264_videotoolbox",))
        self.assertEqual(transcode.hardware_encoders("av1", "apple"), ())
        with patch.object(transcode.sys, "platform", "linux"):
            self.assertEqual(transcode.hardware_encoders("hevc", "amd"), ("hevc_vaapi",))
        with patch.object(transcode.sys, "platform", "win32"):
            self.assertEqual(transcode.hardware_encoders("hevc", "amd"), ("hevc_amf",))

    def test_amd_and_apple_rate_control(self):
        from mediaflo import transcode
        encoding = Encoding(container="mkv", codec="hevc", quality=22, max_height=0, audio="aac", subtitles=False, backend="amd")
        self.assertEqual(transcode.rate_args(encoding, "hevc_vaapi", "amd", "medium", 22), ["-rc_mode", "CQP", "-qp", "22"])
        self.assertEqual(transcode.rate_args(encoding, "hevc_videotoolbox", "apple", "medium", 22), ["-allow_sw", "1", "-q:v", "65"])
        self.assertEqual(transcode.rate_args(encoding, "hevc_amf", "amd", "slow", 22),
                         ["-quality", "quality", "-rc", "cqp", "-qp_i", "22", "-qp_p", "22"])

    def test_vaapi_encodes_upload_frames_from_the_gpu_device(self):
        from mediaflo import transcode
        row = {"path": "/in.mkv", "video": {"index": 0, "width": 1280, "height": 720}, "audio": [], "subtitleTracks": [],
               "chapters": [], "duration": 10}
        encoding = Encoding(container="mkv", codec="hevc", quality=24, max_height=0, audio="aac", subtitles=False, backend="amd")
        with patch.object(transcode, "vaapi_device", return_value="/dev/dri/renderD128"):
            args = encode_args(row, Path("/out.mkv"), encoding, "hevc_vaapi", "nv12")
        self.assertLess(args.index("-vaapi_device"), args.index("-i"))
        self.assertTrue(args[args.index("-vf") + 1].endswith(",format=nv12,hwupload"))
        self.assertNotIn("-pix_fmt", args)

    def test_a_sample_is_up_to_thirty_seconds_from_the_middle(self):
        from mediaflo import transcode
        self.assertEqual(transcode.sample_window(600), (285.0, 30.0))
        self.assertEqual(transcode.sample_window(8), (0.0, 8.0))
        args = transcode.sample_args(["-y", "-i", "/in.mkv", "-c:v", "x", "/out.mkv"], 285.0, 30.0)
        self.assertEqual(args, ["-y", "-ss", "285.000", "-i", "/in.mkv", "-c:v", "x", "-t", "30.000", "/out.mkv"])

    def test_an_output_already_there_is_skipped_numbered_or_replaced(self):
        from mediaflo import transcode
        with tempfile.TemporaryDirectory() as folder:
            taken = Path(folder) / "Film.mkv"
            taken.write_bytes(b"x")
            (Path(folder) / "Film (2).mkv").write_bytes(b"x")
            self.assertEqual(transcode.free_name(taken).name, "Film (3).mkv")
            dialog = TranscoderDialog.__new__(TranscoderDialog)
            job = ({"name": "Film"}, taken, "ffmpeg", "x", "p", 8, object(), "encoding")
            other = ({"name": "Other"}, Path(folder) / "Other.mkv", "ffmpeg", "x", "p", 8, None, "encoding")
            jobs, replacements = [job, other], [str(taken)]
            self.assertEqual(dialog._resolve_existing(jobs, replacements, "skip", set()), ([other], [str(taken)]))
            numbered, _ = dialog._resolve_existing(jobs, replacements, "number", set())
            self.assertEqual([entry[1].name for entry in numbered], ["Film (3).mkv", "Other.mkv"])
            self.assertIsNone(numbered[0][6])
            self.assertEqual(dialog._resolve_existing(jobs, replacements, "replace", set()), (jobs, []))
