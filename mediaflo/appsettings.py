"""Reading MediaFlo's saved settings, shared by the window and the command line so both behave the same."""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths

from . import keystore
from .core import DEFAULT_TEMPLATES, ORDER_KINDS, ORGANIZED_TV_FOLDERS, FolderLayout, SubtitleOptions, parse_labels, season_digits
from .history import UNDO_LIMITS, Retention


def identify_app():
    """Name the app so settings and app data are found in the same place by the window and the command line."""
    QCoreApplication.setOrganizationName("MediaFlo")
    QCoreApplication.setApplicationName("MediaFlo")


def state_root():
    """The folder for Undo history, the saved file list, and files being recovered."""
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(base or Path.home() / ".mediaflo")


def subtitle_options(settings):
    return SubtitleOptions(settings.value("subtitles/default_language", "", type=str),
                           settings.value("subtitles/rename_standard", True, type=bool),
                           settings.value("subtitles/rename_captions", True, type=bool),
                           settings.value("filenames/thumbnails", "keep", type=str))


def size_units(settings):
    """The displayed file-size units: decimal or binary, defaulting to binary for existing installations."""
    units = settings.value("appearance/size_units", "binary", type=str)
    return units if units in ("decimal", "binary") else "binary"


def name_templates(settings):
    return {"movie": settings.value("naming/movie_template", DEFAULT_TEMPLATES["movie"], type=str),
            "tv": settings.value("naming/tv_template", DEFAULT_TEMPLATES["tv"], type=str)}


def naming(settings):
    """What proposed_filename() needs after the file: whether release tags are kept, the name templates, whether
    details read from the video are in upper case, and the subtitle settings."""
    return (settings.value("filenames/keep_tags", False, type=bool), name_templates(settings),
            settings.value("filenames/upper_case_details", False, type=bool), subtitle_options(settings))


def folder_layout(settings):
    """The folders files moved to the save location go in. Before folder templates, Organize TV set the TV one. With the
    existing folders switch on, as it is unless turned off, a show or movie already in the save location keeps its
    folder; with the existing collection switch on, a file goes in the collection its show or movie is already in."""
    from .library import LazyIndex

    tv = ORGANIZED_TV_FOLDERS if settings.value("output/organize_tv", False, type=bool) else ""
    destination = settings.value("output/directory", "", type=str).strip()
    tv = settings.value("output/tv_folders", tv, type=str)
    specials = settings.value("output/specials_folder", "season", type=str) == "specials"
    existing = settings.value("output/existing_folders", True, type=bool)
    known = settings.value("output/existing_collection", True, type=bool)
    index = LazyIndex(destination, specials, season_digits(tv)) if destination and (existing or known) else None
    return FolderLayout(settings.value("output/movie_folders", "", type=str), tv,
                        tuple(parse_labels(settings.value("output/collections", "", type=str))), index, specials, known, existing)


# Show posters and season posters are saved or not on their own; before 1.10.4 one setting, output/write_posters, covered
# both, and it still does until either is changed.
POSTER_SETTINGS = {"show": "output/write_show_posters", "season": "output/write_season_posters"}


def poster_kinds(settings):
    """The posters saved for media servers when TV files are applied: ("show", "season"), one of them, or neither."""
    both = settings.value("output/write_posters", False, type=bool)
    return tuple(key for key, name in POSTER_SETTINGS.items() if settings.value(name, both, type=bool))


def set_poster_kinds(settings, kinds):
    for key, name in POSTER_SETTINGS.items():
        settings.setValue(name, key in kinds)
    settings.remove("output/write_posters")


def art_kinds(settings):
    """The kinds of artwork, besides posters, saved for media servers when files are applied, such as background and
    logo. None unless chosen in Settings → Save location."""
    from .artwork import ART

    saved = settings.value("output/write_art", "", type=str)
    return tuple(key for key in saved.split() if key in ART)


def poster_sets_shown(settings):
    """Whether the Artwork tab offers Import poster set and Open ThePosterDB."""
    return settings.value("artwork/poster_sets", True, type=bool)


def art_naming(settings):
    """The media server artwork is named for ("plex", "jellyfin", "kodi", "mediaflo"), or "custom"."""
    from .artwork import DEFAULT_NAMING, NAMING

    standard = settings.value("artwork/naming", DEFAULT_NAMING, type=str)
    return standard if standard in NAMING or standard == "custom" else DEFAULT_NAMING


