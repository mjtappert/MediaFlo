"""Keep the TMDB API key in the operating system keyring when one is available."""

SERVICE = "MediaFlo"
ACCOUNT = "tmdb-api-key"
LEGACY_SETTING = "tmdb_key"


def _keyring():
    try:
        import keyring
        from keyring.backends.fail import Keyring as NoKeyring
    except ImportError:
        return None
    backend = keyring.get_keyring()
    return None if isinstance(backend, NoKeyring) else keyring


def storage_name():
    return "system keyring" if _keyring() else "local settings (no keyring available)"


def load_key(settings):
    """Return the saved key, moving a key from the older plain-text setting into the keyring when possible."""
    legacy = settings.value(LEGACY_SETTING, "", type=str)
    keyring = _keyring()
    if keyring is None:
        return legacy
    try:
        key = keyring.get_password(SERVICE, ACCOUNT) or ""
        if legacy:
            if not key:
                keyring.set_password(SERVICE, ACCOUNT, legacy)
                key = legacy
            settings.remove(LEGACY_SETTING)
        return key
    except Exception:
        return legacy


def save_key(settings, key):
    """Store the key in the keyring when available, otherwise in local settings."""
    keyring = _keyring()
    if keyring is not None:
        try:
            if key:
                keyring.set_password(SERVICE, ACCOUNT, key)
            elif keyring.get_password(SERVICE, ACCOUNT):
                keyring.delete_password(SERVICE, ACCOUNT)
            settings.remove(LEGACY_SETTING)
            return
        except Exception:
            pass
    settings.setValue(LEGACY_SETTING, key)
