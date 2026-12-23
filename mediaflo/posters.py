"""Show and season posters, saved in the show folder as Poster and Season 01, Season 02, and so on.

Posters come from the source an episode was matched with. They are only written when the show folder is known: when the
TV folder template names a folder after the show, or when the episode is in a Season NN folder. Existing posters are
kept unless one was chosen.
"""

from pathlib import Path
import re

from .core import folder_season, rank_artwork_options, template_fields

POSTER_SUFFIXES = (".jpg", ".jpeg", ".png")


def poster_stem(season=None):
    return "Poster" if season is None else f"Season {season:02d}"


def poster_options(client, series_id, season=None):
    """Artwork options for a show's poster, or for one season's poster, from the client's source."""
    if client.source == "tmdb":
        endpoint = f"tv/{series_id}/images" if season is None else f"tv/{series_id}/season/{season}/images"
        # Every language (None leaves the metadata language out of the request), ranked by the Artwork language after.
        options = client.get(endpoint, language=None).get("posters", [])
    elif client.source == "tvdb":
        options = tvdb_posters(client, series_id, season)
    elif client.source == "tvmaze":
        options = tvmaze_posters(client, series_id, season)
    else:
        options = client.poster_options(series_id, season)
    return [{**option, "source": client.source} for option in options if option.get("file_path")]


def tvdb_posters(client, series_id, season):
    series = client.get(f"series/{series_id}/extended") or {}
    if season is None:
        artworks = [art for art in series.get("artworks") or [] if art.get("type") == 2]
    else:
        season_ids = [entry["id"] for entry in series.get("seasons") or []
                      if entry.get("number") == season and (entry.get("type") or {}).get("type", "official") == "official"]
        artworks = []
        for season_id in season_ids:
            artworks += [art for art in (client.get(f"seasons/{season_id}/extended") or {}).get("artwork") or [] if art.get("type") == 7]
    return [{"file_path": art.get("image"), "width": art.get("width"), "height": art.get("height"),
             "iso_639_1": (art.get("language") or "")[:2] or None} for art in artworks]


def tvmaze_posters(client, series_id, season):
    if season is None:
        image = (client.get(f"shows/{series_id}").get("image") or {}).get("original")
        return [{"file_path": image, "width": None, "height": None, "iso_639_1": None}] if image else []
    for entry in client.get(f"shows/{series_id}/seasons"):
        image = (entry.get("image") or {}).get("original")
        if entry.get("number") == season and image:
            return [{"file_path": image, "width": None, "height": None, "iso_639_1": None}]
    return []


def best_poster(client, series_id, season=None):
    """The highest-ranked poster as (bytes, image type), or (None, "") when there is none."""
    options = rank_artwork_options(poster_options(client, series_id, season), preferred_language=client.artwork_language)
    return client.artwork(options[0]["file_path"]) if options else (None, "")


def show_folder(target, layout=None):
    """The show folder for an episode saved at `target`, or None when it cannot be told safely. An episode in a season
    folder (Season 01, S01, Specials) has the show folder above it, whatever the TV template says, as the library index
    can put an episode in its show's existing season folder; a season folder is never taken for the show's. Otherwise,
    with `layout`, the show folder is the one its TV template names after {series}."""
    if folder_season(target.parent.name) is not None:
        return target.parent.parent
    steps = [step for step in re.split(r"[/\\]", layout.tv if layout else "") if step.strip()]
    for depth, step in enumerate(reversed(steps[-2:])):
        if "series" in template_fields(step):
            folder = target.parents[depth]
            return None if folder_season(folder.name) is not None else folder
    return None


def existing_posters(folder, stem):
    """The images named `stem` in `folder`, whatever the case of their names, so a Poster.jpg counts as a poster.jpg."""
    wanted = {f"{stem}{suffix}".casefold() for suffix in POSTER_SUFFIXES}
    try:
        return sorted(path for path in Path(folder).iterdir() if path.name.casefold() in wanted and path.is_file())
    except OSError:
        return []


def write_poster(folder, stem, data, image_type, chosen):
    """Write one poster. A poster chosen for this show replaces existing ones with that name; the best available poster
    is only written when there is none. Returns (created paths, replaced [{"path", "data"}]) for undo."""
    existing = existing_posters(folder, stem)
    if existing and not chosen:
        return [], []
    target = folder / f"{stem}.{'png' if image_type == 'png' else 'jpg'}"
    replaced = [{"path": str(path), "data": path.read_bytes()} for path in existing]
    folder.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    for path in existing:
        if path != target:
            path.unlink()
    return ([] if target in existing else [str(target)]), replaced


def poster_jobs(items, layout=None):
    """The posters applied episodes need: (folder, stem, show key, season or None, item to credit for undo)."""
    jobs, seen = [], set()
    for item in items:
        if item.kind != "tv" or item.tmdb_id is None:
            continue
        folder = show_folder(Path(item.path), layout)
        if folder is None:
            continue
        for season in (None, item.season):
            key = (str(folder), poster_stem(season))
            if key not in seen:
                seen.add(key)
                jobs.append((folder, poster_stem(season), (item.match_source, item.tmdb_id), season, item))
    return jobs
