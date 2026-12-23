"""Artwork for media servers beside a show's or movie's files: posters, and the extra kinds Plex, Jellyfin, and Kodi
read, such as a clear logo, a background, a banner, or square art.

Names follow what the server chosen in Settings → Artwork reads from local files (NAMING), and can be changed there. In
a show's folder, or a movie's own folder, the plain names are used, such as clearlogo.png, fanart.jpg, banner.jpg,
squareArt.jpg, and landscape.jpg. A movie that shares its folder with
other movies gets its file name in front instead, as in Dune (2021)-fanart.jpg, which Plex and Jellyfin both read; square
art, which only Plex reads and only by its plain name, is then left out. Existing files are kept unless one was chosen.

The images come from the source the file was matched with: TMDB has backgrounds and logos, TheTVDB has backgrounds,
logos, banners, and square icons, and TVmaze has show backgrounds and banners. With no square art to be had, one is cut
from the middle of the background.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from .core import folder_season, rank_artwork_options, template_fields
from .i18n import tr
from .posters import best_poster, existing_posters, poster_options, show_folder, write_poster


@dataclass(frozen=True)
class ArtKind:
    key: str
    stem: str
    servers: str
    # TheTVDB's artwork type for shows and for movies; None when it has none.
    tvdb: tuple = (None, None)

    @property
    def name(self):
        return {"background": tr("Background"), "logo": tr("Clear logo"), "banner": tr("Banner"), "square": tr("Square art"),
                "landscape": tr("Landscape")}[self.key]

    @property
    def purpose(self):
        return {"background": tr("Behind a show's or movie's details, and in slideshows"),
                "logo": tr("The title as a picture, over the background on details screens"),
                "banner": tr("A wide strip, for browsing in banner view"),
                "square": tr("Behind details in the Plex phone and tablet apps"),
                "landscape": tr("A wide picture with the title, for browsing in thumb view")}[self.key]


ART_KINDS = (
    ArtKind("background", "fanart", "Plex, Jellyfin, Kodi", (3, 15)),
    ArtKind("logo", "clearlogo", "Plex, Jellyfin, Kodi", (23, 25)),
    ArtKind("banner", "banner", "Plex, Jellyfin, Kodi", (1, 16)),
    ArtKind("square", "squareArt", "Plex", (5, 18)),
    ArtKind("landscape", "landscape", "Jellyfin, Kodi"),
)
ART = {kind.key: kind for kind in ART_KINDS}
POSTER_KEYS = ("show", "season")

# File names, without the extension, for each media server. A / puts the file in a folder of the show, such as its
# season folder; {season}, {season:02d}, and {season_folder} are filled in for each episode.
_SAME = {"background": "fanart", "logo": "clearlogo", "banner": "banner", "square": "squareArt", "landscape": "landscape"}
NAMING = {
    "plex": {"show": "poster", "season": "{season_folder}/Season{season:02d}", **_SAME},
    "jellyfin": {"show": "poster", "season": "{season_folder}/poster", **_SAME},
    "kodi": {"show": "poster", "season": "season{season:02d}-poster", **_SAME},
    "mediaflo": {"show": "Poster", "season": "{season_folder}/Season {season:02d}", **_SAME, "logo": "clearLogo"},
}
DEFAULT_NAMING = "plex"
NAME_FIELDS = ("season", "season_folder")


def naming_title(standard):
    return {"plex": "Plex", "jellyfin": "Jellyfin", "kodi": "Kodi", "mediaflo": "MediaFlo", "custom": tr("Custom")}[standard]


def name_template_error(template):
    """Why an artwork file name cannot be used, or "" when it can."""
    if not template.strip():
        return tr("Enter a file name.")
    try:
        # The name as it comes out, since {season:02d} has a : of its own.
        filled = template.format(season=1, season_folder="Season 01")
    except (KeyError, IndexError, ValueError):
        return tr("Artwork names can use only {season} and {season_folder}.")
    if re.search(r'[<>:"\\|?*\x00-\x1f]', filled) or filled.startswith("/") or ".." in filled.split("/"):
        return tr('Artwork names cannot start with / or contain .. or any of these characters: < > : " \\ | ? *')
    return ""


def art_options(client, media, identifier, key):
    """Images of the kind `key` for a show ("tv") or movie from the client's source, best first, each a dict with
    file_path, width, height, iso_639_1, and source."""
    kind = ART[key]
    options = []
    if client.source not in ("tmdb", "tvdb", "tvmaze"):
        options = client.art_options(media, identifier, key)
    elif client.source == "tmdb":
        images = client.get(f"{'tv' if media == 'tv' else 'movie'}/{identifier}/images", language=None)
        if key == "background":
            # Without words on it, so it works behind any title.
            options = [option for option in images.get("backdrops", []) if not option.get("iso_639_1")]
        elif key == "landscape":
            # With the title on it, as landscape pictures are.
            options = [option for option in images.get("backdrops", []) if option.get("iso_639_1")]
        elif key == "logo":
            # TMDB also has SVG logos, which media servers do not read.
            options = [option for option in images.get("logos", []) if str(option.get("file_path", "")).lower().endswith(".png")]
    elif client.source == "tvdb":
        art_type = kind.tvdb[0 if media == "tv" else 1]
        if art_type is not None:
            record = client.get(f"{'series' if media == 'tv' else 'movies'}/{identifier}/extended") or {}
            options = [{"file_path": art.get("image"), "width": art.get("width"), "height": art.get("height"),
                        "iso_639_1": (art.get("language") or "")[:2] or None}
                       for art in record.get("artworks") or [] if art.get("type") == art_type]
    elif client.source == "tvmaze" and media == "tv" and key in ("background", "banner"):
        for image in client.get(f"shows/{identifier}/images") or []:
            original = ((image.get("resolutions") or {}).get("original") or {})
            if image.get("type") == key and original.get("url"):
                options.append({"file_path": original["url"], "width": original.get("width"), "height": original.get("height"),
                                "iso_639_1": None})
    options = [{**option, "source": client.source} for option in options if option.get("file_path")]
    return rank_artwork_options(options, preferred_language=client.artwork_language) if key in ("logo", "landscape") else \
        sorted(options, key=lambda option: -(option.get("width") or 0) * (option.get("height") or 0))


def text_profile(image, along_rows=True):
    """How much each row (or column) of `image` looks like printed words: the share of sharp changes from light to dark
    along it, which titles and credit blocks are full of and faces and scenery are not. Read from a small grey copy."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    small = image.scaled(120, 120, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_Grayscale8)
    width, height, stride = small.width(), small.height(), small.bytesPerLine()
    pixels = bytes(small.constBits())[:stride * height]
    sharp = [[abs(pixels[y * stride + x] - pixels[y * stride + x + 1]) > 48 for x in range(width - 1)] for y in range(height)]
    if along_rows:
        return [sum(row) / max(width - 1, 1) for row in sharp]
    return [sum(sharp[y][x] for y in range(height)) / max(height, 1) for x in range(width - 1)]


