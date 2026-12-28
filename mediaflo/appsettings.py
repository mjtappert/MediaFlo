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


# How buttons with an icon show their label: always, never (the label becomes the tooltip), or only while the window
# is wide enough for them.
BUTTON_LABELS = ("labels", "icons", "adaptive")
BUTTON_LABELS_SETTING = "appearance/button_labels"


def button_labels(settings):
    """How buttons with an icon show their label, from BUTTON_LABELS: with their labels unless chosen otherwise."""
    mode = settings.value(BUTTON_LABELS_SETTING, "labels", type=str)
    return mode if mode in BUTTON_LABELS else "labels"


PLUGIN_ICONS_SETTING = "plugins/icon_buttons"
# Whether MediaFlo and its plugins show desktop notifications, such as what a look applied; on until turned off.
NOTIFICATIONS_SETTING = "app/notifications"


def notifications(settings):
    """Whether desktop notifications are shown (Settings → General → In the background)."""
    return settings.value(NOTIFICATIONS_SETTING, True, type=bool)


def plugin_icon_buttons(settings, labels=None):
    """Whether the plugin buttons at the top of the main window show just their icons, which fits three before More.
    Always with Icons only; otherwise as chosen in Settings → Plugins, on by default with Adaptive. `labels` is the
    Button labels mode in use, the saved one by default."""
    labels = labels or button_labels(settings)
    if labels == "icons":
        return True
    if settings.contains(PLUGIN_ICONS_SETTING):
        return settings.value(PLUGIN_ICONS_SETTING, False, type=bool)
    return labels == "adaptive"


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
    logo. None unless chosen in Settings → Artwork."""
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


def trash_replaced(settings):
    """Whether files already at the destination that applying replaces go to the trash rather than being deleted for
    good. On unless turned off; Review changes can change it for one apply."""
    return settings.value("output/trash_replaced", True, type=bool)


# What applying writes: tags and artwork into the video, images beside it, an .nfo file beside it, in these
# combinations. "images_nfo" leaves the video itself unchanged, unless an MP4 is made fast start. "embed_nfo" is
# what a setup from before 1.19.6 with .nfo files but no images had, kept as it was.
WRITE_MODES = ("embed", "embed_images", "embed_images_nfo", "images_nfo")
WRITE_MODE_PARTS = {"embed": (True, False, False), "embed_images": (True, True, False), "embed_images_nfo": (True, True, True),
                    "images_nfo": (False, True, True), "embed_nfo": (True, False, True)}


def write_mode(settings):
    """One of WRITE_MODES, or "embed_nfo"; before it was chosen, what the .nfo and sidecar image settings had."""
    mode = settings.value("output/write_mode", "", type=str)
    if mode in WRITE_MODE_PARTS:
        return mode
    images = settings.value("artwork/save_sidecar", False, type=bool)
    nfo = settings.value("output/write_nfo", False, type=bool)
    return {(False, False): "embed", (True, False): "embed_images", (True, True): "embed_images_nfo", (False, True): "embed_nfo"}[images, nfo]


def set_write_mode(settings, mode):
    """Choose what applying writes. Sidecar images become the Artwork tab's default to match; .nfo files follow too."""
    if mode not in WRITE_MODE_PARTS:
        return
    _, images, nfo = WRITE_MODE_PARTS[mode]
    settings.setValue("output/write_mode", mode)
    settings.setValue("output/write_nfo", nfo)
    settings.setValue("artwork/save_sidecar", images)
    if mode != "images_nfo":
        # Removing what is inside the videos only goes with leaving them alone otherwise; it is never carried over.
        settings.setValue("output/strip_embedded", False)


def embeds(settings):
    """Whether applying writes tags and artwork into the video. Off only when images and an .nfo file stand in for them."""
    return WRITE_MODE_PARTS[write_mode(settings)][0]


def strips_embedded(settings):
    """Whether applying also removes the tags and artwork already inside each video: only when the switch is on and
    applying doesn't write tags into the video, which is the one mode ("images_nfo") that leaves the video's own alone."""
    return settings.value("output/strip_embedded", False, type=bool) and not embeds(settings)


def writes_nfo(settings):
    """Whether applying writes an .nfo file beside each video."""
    return WRITE_MODE_PARTS[write_mode(settings)][2]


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


def fold_companions(settings):
    """Whether a subtitle or image listed on its own leaves the list and goes with the video it's matched to the same
    name as. On unless turned off."""
    return settings.value("queue/fold_companions", True, type=bool)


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


BUILT_IN_SOURCES = ("tmdb", "tvdb", "tvmaze")
DISABLED_SOURCES = "metadata/disabled_sources"


def disabled_sources(settings):
    """The built-in sources turned off in Settings → Matching & metadata, which are never searched or shown."""
    saved = settings.value(DISABLED_SOURCES, "", type=str)
    return [source for source in BUILT_IN_SOURCES if source in saved.split(",")]


def enabled_sources(settings):
    """The built-in sources left on, then the plugin sources on offer."""
    from . import plugin_metadata

    disabled = disabled_sources(settings)
    return [*(source for source in BUILT_IN_SOURCES if source not in disabled), *(found.identifier for found in plugin_metadata.sources())]


def metadata_source(settings):
    """The preferred metadata source. One turned off, or a plugin's no longer offered, gives way to the first source
    still on, or TMDB when there is none."""
    source = settings.value("metadata/source", "tmdb", type=str)
    enabled = enabled_sources(settings)
    return source if source in enabled else (enabled[0] if enabled else "tmdb")


def tvmaze_stills(settings, languages):
    """The TVmaze client that adds episode stills for shows from other sources, or None when TVmaze is turned off."""
    from .providers import make_client

    return None if "tvmaze" in disabled_sources(settings) else make_client("tvmaze", "", *languages)


def match_episodes_by_title(settings):
    return settings.value("metadata/match_episodes", "number", type=str) == "title"


def language_settings(settings):
    """(metadata language, artwork language, country)."""
    return (settings.value("metadata/language", "en", type=str), settings.value("artwork/language", "en", type=str),
            settings.value("metadata/country", "US", type=str))


def source_keys(settings):
    """Keys for each source that can search, preferred source first. TVmaze and plugin sources need no key and are
    always included."""
    from . import plugin_metadata
    from .providers import needs_key

    plugin_metadata.sync(settings)
    keys = {}
    for source in [metadata_source(settings), *enabled_sources(settings)]:
        if source not in enabled_sources(settings):
            continue
        if source in keys:
            continue
        key = keystore.load_key(settings, source) if needs_key(source) else ""
        if key or not needs_key(source):
            keys[source] = key
    return keys


def open_settings():
    identify_app()
    return QSettings()
