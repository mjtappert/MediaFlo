"""Extra metadata fields that metadata plugins declare. MediaFlo shows them in the Metadata tab, embeds them in MP4
and MKV tags, and writes them in .nfo files. Each value is kept under a key such as "plugin:animematch:anidb_id"."""

import re
import threading
from dataclasses import asdict, dataclass

from .i18n import tr

PREFIX = "plugin:"
MAX_FIELDS = 20
NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
MKV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
MP4_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")
NFO_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
# Tags MediaFlo writes itself, which a plugin field cannot replace.
RESERVED_MKV = {"TITLE", "DATE_RELEASED", "DESCRIPTION", "SUMMARY", "SYNOPSIS", "GENRE", "LAW_RATING", "RATING", "COLLECTION",
                "SHOW", "SEASON", "PART_NUMBER", "EPISODE", "EPISODE_ID", "NETWORK", "DIRECTOR", "PRODUCER", "ACTOR", "STUDIO",
                "PRODUCTION_STUDIO", "ALBUM", "ARTIST", "COMMENT", "ENCODER", "DURATION", "COMPATIBLE_BRANDS", "MAJOR_BRAND",
                "MINOR_VERSION", "CREATION_TIME", "SEASON_NUMBER", "EPISODE_SORT", "VIEWER_SCORE", "DATE"}
RESERVED_MP4 = {"iTunEXTC", "iTunMOVI", "iTunNORM", "iTunSMPB"}
RESERVED_NFO = {"title", "originaltitle", "sorttitle", "showtitle", "season", "episode", "displayseason", "displayepisode", "aired",
                "premiered", "year", "plot", "outline", "tagline", "genre", "studio", "director", "producer", "credits", "actor",
                "mpaa", "ratings", "rating", "userrating", "uniqueid", "id", "runtime", "thumb", "fanart", "fileinfo", "set",
                "tag", "country", "trailer", "playcount", "lastplayed", "dateadded", "status", "code", "top250", "votes"}


@dataclass(frozen=True)
class Field:
    label: str
    mkv: str
    mp4: str
    nfo: str

    @property
    def mp4_atom(self):
        return f"----:com.apple.iTunes:{self.mp4}"


_FIELDS = {}
_UNIQUE_IDS = {}
_LOCK = threading.Lock()


def key(source, name):
    return f"{PREFIX}{source}:{name}"


def parse(plugin_name, declared):
    """{name: Field} from an adapter's FIELDS, {name: label} or {name: {"label", "mkv", "mp4", "nfo"}}. Raises
    ValueError for a declaration MediaFlo cannot write safely."""
    if declared in (None, {}):
        return {}

    def fail(detail):
        return ValueError(tr("The metadata adapter for {v0} declares an invalid field: {v1}").format(v0=plugin_name, v1=detail))

    if not isinstance(declared, dict) or len(declared) > MAX_FIELDS:
        raise fail(tr("FIELDS must be a dictionary of at most {v0} fields.").format(v0=MAX_FIELDS))
    fields, used = {}, {"mkv": set(), "mp4": set(), "nfo": set()}
    for name, spec in declared.items():
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise fail(repr(name))
        spec = {"label": spec} if isinstance(spec, str) else spec
        if not isinstance(spec, dict):
            raise fail(name)
        label = spec.get("label")
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 40:
            raise fail(tr("{v0} needs a label of at most 40 characters.").format(v0=name))
        field = Field(label.strip(), spec.get("mkv", name.upper()), spec.get("mp4", name.upper()), spec.get("nfo", name))
        checks = (("mkv", MKV_NAME, RESERVED_MKV), ("mp4", MP4_NAME, RESERVED_MP4), ("nfo", NFO_NAME, RESERVED_NFO))
        for part, pattern, reserved in checks:
            value = getattr(field, part)
            if not isinstance(value, str) or not pattern.fullmatch(value) or value in reserved or value in used[part]:
                raise fail(f"{name} ({part}: {value!r})")
            used[part].add(value)
        fields[name] = field
    return fields


def update(source, fields):
    """Offer the fields of one source, replacing any it offered before. Fields of a removed source go too."""
    with _LOCK:
        for existing in [existing for existing in _FIELDS if existing.startswith(key(source, ""))]:
            del _FIELDS[existing]
        _FIELDS.update({key(source, name): field for name, field in fields.items()})


def keep_sources(sources):
    with _LOCK:
        for source in set(_UNIQUE_IDS) - set(sources):
            del _UNIQUE_IDS[source]
        for existing in [existing for existing in _FIELDS if existing[len(PREFIX):].split(":", 1)[0] not in sources]:
            del _FIELDS[existing]


def set_unique_id(source, name):
    with _LOCK:
        if name:
            _UNIQUE_IDS[source] = name
        else:
            _UNIQUE_IDS.pop(source, None)


def unique_id(source):
    """The type a match from `source` gets in an .nfo file's <uniqueid>: the plugin's UNIQUE_ID, or the source itself."""
    with _LOCK:
        return _UNIQUE_IDS.get(source, source)


def registered():
    """{value key: Field} for every field the loaded plugins offer."""
    with _LOCK:
        return dict(_FIELDS)


def for_source(source):
    return {name: field for name, field in registered().items() if name.startswith(key(source, ""))}


def snapshot(fields):
    """The fields in a form saved with Undo history."""
    return {name: asdict(field) for name, field in fields.items()}


def from_snapshot(saved):
    fields = {}
    for name, spec in (saved or {}).items():
        try:
            fields[name] = Field(**spec)
        except TypeError:
            continue
    return fields


def changed(values, existing, locks, fields=None):
    """[(key, Field)] for the plugin fields with a new value to write."""
    fields = registered() if fields is None else fields
    return [(name, field) for name, field in fields.items() if name not in locks
            and (values.get(name) or "").strip() and (values.get(name) or "").strip() != (existing.get(name) or "").strip()]
