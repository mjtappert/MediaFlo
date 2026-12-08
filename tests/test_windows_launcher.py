from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == "nt", "Windows launcher requires cmd.exe")
class WindowsLauncherTests(unittest.TestCase):
    def test_first_run_relaunch_and_changed_requirements(self):
        with tempfile.TemporaryDirectory(prefix="MediaFlo launch ") as directory:
            folder = Path(directory)
            shutil.copy2(Path(__file__).resolve().parents[1] / "MediaFlo.bat", folder)
            package = folder / "mediaflo"
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "ui.py").write_text("", encoding="utf-8")
            (package / "__main__.py").write_text(
                "from pathlib import Path\n"
                "marker = Path('launched.txt')\n"
                "marker.write_text(str(int(marker.read_text()) + 1 if marker.exists() else 1))\n",
                encoding="utf-8",
            )
            requirements = folder / "requirements.txt"
            requirements.write_text("", encoding="utf-8")

            for count in (1, 2, 3):
                if count == 3:
                    requirements.write_text("# changed\n", encoding="utf-8")
                result = subprocess.run(["cmd.exe", "/c", "MediaFlo.bat"], cwd=folder, stdin=subprocess.DEVNULL,
                                        capture_output=True, text=True, timeout=90)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual("Installing MediaFlo dependencies" in result.stdout, count != 2)
                marker = folder / "launched.txt"
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if marker.exists() and marker.read_text() == str(count):
                        break
                    time.sleep(0.1)
                else:
                    self.fail("MediaFlo did not launch")
            self.assertEqual((folder / ".venv-windows" / "mediaflo-requirements.txt").read_text(), "# changed\n")
