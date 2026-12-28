"""Searching every source for a file and using the result chosen for it, shared by the window and the command line."""

import difflib
from dataclasses import replace

from .core import (CONFIDENCE_ORDER, SOURCE_NAMES, Candidate, EpisodeMissing, fetch_candidate, find_candidates, guess_cached,
                   known_year, normalized_name, proposed_filename, score_candidates, score_runtimes, sidecar_kind)
from .file_ids import file_ids
from .i18n import tr
from .providers import make_client


def use_candidate_identity(item, candidate):
    if candidate.inferred:
        item.query, _, item.season, item.episode = candidate.inferred
        item.kind = "tv"


class Unavailable:
    """Stands in for a plugin's source that could not start, so searching reports its error beside the other sources'
    results instead of stopping them."""

    def __init__(self, source, error):
        self.source, self.error, self.key = source, error, ""

    def redact(self, text):
        return str(text)

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise self.error
        return fail


def make_clients(keys, languages=("en", "en", "US")):
    clients = {}
    for source, key in keys.items():
        try:
            clients[source] = make_client(source, key, *languages)
        except ValueError as error:
            if source in ("tmdb", "tvdb", "tvmaze"):
                raise
            clients[source] = Unavailable(source, error)
    return clients


# A title this alike (0 to 1) to the file's name, or less, is not the file's: the ID in its name or .nfo is a wrong one.
UNLIKE = 0.5


def contradiction(item, candidate):
    """Why the title an ID points to cannot be the file's, or "": a year more than one apart from the name's, or a title
    not at all like it."""
    year = known_year(item)
    if year and candidate.year.isdigit() and abs(int(year) - int(candidate.year)) > 1:
        return tr("its year is {v0}, the name says {v1}").format(v0=candidate.year, v1=year)
    wanted = normalized_name(item.query)
    names = [normalized_name(candidate.result.get(key)) for key in ("title", "name", "original_title", "original_name")]
    if wanted and any(names) and max(difflib.SequenceMatcher(None, wanted, name).ratio() for name in names if name) < UNLIKE:
        return tr("its title is {v0}").format(v0=candidate.title)
    return ""


def lookup_by_id(client, kind, source, identifier):
    """The title a client has for an ID of `source` (tmdb, tvdb, or imdb), or None when it can't look that up."""
    if source == client.source and hasattr(client, "by_id"):
        return client.by_id(kind, identifier)
    if source != client.source and hasattr(client, "by_external_id"):
        return client.by_external_id(kind, source, identifier)
    return None


def id_candidates(clients, item):
    """(candidates, why not, errors): the titles a file's own IDs point to in the sources the user has, one lookup each,
    and, when an ID's title does not fit the file's name, a sentence saying so."""
    found, why, errors = [], [], []
    # An item the user has since searched for or renamed no longer stands for what its name says.
    guessed = guess_cached(item.path)
    if guessed.kind != item.kind or guessed.query != item.query:
        return found, why, errors
    ids = file_ids(item)
    for name, client in clients.items():
        if isinstance(client, Unavailable):
            continue
        # The source's own ID is one request; an IMDb or TheTVDB ID takes a lookup through the source, so it comes second.
        for source, identifier, origin in sorted(ids, key=lambda known: known[0] != name):
            try:
                result = lookup_by_id(client, item.kind, source, identifier)
            except Exception as error:
                errors.append(tr("{v0}: {v1}").format(v0=SOURCE_NAMES[name], v1=client.redact(error)))
                continue
            if not result:
                continue
            candidate = Candidate(result, "exact", source=name, id_origin=origin)
            reason = contradiction(item, candidate)
            if not reason:
                found.append(candidate)
                break
            why.append(tr("{v0} {v1} is not used: {v2}").format(
                v0=SOURCE_NAMES.get(source, source.upper()), v1=identifier, v2=reason))
    return found, why, errors


def gather_candidates(clients, item, match_by_title=False):
    """Search every source for one file. Returns (item, candidates best first, error text if nothing was found).
    A file with an ID for a source the user has is looked up by that ID instead, when its title fits the file's name."""
    candidates, errors = [], []
    why = []
    if not match_by_title:
        by_id, why, errors = id_candidates(clients, item)
        if by_id:
            return item, score_candidates(item, by_id), ""
    for index, (source, client) in enumerate(clients.items()):
        try:
            candidates += [(index, candidate) for candidate in find_candidates(client, item, match_by_title)]
        except Exception as error:
            errors.append(tr("{v0}: {v1}").format(v0=SOURCE_NAMES[source], v1=client.redact(error)))
    # Among results as sure of the title, one from the year the name gives comes first, so Magnum P.I. (1980) is not
    # taken for the 2018 remake.
    year = known_year(item)
    candidates.sort(key=lambda pair: (CONFIDENCE_ORDER[pair[1].confidence], bool(year) and pair[1].year != year, pair[0]))
    ordered = score_candidates(item, [candidate for _, candidate in candidates])
    if why and ordered:
        # Say why the file's own ID was passed over, on the result shown first.
        ordered[0] = replace(ordered[0], reasons=ordered[0].reasons + tuple((text.replace("{", "{{").replace("}", "}}"), 0, "") for text in why))
    if item.kind == "movie" and len(ordered) > 1:
        ordered = score_runtimes(ordered, file_minutes(item), lambda candidate: movie_runtime(clients, candidate))
    return item, ordered, "" if ordered else "; ".join(errors + why)


def file_minutes(item):
    """How long a video is, in minutes, or 0 when it can't be read."""
    if sidecar_kind(item.path):
        return 0
    try:
        from .properties import probe_media
        return float(probe_media(item.path)["format"].get("duration") or 0) / 60
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        return 0


def movie_runtime(clients, candidate):
    """A movie result's length in minutes from its source, or 0 when the source doesn't give lengths."""
    client = clients.get(candidate.source)
    lookup = getattr(client, "runtime", None)
    return lookup("movie", candidate.result["id"]) if callable(lookup) and not isinstance(client, Unavailable) else 0


# How many results with the same title are tried for an episode the first ones do not have.
TRIES = 4


def fetch_first(clients, item, candidates, tvmaze=None, orders=None, kind="aired"):
    """fetch_candidate() for the top result, or, when its show has no episode with the file's numbers, for the next
    one as sure of the title that has, as for Magnum P.I., whose 2018 remake is found first and has five of the 1980
    show's eight seasons. Returns (candidate, result); raises the top result's error when none has the episode."""
    top, first_error = candidates[0], None
    for candidate in [top, *(other for other in candidates[1:] if other.confidence == top.confidence)][:TRIES]:
        try:
            return candidate, fetch_candidate(clients[candidate.source], item, candidate, tvmaze, orders, kind)
        except EpisodeMissing as error:
            first_error = first_error or error
    raise first_error


def set_match(item, result, naming):
    """Use what fetch_candidate() found for a file: its details, artwork, and the name the templates give it.
    Returns a warning about missing artwork, or ""."""
    values, artwork, image_type, warning, item.tmdb_id, *order = result
    item.episode_order, item.episode_order_name = (order + ["", ""])[:2]
    item.tmdb_artwork, item.tmdb_artwork_type = artwork, image_type
    item.values = {**item.existing, **values}
    item.proposed = dict(item.values)
    try:
        item.filename = proposed_filename(item, *naming)
    except ValueError:
        item.filename = item.path.name
    item.matched = True
    item.match_signature = (item.kind, item.query, item.season, item.episode)
    item.status = "Ready for review"
    return warning
