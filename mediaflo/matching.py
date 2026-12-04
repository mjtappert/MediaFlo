"""Searching every source for a file and using the result chosen for it, shared by the window and the command line."""

from .core import CONFIDENCE_ORDER, SOURCE_NAMES, find_candidates, proposed_filename
from .i18n import tr
from .providers import make_client


def use_candidate_identity(item, candidate):
    if candidate.inferred:
        item.query, _, item.season, item.episode = candidate.inferred
        item.kind = "tv"


def make_clients(keys, languages=("en", "en", "US")):
    return {source: make_client(source, key, *languages) for source, key in keys.items()}


def gather_candidates(clients, item, match_by_title=False):
    """Search every source for one file. Returns (item, candidates best first, error text if nothing was found)."""
    candidates, errors = [], []
    for index, (source, client) in enumerate(clients.items()):
        try:
            candidates += [(index, candidate) for candidate in find_candidates(client, item, match_by_title)]
        except Exception as error:
            errors.append(tr("{v0}: {v1}").format(v0=SOURCE_NAMES[source], v1=client.redact(error)))
    candidates.sort(key=lambda pair: (CONFIDENCE_ORDER[pair[1].confidence], pair[0]))
    ordered = [candidate for _, candidate in candidates]
    return item, ordered, "" if ordered else "; ".join(errors)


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
