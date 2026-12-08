from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import subprocess
import unittest
from unittest.mock import patch

from mediaflo import windows


class HiddenConsoleTests(unittest.TestCase):
    def test_programs_start_without_a_console_window_on_windows(self):
        calls = []

        def start(self, args, *rest, **options):
            calls.append((args, options.get("creationflags")))

        with patch.object(subprocess.Popen, "__init__", start), patch.object(windows.sys, "platform", "win32"), \
             patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), patch.object(windows, "started", []):
            try:
                windows.hide_consoles()
                windows.hide_consoles()
                subprocess.Popen(["cmd", "/c", "ver"])
                subprocess.Popen("tool --version", creationflags=0x200)
                self.assertEqual(windows.started, ["cmd /c ver", "tool --version"])
            finally:
                del subprocess.Popen.hides_consoles
        # A program started a second time is not wrapped twice, and the caller's own way of starting it is kept.
        self.assertEqual(calls, [(["cmd", "/c", "ver"], 0x08000000), ("tool --version", 0x200)])

    def test_nothing_changes_elsewhere(self):
        with patch.object(windows.sys, "platform", "linux"):
            original = subprocess.Popen.__init__
            windows.hide_consoles()
            self.assertIs(subprocess.Popen.__init__, original)


if __name__ == "__main__":
    unittest.main()