def auto_square(image):
    """(x, y, side) of the square to cut from `image`: as large as it can be, slid to where there are the fewest words,
    and, between places alike, a little above the middle, where faces usually are."""
    width, height = image.width(), image.height()
    side = min(width, height)
    if width == height:
        return 0, 0, side
    tall = height > width
    profile = text_profile(image, along_rows=tall)
    count = len(profile)
    window = max(1, round(count * side / (height if tall else width)))
    centre = 0.42 if tall else 0.5
    best, best_cost = 0, None
    for start in range(count - window + 1):
        cost = sum(profile[start:start + window]) + 0.15 * window * abs((start + window / 2) / count - centre)
        if best_cost is None or cost < best_cost:
            best, best_cost = start, cost
    offset = min(round(best / count * (height if tall else width)), (height if tall else width) - side)
    return (0, offset, side) if tall else (offset, 0, side)


def square_from(data, crop=None):
    """A square from an image as JPEG bytes, or None when it cannot be read. `crop` is (left, top, side) as shares of the
    image's width, height, and shorter side; without it, auto_square chooses one."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    image = QImage.fromData(data)
    if image.isNull():
        return None
    if crop is None:
        x, y, side = auto_square(image)
    else:
        side = max(1, round(crop[2] * min(image.width(), image.height())))
        x = min(max(0, round(crop[0] * image.width())), image.width() - side)
        y = min(max(0, round(crop[1] * image.height())), image.height() - side)
    square = image.copy(x, y, side, side)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    square.save(buffer, "JPEG", 92)
    return bytes(buffer.data())


def square_source(client, media, identifier, item=None, choices=None, preview=False):
    """The poster square art is cut from, as bytes: the show poster chosen in the Artwork tab, or a movie's cover art,
    or else the source's best poster, one without words on it when there is one. None when there is no poster. With
    `preview`, a small copy is enough."""
    choices = choices or {}
    if media == "tv":
        chosen = choices.get((client.source, identifier, None))
        if chosen:
            return chosen[0]
        options = poster_options(client, identifier, None)
    else:
        if item is not None and item.artwork:
            return item.artwork
        try:
            options = [{**option, "source": client.source} for option in client.artwork_options("movie", identifier) if option.get("file_path")]
        except (AttributeError, NotImplementedError):
            options = []
    if not options:
        return None
    textless = [option for option in options if not option.get("iso_639_1")]
    path = rank_artwork_options(textless or options, preferred_language=client.artwork_language)[0]["file_path"]
    if preview:
        return client.thumbnail(path, "w342")
    data, _ = client.artwork(path)
    return data


def best_art(client, media, identifier, key, item=None, choices=None):
    """The best image of the kind `key` as (bytes, image type), or (None, "") when there is none. Square art is cut
    from the poster, avoiding its words where it can, or else is the source's square art, or a square from the
    background."""
    if key == "square":
        poster = square_source(client, media, identifier, item, choices)
        square = square_from(poster) if poster else None
        if square:
            return square, "jpeg"
    options = art_options(client, media, identifier, key)
    if options:
        return client.artwork(options[0]["file_path"])
    if key == "square":
        data, _ = best_art(client, media, identifier, "background")
        square = square_from(data) if data else None
        if square:
            return square, "jpeg"
    return None, ""


def movie_own_folder(target, layout=None):
    """Whether a movie saved at `target` has a folder of its own: its movie folder template ends in a folder named after
    its title, or the folder is named like the file."""
    steps = [step for step in re.split(r"[/\\]", layout.movie if layout else "") if step.strip()]
    if steps and "title" in template_fields(steps[-1]):
        return True
    return target.parent.name.casefold() == target.stem.casefold()


def art_place(item, layout, key, names=None, season=None):
    """(folder, stem) where `item`'s artwork of the kind `key` goes once applied, named as `names` says, or None when
    it has no safe place. Show posters and the others go in the show folder, season posters where their name puts
    them, and a movie's poster in its folder or beside its file."""
    names = names or NAMING[DEFAULT_NAMING]
    target = Path(item.path)
    if item.kind == "tv":
        show = show_folder(target, layout)
        if show is None:
            return None
        number = (item.season or 0) if season is None else season
        season_folder = f"Season {number:02d}"
        if key == "season":
            current_folder = target.parent
            if current_folder.parent == show and folder_season(current_folder.name) == number:
                season_folder = current_folder.name
            else:
                try:
                    existing = next((path.name for path in show.iterdir()
                                     if path.is_dir() and folder_season(path.name) == number), None)
                    season_folder = existing or season_folder
                except OSError:
                    pass
        parts = [part for part in names[key].format(season=number, season_folder=season_folder).split("/") if part.strip()]
        return show.joinpath(*parts[:-1]), parts[-1]
    if key == "season":
        return None
    if key == "movie_poster":
        stem = names["show"].format(season=0, season_folder="").split("/")[-1]
        return (target.parent, stem) if movie_own_folder(target, layout) else (target.parent, f"{target.stem}-{stem}")
    if key in POSTER_KEYS:
        return None
    stem = names[key].format(season=0, season_folder="").split("/")[-1]
    if movie_own_folder(target, layout):
        return target.parent, stem
    # Square art is read only by its plain name, in a folder of the movie's own.
    return None if key == "square" else (target.parent, f"{target.stem}-{stem}")


