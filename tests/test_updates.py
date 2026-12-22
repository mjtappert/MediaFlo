from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from mediaflo import __version__
from mediaflo.ui import MainWindow
from mediaflo.updates import download, fetch_latest, is_newer, version_tuple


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
                                  "notes": "Notes", "zip_url": "https://example/zip", "installer_url": ""})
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


if __name__ == "__main__":
    unittest.main()
