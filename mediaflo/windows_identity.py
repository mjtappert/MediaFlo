"""Windows taskbar identity. The taskbar groups windows, and picks their icon and name, by AppUserModelID. MediaFlo's
process has its own; a plugin added as an app gets an ID of its own on its window and on its Start menu shortcut, so
its taskbar button is its own, with the plugin's icon, and pinning it opens the plugin."""

import ctypes
from uuid import UUID

PROPERTY_FORMAT = UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3")
RELAUNCH_COMMAND, RELAUNCH_ICON, RELAUNCH_NAME, APP_ID = 2, 3, 4, 5
VT_EMPTY, VT_LPWSTR = 0, 31
IID_PROPERTY_STORE = UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
CLSID_SHELL_LINK = UUID("00021401-0000-0000-c000-000000000046")
IID_PERSIST_FILE = UUID("0000010b-0000-0000-c000-000000000046")
IID_SHELL_LINK = UUID("000214f9-0000-0000-c000-000000000046")
# IShellLinkW vtable slots.
GET_PATH, GET_WORKING_DIRECTORY, SET_WORKING_DIRECTORY, GET_ARGUMENTS, SET_ARGUMENTS = 3, 8, 9, 10, 11
GET_ICON_LOCATION, SET_ICON_LOCATION, SET_PATH = 16, 17, 20


def app_id(plugin):
    return f"MediaFlo.{getattr(plugin, 'kind', 'plugin').title()}.{plugin.identifier}"[:128]


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def of(cls, uuid):
        return cls((ctypes.c_ubyte * 16).from_buffer_copy(uuid.bytes_le))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("format", GUID), ("pid", ctypes.c_ulong)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3), ("value", ctypes.c_void_p),
                ("padding", ctypes.c_void_p)]


class _Com:
    """A COM interface pointer, called through its vtable."""

    def __init__(self, pointer):
        self.pointer = pointer

    def call(self, index, *arguments):
        vtable = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        types = [ctypes.c_void_p] + [type(argument) if isinstance(argument, ctypes._SimpleCData) else ctypes.c_void_p
                                     for argument in arguments]
        function = ctypes.WINFUNCTYPE(ctypes.c_long, *types)(vtable[index])
        result = function(self.pointer, *arguments)
        if result < 0:
            raise OSError(f"Windows shell call failed: HRESULT {result & 0xFFFFFFFF:#x}")
        return result

    def query(self, iid):
        found = ctypes.c_void_p()
        self.call(0, ctypes.byref(GUID.of(iid)), ctypes.byref(found))
        return _Com(found)

    def release(self):
        if self.pointer:
            vtable = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])(self.pointer)
            self.pointer = None


def _set(store, pid, text):
    key = PROPERTYKEY(GUID.of(PROPERTY_FORMAT), pid)
    buffer = ctypes.create_unicode_buffer(text) if text else None
    value = PROPVARIANT(VT_LPWSTR if text else VT_EMPTY)
    if buffer is not None:
        value.value = ctypes.cast(buffer, ctypes.c_void_p)
    store.call(6, ctypes.byref(key), ctypes.byref(value))


def _get(store, pid):
    key = PROPERTYKEY(GUID.of(PROPERTY_FORMAT), pid)
    value = PROPVARIANT()
    store.call(5, ctypes.byref(key), ctypes.byref(value))
    try:
        return ctypes.wstring_at(value.value) if value.vt == VT_LPWSTR and value.value else ""
    finally:
        ctypes.windll.ole32.PropVariantClear(ctypes.byref(value))


def _window_store(hwnd):
    ctypes.windll.ole32.CoInitializeEx(None, 2)
    found = ctypes.c_void_p()
    result = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
        ctypes.c_void_p(int(hwnd)), ctypes.byref(GUID.of(IID_PROPERTY_STORE)), ctypes.byref(found))
    if result < 0:
        raise OSError(f"Could not open the window's properties: HRESULT {result & 0xFFFFFFFF:#x}")
    return _Com(found)