def art_jobs(items, layout, keys, names=None):
    """The artwork applied files need: (folder, stem, choice key, media, art key, item to credit for undo), once for
    each show folder, season, or movie, however many of its files were applied."""
    jobs, seen = [], set()
    for item in items:
        if item.tmdb_id is None or item.kind not in ("tv", "movie"):
            continue
        for key in keys:
            place = art_place(item, layout, key, names)
            if place is None or (str(place[0]), place[1].casefold()) in seen:
                continue
            seen.add((str(place[0]), place[1].casefold()))
            jobs.append((*place, art_choice_key(item, key), item.kind, key, item))
    return jobs


def art_choice_key(item, key):
    """How a chosen image is remembered: the same show or movie, from the same source, and the same kind; posters as
    (source, show, season), None for the show's own."""
    if key == "show":
        return (item.match_source, item.tmdb_id, None)
    if key == "season":
        return (item.match_source, item.tmdb_id, item.season)
    return (item.match_source, item.tmdb_id, item.kind, key)


def kind_name(key):
    return tr("Poster") if key == "show" else tr("Season poster") if key == "season" else ART[key].name


def fetch_previews(client, media, identifier, season, keys):
    """The best image of each kind in `keys` ("show" and "season" for posters) as {key: (file path, thumbnail bytes)},
    or (None, None) for a kind the source has none of. Square art is previewed as the square cut from the source's best
    poster. Each endpoint is asked once, however many kinds use it."""
    answers, get = {}, client.get

    def remembered(endpoint, **params):
        if endpoint not in answers:
            answers[endpoint] = get(endpoint, **params)
        return answers[endpoint]

    client.get = remembered
    previews = {}
    try:
        for key in keys:
            if key in ("show", "season"):
                options = rank_artwork_options(poster_options(client, identifier, None if key == "show" else season),
                                               preferred_language=client.artwork_language)
            elif key == "square":
                poster = square_source(client, media, identifier, preview=True)
                square = square_from(poster) if poster else None
                previews[key] = ("poster", square) if square else (None, None)
                continue
            else:
                options = art_options(client, media, identifier, key)
            if not options:
                previews[key] = (None, None)
                continue
            path = options[0]["file_path"]
            try:
                previews[key] = (path, client.thumbnail(path, "w342"))
            except Exception:
                previews[key] = (path, None)
    finally:
        client.get = get
    return previews


