"""The curated plugin index: a short list of plugins worth installing, each with what it does and the repository to
install it from. A copy ships in assets/plugins.json so the list works offline; Settings → Plugins may fetch the
newer plugins.json from the MediaFlo repository in the background and use that instead. See docs/plugins.md.

The file is {"format": 1, "plugins": [...]}. Each plugin has `id`, `name`, `repository` (owner/name), `summary` (one
line), `description`, `category`, `mediaflo` (the oldest MediaFlo it works with), `color` (#rrggbb), `logo` (a path in
the MediaFlo repository, such as mediaflo/assets/plugins/<id>.svg) and `screenshot` (an optional https address), and
optionally `i18n`: {"fr": {"summary", "description"}}. An entry that is not valid is left out; the rest are used.
"""

import json
import re
from pathlib import Path

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")

from . import __version__
from .i18n import current_language, tr
from .updates import HEADERS, version_tuple

ASSETS = Path(__file__).with_name("assets")
BUNDLED = ASSETS / "plugins.json"
ONLINE_URL = "https://raw.githubusercontent.com/mjtappert/MediaFlo/main/plugins.json"
# The index is a short list; a larger answer is not the index.
LIMIT = 512 * 1024
FORMAT = 1

IDENTIFIER = re.compile(r"[a-z][a-z0-9-]*")
REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
VERSION = re.compile(r"\d+(\.\d+){0,2}")
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def category_name(category):
    """A category's name in the interface language; one the index adds later stays as written."""
    return {"Library": tr("Library"), "Subtitles": tr("Subtitles"), "Metadata": tr("Metadata"), "Uploads": tr("Uploads"),
            "Automation": tr("Automation"), "Tools": tr("Tools")}.get(category, category)


def _text(value, limit):
    return value.strip() if isinstance(value, str) and 0 < len(value.strip()) <= limit else ""


def clean_entry(raw):
    """One index entry with every field checked, or None when it is not usable."""
    if not isinstance(raw, dict):
        return None
    identifier, name, repository = raw.get("id"), _text(raw.get("name"), 24), raw.get("repository")
    summary = _text(raw.get("summary"), 160)
    if not (isinstance(identifier, str) and IDENTIFIER.fullmatch(identifier) and name and summary
            and isinstance(repository, str) and REPOSITORY.fullmatch(repository)):
        return None
    minimum = raw.get("mediaflo") or ""
    if not isinstance(minimum, str) or (minimum and not VERSION.fullmatch(minimum.strip())):
        return None
    color = raw.get("color") or ""
    screenshot = raw.get("screenshot") or ""
    logo = raw.get("logo") or ""
    translated = {}
    for language, fields in (raw.get("i18n") if isinstance(raw.get("i18n"), dict) else {}).items():
        if isinstance(fields, dict):
            translated[str(language)] = {key: _text(fields.get(key), 1200) for key in ("summary", "description")}
    return {"id": identifier, "name": name, "repository": repository, "summary": summary,
            "description": _text(raw.get("description"), 1200), "category": _text(raw.get("category"), 24),
            "mediaflo": minimum.strip(), "color": color if isinstance(color, str) and COLOR.fullmatch(color) else "",
            "logo": logo if isinstance(logo, str) else "",
            "screenshot": screenshot if isinstance(screenshot, str) and screenshot.startswith("https://") else "",
            "i18n": translated}


def parse(data):
    """The usable entries of an index read from JSON; ValueError when it is not an index at all."""
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("plugins"), list):
        raise ValueError("Not a MediaFlo plugin index.")
    entries, seen = [], set()
    for raw in data["plugins"]:
        entry = clean_entry(raw)
        if entry is not None and entry["id"] not in seen:
            seen.add(entry["id"])
            entries.append(entry)
    return entries


def load_bundled(path=BUNDLED):
    """The copy that ships with MediaFlo; empty when it can't be read."""
    try:
        return parse(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def fetch_online(session=None, timeout=8, url=ONLINE_URL):
    """The index on GitHub, read like the update checks do: one request, with a timeout. Raises when it can't be read
    or holds no plugin, so the caller keeps the bundled copy."""
    session = session or requests.Session()
    response = session.get(url, headers=HEADERS, timeout=timeout)
    response.raise_for_status()
    if len(response.content) > LIMIT:
        raise ValueError("The plugin index is too large.")
    entries = parse(response.json())
    if not entries:
        raise ValueError("The plugin index is empty.")
    return entries


def logo_file(entry):
    """The entry's logo from the plugin logos MediaFlo ships, or None. Only the file's name is used, so an entry
    can't point outside that folder; a plugin added to the index later has no logo until MediaFlo ships one."""
    name = Path(entry["logo"]).name
    path = ASSETS / "plugins" / name
    return path if name and path.suffix.lower() == ".svg" and path.is_file() else None


def needs_newer(entry, current=__version__):
    """Whether this MediaFlo is older than the one the plugin needs."""
    return bool(entry["mediaflo"]) and version_tuple(entry["mediaflo"]) > version_tuple(current)


def localized(entry, language=None):
    """(summary, description) in the interface language, falling back to MediaFlo's own French for the summary and then
    to the English text."""
    language = language or current_language()
    own = entry["i18n"].get(language, {})
    return own.get("summary") or (tr(entry["summary"]) if language != "en" else entry["summary"]), \
        own.get("description") or entry["description"]
