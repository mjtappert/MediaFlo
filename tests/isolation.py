"""Imported first by every test module, so that for the whole test run settings and app data go to a scratch folder,
never to the real MediaFlo settings, Undo history, or saved file list. Tests that need their own folders still set
them; this is the safety net for those that do not.

A message box a test did not expect would wait for a click no test can give, and hold up the whole run, so one fails
the test at once instead. Tests that expect one patch it, as before."""

import atexit
import os
import shutil
import tempfile

SCRATCH = tempfile.mkdtemp(prefix="mediaflo-tests-")
atexit.register(shutil.rmtree, SCRATCH, True)
os.environ["XDG_CONFIG_HOME"] = os.path.join(SCRATCH, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(SCRATCH, "data")
# The desktop's window rounding would otherwise reshape the corners the UI tests click and measure.
os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)

from PySide6.QtCore import QSettings  # noqa: E402

for settings_format in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):
    QSettings.setPath(settings_format, QSettings.Scope.UserScope, os.path.join(SCRATCH, "config"))



# The real keyring would lend tests the person's own API keys, and take the test ones. Tests that need a keyring
# patch keystore._keyring.
try:
    import keyring  # noqa: E402
    from keyring.backends.fail import Keyring as _NoKeyring  # noqa: E402
except ImportError:
    pass
else:
    keyring.set_keyring(_NoKeyring())

from PySide6.QtWidgets import QMessageBox  # noqa: E402


def _unexpected(kind):
    def refuse(*args, **_kwargs):
        texts = [str(arg) for arg in args if isinstance(arg, str)]
        raise AssertionError(f"An unexpected {kind} message box would wait for a click: {' / '.join(texts)[:300]}")
    return refuse


for _kind in ("information", "warning", "critical", "question"):
    setattr(QMessageBox, _kind, _unexpected(_kind))


def _unexpected_box(box):
    raise AssertionError(f"An unexpected message box would wait for a click: {box.windowTitle()} / {box.text()[:300]}")


QMessageBox.exec = _unexpected_box
