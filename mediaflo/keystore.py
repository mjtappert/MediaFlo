"""Keep the metadata API keys in the operating system keyring when one is available."""

from .i18n import tr

SERVICE = "MediaFlo"
ACCOUNT = "tmdb-api-key"
LEGACY_SETTING = "tmdb_key"
ACCOUNTS = {"tmdb": (ACCOUNT, LEGACY_SETTING), "tvdb": ("tvdb-api-key", "tvdb_key")}


def _keyring():
    try:
        import keyring
        from keyring.backends.fail import Keyring as NoKeyring
    except ImportError:
        return None
    backend = keyring.get_keyring()
    return None if isinstance(backend, NoKeyring) else keyring


def storage_name():
    return tr("system keyring") if _keyring() else tr("local settings (no keyring available)")


def load_key(settings, source="tmdb"):
    """Return the saved key, moving a key from the older plain-text setting into the keyring when possible."""
    account, legacy_setting = ACCOUNTS[source]
    legacy = settings.value(legacy_setting, "", type=str)
    keyring = _keyring()
    if keyring is None:
        return legacy
    try:
        key = keyring.get_password(SERVICE, account) or ""
        if legacy:
            if not key:
                keyring.set_password(SERVICE, account, legacy)
                key = legacy
            settings.remove(legacy_setting)
        return key
    except Exception:
        return legacy


def save_key(settings, key, source="tmdb"):
    """Store the key in the keyring when available, otherwise in local settings."""
    account, legacy_setting = ACCOUNTS[source]
    keyring = _keyring()
    if keyring is not None:
        try:
            if key:
                keyring.set_password(SERVICE, account, key)
            elif keyring.get_password(SERVICE, account):
                keyring.delete_password(SERVICE, account)
            settings.remove(legacy_setting)
            return
        except Exception:
            pass
    settings.setValue(legacy_setting, key)
