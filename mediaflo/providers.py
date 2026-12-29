"""Metadata sources other than TMDB, with the same methods the app calls on TMDB."""

import re

from . import lazy

# Imported when first used: see lazy.py.
requests = lazy.module("requests")

from .core import TMDB, EpisodeMissing, is_not_found, show_words, viewer_score
from .credits import is_producer, joined_names
from . import metadata_cache
from .i18n import tr


IMAGE_TYPES = {b"\xff\xd8\xff": "jpeg", b"\x89PNG\r\n\x1a\n": "png"}


TVDB_LANGUAGES = {"en": "eng", "fr": "fra", "de": "deu", "es": "spa", "it": "ita", "pt": "por", "ja": "jpn", "ko": "kor", "zh": "zho"}
TVDB_COUNTRIES = {"US": "usa", "GB": "gbr", "FR": "fra", "DE": "deu", "CA": "can", "AU": "aus",
                  "ES": "esp", "IT": "ita",
                  "JP": "jpn", "KR": "kor", "CN": "chn"}


def needs_key(source):
    """Whether the source needs an API key from Settings → Matching & metadata. TVmaze and plugin sources do not."""
    return source in ("tmdb", "tvdb")


def source_key(settings, source):
    """The saved API key for a source that needs one, or ""."""
    from . import keystore

    return keystore.load_key(settings, source) if needs_key(source) else ""


def make_client(source, key="", language="en", artwork_language="en", country="US"):
    """A client for one source. `language` is the metadata language, `artwork_language` the preferred artwork
    language, and `country` the region TMDB uses for release dates and search results. Any other source is a plugin's,
    which raises ValueError when that plugin is not installed and turned on."""
    if source == "tvmaze":
        return TVMaze(artwork_language)
    if source == "tvdb":
        return TVDB(key, language, artwork_language, country)
    if source == "tmdb":
        return TMDB(key, language, artwork_language, country)
    from . import plugin_metadata

    return plugin_metadata.make_client(source, language, artwork_language, country)


