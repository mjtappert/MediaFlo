from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtTest import QTest

from mediaflo import __version__
from mediaflo.dialogs import SettingsDialog
from mediaflo.ui import MainWindow
from mediaflo.plugins import Plugin, load_plugin
from mediaflo.updates import (download, fetch_latest, fetch_plugin_updates, folder_plugin_updates, install_plugin,
                              install_plugin_archive, is_newer, merge_plugin_updates, version_tuple)


def response(payload=None, chunks=(), status=200):
    fake = MagicMock()
    fake.json.return_value = payload
    fake.iter_content.return_value = list(chunks)
    if status >= 400:
        import requests
        fake.raise_for_status.side_effect = requests.HTTPError(f"{status}")
    fake.__enter__.return_value = fake
    return fake


class VersionTests(unittest.TestCase):
    def test_versions_compare_numerically(self):
        self.assertEqual(version_tuple("v0.5.10"), (0, 5, 10))
        self.assertTrue(is_newer("0.5.10", "0.5.9"))
        self.assertFalse(is_newer("0.5.2", "0.5.2"))
        self.assertFalse(is_newer("0.4.1", "0.5.0"))

    def test_the_running_version_is_not_newer_than_itself(self):
        self.assertFalse(is_newer(__version__))


class FetchTests(unittest.TestCase):
    def test_latest_release_is_read_from_github(self):
        payload = {"tag_name": "v9.9.9", "html_url": "https://example/release", "body": "Notes", "zipball_url": "https://example/zip"}
        session = MagicMock()
        session.get.return_value = response(payload)
        latest = fetch_latest(session)
        self.assertEqual(latest, {"version": "9.9.9", "tag": "v9.9.9", "page": "https://example/release",
                                  "notes": "Notes", "zip_url": "https://example/zip", "installer_url": "",
                                  "zip_sha256": "", "installer_sha256": ""})
        self.assertIn("api.github.com", session.get.call_args.args[0])

    def test_the_app_package_is_preferred_over_the_source_archive(self):
        payload = {"tag_name": "v9.9.9", "zipball_url": "https://example/source.zip",
                   "assets": [{"name": "other.zip", "browser_download_url": "https://example/other.zip"},
                              {"name": "MediaFlo-9.9.9.zip", "browser_download_url": "https://example/MediaFlo-9.9.9.zip"}]}
        session = MagicMock()
        session.get.return_value = response(payload)
        self.assertEqual(fetch_latest(session)["zip_url"], "https://example/MediaFlo-9.9.9.zip")

    def test_the_windows_installer_is_found_beside_the_app_package(self):
        payload = {"tag_name": "v9.9.9", "assets": [{"name": "MediaFlo-9.9.9.zip", "browser_download_url": "https://example/zip"},
                                                    {"name": "MediaFlo-9.9.9-Setup.exe", "browser_download_url": "https://example/setup"}]}
        session = MagicMock()
        session.get.return_value = response(payload)
        with patch("mediaflo.updates.sys.platform", "win32"):
            self.assertEqual(fetch_latest(session)["installer_url"], "https://example/setup")

    def test_a_mac_updates_with_the_disk_image(self):
        from mediaflo.updates import installer_name
        self.assertEqual(installer_name("9.9.9", "darwin"), "MediaFlo-9.9.9-macOS.dmg")
        self.assertEqual(installer_name("9.9.9", "win32"), "MediaFlo-9.9.9-Setup.exe")
        self.assertEqual(installer_name("9.9.9", "linux", appimage="/home/me/MediaFlo.AppImage"), "MediaFlo-9.9.9-x86_64.AppImage")
        self.assertEqual(installer_name("9.9.9", "linux", appimage="", package="deb"), "MediaFlo-9.9.9-amd64.deb")
        self.assertEqual(installer_name("9.9.9", "linux", appimage="", package="rpm"), "MediaFlo-9.9.9-x86_64.rpm")
        self.assertEqual(installer_name("9.9.9", "linux", appimage="", package="pacman"), "mediaflo-9.9.9-1-any.pkg.tar.zst")

    def test_a_copy_pacman_installed_says_so_and_updates_with_a_pacman_package(self):
        import mediaflo
        from mediaflo.updates import installer_name

        self.assertEqual(mediaflo.system_package(), "")
        # A copy of the package's folder with the file pacman's package adds, rather than this checkout, which may be
        # running.
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "PACKAGED").write_text("pacman\n", encoding="utf-8")
        with patch.object(mediaflo, "__file__", str(folder / "__init__.py")):
            self.assertEqual(mediaflo.system_package(), "pacman")
            with patch.dict(os.environ, {"APPIMAGE": ""}):
                self.assertEqual(installer_name("9.9.9", "linux"), "mediaflo-9.9.9-1-any.pkg.tar.zst")

    def test_an_installed_linux_copy_updates_with_the_kind_of_package_it_came_in(self):
        from mediaflo.updates import linux_package
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        with patch("mediaflo.updates.sys.executable", str(folder / "MediaFlo")):
            self.assertEqual(linux_package(), "deb")
            (folder / "package").write_text("rpm\n", encoding="utf-8")
            self.assertEqual(linux_package(), "rpm")
            (folder / "package").write_text("snap\n", encoding="utf-8")
            self.assertEqual(linux_package(), "deb")
        payload = {"tag_name": "v9.9.9", "assets": [{"name": "MediaFlo-9.9.9-Setup.exe", "browser_download_url": "https://example/setup"},
                                                    {"name": "MediaFlo-9.9.9-macOS.dmg", "browser_download_url": "https://example/dmg"}]}
        session = MagicMock()
        session.get.return_value = response(payload)
        with patch("mediaflo.updates.sys.platform", "darwin"):
            self.assertEqual(fetch_latest(session)["installer_url"], "https://example/dmg")

    def test_plugin_updates_come_from_public_repositories_and_skip_unreadable_ones(self):
        plugins = [Plugin("Public", Path("Public.qml"), "public", "0.2.0", updates="someone/public"),
                   Plugin("Private", Path("Private.qml"), "private", "0.1.0", updates="someone/private"),
                   Plugin("Current", Path("Current.qml"), "current", "1.0.0", updates="someone/current"),
                   Plugin("Unlisted", Path("Unlisted.qml"), "unlisted", "0.1.0")]
        replies = {"someone/public": response({"tag_name": "v0.3.0", "html_url": "https://github.com/someone/public/releases/tag/v0.3.0"}),
                   "someone/private": response(status=404),
                   "someone/current": response({"tag_name": "v1.0.0"})}
        session = MagicMock()
        session.get.side_effect = lambda url, **_: replies[url.split("/repos/")[1].removesuffix("/releases/latest")]
        unreadable = []
        self.assertEqual(fetch_plugin_updates(plugins, session=session, unreadable=unreadable),
                         [{"id": "public", "name": "Public", "current": "0.2.0", "version": "0.3.0",
                           "page": "https://github.com/someone/public/releases/tag/v0.3.0",
                           "repository": "someone/public", "folder": "."}])
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(unreadable, ["Private"])

    @staticmethod
    def plugin_zip(files):
        import io
        import zipfile
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as bundle:
            for name, text in files.items():
                bundle.writestr(name, text)
        return buffer.getvalue()

    def install_from(self, root, files, release=None):
        import json
        files = {name: json.dumps(text) if isinstance(text, dict) else text for name, text in files.items()}
        release = release or {"tag_name": "v0.2.0", "assets": [
            {"name": "Example-0.2.0.zip", "browser_download_url": "https://example.test/Example-0.2.0.zip"}]}
        session = MagicMock()
        session.get.side_effect = lambda url, **_: (response(release) if "api.github.com" in url
                                                    else response(chunks=[self.plugin_zip(files)]))
        return install_plugin("someone/example", root, session=session)

    def test_a_plugin_release_is_downloaded_unpacked_and_replaces_the_earlier_copy(self):
        manifest = {"api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "version": "0.2.0"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "plugins"
            (root / "example").mkdir(parents=True)
            (root / "example" / "Stale.qml").touch()
            plugin = self.install_from(root, {"Example/plugin.json": manifest, "Example/Example.qml": "Item {}",
                                              "Example/icons/a.svg": "<svg/>"})
            self.assertEqual((plugin.identifier, plugin.version), ("example", "0.2.0"))
            self.assertEqual(plugin.entry, (root / "example" / "Example.qml").resolve())
            self.assertTrue((root / "example" / "icons" / "a.svg").is_file())
            self.assertFalse((root / "example" / "Stale.qml").exists())
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["example"])

    def test_a_plugin_release_is_checked_against_the_sha256_github_lists_for_it(self):
        import hashlib
        manifest = {"api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "version": "0.2.0"}
        files = {"Example/plugin.json": manifest, "Example/Example.qml": "Item {}"}
        import json
        archive = self.plugin_zip({name: json.dumps(text) if isinstance(text, dict) else text for name, text in files.items()})
        right = hashlib.sha256(archive).hexdigest()
        for digest, installs in ((f"sha256:{right}", True), ("sha256:" + "0" * 64, False)):
            release = {"tag_name": "v0.2.0", "assets": [{"name": "Example-0.2.0.zip", "digest": digest,
                                                          "browser_download_url": "https://example.test/Example-0.2.0.zip"}]}
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder) / "plugins"
                if installs:
                    self.assertEqual(self.install_from(root, files, release).identifier, "example")
                else:
                    with self.assertRaisesRegex(ValueError, "SHA-256"):
                        self.install_from(root, files, release)
                    self.assertEqual([path.name for path in root.iterdir() if not path.name.startswith(".")], [])

    def test_a_plugin_release_that_is_unsafe_or_not_a_plugin_is_refused_and_changes_nothing(self):
        manifest = {"api": 1, "id": "example", "name": "Example", "entry": "Example.qml"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "plugins"
            for files in ({"plugin.json": manifest, "Example.qml": "", "../escape.txt": ""},
                          {"a/plugin.json": manifest, "b/plugin.json": manifest},
                          {"README.md": ""},
                          {"plugin.json": {**manifest, "entry": "Missing.qml"}}):
                with self.assertRaises((ValueError, OSError)):
                    self.install_from(root, files)
            self.assertEqual(list(root.iterdir()), [])
            self.assertFalse((Path(folder) / "escape.txt").exists())
            session = MagicMock()
            session.get.return_value = response(status=404)
            session.get.return_value.status_code = 404
            with self.assertRaisesRegex(ValueError, "no public release"):
                install_plugin("someone/private", root, session=session)

    def test_a_downloaded_plugin_zip_installs_and_a_newer_one_updates_it(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            root, archive = Path(folder) / "plugins", Path(folder) / "Example.zip"
            for version in ("0.1.0", "0.2.0"):
                manifest = {"api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "version": version}
                archive.write_bytes(self.plugin_zip({"plugin.json": json.dumps(manifest), "Example.qml": "Item {}"}))
                plugin = install_plugin_archive(archive, root)
                self.assertEqual(plugin.version, version)
            self.assertEqual(plugin.entry, (root / "example" / "Example.qml").resolve())
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["example"])
            archive.write_text("not a zip")
            with self.assertRaisesRegex(ValueError, "not a valid .zip"):
                install_plugin_archive(archive, root)
            self.assertTrue(plugin.entry.is_file())

    def test_downloaded_zips_of_installed_plugins_are_found_as_updates(self):
        import json
        import time
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)

            def release(name, identifier, version, age=60):
                manifest = {"api": 1, "id": identifier, "name": identifier, "entry": "P.qml", "version": version}
                (folder / name).write_bytes(self.plugin_zip({f"{identifier}/plugin.json": json.dumps(manifest)}))
                os.utime(folder / name, (time.time() - age,) * 2)

            release("Example-0.2.0.zip", "example", "0.2.0")
            release("Example-0.3.0.zip", "example", "0.3.0")
            release("Example-0.1.0.zip", "example", "0.1.0")
            release("Example-0.4.0.zip", "example", "0.4.0", age=0)  # Still downloading.
            release("Other-9.0.0.zip", "other", "9.0.0")  # Not installed, so never offered.
            (folder / "broken.zip").write_text("not a zip")
            plugin = Plugin("Example", folder / "installed" / "P.qml", identifier="example", version="0.1.0")
            found = folder_plugin_updates([plugin], folder)
            self.assertEqual([(item["id"], item["version"], Path(item["archive"]).name) for item in found],
                             [("example", "0.3.0", "Example-0.3.0.zip")])
            self.assertEqual(folder_plugin_updates([plugin], folder / "missing"), [])
            online = {"id": "example", "version": "0.3.0", "page": "https://example/release"}
            self.assertEqual(merge_plugin_updates(found, [online]), found)
            self.assertEqual(merge_plugin_updates(found, [dict(online, version="0.5.0")]), [dict(online, version="0.5.0")])

    def test_download_saves_the_archive_and_removes_partial_files(self):
        folder = Path(tempfile.mkdtemp())
        session = MagicMock()
        session.get.return_value = response(chunks=[b"abc", b"def"])
        target = download("https://example/zip", folder, "9.9.9", session)
        self.assertEqual(target.read_bytes(), b"abcdef")
        session.get.return_value = response(status=500)
        with self.assertRaises(Exception):
            download("https://example/zip", folder, "9.9.10", session)
        self.assertFalse((folder / "MediaFlo-9.9.10.zip").exists())
        session.get.return_value = response(chunks=[b"exe"])
        self.assertEqual(download("https://example/setup", folder, "9.9.9", session, name="MediaFlo-9.9.9-Setup.exe").name,
                         "MediaFlo-9.9.9-Setup.exe")
        # A file that does not match the SHA-256 the release lists is removed and refused.
        import hashlib
        session.get.return_value = response(chunks=[b"good"])
        self.assertTrue(download("https://example/zip", folder, "9.9.11", session, sha256=hashlib.sha256(b"good").hexdigest()).is_file())
        session.get.return_value = response(chunks=[b"tampered"])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            download("https://example/zip", folder, "9.9.12", session, sha256=hashlib.sha256(b"good").hexdigest())
        self.assertFalse((folder / "MediaFlo-9.9.12.zip").exists())

    def test_the_latest_release_says_the_sha256_of_its_files(self):
        payload = {"tag_name": "v9.9.9", "assets": [
            {"name": "MediaFlo-9.9.9.zip", "browser_download_url": "https://example/MediaFlo-9.9.9.zip", "digest": "sha256:" + "ab" * 32},
            {"name": "other.zip", "browser_download_url": "https://example/other.zip", "digest": "md5:123"}]}
        session = MagicMock()
        session.get.return_value = response(payload)
        self.assertEqual(fetch_latest(session)["zip_sha256"], "ab" * 32)


class PromptRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = QSettings(str(Path(directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        with patch("mediaflo.ui.QSettings", return_value=settings):
            self.window = MainWindow()
        self.addCleanup(self.close_window)

    def test_plugin_notifications_fall_back_to_a_note_and_beep(self):
        with patch("mediaflo.ui.tray.available", return_value=False), \
             patch("mediaflo.ui.QSystemTrayIcon.supportsMessages", return_value=False), \
             patch("mediaflo.ui.QApplication.beep") as beep:
            self.assertTrue(self.window.notify_plugin("Task complete", "The transfer finished.", True))
        beep.assert_called_once_with()
        self.assertEqual(self.window.shell.bridge.toast["text"], "Task complete: The transfer finished.")

    def test_a_plugin_is_offered_only_an_update_newer_than_the_installed_version(self):
        self.window.remember_plugin_updates([{"id": "example", "version": "1.3.0"}])
        older = Plugin("Example", Path("Plugin.qml"), identifier="example", version="1.2.0")
        self.assertEqual(self.window.known_plugin_update(older)["version"], "1.3.0")
        self.assertEqual(self.window.known_plugin_update(replace(older, version="1.3.0")), {})

    def close_window(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.close()
        self.window.deleteLater()

    def test_a_manual_check_reports_when_up_to_date(self):
        self.window.update_manual = True
        with patch.object(QMessageBox, "information") as information:
            self.window.update_checked({"version": __version__, "notes": "", "page": "", "zip_url": ""})
        information.assert_called_once()

    def test_an_installed_copy_updates_with_the_installer_and_closes_to_run_it(self):
        latest = {"version": "99.0.0", "notes": "", "page": "https://example/release", "zip_url": "https://example/zip",
                  "installer_url": "https://example/setup"}
        with patch.object(type(self.window), "installed", return_value=True), patch.object(self.window, "run_worker") as run_worker:
            self.window.download_update(latest)
        run_worker.assert_called_once()
        self.assertEqual(run_worker.call_args.args[1], self.window.installer_downloaded)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(self.window, "close", return_value=True) as close, \
             patch("mediaflo.ui.QProcess.startDetached", return_value=(True, 1)) as start:
            self.window.installer_downloaded(Path("C:/Downloads/MediaFlo-99.0.0-Setup.exe"))
        close.assert_called_once()
        self.assertEqual(start.call_args.args[0], str(Path("C:/Downloads/MediaFlo-99.0.0-Setup.exe")))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(self.window, "close", return_value=False), patch("mediaflo.ui.QProcess.startDetached") as start:
            self.window.installer_downloaded(Path("setup.exe"))
        start.assert_not_called()

    def test_an_update_quits_mediaflo_even_when_the_tray_keeps_it_running(self):
        from mediaflo import tray

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = QSettings(str(Path(directory.name) / "settings.ini"), QSettings.Format.IniFormat)
        settings.setValue(tray.SETTING, True)
        settings.setValue("automation/enabled", True)
        with patch("mediaflo.ui.QSettings", return_value=settings), patch("mediaflo.tray.available", return_value=True):
            window = MainWindow(automate=True)
            window.automation_timer.stop()
            self.addCleanup(lambda: (setattr(window, "quitting", True), window.close(), window.deleteLater(),
                                     QApplication.instance().setQuitOnLastWindowClosed(True)))
            self.assertIsNotNone(window.tray)
            window.show()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                 patch.object(QApplication, "quit") as quit_app, \
                 patch("mediaflo.ui.QProcess.startDetached", return_value=(True, 1)) as start:
                window.installer_downloaded(Path("C:/Downloads/MediaFlo-99.0.0-Setup.exe"))
        self.assertFalse(window.isVisible())
        quit_app.assert_called_once()
        start.assert_called_once()

    def test_an_installed_copy_opens_the_release_page_when_there_is_no_installer(self):
        latest = {"version": "99.0.0", "notes": "", "page": "https://example/release", "zip_url": "https://example/zip", "installer_url": ""}
        with patch.object(type(self.window), "installed", return_value=True), patch("mediaflo.ui.QDesktopServices.openUrl") as open_url:
            self.window.download_update(latest)
        self.assertEqual(open_url.call_args.args[0].toString(), "https://example/release")

    def test_an_appimage_is_replaced_by_the_new_one_and_restarted(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        current = folder / "apps" / "MediaFlo.AppImage"
        current.parent.mkdir()
        current.write_bytes(b"old")
        downloaded = folder / "MediaFlo-99.0.0-x86_64.AppImage"
        downloaded.write_bytes(b"new")
        with patch.dict(os.environ, {"APPIMAGE": str(current)}), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(self.window, "close", return_value=True), \
             patch("mediaflo.ui.QProcess.startDetached", return_value=(True, 1)) as start:
            self.window.installer_downloaded(downloaded)
        self.assertEqual(current.read_bytes(), b"new")
        self.assertTrue(os.access(current, os.X_OK))
        self.assertFalse(downloaded.exists())
        self.assertEqual(start.call_args.args[0], str(current))

    def test_a_deb_is_opened_in_the_software_installer_after_closing(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(self.window, "close", return_value=True) as close, \
             patch("mediaflo.ui.QDesktopServices.openUrl", return_value=True) as open_url, \
             patch("mediaflo.ui.QProcess.startDetached") as start:
            self.window.installer_downloaded(Path("/tmp/MediaFlo-99.0.0-amd64.deb"))
        close.assert_called_once()
        self.assertEqual(open_url.call_args.args[0].toLocalFile(), "/tmp/MediaFlo-99.0.0-amd64.deb")
        start.assert_not_called()

    def test_an_rpm_that_no_program_opens_gets_the_dnf_command(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(self.window, "close", return_value=True), \
             patch("mediaflo.ui.QDesktopServices.openUrl", return_value=False), \
             patch.object(QMessageBox, "warning") as warning:
            self.window.installer_downloaded(Path("/tmp/MediaFlo-99.0.0-x86_64.rpm"))
        self.assertIn("sudo dnf install /tmp/MediaFlo-99.0.0-x86_64.rpm", warning.call_args.args[2])

    def test_startup_offers_each_new_version_only_once(self):
        latest = {"version": "99.0.0", "notes": "", "page": "", "zip_url": ""}
        self.window.update_manual = False
        with patch.object(self.window, "offer_update") as offer:
            self.window.update_checked(latest)
            self.window.update_checked(latest)
        offer.assert_called_once()

    def test_startup_offers_each_new_plugin_version_only_once(self):
        found = [{"id": "public", "name": "Public", "current": "0.2.0", "version": "0.3.0", "page": ""}]
        self.window.update_manual = False
        with patch.object(self.window, "offer_plugin_updates") as offer:
            self.window.plugin_updates_checked(found)
            self.window.plugin_updates_checked(found)
        offer.assert_called_once_with(found)

    def test_a_check_asked_for_says_when_the_plugins_are_up_to_date(self):
        with patch.object(self.window, "toast") as toast:
            self.window.update_manual = True
            self.window.plugin_updates_checked([])
            toast.assert_called_once_with("Your plugins are up to date.")
            # A check at startup stays quiet.
            self.window.update_manual = False
            self.window.plugin_updates_checked([])
            toast.assert_called_once()

    def test_settings_keeps_a_plugin_repository_only_when_it_differs_from_the_manifest(self):
        import json
        from mediaflo.plugins import update_key
        with tempfile.TemporaryDirectory() as folder:
            plugin = Path(folder) / "example"
            plugin.mkdir()
            (plugin / "Example.qml").touch()
            (plugin / "plugin.json").write_text(json.dumps({"api": 1, "id": "example", "name": "Example", "entry": "Example.qml",
                                                            "version": "0.1.0", "updates": "someone/example"}), encoding="utf-8")
            self.window.settings.setValue("plugins/enabled", True)
            self.window.settings.setValue("plugins/folder", str(plugin))
            self.window.load_configured_plugin()
            self.window.save_plugin_repositories({"example": "fork/example"})
            self.window.load_configured_plugin()
            self.assertEqual(self.window.plugins[0].updates, "fork/example")
            self.window.save_plugin_repositories({"example": ""})
            self.window.load_configured_plugin()
            self.assertEqual(self.window.plugins[0].updates, "")
            self.window.save_plugin_repositories({"example": "someone/example"})
            self.assertFalse(self.window.settings.contains(update_key("example")))

    def test_installed_plugin_list_refreshes_after_install_and_shows_its_logo(self):
        import json
        self.window.settings.setValue("plugins/enabled", True)
        self.window.settings.setValue("plugins/folder", "")
        self.window.plugins = []
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        try:
            plugin_folder = self.window.installed_plugins_root() / "example"
            self.addCleanup(shutil.rmtree, plugin_folder, True)
            plugin_folder.mkdir(parents=True)
            (plugin_folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
            (plugin_folder / "destination.py").write_text("def transfer(*args): pass\n", encoding="utf-8")
            (plugin_folder / "logo.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>', encoding="utf-8")
            (plugin_folder / "plugin.json").write_text(json.dumps({
                "api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "logo": "logo.svg",
                "destination": "destination.py",
            }), encoding="utf-8")
            self.window.load_configured_plugin()
            dialog.plugin_installed("example.zip", load_plugin(plugin_folder), "")

            self.assertEqual([plugin.identifier for plugin, _ in dialog.plugin_repositories], ["example"])
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Plugins")
            card = next(card for card in page["cards"] if card["title"] == "Installed plugins")
            row = next(row for row in card["rows"] if row["label"] == "Example")
            self.assertEqual(row["labelImage"], (plugin_folder / "logo.svg").as_uri())
            self.assertEqual(row["labelIcon"], "")
            self.assertEqual(dialog.transcode_destination.itemData(dialog.transcode_destination.findData("example")), "example")
        finally:
            dialog.close()
            dialog.deleteLater()
            QApplication.processEvents()

    def test_settings_shows_the_new_version_once_an_offered_plugin_update_installs(self):
        import json
        self.window.settings.setValue("plugins/enabled", True)
        self.window.settings.setValue("plugins/folder", "")
        plugin_folder = self.window.installed_plugins_root() / "example"
        self.addCleanup(shutil.rmtree, plugin_folder, True)
        plugin_folder.mkdir(parents=True)
        (plugin_folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")

        def manifest(version):
            (plugin_folder / "plugin.json").write_text(json.dumps({
                "api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "version": version,
                "updates": "someone/example"}), encoding="utf-8")

        manifest("0.1.0")
        self.window.load_configured_plugin()
        found = [{"id": "example", "name": "Example", "current": "0.1.0", "version": "0.1.1", "page": "",
                  "repository": "someone/example", "folder": str(plugin_folder)}]

        def install(_repository, done):
            manifest("0.1.1")
            self.window.load_configured_plugin()
            done(load_plugin(plugin_folder), "")

        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        try:
            with patch.object(QMessageBox, "exec", lambda box: 0), \
                 patch.object(QMessageBox, "clickedButton",
                              lambda box: next(button for button in box.buttons() if button.text() == "Install update")), \
                 patch.object(self.window, "install_plugin_release", side_effect=install):
                dialog.plugins_checked(found, [])
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Plugins")
            card = next(card for card in page["cards"] if card["title"] == "Installed plugins")
            self.assertIn(("Example", "0.1.1"), [(row["label"], row["labelDetail"]) for row in card["rows"]])
            self.assertEqual(dialog.plugin_check_status.text(), "Example 0.1.1 is installed.")
        finally:
            dialog.close()
            dialog.deleteLater()
            QApplication.processEvents()

    def test_check_plugins_now_installs_an_update_from_the_updates_folder(self):
        import io
        import json
        import time
        import zipfile
        self.window.settings.setValue("plugins/enabled", True)
        self.window.settings.setValue("plugins/folder", "")
        plugin_folder = self.window.installed_plugins_root() / "private"
        self.addCleanup(shutil.rmtree, plugin_folder, True)
        plugin_folder.mkdir(parents=True)
        manifest = {"api": 1, "id": "private", "name": "Private", "entry": "Private.qml", "version": "0.1.0"}
        (plugin_folder / "Private.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
        (plugin_folder / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.window.load_configured_plugin()
        downloads = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, downloads, True)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.writestr("Private/plugin.json", json.dumps(dict(manifest, version="0.2.0")))
            bundle.writestr("Private/Private.qml", "import QtQuick\nItem {}")
        (downloads / "Private-0.2.0.zip").write_bytes(buffer.getvalue())
        os.utime(downloads / "Private-0.2.0.zip", (time.time() - 60,) * 2)

        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        try:
            # The folder is used as typed, before Settings is saved.
            dialog.plugin_update_folder.setText(str(downloads))
            with patch.object(QMessageBox, "exec", lambda box: 0), \
                 patch.object(QMessageBox, "clickedButton",
                              lambda box: next(button for button in box.buttons() if button.text() == "Install update")):
                dialog.check_plugins()
                for _ in range(200):
                    QTest.qWait(20)
                    if "installed" in dialog.plugin_check_status.text():
                        break
            self.assertEqual(dialog.plugin_check_status.text(), "Private 0.2.0 is installed.")
            self.assertEqual(load_plugin(plugin_folder).version, "0.2.0")
        finally:
            dialog.close()
            dialog.deleteLater()
            QApplication.processEvents()

    def test_open_settings_shows_the_new_version_when_an_update_from_the_about_check_installs(self):
        import json
        self.window.settings.setValue("plugins/enabled", True)
        self.window.settings.setValue("plugins/folder", "")
        plugin_folder = self.window.installed_plugins_root() / "example"
        self.addCleanup(shutil.rmtree, plugin_folder, True)
        plugin_folder.mkdir(parents=True)
        (plugin_folder / "Example.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")

        def manifest(version):
            (plugin_folder / "plugin.json").write_text(json.dumps({
                "api": 1, "id": "example", "name": "Example", "entry": "Example.qml", "version": version,
                "updates": "someone/example"}), encoding="utf-8")

        manifest("0.1.0")
        self.window.load_configured_plugin()
        found = [{"id": "example", "name": "Example", "current": "0.1.0", "version": "0.1.1", "page": "",
                  "repository": "someone/example", "folder": str(plugin_folder)}]

        def install(_repository, done):
            manifest("0.1.1")
            self.window.load_configured_plugin()
            done(load_plugin(plugin_folder), "")

        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        self.window.settings_dialog = dialog
        try:
            with patch.object(QMessageBox, "exec", lambda box: 0), \
                 patch.object(QMessageBox, "clickedButton",
                              lambda box: next(button for button in box.buttons() if button.text() == "Install update")), \
                 patch.object(self.window, "install_plugin_release", side_effect=install):
                self.window.offer_plugin_updates(found)
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Plugins")
            card = next(card for card in page["cards"] if card["title"] == "Installed plugins")
            self.assertIn(("Example", "0.1.1"), [(row["label"], row["labelDetail"]) for row in card["rows"]])
        finally:
            self.window.settings_dialog = None
            dialog.close()
            dialog.deleteLater()
            QApplication.processEvents()

    def test_update_offers_show_the_logos_of_what_they_update(self):
        import json
        shown = []
        with patch.object(QMessageBox, "exec", lambda box: shown.append(box.iconPixmap()) or 0):
            self.window.offer_update({"version": "99.0.0", "notes": "", "page": "https://example.com"})
            folders = []
            for name, color in (("one", "#e33"), ("two", "#3a3")):
                folder = self.window.installed_plugins_root() / name
                self.addCleanup(shutil.rmtree, folder, True)
                folder.mkdir(parents=True)
                folders.append(folder)
                (folder / "Plugin.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
                (folder / "logo.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8">'
                                                 f'<rect width="8" height="8" fill="{color}"/></svg>', encoding="utf-8")
                (folder / "plugin.json").write_text(json.dumps({
                    "api": 1, "id": name, "name": name.title(), "entry": "Plugin.qml", "version": "1.0.0",
                    "logo": "logo.svg"}), encoding="utf-8")
            self.window.settings.setValue("plugins/enabled", True)
            self.window.load_configured_plugin()
            self.assertEqual(sorted(plugin.identifier for plugin in self.window.plugins), ["one", "two"])
            found = [{"id": name, "name": name.title(), "current": "1.0.0", "version": "1.1.0", "page": "",
                      "repository": "", "folder": str(folder)} for name, folder in zip(("one", "two"), folders)]
            self.window.offer_plugin_updates(found[:1])
            self.window.offer_plugin_updates(found)
        app_icon, one, both = shown
        self.assertFalse(app_icon.isNull())
        self.assertEqual(one.toImage().pixelColor(32 * round(one.devicePixelRatio()), 32 * round(one.devicePixelRatio())).name(), "#ee3333")
        # Two plugins' logos sit side by side, each in its own colour.
        image = both.toImage()
        ratio = both.devicePixelRatio()
        self.assertEqual([image.pixelColor(round(x * ratio), round(15 * ratio)).name() for x in (15, 49)], ["#ee3333", "#33aa33"])

    def test_installed_plugin_without_a_logo_shows_its_icon(self):
        import json
        plugin_folder = self.window.installed_plugins_root() / "plain"
        self.addCleanup(shutil.rmtree, plugin_folder, True)
        plugin_folder.mkdir(parents=True)
        (plugin_folder / "Plain.qml").write_text("import QtQuick\nItem {}", encoding="utf-8")
        (plugin_folder / "plugin.json").write_text(json.dumps({
            "api": 1, "id": "plain", "name": "Plain", "entry": "Plain.qml", "icon": "video"}), encoding="utf-8")
        self.window.plugins = [load_plugin(plugin_folder)]
        dialog = SettingsDialog(self.window.settings, self.window.theme.mode, self.window.subtitle_options(), self.window)
        try:
            page = next(page for page in dialog.settings_bridge.state["pages"] if page["title"] == "Plugins")
            card = next(card for card in page["cards"] if card["title"] == "Installed plugins")
            row = next(row for row in card["rows"] if row["label"] == "Plain")
            self.assertEqual((row["labelImage"], row["labelIcon"]), ("", "video"))
        finally:
            dialog.close()
            dialog.deleteLater()
            QApplication.processEvents()

    def test_installed_plugins_load_beside_the_chosen_folder_without_replacing_its_plugins(self):
        import json
        from mediaflo.plugins import configured_plugins

        def make(parent, identifier, name):
            folder = parent / identifier
            folder.mkdir(parents=True)
            (folder / "Entry.qml").touch()
            (folder / "plugin.json").write_text(json.dumps({"api": 1, "id": identifier, "name": name, "entry": "Entry.qml"}),
                                                encoding="utf-8")

        with tempfile.TemporaryDirectory() as folder:
            chosen, installed = Path(folder) / "chosen", Path(folder) / "installed"
            make(chosen, "shared", "Chosen copy")
            make(installed, "shared", "Installed copy")
            make(installed, "extra", "Extra")
            settings = self.window.settings
            settings.setValue("plugins/enabled", True)
            settings.setValue("plugins/folder", str(chosen))
            self.assertEqual([plugin.name for plugin in configured_plugins(settings, installed)], ["Chosen copy", "Extra"])
            settings.setValue("plugins/folder", "")
            self.assertEqual([plugin.name for plugin in configured_plugins(settings, installed)], ["Extra", "Installed copy"])

    def test_removing_a_plugin_deletes_its_files_and_forgets_it_unless_its_window_is_open(self):
        import json
        from mediaflo.plugins import update_key
        with tempfile.TemporaryDirectory() as folder:
            plugin = Path(folder) / "example"
            plugin.mkdir()
            (plugin / "Example.qml").touch()
            (plugin / "plugin.json").write_text(json.dumps({"api": 1, "id": "example", "name": "Example", "entry": "Example.qml"}),
                                                encoding="utf-8")
            settings = self.window.settings
            settings.setValue("plugins/enabled", True)
            settings.setValue("plugins/folder", str(plugin))
            settings.setValue(update_key("example"), "fork/example")
            settings.setValue("plugins/example/transcode_presets", "[]")
            self.window.load_configured_plugin()
            loaded = self.window.plugins[0]
            self.window.plugin_dialogs[loaded.entry.parent] = object()
            with self.assertRaises(ValueError):
                self.window.remove_plugin(loaded)
            self.assertTrue(plugin.exists())
            del self.window.plugin_dialogs[loaded.entry.parent]
            self.window.remove_plugin(loaded)
            self.assertFalse(plugin.exists())
            self.assertEqual(self.window.plugins, [])
            self.assertEqual(settings.value("plugins/folder", "", type=str), "")
            self.assertFalse(settings.contains(update_key("example")))
            self.assertTrue(settings.contains("plugins/example/transcode_presets"))
            self.assertTrue(settings.value("plugins/enabled", type=bool))

    def test_an_updated_plugin_reloads_its_open_window_once_its_queue_is_empty(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            plugin = Path(folder) / "example"
            plugin.mkdir()

            def version(number):
                (plugin / "Example.qml").write_text(f'import QtQuick\nItem {{ objectName: "example{number}" }}', encoding="utf-8")
                (plugin / "plugin.json").write_text(json.dumps({"api": 1, "id": "example", "name": "Example",
                                                                "entry": "Example.qml", "version": number}), encoding="utf-8")

            version("1")
            self.window.settings.setValue("plugins/enabled", True)
            self.window.settings.setValue("plugins/folder", str(plugin))
            self.window.load_configured_plugin()
            plugin = self.window.plugins[0].entry.parent
            old = self.window.plugin_window(plugin)
            old.state["inputs"] = ["/videos/Heat (1995).mkv"]
            installed = []
            self.window.run_plugin_install(lambda: version("2") or load_plugin(plugin), "",
                                           lambda loaded, problem: installed.append(self.window.plugin_reload_note(loaded)))
            for _ in range(500):
                if installed:
                    break
                QTest.qWait(10)
            self.assertIn("once its current work and queue are done", installed[0])
            self.assertIs(self.window.plugin_dialogs[plugin], old)

            old.state["inputs"] = []
            self.window.sync_plugin_activity()
            QApplication.processEvents()
            new = self.window.plugin_dialogs[plugin]
            self.assertIsNot(new, old)
            self.assertEqual(new.plugin.version, "2")
            self.assertEqual(self.window.pending_plugin_reloads, set())
            self.assertEqual(self.window.shell.bridge.toast["text"], "Example now uses its new version.")

            version("3")
            self.assertEqual(self.window.reload_updated_plugin(plugin), "reloaded")
            self.assertEqual(self.window.plugin_dialogs[plugin].plugin.version, "3")
            self.window.plugin_dialogs[plugin].close_for_shutdown()


if __name__ == "__main__":
    unittest.main()
