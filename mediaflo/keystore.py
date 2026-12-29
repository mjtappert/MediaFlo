"""Keep the metadata API keys, and Remote access's pairing codes and certificate key, in the operating system keyring
when one is available, falling back to local settings when there is none."""

import logging
import re
import sys
import threading

from .i18n import tr

SERVICE = "MediaFlo"
ACCOUNT = "tmdb-api-key"
LEGACY_SETTING = "tmdb_key"
ACCOUNTS = {"tmdb": (ACCOUNT, LEGACY_SETTING), "tvdb": ("tvdb-api-key", "tvdb_key")}


# keyring's macOS and Windows backends can never work on Linux; loading the macOS one alone runs
# ldconfig, gcc and ld three times each while looking for Apple libraries. The chainer is skipped
# because deciding whether it applies loads every backend again.
SKIPPED_ON_LINUX = ("keyring.backends.macOS", "keyring.backends.Windows", "keyring.backends.chainer")
# The libsecret backend loads GObject introspection, which is slow, and at a priority of 4.8 it loses
# to SecretService and KWallet whenever either works, so it is only loaded when neither does.
LIBSECRET = "keyring.backends.libsecret"
LIBSECRET_PRIORITY = 4.8


def _linux_backend():
    """Pick the keyring as keyring itself would, loading only the backends that can win on Linux."""
    from importlib import metadata

    from keyring import core
    from keyring.backend import KeyringBackend, by_priority
    from keyring.backends.fail import Keyring as NoKeyring

    def load(entries):
        for entry in entries:
            try:
                init = entry.load()
                if callable(init):
                    init()
            except Exception:
                pass

    def best():
        rings = []
        for cls in KeyringBackend.get_viable_backends():
            try:
                rings.append(cls())
            except TypeError:
                pass
        return max(rings, default=None, key=by_priority)

    chosen = core.load_env() or core.load_config()
    if chosen is not None:
        return chosen
    entries = [entry for entry in metadata.entry_points(group="keyring.backends")
               if not entry.value.split(":")[0].startswith(SKIPPED_ON_LINUX)]
    load(entry for entry in entries if entry.value.split(":")[0] != LIBSECRET)
    chosen = best()
    if chosen is None or chosen.priority < LIBSECRET_PRIORITY:
        load(entry for entry in entries if entry.value.split(":")[0] == LIBSECRET)
        chosen = best()
    return chosen or NoKeyring()


# Choosing the keyring takes a while (it imports the backends and asks the desktop for its secret service), so it can
# be started on another thread, by preload(), while MediaFlo does other things. One at a time, so that a caller
# arriving meanwhile waits for that choice instead of making its own.
_CHOOSING = threading.Lock()


def _keyring():
    try:
        import keyring
        from keyring.backends.fail import Keyring as NoKeyring
    except ImportError:
        return None
    with _CHOOSING:
        if sys.platform.startswith("linux") and keyring.core._keyring_backend is None:
            try:
                keyring.set_keyring(_linux_backend())
            except Exception:
                pass
        backend = keyring.get_keyring()
    return None if isinstance(backend, NoKeyring) else keyring


def preload():
    """Choose the keyring on a background thread, so the first key read or secrets check does not wait for it."""
    thread = threading.Thread(target=_keyring, name="mediaflo-keyring", daemon=True)
    thread.start()
    return thread


def storage_name():
    return tr("system keyring") if _keyring() else tr("local settings (no keyring available)")


def load_private(settings, account, setting):
    """A secret kept under `account` in the keyring, or in the local setting `setting` when there is no keyring. A
    value still in the setting from before is moved into the keyring."""
    legacy = settings.value(setting, "", type=str)
    keyring = _keyring()
    if keyring is None:
        return legacy
    try:
        value = keyring.get_password(SERVICE, account) or ""
        if legacy:
            if not value:
                keyring.set_password(SERVICE, account, legacy)
                value = legacy
            settings.remove(setting)
        return value
    except Exception as error:  # noqa: BLE001  The keyring can fail in many ways; MediaFlo still opens.
        logging.getLogger(__name__).warning("The keyring could not be read for %s: %s", account, type(error).__name__)
        return legacy


def save_private(settings, account, setting, value):
    """Keep `value` under `account` in the keyring when there is one, otherwise in the local setting `setting`. An
    empty value removes it."""
    keyring = _keyring()
    if keyring is not None:
        try:
            if value:
                keyring.set_password(SERVICE, account, value)
            elif keyring.get_password(SERVICE, account):
                keyring.delete_password(SERVICE, account)
            settings.remove(setting)
            return
        except Exception as error:  # noqa: BLE001  Kept in local settings instead, and said so in the log.
            logging.getLogger(__name__).warning("The keyring could not keep %s, so it is in local settings: %s", account,
                                                type(error).__name__)
    settings.setValue(setting, value)


def load_key(settings, source="tmdb"):
    """Return the saved key, moving a key from the older plain-text setting into the keyring when possible."""
    account, legacy_setting = ACCOUNTS[source]
    return load_private(settings, account, legacy_setting)


def save_key(settings, key, source="tmdb"):
    """Store the key in the keyring when available, otherwise in local settings."""
    account, legacy_setting = ACCOUNTS[source]
    save_private(settings, account, legacy_setting, key)


def secrets_available():
    """Whether plugin secrets can be kept. Unlike the metadata keys, they are never written to plain settings."""
    return _keyring() is not None


def plugin_account(identifier, name):
    if not re.fullmatch(r"[a-z][a-z0-9-]*", identifier or "") or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name or ""):
        raise ValueError(tr("Plugin secret names must be short and use only letters, digits, hyphens, or underscores."))
    return f"plugin-{identifier}-{name}"


def load_secret(identifier, name):
    """A secret a plugin saved, or "" when there is none or the keyring cannot be read."""
    account = plugin_account(identifier, name)
    keyring = _keyring()
    if keyring is None:
        return ""
    try:
        return keyring.get_password(SERVICE, account) or ""
    except Exception:
        return ""


def save_secret(identifier, name, value):
    """Keep a plugin's secret in the keyring, or forget it when `value` is empty. Returns False when it could not."""
    account = plugin_account(identifier, name)
    keyring = _keyring()
    if keyring is None:
        return False
    try:
        if value:
            keyring.set_password(SERVICE, account, value)
        elif keyring.get_password(SERVICE, account):
            keyring.delete_password(SERVICE, account)
        return True
    except Exception:
        return False
