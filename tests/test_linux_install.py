from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import configparser
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import install_linux


class LinuxInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.project = self.root / 'MediaFlo with spaces 100% $cash "quotes" \\ slash @PATH@'
        self.project.mkdir()
        shutil.copy(install_linux.PROJECT / "MediaFlo.desktop.in", self.project)
        self.launcher = self.root / "applications/MediaFlo.desktop"

    def test_create_environment_install_dependencies_and_write_launcher(self):
        with patch("install_linux.subprocess.run") as run:
            install_linux.install(self.project, self.launcher)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0][1:3], ["-m", "venv"])
        self.assertIn(str(self.project / "requirements.txt"), run.call_args_list[1].args[0])
        content = self.launcher.read_text(encoding="utf-8")
        self.assertIn("100%%", content)
        self.assertIn("X-MediaFlo-Managed=true", content)
        self.assertIn("mediaflo/assets/mediaflo.svg", content)
        if shutil.which("desktop-file-validate"):
            subprocess.run(["desktop-file-validate", str(self.launcher)], check=True)

    def test_existing_environment_and_managed_launcher_are_reused(self):
        python = self.project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.touch()
        self.launcher.parent.mkdir()
        self.launcher.write_text("X-MediaFlo-Managed=true\n", encoding="utf-8")
        with patch("install_linux.subprocess.run") as run:
            install_linux.install(self.project, self.launcher)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], str(python))

    def test_unmanaged_launcher_and_broken_environment_are_not_overwritten(self):
        self.launcher.parent.mkdir()
        self.launcher.write_text("user launcher", encoding="utf-8")
        with patch("install_linux.subprocess.run") as run:
            with self.assertRaises(FileExistsError):
                install_linux.install(self.project, self.launcher)
            run.assert_not_called()
        self.assertEqual(self.launcher.read_text(encoding="utf-8"), "user launcher")
        self.launcher.unlink()
        (self.project / ".venv").mkdir()
        with self.assertRaises(RuntimeError):
            install_linux.install(self.project, self.launcher)
        self.assertFalse(self.launcher.exists())

    def test_the_command_runs_the_cli_and_an_unmanaged_one_is_kept(self):
        command = self.root / "bin/mediaflo-cli"
        with patch("install_linux.subprocess.run"):
            install_linux.install(self.project, self.launcher, command)
        script = command.read_text(encoding="utf-8")
        self.assertIn("-m mediaflo.cli", script)
        self.assertTrue(os.access(command, os.X_OK))
        python = self.project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
        python.chmod(0o755)
        result = subprocess.run([str(command), "scan", "a b"], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), ["-m", "mediaflo.cli", "scan", "a b"])
        command.write_text("someone else's script", encoding="utf-8")
        with patch("install_linux.subprocess.run"), self.assertRaises(FileExistsError):
            install_linux.install(self.project, self.launcher, command)
        self.assertEqual(command.read_text(encoding="utf-8"), "someone else's script")

    def test_failed_setup_does_not_create_launcher(self):
        with patch("install_linux.subprocess.run", side_effect=subprocess.CalledProcessError(1, "venv")):
            with self.assertRaises(subprocess.CalledProcessError):
                install_linux.install(self.project, self.launcher)
        self.assertFalse(self.launcher.exists())

    def test_xdg_data_home_must_be_absolute(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": str(self.root)}, clear=False):
            self.assertEqual(install_linux.launcher_path(), self.launcher)
        with patch.dict(os.environ, {"XDG_DATA_HOME": "relative"}, clear=False):
            self.assertEqual(install_linux.launcher_path(), Path.home() / ".local/share/applications/MediaFlo.desktop")

    def test_template_points_to_project_icon(self):
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(install_linux.desktop_entry(install_linux.PROJECT))
        self.assertEqual(Path(parser["Desktop Entry"]["Icon"]), install_linux.PROJECT / "mediaflo/assets/mediaflo.svg")

    @unittest.skipUnless(shutil.which("gio"), "gio is unavailable")
    def test_launcher_runs_from_special_character_path(self):
        python = self.project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$MEDIAFLO_TEST_OUTPUT"\npwd >> "$MEDIAFLO_TEST_OUTPUT"\n', encoding="utf-8")
        python.chmod(0o755)
        self.launcher.parent.mkdir()
        self.launcher.write_text(install_linux.desktop_entry(self.project), encoding="utf-8")
        output = self.root / "launched.txt"
        environment = dict(os.environ, MEDIAFLO_TEST_OUTPUT=str(output))
        subprocess.run(["gio", "launch", str(self.launcher)], env=environment, check=True, timeout=10)
        for attempt in range(50):
            if output.exists() and len(output.read_text(encoding="utf-8").splitlines()) >= 3:
                break
            time.sleep(0.1)
        self.assertEqual(output.read_text(encoding="utf-8").splitlines(), ["-m", "mediaflo", str(self.project)])


if __name__ == "__main__":
    unittest.main()