def download_image(session, url):
    with session.get(url, timeout=30, stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 20 * 1024 * 1024:
                raise ValueError(tr("Artwork exceeds the 20 MB limit."))
    for magic, image_type in IMAGE_TYPES.items():
        if data.startswith(magic):
            return bytes(data), image_type
    raise ValueError(tr("The downloaded artwork is not a JPEG or PNG image."))


def alternate_list_name(found):
    """What kind of TVmaze alternate list this is, from the flags it has: DVD release, Streaming premiere, …"""
    kinds = (("dvd_release", "DVD release"), ("verbatim_order", "Verbatim order"), ("country_premiere", "Country premiere"),
             ("streaming_premiere", "Streaming premiere"), ("broadcast_premiere", "Broadcast premiere"),
             ("language_premiere", "Language premiere"))
    name = next((tr(words) for flag, words in kinds if found.get(flag)), tr("Alternate order"))
    where = (found.get("network") or found.get("webChannel") or {}).get("name") or found.get("language")
    return f"{name} ({where})" if where else name


def plain_text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def year_of(date):
    return (date or "")[:4]


def tvmaze_credits(show, episode):
    show_credits = show.get("_embedded") or {}
    guest_credits = episode.get("_embedded") or {}
    cast = (show_credits.get("cast") or []) + (guest_credits.get("guestcast") or [])
    guest_crew = guest_credits.get("guestcrew") or []
    crew = guest_crew + (show_credits.get("crew") or [])

    def person(credit):
        return (credit.get("person") or {}).get("name")

    def role(credit):
        return credit.get("guestCrewType") or credit.get("type") or ""

    return {
        "cast": joined_names(person(credit) for credit in cast),
        "directors": joined_names(person(credit) for credit in crew
                                  if role(credit).casefold() == "director"),
        "producers": joined_names(person(credit) for credit in crew
                                  if is_producer(role(credit))),
    }


def tvdb_credits(credits, series_credits=()):
    return {
        "cast": joined_names(credit.get("personName") for credit in (*series_credits, *credits)
                             if (credit.get("peopleType") or "").casefold() in {"actor", "guest star"}),
        "directors": joined_names(credit.get("personName") for credit in credits
                                  if (credit.get("peopleType") or "").casefold() == "director"),
        "producers": joined_names(credit.get("personName") for credit in (*credits, *series_credits)
                                  if is_producer(credit.get("peopleType"))),
    }


def tvdb_studios(companies):
    if isinstance(companies, dict):
        return joined_names(company.get("name") for kind in ("studio", "production")
                            for company in companies.get(kind) or [])
    return joined_names(company.get("name") for company in companies
                        if (company.get("companyType") or {}).get("companyTypeName", "").casefold()
                        in {"studio", "production", "production company"})


class TVMaze:
    """TV shows only; no API key needed."""

    source = "tvmaze"
    key = ""

    def __init__(self, artwork_language="en"):
        self.session = requests.Session()
        self.artwork_language = artwork_language
        self.list_cache = {}

    def get(self, endpoint, **params):
        return metadata_cache.get_json(self.session, "https://api.tvmaze.com/" + endpoint, params)

    def redact(self, text):
        return str(text)

    def episode_by_title(self, item, include_folder=False):
        return None

    def search(self, kind, query):
        if not query.strip():
            raise ValueError(tr("Enter a search term."))
        if kind != "tv":
            raise ValueError(tr("TVmaze covers TV shows only. Match movies with TMDB or TheTVDB."))
        results = self.get("search/shows", q=query.strip())
        return [{"id": found["show"]["id"], "name": found["show"]["name"],
                 "first_air_date": found["show"].get("premiered") or "",
                 "overview": plain_text(found["show"].get("summary")),
                 "poster_path": ((found["show"].get("image") or {}).get("medium") or "")}
                for found in results]

    @staticmethod
    def show_result(show):
        return {"id": show["id"], "name": show["name"], "first_air_date": show.get("premiered") or "",
                "overview": plain_text(show.get("summary")), "poster_path": ((show.get("image") or {}).get("medium") or "")}

    def by_external_id(self, kind, source, identifier):
        """The show TVmaze lists for a TheTVDB or IMDb ID, or None. Movies are not covered."""
        if kind != "tv" or source not in ("tvdb", "imdb"):
            return None
        try:
            show = self.get("lookup/shows", **{"thetvdb" if source == "tvdb" else "imdb": identifier})
        except requests.HTTPError as error:
            if is_not_found(error):
                return None
            raise
        return self.show_result(show) if show and show.get("id") else None

    def episode_orders(self, identifier):
        """The other orders the show's episodes come in, as [(order, name, kind)]: its TVmaze alternate lists, with a
        DVD release marked as a DVD order."""
        return [(str(found["id"]), alternate_list_name(found), "dvd" if found.get("dvd_release") else "")
                for found in self.get(f"shows/{identifier}/alternatelists") if found.get("id")]

    def ordered_episode(self, item):
        """The episode that is `item`'s season and episode in its alternate list."""
        if item.episode_order not in self.list_cache:
            self.list_cache[item.episode_order] = self.get(f"alternatelists/{item.episode_order}/alternateepisodes", embed="episodes")
        for entry in self.list_cache[item.episode_order]:
            episodes = (entry.get("_embedded") or {}).get("episodes") or []
            if entry.get("season") == item.season and entry.get("number") == item.episode and episodes:
                return episodes[0]
        raise ValueError(tr("This episode order has no episode S{v0:02d}E{v1:02d}.").format(v0=item.season, v1=item.episode))

    def aired_episode(self, identifier, item):
        """(season, episode) in the usual order for the episode that is `item`'s season and episode in its order."""
        if not item.episode_order:
            return item.season, item.episode
        episode = self.ordered_episode(item)
        return episode.get("season"), episode.get("number")

    def order_position(self, identifier, order, season, episode):
        """(season, episode) in the alternate list `order` for the episode usually numbered `season`, `episode`."""
        if not order:
            return season, episode
        if order not in self.list_cache:
            self.list_cache[order] = self.get(f"alternatelists/{order}/alternateepisodes", embed="episodes")
        for entry in self.list_cache[order]:
            for found in (entry.get("_embedded") or {}).get("episodes") or []:
                if (found.get("season"), found.get("number")) == (season, episode):
                    return entry.get("season"), entry.get("number")
        raise ValueError(tr("Episode S{v0:02d}E{v1:02d} is not in this episode order.").format(v0=season, v1=episode))

    def details(self, item, result):
        show = self.get(f"shows/{result['id']}", **{"embed[]": ["cast", "crew"]})
        if item.episode_order:
            episode = self.ordered_episode(item)
        else:
            try:
                episode = self.get(f"shows/{result['id']}/episodebynumber", season=item.season, number=item.episode)
            except requests.HTTPError as error:
                if error.response is not None and error.response.status_code == 404:
                    raise EpisodeMissing(tr("TVmaze has no episode S{v0:02d}E{v1:02d} for {v2}.").format(
                        v0=item.season, v1=item.episode, v2=show_words(show.get("name", ""), (show.get("premiered") or "")[:4]))) from error
                raise
        if episode.get("id"):
            episode = self.get(f"episodes/{episode['id']}", **{"embed[]": ["guestcast", "guestcrew"]})
        return self.episode_values(item, show, episode)

    @staticmethod
    def episode_values(item, show, episode):
        values = {"title": episode.get("name"), "date": episode.get("airdate"),
                  "description": plain_text(episode.get("summary")), "series": show.get("name"),
                  "series_year": year_of(show.get("premiered")), "season": str(item.season), "episode": str(item.episode),
                  "episode_id": f"S{item.season:02d}E{item.episode:02d}", "genre": ", ".join(show.get("genres") or []),
                  "network": ((show.get("network") or show.get("webChannel") or {}).get("name") or "")}
        values.update(tvmaze_credits(show, episode), viewer_score=viewer_score((episode.get("rating") or {}).get("average")))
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

    def __init__(self, key, language="en", artwork_language="en", country="US"):
        self.key = key.strip()
        if not self.key:
            raise ValueError(tr("Enter your TheTVDB API key in Settings first."))
        self.language = TVDB_LANGUAGES.get(language, "eng")
        self.country = country.upper()
        self.artwork_language = artwork_language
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
        if not metadata_cache.offline():
            try:
                self.login()
            except (requests.ConnectionError, requests.Timeout):
                # TheTVDB can't be reached to log in: an answer saved before still serves.
                cached = metadata_cache.load(metadata_cache.key(self.base + endpoint, params))
                if cached is None:
                    raise
                return cached
        return metadata_cache.get_json(self.session, self.base + endpoint, params, unwrap=lambda data: data.get("data"))

    def episode_by_title(self, item, include_folder=False):
        return None

    def runtime(self, kind, identifier):
        """A movie's length in minutes, or 0 when TheTVDB doesn't say."""
        return int((self.get(f"movies/{identifier}") or {}).get("runtime") or 0) if kind == "movie" else 0

    def search(self, kind, query):
        if not query.strip():
            raise ValueError(tr("Enter a search term."))
        results = self.get("search", query=query.strip(), type="series" if kind == "tv" else "movie") or []
        return [{"id": int(found["tvdb_id"]), "name": found.get("name") or "",
                 "release_date": f"{found.get('year') or ''}", "first_air_date": f"{found.get('year') or ''}",
                 "overview": found.get("overview") or "", "poster_path": found.get("image_url") or ""}
                for found in results if found.get("tvdb_id")]

    def by_id(self, kind, identifier):
        """The movie or series with this TheTVDB ID, shaped like a search result, or None when there is none."""
        try:
            found = self.get(f"{'series' if kind == 'tv' else 'movies'}/{identifier}") or {}
        except requests.HTTPError as error:
            if is_not_found(error):
                return None
            raise
        if not found.get("id"):
            return None
        year = f"{found.get('year') or (found.get('firstAired') or '')[:4]}"
        return {"id": int(found["id"]), "name": found.get("name") or "", "release_date": year, "first_air_date": year,
                "overview": found.get("overview") or "", "poster_path": found.get("image") or ""}

    def details(self, item, result):
        identifier = result["id"]
        if item.kind == "movie":
            movie = self.get(f"movies/{identifier}/extended") or {}
            release = (movie.get("first_release") or {}).get("date") or ""
            values = {"title": movie.get("name"), "date": release, "description": movie.get("overview"),
                      "genre": ", ".join(genre["name"] for genre in movie.get("genres") or [])}
            companies = movie.get("companies") or {}
            values.update(tvdb_credits(movie.get("characters") or []),
                          studio=joined_names(company.get("name") for group in ("studio", "production")
                                              for company in companies.get(group) or []),
                          network=", ".join(company["name"] for company in companies.get("network") or []))
            self.add_content_rating(values, movie)
            return {key: value for key, value in values.items() if value}, movie.get("image")
        series = self.get(f"series/{identifier}/extended") or {}
        # Episodes are numbered by the series' order of that name: default, or another such as dvd or absolute.
        order = item.episode_order or "default"
        episodes = self.get(f"series/{identifier}/episodes/{order}/{self.language}", season=item.season, episodeNumber=item.episode) or {}
        matches = [episode for episode in episodes.get("episodes", [])
                   if episode.get("seasonNumber") == item.season and episode.get("number") == item.episode]
        if not matches:
            if item.episode_order:
                raise ValueError(tr("This episode order has no episode S{v0:02d}E{v1:02d}.").format(v0=item.season, v1=item.episode))
            raise EpisodeMissing(tr("TheTVDB has no episode S{v0:02d}E{v1:02d} for {v2}.").format(
                v0=item.season, v1=item.episode, v2=show_words(series.get("name", "this series"), year_of(series.get("firstAired")))))
        episode = matches[0]
        extended = self.get(f"episodes/{episode['id']}/extended") if episode.get("id") else None
        extended = extended or {}
        values = {"title": episode.get("name"), "date": episode.get("aired"), "description": episode.get("overview"),
                  "series": series.get("name"), "series_year": year_of(series.get("firstAired")),
                  "season": str(item.season), "episode": str(item.episode),
                  "episode_id": f"S{item.season:02d}E{item.episode:02d}",
                  "genre": ", ".join(genre["name"] for genre in series.get("genres") or []),
                  "network": (series.get("originalNetwork") or {}).get("name") or ""}
        values.update(tvdb_credits(extended.get("characters") or [], series.get("characters") or []),
                      studio=tvdb_studios(extended.get("companies") or []) or tvdb_studios(series.get("companies") or []))
        if networks := ", ".join(network["name"] for network in extended.get("networks") or []):
            values["network"] = networks
        self.add_content_rating(values, extended, series)
        return {key: value for key, value in values.items() if value}, episode.get("image")

    def add_content_rating(self, values, *records):
        country = self.country.casefold()
        country_codes = {country, TVDB_COUNTRIES.get(self.country, country)}
        for record in records:
            for rating in record.get("contentRatings") or []:
                if (rating.get("country") or "").casefold() in country_codes and rating.get("name"):
                    values.update(content_rating=rating["name"], content_rating_country=self.country)
                    return

    def episode_orders(self, identifier):
        """The other orders the series' episodes come in, as [(order, name, kind)]: its season types other than the
        aired one, such as dvd or absolute, which are also those kinds of order."""
        series = self.get(f"series/{identifier}/extended", short="true") or {}
        orders = {}
        for season in series.get("seasons") or []:
            kind = season.get("type") or {}
            if kind.get("type") and kind["type"] not in ("official", "default"):
                orders.setdefault(kind["type"], kind.get("name") or kind["type"])
        return [(order, name, order if order in ("dvd", "absolute") else "") for order, name in orders.items()]

    def aired_episode(self, identifier, item):
        """(season, episode) in the aired order, or None for another order, which TheTVDB does not translate."""
        return None if item.episode_order else (item.season, item.episode)

    def order_position(self, identifier, order, season, episode):
        """(season, episode) in the season type `order` for the episode aired as `season`, `episode`: the same episode,
        found by its ID in both lists."""
        if not order:
            return season, episode
        aired = self.get(f"series/{identifier}/episodes/default/{self.language}") or {}
        ids = [found.get("id") for found in aired.get("episodes", []) if (found.get("seasonNumber"), found.get("number")) == (season, episode)]
        if ids:
            ordered = self.get(f"series/{identifier}/episodes/{order}/{self.language}") or {}
            for found in ordered.get("episodes", []):
                if found.get("id") == ids[0]:
                    return found.get("seasonNumber"), found.get("number")
        raise ValueError(tr("Episode S{v0:02d}E{v1:02d} is not in this episode order.").format(v0=season, v1=episode))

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
