"""Make cryptography importable on Windows with Python 3.15.

cryptography 51 publishes a cp315-abi3.abi3t wheel for Windows whose _rust module needs python3t.dll, which only a
free-threaded Python has, so on the usual Python 3.15 SFTP (paramiko) fails with "DLL load failed while importing
_rust". When that happens, the same version's cp311-abi3 wheel, which works on every Python from 3.11, is installed
in its place. Run with the Python whose packages need it; does nothing when cryptography already imports.
"""

import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path


def imports():
    return subprocess.run([sys.executable, "-c", "import cryptography.hazmat.bindings._rust"],
                          capture_output=True).returncode == 0


def main():
    if sys.platform != "win32" or imports():
        return 0
    version = metadata.version("cryptography")
    with tempfile.TemporaryDirectory() as folder:
        pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
        subprocess.run([*pip, "download", f"cryptography=={version}", "--no-deps", "--only-binary=:all:",
                        "--platform", "win_amd64", "--python-version", "3.11", "--implementation", "cp", "--abi", "abi3",
                        "--dest", folder], check=True)
        wheel = next(Path(folder).glob("cryptography-*-cp311-abi3-*.whl"))
        subprocess.run([*pip, "install", "--force-reinstall", "--no-deps", str(wheel)], check=True)
    if not imports():
        print("cryptography still does not import; SFTP uploads will not work.", file=sys.stderr)
        return 1
    print(f"Installed cryptography {version} for every Python from 3.11 (cp311-abi3).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
