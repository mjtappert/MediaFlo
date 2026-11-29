"""Metadata sources other than TMDB, with the same methods the app calls on TMDB."""

import re

import requests

from .core import TMDB


IMAGE_TYPES = {b"\xff\xd8\xff": "jpeg", b"\x89PNG\r\n\x1a\n": "png"}


def make_client(source, key=""):
    if source == "tvmaze":
        return TVMaze()
    if source == "tvdb":
        return TVDB(key)
    return TMDB(key)


def download_image(session, url):
    with session.get(url, timeout=30, stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 20 * 1024 * 1024:
                raise ValueError("Artwork exceeds the 20 MB limit.")
    for magic, image_type in IMAGE_TYPES.items():
        if data.startswith(magic):
            return bytes(data), image_type
    raise ValueError("The downloaded artwork is not a JPEG or PNG image.")


def plain_text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def year_of(date):
    return (date or "")[:4]


class TVMaze:
    """TV shows only; no API key needed."""

    source = "tvmaze"
    key = ""

    def __init__(self):
        self.session = requests.Session()

    def get(self, endpoint, **params):
        response = self.session.get("https://api.tvmaze.com/" + endpoint, params=params, timeout=20)
        response.raise_for_status()
        return response.json()

    def redact(self, text):
        return str(text)

    def episode_by_title(self, item, include_folder=False):
        return None

    def search(self, kind, query):
        if not query.strip():
            raise ValueError("Enter a search term.")
        if kind != "tv":
            raise ValueError("TVMaze covers TV shows only. Match movies with TMDB or TheTVDB.")
        results = self.get("search/shows", q=query.strip())
        return [{"id": found["show"]["id"], "name": found["show"]["name"],
                 "first_air_date": found["show"].get("premiered") or "",
                 "overview": plain_text(found["show"].get("summary")),
                 "poster_path": ((found["show"].get("image") or {}).get("medium") or "")}
                for found in results]

    def details(self, item, result):
        show = self.get(f"shows/{result['id']}")
        try:
            episode = self.get(f"shows/{result['id']}/episodebynumber", season=item.season, number=item.episode)
        except requests.HTTPError as error:
            if error.response is not None and error.response.status_code == 404:
                raise ValueError(f"TVMaze has no episode S{item.season:02d}E{item.episode:02d} for {show['name']}.") from error
            raise
        values = {"title": episode.get("name"), "date": episode.get("airdate"),
                  "description": plain_text(episode.get("summary")), "series": show.get("name"),
                  "series_year": year_of(show.get("premiered")), "season": str(item.season), "episode": str(item.episode),
                  "episode_id": f"S{item.season:02d}E{item.episode:02d}", "genre": ", ".join(show.get("genres") or []),
                  "network": ((show.get("network") or show.get("webChannel") or {}).get("name") or "")}
        image = ((episode.get("image") or {}).get("original") or (episode.get("image") or {}).get("medium"))
        return {key: value for key, value in values.items() if value}, image

    def artwork_options(self, kind, identifier, season=0, episode=0):
        if kind != "tv":
            return []
        options = []
        show = self.get(f"shows/{identifier}")
        poster = (show.get("image") or {}).get("original")
        if poster:
            options.append({"file_path": poster, "width": None, "height": None, "iso_639_1": None, "label": "Show poster"})
        episode_data = self.get(f"shows/{identifier}/episodebynumber", season=season, number=episode)
        still = (episode_data.get("image") or {}).get("original")
        if still:
            options.append({"file_path": still, "width": None, "height": None, "iso_639_1": None, "label": "Episode still"})
        return options

    def best_artwork(self, item, identifier, preferred_path=None):
        return self.artwork(preferred_path) if preferred_path else (None, "")

    def artwork(self, url):
        return download_image(self.session, url) if url else (None, "")

    def thumbnail(self, url, size="w92"):
        with self.session.get(url, timeout=20) as response:
            response.raise_for_status()
            return response.content


class TVDB:
    """TheTVDB v4: needs a project API key from thetvdb.com."""

    source = "tvdb"
    base = "https://api4.thetvdb.com/v4/"

    def __init__(self, key):
        self.key = key.strip()
        if not self.key:
            raise ValueError("Enter your TheTVDB API key in Settings first.")
        self.session = requests.Session()
        self.token = None

    def redact(self, text):
        return str(text).replace(self.key, "[redacted]")

    def login(self):
        if self.token is None:
            response = self.session.post(self.base + "login", json={"apikey": self.key}, timeout=20)
            response.raise_for_status()
            self.token = response.json()["data"]["token"]
            self.session.headers["Authorization"] = f"Bearer {self.token}"

    def get(self, endpoint, **params):
        self.login()
        response = self.session.get(self.base + endpoint, params=params, timeout=20)
        response.raise_for_status()
        return response.json().get("data")

    def episode_by_title(self, item, include_folder=False):
        return None

    def search(self, kind, query):
        if not query.strip():
            raise ValueError("Enter a search term.")
        results = self.get("search", query=query.strip(), type="series" if kind == "tv" else "movie") or []
        return [{"id": int(found["tvdb_id"]), "name": found.get("name") or "",
                 "release_date": f"{found.get('year') or ''}", "first_air_date": f"{found.get('year') or ''}",
                 "overview": found.get("overview") or "", "poster_path": found.get("image_url") or ""}
                for found in results if found.get("tvdb_id")]

    def details(self, item, result):
        identifier = result["id"]
        if item.kind == "movie":
            movie = self.get(f"movies/{identifier}/extended") or {}
            release = (movie.get("first_release") or {}).get("date") or ""
            values = {"title": movie.get("name"), "date": release, "description": movie.get("overview"),
                      "genre": ", ".join(genre["name"] for genre in movie.get("genres") or [])}
            return {key: value for key, value in values.items() if value}, movie.get("image")
        series = self.get(f"series/{identifier}/extended") or {}
        episodes = self.get(f"series/{identifier}/episodes/default", season=item.season, episodeNumber=item.episode) or {}
        matches = [episode for episode in episodes.get("episodes", [])
                   if episode.get("seasonNumber") == item.season and episode.get("number") == item.episode]
        if not matches:
            raise ValueError(f"TheTVDB has no episode S{item.season:02d}E{item.episode:02d} for {series.get('name', 'this series')}.")
        episode = matches[0]
        values = {"title": episode.get("name"), "date": episode.get("aired"), "description": episode.get("overview"),
                  "series": series.get("name"), "series_year": year_of(series.get("firstAired")),
                  "season": str(item.season), "episode": str(item.episode),
                  "episode_id": f"S{item.season:02d}E{item.episode:02d}",
                  "genre": ", ".join(genre["name"] for genre in series.get("genres") or []),
                  "network": (series.get("originalNetwork") or {}).get("name") or ""}
        return {key: value for key, value in values.items() if value}, episode.get("image")

    def artwork_options(self, kind, identifier, season=0, episode=0):
        if kind == "tv":
            data = self.get(f"series/{identifier}/extended") or {}
        else:
            data = self.get(f"movies/{identifier}/extended") or {}
        return [{"file_path": art["image"], "width": art.get("width"), "height": art.get("height"),
                 "iso_639_1": (art.get("language") or "")[:2] or None}
                for art in data.get("artworks") or [] if art.get("image")]

    def best_artwork(self, item, identifier, preferred_path=None):
        return self.artwork(preferred_path) if preferred_path else (None, "")

    def artwork(self, url):
        return download_image(self.session, url) if url else (None, "")

    def thumbnail(self, url, size="w92"):
        with self.session.get(url, timeout=20) as response:
            response.raise_for_status()
            return response.content
