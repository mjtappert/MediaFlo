"""Metadata sources that plugins supply, searched and used beside TMDB, TheTVDB, and TVmaze.

A plugin's manifest names a Python adapter in "metadata". The adapter defines client(host), which returns an object
with at least search() and details(); every other method MediaFlo calls on a source is optional and has a default here.
A plugin source's ID is its plugin ID, which is what matches, undo history, and .nfo files remember it by.
"""

import logging
import importlib.util
import re
import sys
import threading
import time
from dataclasses import dataclass

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")

from . import __version__, appsettings, custom_fields, keystore
from .core import SOURCE_NAMES
from .i18n import tr
from .plugins import BUILT_IN_SOURCES as BUILT_IN

KINDS = ("movie", "tv")
BUILT_IN_NAMES = {source: SOURCE_NAMES[source] for source in BUILT_IN}


@dataclass(frozen=True)
class Source:
    identifier: str
    name: str
    kinds: tuple
    site: str
    attribution: str
    logo: object
    logo_dark: object
    plugin: object
    module: object
    options: dict
    fields: dict = None
    unique_id: str = ""
    # For a plugin with several SOURCES, the key of this one and its entry in SOURCES; "" and the module otherwise.
    key: str = ""
    spec: object = None

    def attribute(self, name, default=None):
        return attribute(self.spec if self.spec is not None else self.module, name, default)


_SOURCES = {}
_ERRORS = {}
_LOADED = {}
_LOCK = threading.Lock()
_MEMORY = {}
_THROTTLES = {}


MAX_SOURCES = 8
SOURCE_KEY = re.compile(r"[a-z][a-z0-9-]{0,23}")


def attribute(spec, name, default=None):
    """An attribute of an adapter module or of one of its SOURCES entries, which can be a dict or an object."""
    return spec.get(name, default) if isinstance(spec, dict) else getattr(spec, name, default)


def load_metadata(plugin):
    """The plugin's metadata module, which must define client(host), or SOURCES with a client(host) in each."""
    if plugin.metadata is None:
        raise ValueError(tr("{v0} does not supply metadata.").format(v0=plugin.name))
    name = f"mediaflo_metadata_{re.sub(r'[^a-zA-Z0-9_]', '_', plugin.identifier)}"
    spec = importlib.util.spec_from_file_location(name, plugin.metadata)
    if spec is None or spec.loader is None:
        raise ValueError(tr("Could not load the metadata adapter for {v0}.").format(v0=plugin.name))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        sys.modules.pop(name, None)
        raise ValueError(tr("Could not start the metadata adapter for {v0}: {v1}").format(v0=plugin.name, v1=error)) from error
    declared = getattr(module, "SOURCES", None)
    if declared is not None:
        if (not isinstance(declared, dict) or not 1 <= len(declared) <= MAX_SOURCES
                or any(not isinstance(key, str) or not SOURCE_KEY.fullmatch(key) for key in declared)):
            raise ValueError(tr("The metadata adapter for {v0} must list at most {v1} SOURCES, each under a lowercase key.").format(
                v0=plugin.name, v1=MAX_SOURCES))
        if any(not callable(attribute(spec, "client")) for spec in declared.values()):
            raise ValueError(tr("Each source in the metadata adapter for {v0} must define client(host).").format(v0=plugin.name))
    elif not callable(getattr(module, "client", None)):
        raise ValueError(tr("The metadata adapter for {v0} must define client(host).").format(v0=plugin.name))
    return module


def adapter_stamp(plugin):
    """When the adapter or any Python file beside it in the plugin folder last changed, so helper modules count too."""
    root = plugin.metadata.parent
    files = [plugin.metadata, *(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)]
    return max(path.stat().st_mtime_ns for path in files)


def cached_metadata(plugin):
    """load_metadata(), loaded again when the adapter or another Python file in the plugin changes."""
    stamp = adapter_stamp(plugin)
    key = (plugin.identifier, str(plugin.metadata))
    if key not in _LOADED or _LOADED[key][0] != stamp:
        _LOADED[key] = (stamp, load_metadata(plugin))
    return _LOADED[key][1]


LOGO_TYPES = (".svg", ".png")


