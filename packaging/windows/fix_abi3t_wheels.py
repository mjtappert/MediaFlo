"""Make packages built for both stable ABIs work in MediaFlo's Windows build on Python 3.15.

Some packages, such as cryptography and bcrypt (which SFTP uploads use, through paramiko), publish cp315-abi3.abi3t
wheels for Windows whose modules need python3t.dll, which only a free-threaded Python has. Python itself may find it,
but a PyInstaller build does not, and the module fails with "DLL load failed". Every installed package from such a
wheel is replaced with the same version's plain abi3 wheel, which works on every Python from 3.11. Run with the Python
whose packages need it; does nothing elsewhere or when no such wheel is installed.
"""

import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path


def abi3t_packages():
    """(name, version) of the installed packages that came from a wheel tagged for the free-threaded stable ABI."""
    found = []
    for dist in metadata.distributions():
        tags = [line for line in (dist.read_text("WHEEL") or "").splitlines() if line.startswith("Tag:")]
        if any("abi3t" in tag for tag in tags):
            found.append((dist.metadata["Name"], dist.version))
    return found


def main():
    if sys.platform != "win32":
        return 0
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    for name, version in abi3t_packages():
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([*pip, "download", f"{name}=={version}", "--no-deps", "--only-binary=:all:", "--platform",
                            "win_amd64", "--python-version", "3.11", "--implementation", "cp", "--abi", "abi3",
                            "--dest", folder], check=True)
            wheel = next(path for path in Path(folder).glob("*.whl") if "abi3t" not in path.name)
            subprocess.run([*pip, "install", "--force-reinstall", "--no-deps", str(wheel)], check=True)
            print(f"Installed {name} {version} from {wheel.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