def set_window(hwnd, identity, name="", command="", icon=""):
    """Give a window its own taskbar button: `identity` is its AppUserModelID, and `command`, `name`, and `icon` are
    what a pinned button opens and shows. An empty identity puts the window back with its process."""
    store = _window_store(hwnd)
    try:
        if identity:
            # What a pinned button opens is a nicety; Windows refuses a command whose program it cannot find, and the
            # window still gets its own button without it.
            try:
                _set(store, RELAUNCH_COMMAND, command)
                _set(store, RELAUNCH_NAME, name)
                _set(store, RELAUNCH_ICON, icon)
            except OSError:
                pass
            _set(store, APP_ID, identity)
        else:
            _set(store, APP_ID, "")
            for pid in (RELAUNCH_COMMAND, RELAUNCH_NAME, RELAUNCH_ICON):
                _set(store, pid, "")
    finally:
        store.release()


def window_app_id(hwnd):
    store = _window_store(hwnd)
    try:
        return _get(store, APP_ID)
    finally:
        store.release()


def _shell_link():
    ctypes.windll.ole32.CoInitializeEx(None, 2)
    found = ctypes.c_void_p()
    result = ctypes.windll.ole32.CoCreateInstance(ctypes.byref(GUID.of(CLSID_SHELL_LINK)), None, 1,
                                                  ctypes.byref(GUID.of(IID_SHELL_LINK)), ctypes.byref(found))
    if result < 0:
        raise OSError(f"Could not open a shortcut: HRESULT {result & 0xFFFFFFFF:#x}")
    return _Com(found)


def _text(link, index, *extra):
    buffer = ctypes.create_unicode_buffer(1024)
    link.call(index, buffer, ctypes.c_int(len(buffer)), *extra)
    return buffer.value


def write_shortcut(path, target, arguments="", folder="", icon="", identity=""):
    """Write a .lnk file that starts `target` with `arguments`, drawn with `icon`, and carrying the AppUserModelID
    `identity`, so the windows that share it are grouped under the shortcut's name and icon on the taskbar."""
    link = _shell_link()
    store = persist = None
    try:
        link.call(SET_PATH, ctypes.c_wchar_p(str(target)))
        link.call(SET_ARGUMENTS, ctypes.c_wchar_p(arguments))
        if folder:
            link.call(SET_WORKING_DIRECTORY, ctypes.c_wchar_p(str(folder)))
        link.call(SET_ICON_LOCATION, ctypes.c_wchar_p(str(icon or target)), ctypes.c_int(0))
        store = link.query(IID_PROPERTY_STORE)
        _set(store, APP_ID, identity)
        store.call(7)
        persist = link.query(IID_PERSIST_FILE)
        persist.call(6, ctypes.c_wchar_p(str(path)), ctypes.c_int(1))
    finally:
        for interface in (persist, store, link):
            if interface is not None:
                interface.release()


def read_shortcut(path):
    """What a .lnk file starts, as (target, arguments, folder, icon, AppUserModelID)."""
    link = _shell_link()
    store = persist = None
    try:
        persist = link.query(IID_PERSIST_FILE)
        persist.call(5, ctypes.c_wchar_p(str(path)), ctypes.c_ulong(0))
        store = link.query(IID_PROPERTY_STORE)
        icon_index = ctypes.c_int()
        return (_text(link, GET_PATH, None, ctypes.c_ulong(4)), _text(link, GET_ARGUMENTS),
                _text(link, GET_WORKING_DIRECTORY), _text(link, GET_ICON_LOCATION, ctypes.byref(icon_index)),
                _get(store, APP_ID))
    finally:
        for interface in (persist, store, link):
            if interface is not None:
                interface.release()


def shortcut_app_id(path):
    return read_shortcut(path)[4]
