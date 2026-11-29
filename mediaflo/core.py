from __future__ import annotations

import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import requests


SUPPORTED = {".mp4", ".m4v"}
FIELDS = {
    "title": ("Title", "\xa9nam"),
    "date": ("Release date", "\xa9day"),
    "description": ("Description", "ldes"),
    "genre": ("Genres", "\xa9gen"),
    "series": ("Series", "tvsh"),
    "season": ("Season", "tvsn"),
    "episode": ("Episode", "tves"),
    "episode_id": ("Episode ID", "tven"),
    "network": ("Network", "tvnn"),
    "album": ("Album", "\xa9alb"),
    "artist": ("Artist", "\xa9ART"),
    "comment": ("Comment", "\xa9cmt"),
}
NUMERIC_FIELDS = {"season", "episode"}
EPISODE_PATTERN = re.compile(r"(?i)s(\d{1,3})[\s._-]*e(\d{1,4})(?!\d)")
SEASON_FOLDER_PATTERN = re.compile(r"(?i)(?:season[ ._-]*|s)(\d{1,3})")
EPISODE_ONLY_PATTERN = re.compile(r"(?i)^e(?:pisode)?[ ._-]*(\d{1,4})(?!\d)")
YEAR_PATTERN = re.compile(r"(?:^|\s)[\[(]?(19\d{2}|20\d{2})[\])]?(?:\s|$)")


@dataclass
class Item:
    path: Path
    kind: str = "movie"
    query: str = ""
    season: int = 0
    episode: int = 0
    filename: str = ""
    values: dict = field(default_factory=dict)
    existing: dict = field(default_factory=dict)
    locks: set = field(default_factory=set)
    artwork: bytes | None = None
    artwork_type: str = ""
    existing_artwork: bool = False
    existing_artwork_data: bytes | None = None
    lock_artwork: bool = False
    remove_artwork: bool = False
    keep_artwork: bool = False
    artwork_source: str = ""
    tmdb_id: int | None = None
    selected: bool = True
    matched: bool = False
    match_signature: tuple | None = None
    status: str = "Needs a match"


@dataclass(frozen=True)
class SubtitleOptions:
    default_language: str = ""
    rename_standard: bool = True
    rename_captions: bool = True


@dataclass(frozen=True)
class SubtitleEntry:
    path: Path
    destination: Path | None
    message: str = ""
    blocking: bool = False
    ambiguous: bool = False


def subtitle_language(value):
    value = value.strip().lower()
    aliases = {"english": "en", "eng": "en", "french": "fr", "fra": "fr", "fre": "fr"}
    value = aliases.get(value, value)
    if value in {"cc", "sdh"} or not re.fullmatch(r"[a-z]{2,3}", value):
        return ""
    return value


def normalized_name(value):
    return " ".join(re.findall(r"[^\W_]+", (value or "").casefold(), flags=re.UNICODE))


def episode_title_parts(stem):
    parts = re.split(r"\s+-\s+", stem, maxsplit=1)
    if len(parts) != 2 or not all(part.strip() for part in parts):
        return None
    return tuple(part.strip() for part in parts)


def series_folder(path):
    folder = path.parent
    season_match = SEASON_FOLDER_PATTERN.fullmatch(folder.name)
    if season_match:
        folder = folder.parent
    name = folder.name
    if not name or name.casefold() in {"movies", "movie", "tv", "shows", "series", "videos", "downloads", "media"}:
        name = ""
    return name, int(season_match.group(1)) if season_match else None


def episode_after_series(stem, series):
    words = list(re.finditer(r"[^\W_]+", stem, flags=re.UNICODE))
    series_words = normalized_name(series).split()
    if series_words and [word.group().casefold() for word in words[:len(series_words)]] == series_words:
        return stem[words[len(series_words) - 1].end():].strip(" ._-")
    return stem


def guess(path: Path) -> Item:
    stem = path.stem
    match = EPISODE_PATTERN.search(stem)
    folder, folder_season = series_folder(path)
    episode_only = EPISODE_ONLY_PATTERN.match(stem) if not match and folder_season is not None else None
    prefix = stem[:match.start()] if match else stem
    prefix = re.sub(r"[._]+", " ", prefix)
    prefix = YEAR_PATTERN.sub(" ", prefix)
    query = re.sub(r"\s+", " ", prefix).strip(" -")
    if match or episode_only:
        if not match or not query:
            query = folder
        return Item(path=path, kind="tv", query=query,
                    season=int(match.group(1)) if match else folder_season,
                    episode=int(match.group(2)) if match else int(episode_only.group(1)), filename=path.name)
    return Item(path=path, query=query, filename=path.name)


