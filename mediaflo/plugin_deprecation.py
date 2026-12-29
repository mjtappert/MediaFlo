"""Warnings for the parts of the plugin API that are deprecated. The policy is in docs/plugin-api-stability.md: a
deprecated part keeps working for at least three minor versions and six months after the release that announces it,
and MediaFlo logs a warning, once for each plugin and each part, when a plugin uses it.

DEPRECATED lists what is deprecated now, by the name the docs give it. It is empty while nothing is.
"""

from dataclasses import dataclass
import logging

LOG = logging.getLogger("mediaflo.plugins")


@dataclass(frozen=True)
class Deprecation:
    # The MediaFlo version whose changelog announced it, the first version it may stop working in, and what to use.
    announced: str
    removal: str
    replacement: str


DEPRECATED = {}
_warned = set()


def warn_deprecated(plugin, name):
    """Log once that `plugin` (its id) used the deprecated `name`, with what to use and when it goes. Returns whether
    it warned."""
    entry = DEPRECATED.get(name)
    if entry is None or (plugin, name) in _warned:
        return False
    _warned.add((plugin, name))
    LOG.warning("Plugin %s uses %s, which is deprecated since MediaFlo %s and may stop working in MediaFlo %s. Use %s instead.",
                plugin, name, entry.announced, entry.removal, entry.replacement)
    return True