def logo_file(plugin, value, field):
    """The provider logo an adapter names in `field`, as a path to an SVG or PNG inside its plugin folder, or None."""
    if value in (None, ""):
        return None
    root = plugin.metadata.parent.resolve()
    path = (root / value).resolve() if isinstance(value, str) else None
    if path is None or not path.is_relative_to(root) or path.suffix.lower() not in LOGO_TYPES or not path.is_file():
        raise ValueError(tr("The metadata adapter for {v0} must name its {v1} as an SVG or PNG file inside the plugin folder.").format(
            v0=plugin.name, v1=field))
    return path


def describe_all(plugin, module, options):
    """Every Source a loaded adapter offers: one for the module itself, or one for each entry in its SOURCES, with
    the ID "<plugin>.<key>"."""
    declared = getattr(module, "SOURCES", None)
    if declared is None:
        return [describe(plugin, module, options)]
    return [describe(plugin, module, options, key, spec) for key, spec in declared.items()]


def describe(plugin, module, options, key="", spec=None):
    """The Source a loaded adapter, or one entry in its SOURCES, describes with its ATTRIBUTION, the credit the
    provider asks for, and its optional NAME, KINDS, SITE, LOGO, LOGO_DARK, FIELDS, and UNIQUE_ID."""
    owner = module if spec is None else spec
    name = attribute(owner, "NAME", plugin.name)
    kinds = attribute(owner, "KINDS", KINDS)
    site = attribute(owner, "SITE", "")
    attribution = attribute(owner, "ATTRIBUTION", "")
    logo = logo_file(plugin, attribute(owner, "LOGO", ""), "LOGO")
    logo_dark = logo_file(plugin, attribute(owner, "LOGO_DARK", ""), "LOGO_DARK") or logo
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 24:
        raise ValueError(tr("The metadata adapter for {v0} must name its source in at most 24 characters.").format(v0=plugin.name))
    if isinstance(kinds, str) or not isinstance(kinds, (list, tuple)) or not kinds or any(kind not in KINDS for kind in kinds):
        raise ValueError(tr("The metadata adapter for {v0} must list the kinds it covers: movie, tv, or both.").format(v0=plugin.name))
    if not isinstance(site, str) or (site and not re.fullmatch(r"https?://\S+", site.strip())):
        raise ValueError(tr("The metadata adapter for {v0} must give its site as an http or https address.").format(v0=plugin.name))
    if not isinstance(attribution, str) or not attribution.strip() or len(attribution) > 500:
        raise ValueError(tr("The metadata adapter for {v0} must credit its provider in ATTRIBUTION, in at most 500 characters.").format(v0=plugin.name))
    fields = custom_fields.parse(plugin.name, attribute(owner, "FIELDS", None))
    unique_id = attribute(owner, "UNIQUE_ID", "")
    if not isinstance(unique_id, str) or (unique_id and not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", unique_id)):
        raise ValueError(tr("The metadata adapter for {v0} must give UNIQUE_ID in lowercase letters, numbers, - and _.").format(v0=plugin.name))
    identifier = f"{plugin.identifier}.{key}" if key else plugin.identifier
    return Source(identifier, name.strip(), tuple(kind for kind in KINDS if kind in kinds), site.strip(),
                  attribution.strip(), logo, logo_dark, plugin, module, dict(options), fields, unique_id, key, spec)


def sync(settings, plugins=None):
    """Offer the metadata sources of `plugins`, or of the plugins configured in `settings`, with each one's saved
    options. Sources from plugins no longer installed or turned on are withdrawn. Returns {plugin ID: error} for
    adapters that could not be loaded."""
    if plugins is None:
        from .plugins import configured_plugins

        try:
            plugins = configured_plugins(settings, appsettings.state_root() / "plugins")
        except (OSError, ValueError, RuntimeError):
            plugins = []
    found, errors = {}, {}
    for plugin in plugins:
        if getattr(plugin, "metadata", None) is None:
            continue
        options = settings.value(f"plugins/{plugin.identifier}/settings", {})
        try:
            offered = describe_all(plugin, cached_metadata(plugin), options if isinstance(options, dict) else {})
            found.update({source.identifier: source for source in offered})
        except (OSError, ValueError) as error:
            errors[plugin.identifier] = str(error)
    with _LOCK:
        for identifier in set(_SOURCES) - set(found):
            SOURCE_NAMES.pop(identifier, None)
        _SOURCES.clear()
        _SOURCES.update(found)
        _ERRORS.clear()
        _ERRORS.update(errors)
        SOURCE_NAMES.update({identifier: source.name for identifier, source in found.items()})
    custom_fields.keep_sources(found)
    for identifier, source in found.items():
        custom_fields.update(identifier, source.fields or {})
        custom_fields.set_unique_id(identifier, source.unique_id)
    SOURCE_NAMES.update(BUILT_IN_NAMES)
    return dict(errors)


def sources():
    """The plugin sources on offer, in plugin order."""
    with _LOCK:
        return list(_SOURCES.values())


def source(identifier):
    with _LOCK:
        return _SOURCES.get(identifier)


def plugin_sources(plugin_identifier):
    """The sources one plugin offers, in the order it lists them."""
    with _LOCK:
        return [found for found in _SOURCES.values() if found.plugin.identifier == plugin_identifier]


def errors():
    with _LOCK:
        return dict(_ERRORS)


class MetadataHost:
    """What a metadata adapter can ask of MediaFlo: the languages chosen in Settings, its saved options and secrets, a
    folder and memory for its caches, an HTTP session, and a shared pause between requests for rate-limited services."""

    def __init__(self, source, language="en", artwork_language="en", country="US"):
        self.name = source.name
        self.identifier = source.identifier
        self.plugin_identifier = source.plugin.identifier
        self.key = source.key
        self.language = language
        self.artwork_language = artwork_language
        self.country = country
        self.options = dict(source.options)
        self.memory = _MEMORY.setdefault(source.plugin.identifier, {})
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"MediaFlo/{__version__}"

    def secret(self, name):
        return keystore.load_secret(self.plugin_identifier, name)

    @property
    def data_folder(self):
        folder = appsettings.state_root() / "plugin-data" / self.plugin_identifier
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def wait(self, seconds):
        """Block until `seconds` have passed since this source's last wait() returned, across every thread and client,
        so a service that allows one request every few seconds is never asked faster."""
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 <= seconds <= 60:
            raise ValueError("The wait must be from 0 to 60 seconds.")
        with _LOCK:
            throttle = _THROTTLES.setdefault(self.identifier, [threading.Lock(), 0.0])
        with throttle[0]:
            delay = throttle[1] + seconds - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            throttle[1] = time.monotonic()


def scalar_values(values, name):
    if not isinstance(values, dict):
        raise ValueError(tr("{v0} returned invalid details.").format(v0=name))
    found = {}
    for key, value in values.items():
        if not isinstance(key, str) or (value is not None and not isinstance(value, (str, int, float))):
            raise ValueError(tr("{v0} returned invalid details.").format(v0=name))
        if value not in (None, "") and not isinstance(value, bool):
            found[key] = value if isinstance(value, str) else str(value)
    return found


def tagged(options, source, name):
    if not isinstance(options, list) or any(not isinstance(option, dict) or not option.get("file_path") for option in options):
        raise ValueError(tr("{v0} returned invalid artwork.").format(v0=name))
    return [{"width": None, "height": None, "iso_639_1": None, **option, "source": source} for option in options]


class PluginClient:
    """A plugin's client with the methods MediaFlo calls on every source, each checked or given its default."""

    def __init__(self, source, client, artwork_language="en"):
        self.source = source.identifier
        self.name = source.name
        self.kinds = source.kinds
        self.fields = source.fields or {}
        self.key = ""
        self.artwork_language = artwork_language
        self.client = client
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"MediaFlo/{__version__}"

    def optional(self, name):
        method = getattr(self.client, name, None)
        return method if callable(method) else None

    def redact(self, text):
        redact = self.optional("redact")
        return str(redact(text)) if redact else str(text)

    def search(self, kind, query):
        if not query.strip():
            raise ValueError(tr("Enter a search term."))
        if kind not in self.kinds:
            raise ValueError(tr("{v0} covers TV shows only.").format(v0=self.name) if self.kinds == ("tv",)
                             else tr("{v0} covers movies only.").format(v0=self.name))
        results = self.client.search(kind, query.strip())
        if not isinstance(results, list) or any(not isinstance(result, dict) or result.get("id") in (None, "")
                                                or not (result.get("title") or result.get("name")) for result in results):
            raise ValueError(tr("{v0} returned invalid search results.").format(v0=self.name))
        return [dict(result) for result in results]

    def details(self, item, result):
        from .core import EpisodeMissing

        try:
            found = self.client.details(item, dict(result))
        except LookupError as error:
            # A plugin says the show has no such episode, as the built-in sources do, so other matches are tried.
            raise EpisodeMissing(str(error) or tr("{v0} has no episode with these numbers.").format(v0=self.name)) from error
        if not isinstance(found, tuple) or len(found) != 2 or not (found[1] is None or isinstance(found[1], str)):
            raise ValueError(tr("{v0} returned invalid details.").format(v0=self.name))
        values = scalar_values(found[0], self.name)
        # Values for the plugin's own FIELDS are kept apart from MediaFlo's fields and other plugins' fields.
        for name in [name for name in values if name.startswith(custom_fields.PREFIX)]:
            del values[name]
        for name in self.fields:
            if name in values:
                values[custom_fields.key(self.source, name)] = values.pop(name)
        return values, found[1] or None

    def episode_by_title(self, item, include_folder=False):
        method = self.optional("episode_by_title")
        return method(item, include_folder) if method and item.kind in self.kinds else None

    def episode_orders(self, identifier):
        method = self.optional("episode_orders")
        orders = method(identifier) if method else []
        if not isinstance(orders, list) or any(not isinstance(order, (list, tuple)) or len(order) != 3 for order in orders):
            raise ValueError(tr("{v0} returned invalid episode orders.").format(v0=self.name))
        return [tuple(str(part) for part in order) for order in orders]

    def aired_episode(self, identifier, item):
        """The usual (season, episode) of `item`, used to find a TVmaze still, or None when the plugin cannot say."""
        method = self.optional("aired_episode")
        return method(identifier, item) if method else None

    def order_position(self, identifier, order, season, episode):
        method = self.optional("order_position")
        if method:
            return method(identifier, order, season, episode)
        if not order:
            return season, episode
        raise ValueError(tr("{v0} cannot place episodes in another order.").format(v0=self.name))

    def artwork_options(self, kind, identifier, season=0, episode=0):
        method = self.optional("artwork_options")
        return tagged(method(kind, identifier, season, episode), self.source, self.name) if method else []

    def art_options(self, media, identifier, key):
        method = self.optional("art_options")
        return tagged(method(media, identifier, key), self.source, self.name) if method else []

    def poster_options(self, series_id, season=None):
        method = self.optional("poster_options")
        return tagged(method(series_id, season), self.source, self.name) if method else []

    def best_artwork(self, item, identifier, preferred_path=None):
        method = self.optional("best_artwork")
        if method:
            return method(item, identifier, preferred_path)
        return self.artwork(preferred_path) if preferred_path else (None, "")

    def artwork(self, url):
        from .providers import download_image

        method = self.optional("artwork")
        if method:
            return method(url)
        return download_image(self.session, url) if url else (None, "")

    def thumbnail(self, url, size="w92"):
        method = self.optional("thumbnail")
        if method:
            return method(url, size)
        with self.session.get(url, timeout=20) as response:
            response.raise_for_status()
            return response.content

    def title_url(self, kind, identifier):
        return title_url(self.source, kind, identifier)


def make_client(identifier, language="en", artwork_language="en", country="US"):
    found = source(identifier)
    if found is None:
        raise ValueError(tr("The {v0} metadata source is not available. Install or turn on the plugin that supplies it.").format(v0=identifier))
    try:
        client = found.attribute("client")(MetadataHost(found, language, artwork_language, country))
    except Exception as error:
        raise ValueError(tr("Could not start {v0}: {v1}").format(v0=found.name, v1=error)) from error
    if not callable(getattr(client, "search", None)) or not callable(getattr(client, "details", None)):
        raise ValueError(tr("{v0} must return a client with search() and details().").format(v0=found.name))
    return PluginClient(found, client, artwork_language)


def title_url(identifier, kind, item_id):
    """The page for a title on the plugin source's website, from the adapter's optional title_url(kind, id)."""
    found = source(identifier)
    method = found.attribute("title_url") if found else None
    if not callable(method) or item_id in (None, ""):
        return ""
    try:
        url = method(kind, item_id)
    except Exception:  # noqa: BLE001  A plugin's code; its link is left out.
        logging.getLogger(__name__).warning("%s's title_url() failed", identifier, exc_info=True)
        return ""
    return url if isinstance(url, str) and re.fullmatch(r"https?://\S+", url) else ""