def art_names(settings):
    """The file name, without extension, of each kind of media server artwork: the chosen server's, or your own."""
    from .artwork import DEFAULT_NAMING, NAMING, name_template_error

    standard = art_naming(settings)
    if standard != "custom":
        return dict(NAMING[standard])
    names = dict(NAMING[DEFAULT_NAMING])
    for key in names:
        value = settings.value(f"artwork/names/{key}", "", type=str).strip()
        if value and not name_template_error(value):
            names[key] = value
    return names


def keep_fast_start(settings):
    """Whether MP4s are written with their index first ("fast start"), even when that means writing the whole file
    again. On unless turned off."""
    return settings.value("output/fast_start", True, type=bool)


def cleanup_fixes(settings):
    """The fixes Fix common errors starts with: the ones used with it last, or the usual ones."""
    from .subtitle_cleanup import DEFAULT_FIXES, FIXES

    saved = settings.value("subtitles/cleanup_fixes", None)
    if saved is None:
        return set(DEFAULT_FIXES)
    saved = [saved] if isinstance(saved, str) else list(saved or [])
    return {key for key in saved if key in FIXES}


def cleanup_options(settings):
    """What some cleanup fixes need from Settings: the words spelling leaves alone, and the user's replacements."""
    from .subtitle_cleanup import parse_replacements

    words = settings.value("subtitles/ignored_words", "", type=str)
    return {"ignored_words": {word.strip().lower() for word in words.splitlines() if word.strip()},
            "replacements": parse_replacements(settings.value("subtitles/replacements", "", type=str))}


def ignore_word(settings, word):
    """Add a word to the ones spelling leaves alone."""
    words = [line for line in settings.value("subtitles/ignored_words", "", type=str).splitlines() if line.strip()]
    if word.lower() not in {line.strip().lower() for line in words}:
        settings.setValue("subtitles/ignored_words", "\n".join([*words, word]))


def clean_on_apply(settings):
    return settings.value("subtitles/clean_on_apply", False, type=bool)


def episode_order_kind(settings):
    """The kind of episode order TV files are matched in unless a show has its own, from core.ORDER_KINDS."""
    kind = settings.value("metadata/episode_order", "aired", type=str)
    return kind if kind in ORDER_KINDS else "aired"


def episode_orders(settings):
    """The episode order chosen for each show, as (order, name) by core.order_key(): {"tmdb-1437": ("5b11…", "DVD")}.
    The usual order is ("", "")."""
    settings.beginGroup("episode_orders")
    try:
        return {key: (settings.value(f"{key}/order", "", type=str), settings.value(f"{key}/name", "", type=str))
                for key in settings.childGroups()}
    finally:
        settings.endGroup()


def remember_episode_order(settings, key, order, name=""):
    """Keep the episode order chosen for a show, the usual one included, so the show's files keep using it."""
    settings.setValue(f"episode_orders/{key}/order", order)
    settings.setValue(f"episode_orders/{key}/name", name)


def undo_retention(settings):
    """How long Undo keeps changes: 30 days unless chosen otherwise."""
    kind = settings.value("undo/limit", "days", type=str)
    kind = kind if kind in UNDO_LIMITS else "days"
    return Retention(kind, settings.value(f"undo/{kind}", UNDO_LIMITS[kind], type=int))


def metadata_source(settings):
    return settings.value("metadata/source", "tmdb", type=str)


def match_episodes_by_title(settings):
    return settings.value("metadata/match_episodes", "number", type=str) == "title"


def language_settings(settings):
    """(metadata language, artwork language, country)."""
    return (settings.value("metadata/language", "en", type=str), settings.value("artwork/language", "en", type=str),
            settings.value("metadata/country", "US", type=str))


def source_keys(settings):
    """Keys for each source that can search, preferred source first. TVmaze needs no key and is always included."""
    keys = {}
    for source in [metadata_source(settings), "tmdb", "tvdb", "tvmaze"]:
        if source in keys:
            continue
        key = "" if source == "tvmaze" else keystore.load_key(settings, source)
        if key or source == "tvmaze":
            keys[source] = key
    return keys


def open_settings():
    identify_app()
    return QSettings()
