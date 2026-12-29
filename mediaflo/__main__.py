import importlib
import os
import sys
import threading

# First, since libraries loaded below, such as keyring, can start programs as they load, which on Windows would open
# a console window for a moment.
from .windows import hide_consoles, started as programs_started

hide_consoles()

from PySide6.QtCore import QLibraryInfo, QSettings, QTranslator
from PySide6.QtWidgets import QApplication

from . import __version__, instance, keystore
from .dialogs import show_welcome_once
from .i18n import configure as configure_language, current_language
from .ui import MainWindow


def use_own_taskbar_icon():
    """On Windows, give MediaFlo its own taskbar identity; otherwise it is grouped under pythonw.exe and shows Python's icon."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MediaFlo.MediaFlo")
        except (AttributeError, OSError):
            pass


def smoke_test(report):
    """Used by the Windows build to check a packaged copy: start MediaFlo without showing its window, run the bundled
    FFprobe and FFmpeg, and write what was found to `report` as JSON. Settings and app data go under a separate name so
    a real install is not touched. Returns 0 when everything needed was found."""
    import json
    import subprocess
    from .frames import ffmpeg_executable
    from .properties import ffprobe_executable

    app = QApplication(sys.argv)
    app.setOrganizationName("MediaFlo")
    app.setApplicationName("MediaFlo smoke test")
    window = MainWindow(check_updates=False, restore_queue=False)
    found = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "icon": not window.windowIcon().isNull()}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    for name, executable in (("ffprobe", ffprobe_executable()), ("ffmpeg", ffmpeg_executable())):
        try:
            runs = bool(executable) and subprocess.run([executable, "-version"], capture_output=True, timeout=30,
                                                       creationflags=flags).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            runs = False
        found[name] = executable if runs else None
    try:
        import keyring
        backend = type(keyring.get_keyring())
        found["keyring"] = backend.__name__
        found["keyring_backend"] = f"{backend.__module__}.{backend.__name__}"
    except Exception as error:
        found["keyring"] = f"error: {error}"
    # Plugins that upload over SSH use the bundled paramiko.
    try:
        import paramiko
        found["sftp"] = paramiko.__version__
    except Exception as error:
        found["sftp"] = None
        found["sftp_error"] = str(error)
    # Plugins can keep their data in SQLite, which MediaFlo itself doesn't use, so the build must bring it.
    try:
        import sqlite3
        with sqlite3.connect(":memory:") as db:
            found["sqlite"] = db.execute("SELECT sqlite_version()").fetchone()[0]
    except Exception as error:
        found["sqlite"] = None
        found["sqlite_error"] = str(error)
    # Every module MediaFlo loads only when it is first used, such as requests for metadata lookups and update
    # checks: PyInstaller can't see those imports, so the build must list them, and a missing one only shows here.
    from . import lazy
    found["lazy_modules"] = {}
    for name in lazy.NAMES:
        try:
            module = importlib.import_module(name)
            found["lazy_modules"][name] = getattr(module, "__version__", "ok")
        except Exception as error:
            found["lazy_modules"][name] = None
            found.setdefault("lazy_errors", {})[name] = str(error)
    # HTTPS needs the certificate bundle requests uses.
    try:
        import certifi
        found["certificates"] = os.path.isfile(certifi.where())
    except Exception as error:
        found["certificates"] = False
        found["certificates_error"] = str(error)
    # Programs started while MediaFlo loads, which the build log shows; none opens a console window.
    found["programs_started"] = list(programs_started)
    # Subtitle spellchecking needs the word lists bundled with the spellchecker.
    from .subtitle_cleanup import spelling_dictionary
    found["spelling"] = spelling_dictionary("en") is not None
    # Every panel's QML compiles with the Qt Quick modules that were bundled.
    from .quick import qml_errors
    found["qml_errors"] = qml_errors()
    window.close()
    with open(report, "w", encoding="utf-8") as output:
        json.dump(found, output, indent=1)
    return 0 if (found["icon"] and found["ffprobe"] and found["ffmpeg"] and found["spelling"] and found["sftp"] and found["sqlite"] and not found["qml_errors"]
                 and all(found["lazy_modules"].values()) and found["certificates"]) else 1


def launch_request(arguments):
    """What a launch asks for: {"plugin": id} to open a plugin as an app, {"tool": name} for one of MediaFlo's own tools (RenameFlo), {"tray": True} to start in the tray, or {}
    to show the window."""
    if "--plugin" in arguments:
        position = arguments.index("--plugin")
        if position + 1 < len(arguments) and arguments[position + 1]:
            return {"plugin": arguments[position + 1]}
    if "--tool" in arguments:
        position = arguments.index("--tool")
        if position + 1 < len(arguments) and arguments[position + 1]:
            return {"tool": arguments[position + 1]}
    return {"tray": True} if "--tray" in arguments else {}


def main():
    use_own_taskbar_icon()
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-test":
        return smoke_test(sys.argv[2])
    # The menu entry's name, MediaFlo.desktop, so Wayland desktops show its icon on MediaFlo's windows.
    # Set before the app exists: Qt registers it with the desktop portal once, at startup.
    QApplication.setDesktopFileName("MediaFlo")
    app = QApplication(sys.argv)
    app.setApplicationName("MediaFlo")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("MediaFlo")
    configure_language(QSettings().value("appearance/language", "system", type=str))
    # MediaFlo's own QML text, such as the Match, Metadata, and Artwork tabs, in that language.
    from .plugin_i18n import install_app
    install_app()
    qt_translator = QTranslator()
    if current_language() != "en" and qt_translator.load(f"qtbase_{current_language()}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt_translator)
    request = launch_request(sys.argv[1:])
    # A MediaFlo already running does what this launch was asked to, such as opening a plugin as an app.
    if instance.hand_off(request):
        return 0
    # A hidden diagnostic of what keeps the main thread busy; nothing is imported or started unless asked for.
    if os.environ.get("MEDIAFLO_PROFILE"):
        from . import profiling
        profiling.start(app)
    return run(app, request)


def run(app, request):
    """Start MediaFlo as `request` asks (see launch_request) and run until it quits. The window that was asked for is
    shown first: the tray icon, the plugins' metadata sources, and the main window's saved file list and key note
    follow once it is up (MainWindow's defer_startup), and the tray still opens the main window afterwards."""
    if request.get("plugin"):
        # The encoders and GPUs FFmpeg offers take a quarter of a second to ask for and the plugin's window needs them
        # when it is made, so they are asked for while the rest of MediaFlo is made.
        from .transcode import available_backends
        threading.Thread(target=available_backends, name="mediaflo-backends", daemon=True).start()
        # And the keyring a plugin that uploads asks whether it can keep secrets in.
        keystore.preload()
    window = MainWindow(check_updates=True, restore_queue=True, automate=True, defer_startup=True)
    app.setWindowIcon(window.windowIcon())
    listener = instance.Listener(window)
    listener.requested.connect(window.handle_launch)
    listener.listen()
    # --plugin opens only that plugin's window, with MediaFlo in the system tray.
    if request.get("plugin") and window.launch_plugin(request["plugin"]):
        window.finish_startup_after_paint(next(iter(window.plugin_dialogs.values())))
        window.recover_interrupted_writes()
        return app.exec()
    # --tool renameflo opens only RenameFlo's window, the same way.
    if request.get("tool") and window.launch_tool(request["tool"]):
        window.finish_startup_after_paint(window.renameflo_dialog)
        window.recover_interrupted_writes()
        return app.exec()
    # --tray, used when MediaFlo starts at login, opens it with only its tray icon when it keeps running there.
    if request.get("tray"):
        window.finish_startup()
        if window.tray is not None:
            window.recover_interrupted_writes()
            return app.exec()
    window.show()
    window.recover_interrupted_writes()
    if show_welcome_once(window, QSettings()):
        window.refresh_key_banner()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
