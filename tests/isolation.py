"""Imported first by every test module, so that for the whole test run settings and app data go to a scratch folder,
never to the real MediaFlo settings, Undo history, or saved file list. Tests that need their own folders still set
them; this is the safety net for those that do not."""

import atexit
import os
import shutil
import tempfile

SCRATCH = tempfile.mkdtemp(prefix="mediaflo-tests-")
atexit.register(shutil.rmtree, SCRATCH, True)
os.environ["XDG_CONFIG_HOME"] = os.path.join(SCRATCH, "config")
os.environ["XDG_DATA_HOME"] = os.path.join(SCRATCH, "data")

from PySide6.QtCore import QSettings  # noqa: E402

for settings_format in (QSettings.Format.NativeFormat, QSettings.Format.IniFormat):
    QSettings.setPath(settings_format, QSettings.Scope.UserScope, os.path.join(SCRATCH, "config"))