def collect(paths):
    found = []
    seen = set()
    for path in map(Path, paths):
        candidates = sorted(path.iterdir()) if path.is_dir() else [path]
        for candidate in candidates:
            if candidate.is_file() and candidate.suffix.lower() in SUPPORTED:
                key = os.path.normcase(os.path.abspath(candidate))
                if key not in seen:
                    seen.add(key)
                    found.append(candidate)
    return found


def read_existing(item):
    from mutagen.mp4 import MP4

    tags = MP4(item.path).tags or {}
    for name, (_, atom) in FIELDS.items():
        value = tags.get(atom)
        if value:
            item.existing[name] = str(value[0])
    covers = tags.get("covr") or []
    item.existing_artwork = bool(covers)
    item.existing_artwork_data = bytes(covers[0]) if covers else None


def safe_component(value):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    if not value:
        raise ValueError("The proposed filename is empty.")
    if re.match(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", value):
        value = "_" + value
    return value


def proposed_filename(item):
    title = item.values.get("title", "").strip()
    if item.kind == "tv":
        series = item.values.get("series", "").strip()
        if not title or not series:
            raise ValueError("A series and episode title are required.")
        name = f"{series} - S{item.season:02d}E{item.episode:02d} - {title}"
    else:
        date = item.values.get("date", "")
        year = re.match(r"^\d{4}", date)
        if not title or not year:
            raise ValueError("A movie title and release year are required.")
        name = f"{title} ({year.group()})"
    return safe_component(name) + item.path.suffix


def rank_artwork_options(options, preferred_path=None):
    def rank(option):
        width, height = option.get("width"), option.get("height")
        area = width * height if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0 else 0
        return area, option.get("file_path") == preferred_path

    return sorted((option for option in options if option.get("file_path")), key=rank, reverse=True)


class TMDB:
    def __init__(self, key):
        self.key = key.strip()
        if not self.key:
            raise ValueError("Enter your TMDB API key in Settings first.")
        self.session = requests.Session()
        self.episode_search_cache = {}
        self.episode_series_cache = {}
        self.episode_season_cache = {}

    def get(self, endpoint, **params):
        response = self.session.get("https://api.themoviedb.org/3/" + endpoint,
                                    params={"api_key": self.key, **params}, timeout=20)
        response.raise_for_status()
        return response.json()

    def search(self, kind, query):
        if not query.strip():
            raise ValueError("Enter a search term.")
        return self.get(f"search/{kind}", query=query.strip()).get("results", [])

    def episode_by_title(self, item, include_folder=False):
        guessed = guess(item.path)
        if item.kind != "movie" or item.query != guessed.query or guessed.kind != "movie":
            return None
        parts = episode_title_parts(item.path.stem)
        folder, folder_season = series_folder(item.path)
        if include_folder:
            episode_name = episode_after_series(item.path.stem, folder) if folder else ""
            if not episode_name or normalized_name(episode_name) == normalized_name(folder):
                return None
            candidates = [(folder, episode_name)]
        elif not parts and item.path.is_file():
            hints = {}
            for path in item.path.parent.iterdir():
                if path.suffix.lower() != ".srt" or not path.is_file():
                    continue
                stem, _, _ = subtitle_parts(path, item)
                subtitle_parts_by_title = episode_title_parts(stem)
                if subtitle_parts_by_title and normalized_name(subtitle_parts_by_title[1]) == normalized_name(item.path.stem):
                    hints[normalized_name(subtitle_parts_by_title[0])] = subtitle_parts_by_title
            if len(hints) > 1:
                raise ValueError("Subtitles suggest more than one series; select the series and episode manually.")
            parts = next(iter(hints.values()), None)
        if not include_folder:
            candidates = [parts] if parts else []
            if not candidates and not YEAR_PATTERN.search(re.sub(r"[._]+", " ", item.path.stem)):
                words = list(re.finditer(r"[^\W_]+", item.path.stem, flags=re.UNICODE))
                for index in range(min(len(words) - 1, 5), 0, -1):
                    series_name = item.path.stem[:words[index - 1].end()].strip(" ._-")
                    episode_name = item.path.stem[words[index].start():].strip(" ._-")
                    candidates.append((re.sub(r"[._]+", " ", series_name), episode_name))
        matches = []
        for series_name, episode_name in candidates:
            season_hint = folder_season if normalized_name(series_name) == normalized_name(folder) else None
            matches.extend((series_name, *match) for match in self.episodes_named(series_name, episode_name, season_hint))
        if len(matches) > 1:
            raise ValueError("More than one episode has this title; select the season and episode manually.")
        return matches[0] if matches else None

    def episodes_named(self, series_name, episode_name, season_hint=None):
        search_key = normalized_name(series_name)
        if search_key not in self.episode_search_cache:
            self.episode_search_cache[search_key] = self.search("tv", series_name)
        results = self.episode_search_cache[search_key]
        series_results = [result for result in results if normalized_name(result.get("name", "")) == normalized_name(series_name)
                          or normalized_name(result.get("original_name", "")) == normalized_name(series_name)]
        if len(series_results) > 5:
            raise ValueError("Too many series match this title; select a series and episode manually.")
        matches = []
        for result in series_results:
            identifier = result["id"]
            if identifier not in self.episode_series_cache:
                self.episode_series_cache[identifier] = self.get(f"tv/{identifier}")
            series = self.episode_series_cache[identifier]
            seasons = series.get("seasons", [])
            if len(seasons) > 30:
                raise ValueError("Too many seasons to identify an episode by title; select it manually.")
            for season in seasons:
                number = season.get("season_number")
                if not isinstance(number, int) or not 0 <= number <= 999:
                    continue
                if season_hint is not None and number != season_hint:
                    continue
                season_key = (identifier, number)
                if season_key not in self.episode_season_cache:
                    self.episode_season_cache[season_key] = self.get(f"tv/{identifier}/season/{number}")
                details = self.episode_season_cache[season_key]
                for episode in details.get("episodes", []):
                    episode_number = episode.get("episode_number")
                    if (isinstance(episode_number, int) and 0 < episode_number <= 9999
                            and normalized_name(episode.get("name", "")) == normalized_name(episode_name)):
                        matches.append((result, number, episode_number))
        return matches

    def details(self, item, result):
        identifier = result["id"]
        if item.kind == "movie":
            data = self.get(f"movie/{identifier}")
            values = {"title": data.get("title"), "date": data.get("release_date"),
                      "description": data.get("overview"),
                      "genre": ", ".join(genre["name"] for genre in data.get("genres", []))}
            image = data.get("poster_path")
        else:
            series = self.get(f"tv/{identifier}")
            data = self.get(f"tv/{identifier}/season/{item.season}/episode/{item.episode}")
            values = {"title": data.get("name"), "date": data.get("air_date"),
                      "description": data.get("overview"), "series": series.get("name"),
                      "series_year": (series.get("first_air_date") or result.get("first_air_date") or "")[:4],
                      "season": str(item.season), "episode": str(item.episode),
                      "episode_id": f"S{item.season:02d}E{item.episode:02d}",
                      "genre": ", ".join(genre["name"] for genre in series.get("genres", [])),
                      "network": ", ".join(network["name"] for network in series.get("networks", []))}
            image = data.get("still_path")
        return {key: value for key, value in values.items() if value}, image

    def artwork(self, image):
        if not image:
            return None, ""
        response = self.session.get("https://image.tmdb.org/t/p/original" + image, timeout=30, stream=True)
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 20 * 1024 * 1024:
                raise ValueError("Artwork exceeds the 20 MB limit.")
        if data.startswith(b"\xff\xd8\xff"):
            return bytes(data), "jpeg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return bytes(data), "png"
        raise ValueError("The downloaded artwork is not a JPEG or PNG image.")

    def artwork_options(self, kind, identifier, season=0, episode=0):
        if kind == "movie":
            return self.get(f"movie/{identifier}/images").get("posters", [])
        return self.get(f"tv/{identifier}/season/{season}/episode/{episode}/images").get("stills", [])

    def best_artwork(self, item, identifier, preferred_path=None):
        options = rank_artwork_options(self.artwork_options(item.kind, identifier, item.season, item.episode), preferred_path)
        return self.artwork(options[0]["file_path"] if options else preferred_path)


def episode_identity(item):
    match = EPISODE_PATTERN.search(item.path.stem)
    parts = episode_title_parts(item.path.stem)
    series = item.values.get("series", "") if item.matched else ""
    title = item.values.get("title", "") if item.matched and item.kind == "tv" else ""
    if not series:
        series = (item.path.stem[:match.start()].strip(" ._-") if match else parts[0] if parts else "")
        if not series and item.kind == "tv":
            series = item.query
    if not title and match:
        trailing_title = re.match(r"\s+-\s+(.+)", item.path.stem[match.end():])
        title = trailing_title.group(1) if trailing_title else ""
    if not title and parts and not match:
        title = parts[1]
    number = (item.season, item.episode) if item.kind == "tv" and item.episode > 0 else None
    return normalized_name(series), normalized_name(title), number


def subtitle_parts(candidate, item):
    video_stem = item.path.stem
    if candidate.name[:len(video_stem)].casefold() == video_stem.casefold():
        suffix = candidate.name[len(video_stem):]
        if suffix.startswith(".") and suffix.lower().endswith(".srt"):
            return video_stem, suffix[:-4].strip("."), True
    stem = candidate.stem
    parts = stem.split(".")
    qualifiers = []
    while len(parts) > 1 and (parts[-1].casefold() in {"cc", "sdh"} or subtitle_language(parts[-1])):
        qualifiers.insert(0, parts.pop())
    return ".".join(parts), ".".join(qualifiers), False


def subtitle_match_score(candidate, item):
    stem, _, exact = subtitle_parts(candidate, item)
    if exact:
        return 100
    if normalized_name(stem) == normalized_name(item.path.stem):
        return 90
    subtitle = guess(Path(stem + ".mp4"))
    series, title, number = episode_identity(item)
    subtitle_series, subtitle_title, subtitle_number = episode_identity(subtitle)
    if not series or series != subtitle_series:
        return 0
    if number and subtitle_number:
        return 80 if number == subtitle_number else 0
    if title and subtitle_title and title == subtitle_title:
        return 80
    return 0


def subtitle_may_match_episode(candidate, item):
    stem, _, _ = subtitle_parts(candidate, item)
    subtitle_series, subtitle_title, subtitle_number = episode_identity(guess(Path(stem + ".mp4")))
    series, title, number = episode_identity(item)
    if not series or series != subtitle_series or not (subtitle_title or subtitle_number) or not (title or number):
        return False
    if number and subtitle_number and number != subtitle_number:
        return False
    if title and subtitle_title and title != subtitle_title:
        return False
    return True


def subtitle_entries(item, filename=None, options=None, peers=None):
    options = options or SubtitleOptions()
    filename = item.filename if filename is None else filename
    if not filename or Path(filename).name != filename or filename in {".", ".."}:
        return []
    target_stem = Path(filename).stem
    entries = []
    candidates = sorted(item.path.parent.iterdir())
    videos = {os.path.normcase(os.path.abspath(video.path)): video for video in (peers or [])
              if video.path.parent == item.path.parent}
    videos[os.path.normcase(os.path.abspath(item.path))] = item
    for path in candidates:
        if path.suffix.lower() in SUPPORTED and path.is_file():
            videos.setdefault(os.path.normcase(os.path.abspath(path)), guess(path))
    for candidate in candidates:
        if candidate.suffix.lower() != ".srt":
            continue
        if not (candidate.is_file() or candidate.is_symlink()):
            continue
        score = subtitle_match_score(candidate, item)
        if not score:
            continue
        other_videos = [video for video in videos.values() if video is not item]
        other_scores = [subtitle_match_score(candidate, video) for video in other_videos]
        if any(other_score > score for other_score in other_scores):
            continue
        _, qualifiers, _ = subtitle_parts(candidate, item)
        tokens = [token.lower() for token in re.split(r"[.\s_-]+", qualifiers) if token]
        captions = any(token in {"cc", "sdh"} for token in tokens)
        if (captions and not options.rename_captions) or (not captions and not options.rename_standard):
            entries.append(SubtitleEntry(candidate, None, "Skipped by subtitle settings"))
            continue
        if score in other_scores or (score == 80 and any(subtitle_may_match_episode(candidate, video) for video in other_videos)):
            entries.append(SubtitleEntry(candidate, None, "Ambiguous: may match more than one video; match the other videos or rename or move the subtitle", True, True))
            continue
        language_tokens = [token for token in tokens if token not in {"cc", "sdh"}]
        if len(language_tokens) > 1:
            entries.append(SubtitleEntry(candidate, None, "Cannot identify a single language", True))
            continue
        language = subtitle_language(language_tokens[0]) if language_tokens else subtitle_language(options.default_language)
        if not language:
            message = "Unrecognized language" if language_tokens else "Missing language; set a default in Subtitle settings"
            entries.append(SubtitleEntry(candidate, None, message, True))
            continue
        new_suffix = f".{language}{'.cc' if captions else ''}.srt"
        entries.append(SubtitleEntry(candidate, candidate.with_name(target_stem + new_suffix),
                                     "Matched by filename or episode" if score < 100 else ""))
    return entries


def subtitle_plan(item, filename=None, options=None, peers=None):
    entries = subtitle_entries(item, filename, options, peers)
    errors = [f"{entry.path.name}: {entry.message}" for entry in entries if entry.blocking]
    if errors:
        raise ValueError("Cannot rename subtitles: " + "; ".join(errors))
    return [(entry.path, entry.destination) for entry in entries if entry.destination is not None]


def output_path(item, destination=None, organize_tv=False):
    folder = Path(destination) if destination else item.path.parent
    if organize_tv and item.kind == "tv":
        series = safe_component(item.values.get("series", ""))
        year = item.values.get("series_year", "")
        if re.fullmatch(r"(?:19|20)\d{2}", year):
            series += f" ({year})"
        folder = folder / series / f"Season {item.season:02d}"
    return folder / item.filename


def artwork_sidecar_path(item, destination=None, organize_tv=False):
    if not item.artwork or item.remove_artwork or item.lock_artwork or not item.filename or Path(item.filename).name != item.filename:
        return None
    target = output_path(item, destination, organize_tv)
    return target.with_suffix(".jpg" if item.artwork_type == "jpeg" else ".png")


def apply_item(item, sidecar=False, subtitles=True, subtitle_options=None, peers=None, destination=None, organize_tv=False):
    from mutagen.mp4 import MP4, MP4Cover

    source = item.path
    if not item.matched:
        raise ValueError("Match and review this file before applying changes.")
    if item.match_signature != (item.kind, item.query, item.season, item.episode):
        raise ValueError("Search again after changing the title, type, season, or episode.")
    if not item.filename or Path(item.filename).name != item.filename or item.filename in {".", ".."}:
        raise ValueError("Enter a filename without a directory path.")
    if item.filename != safe_component(Path(item.filename).stem) + source.suffix:
        raise ValueError("The filename contains unsupported characters or has a different extension.")
    if destination and not Path(destination).is_dir():
        raise ValueError(f"Save location is not an existing folder: {destination}")
    target = output_path(item, destination, organize_tv)
    same = target == source
    if not same and (target.exists() or target.is_symlink()):
        raise FileExistsError(f"Destination already exists: {target.name}")
    sidecar_path = artwork_sidecar_path(item, destination, organize_tv) if sidecar else None
    if sidecar_path and (sidecar_path.is_symlink() or (sidecar_path.exists() and not sidecar_path.is_file())):
        raise ValueError(f"Artwork sidecar is not a regular file: {sidecar_path.name}")
    subtitle_moves = [(old, target.parent / new.name) for old, new in subtitle_plan(item, options=subtitle_options, peers=peers)
                      if old != target.parent / new.name] if subtitles else []
    destinations = [os.path.normcase(os.path.abspath(new)) for _, new in subtitle_moves]
    if len(destinations) != len(set(destinations)):
        raise FileExistsError("Multiple subtitles would have the same destination filename.")
    for old, new in subtitle_moves:
        if old.is_symlink():
            raise ValueError(f"Subtitle is a symbolic link; move it manually: {old.name}")
        if new.exists() or new.is_symlink():
            raise FileExistsError(f"Subtitle destination already exists: {new.name}")
    for name in NUMERIC_FIELDS:
        value = item.values.get(name, "").strip()
        if value and name not in item.locks:
            number = int(value)
            if number < 0 or number > 0xffffffff:
                raise ValueError(f"{FIELDS[name][0]} must be a non-negative integer.")
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=source.suffix, dir=target.parent)
    os.close(descriptor)
    temp = Path(temp_name)
    sidecar_temp = None
    subtitle_links = []
    subtitle_temps = []
    subtitle_stats = {}
    committed = False
    warnings = []
    try:
        shutil.copy2(source, temp)
        audio = MP4(temp)
        if audio.tags is None:
            audio.add_tags()
        for name, (_, atom) in FIELDS.items():
            value = item.values.get(name, "").strip()
            if name in item.locks or not value:
                continue
            audio.tags[atom] = [int(value) if name in NUMERIC_FIELDS else value]
        if not item.lock_artwork:
            if item.remove_artwork:
                audio.tags.pop("covr", None)
            elif item.artwork:
                image_type = MP4Cover.FORMAT_JPEG if item.artwork_type == "jpeg" else MP4Cover.FORMAT_PNG
                audio.tags["covr"] = [MP4Cover(item.artwork, imageformat=image_type)]
        audio.save()
        if sidecar_path:
            sidecar_descriptor, sidecar_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=sidecar_path.suffix, dir=target.parent)
            sidecar_temp = Path(sidecar_name)
            with os.fdopen(sidecar_descriptor, "wb") as output:
                output.write(item.artwork)
        for old, new in subtitle_moves:
            if old.parent == new.parent:
                os.link(old, new)
            else:
                subtitle_stats[old] = old.stat()
                subtitle_descriptor, subtitle_name = tempfile.mkstemp(prefix=".mediaflo-", suffix=".srt", dir=target.parent)
                os.close(subtitle_descriptor)
                subtitle_temp = Path(subtitle_name)
                subtitle_temps.append(subtitle_temp)
                shutil.copy2(old, subtitle_temp)
                os.link(subtitle_temp, new)
            subtitle_links.append(new)
        if same:
            os.replace(temp, source)
        else:
            os.link(temp, target)
            try:
                source.unlink()
            except OSError:
                target.unlink()
                raise
        committed = True
        item.path = target
        if not item.lock_artwork:
            if item.remove_artwork:
                item.existing_artwork = False
                item.existing_artwork_data = None
            elif item.artwork:
                item.existing_artwork = True
                item.existing_artwork_data = item.artwork
        item.status = "Done"
        item.selected = False
        if sidecar_temp:
            try:
                if sidecar_path.is_symlink() or (sidecar_path.exists() and not sidecar_path.is_file()):
                    raise ValueError("Destination is not a regular file")
                os.replace(sidecar_temp, sidecar_path)
            except (OSError, ValueError) as error:
                warnings.append(f"The video was saved, but artwork could not be written: {sidecar_path.name}: {error}")
    except Exception:
        if not committed:
            for link in subtitle_links:
                link.unlink(missing_ok=True)
        raise
    finally:
        for subtitle_temp in subtitle_temps:
            try:
                subtitle_temp.unlink(missing_ok=True)
            except OSError as error:
                if not committed:
                    raise
                warnings.append(f"The temporary subtitle could not be removed: {subtitle_temp.name}: {error}")
        if sidecar_temp:
            try:
                sidecar_temp.unlink(missing_ok=True)
            except OSError as error:
                if not committed:
                    raise
                warnings.append(f"The temporary artwork could not be removed: {sidecar_temp.name}: {error}")
        try:
            temp.unlink(missing_ok=True)
        except OSError as error:
            if not committed:
                raise
            warnings.append(f"The video was saved, but its temporary file could not be removed: {temp.name}: {error}")
    for old, new in subtitle_moves:
        try:
            if old in subtitle_stats:
                before, after = subtitle_stats[old], old.stat()
                unchanged = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) == (
                    after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            else:
                unchanged = os.path.samefile(old, new)
            if not unchanged:
                warnings.append(f"The original subtitle changed during processing and was kept: {old.name}")
                continue
            old.unlink()
        except OSError as error:
            warnings.append(f"The renamed subtitle exists, but its original could not be removed: {old.name}: {error}")
    if warnings:
        item.status = "Done with warning"
    return warnings