def planned_artwork(item, layout, posters=(), kinds=(), choices=None, unavailable=(), names=None):
    """The artwork applying `item` will save, as [(kind name, file name, replaces a file already there)], given the
    target it will have: the posters ("show", "season") and the kinds chosen, leaving out ones already there unless one
    was picked, and ones whose choice key `unavailable` holds because the source has none."""
    choices = choices or {}
    planned = []
    if item.tmdb_id is None or item.kind not in ("tv", "movie"):
        return planned
    for key in tuple(posters) + tuple(kinds):
        place = art_place(item, layout, key, names)
        if place is None:
            continue
        choice_key = art_choice_key(item, key)
        existing = existing_posters(*place)
        if (choices.get(choice_key) or not existing) and choice_key not in unavailable:
            name = existing[0].name if existing else f"{place[1]}.{'png' if key == 'logo' else 'jpg'}"
            planned.append((kind_name(key), name, bool(existing)))
    return planned


def write_server_artwork(applied, layout, source_keys, languages, choices, posters=POSTER_KEYS, kinds=(), names=None):
    """Write the posters ("show", "season") and the other artwork chosen in Settings for files just applied, once for each show, season,
    or movie, named as `names` says, and record what was created and replaced in the undo log of the first file that
    needed it. `choices` holds images picked in the Artwork tab. Returns {id(item): warnings}."""
    from .providers import make_client

    warnings, clients = {}, {}

    def client_for(source):
        if source not in clients:
            clients[source] = make_client(source, source_keys[source], *languages)
        return clients[source]

    for folder, stem, choice_key, media, key, item in art_jobs(applied, layout, tuple(posters) + tuple(kinds), names):
        choice, source, identifier = choices.get(choice_key), choice_key[0], choice_key[1]
        if source not in source_keys and not choice:
            continue
        try:
            if choice:
                data, image_type = choice[0], choice[1]
            elif existing_posters(folder, stem):
                # Already there: kept, and nothing is downloaded.
                continue
            elif key in POSTER_KEYS:
                data, image_type = best_poster(client_for(source), identifier, None if key == "show" else item.season)
            else:
                data, image_type = best_art(client_for(source), media, identifier, key, item, choices)
            if not data:
                continue
            created, replaced = write_poster(folder, stem, data, image_type, bool(choice))
            item.undo_log.setdefault("created", []).extend(created)
            item.undo_log.setdefault("replaced", []).extend(replaced)
        except Exception as error:
            warnings.setdefault(id(item), []).append(tr("The {v0} could not be saved: {v1}").format(v0=kind_name(key).lower(), v1=error))
    return warnings
