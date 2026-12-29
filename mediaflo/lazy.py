"""Modules loaded the first time they are used, so starting MediaFlo does not pay for ones most sessions never need
before the window is up. `requests` and its dependencies take about 80 ms to import and only the metadata lookups,
the update check, and media server calls use them."""

import importlib
import threading


class LazyModule:
    """Stands in for a module; the first attribute asked for imports the real one."""

    def __init__(self, name):
        object.__setattr__(self, "_name", name)

    def __getattr__(self, attribute):
        # Only reached for what the proxy itself does not have, such as everything in the real module.
        return getattr(importlib.import_module(object.__getattribute__(self, "_name")), attribute)

    def __repr__(self):
        return f"<lazy module {object.__getattribute__(self, '_name')!r}>"


def module(name):
    return LazyModule(name)


def preload(*names):
    """Import `names` on a background thread, once the window is up, so their first use costs nothing. Importing is
    safe from any thread; one that asks for the module meanwhile waits for the import to finish."""
    def run():
        for name in names:
            try:
                importlib.import_module(name)
            except Exception:  # noqa: BLE001  A module that cannot load is reported when something really uses it.
                pass

    thread = threading.Thread(target=run, name="mediaflo-preload", daemon=True)
    thread.start()
    return thread
