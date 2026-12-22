"""The Subtitles tab's list: one card per subtitle linked to a video, saying what will happen to it, why, and what
needs fixing, with its language and CC/SDH editable in place."""


from .core import CONCERN_ORDER, subtitle_link_concern
from .i18n import plural, tr


# One colour per state, readable as a tint on light and dark themes alike.
LEVEL_COLORS = {"red": (214, 69, 65), "orange": (226, 125, 30), "yellow": (214, 170, 20), "rename": (66, 133, 244),
                "ready": (46, 160, 67), "muted": (138, 143, 152)}


def tint(level, alpha):
    red, green, blue = LEVEL_COLORS[level]
    return f"rgba({red}, {green}, {blue}, {alpha})"


def content_level(entry):
    return max((level for level, _ in entry.issues), key=CONCERN_ORDER.get, default="")


def content_message(entry):
    return max(entry.issues, key=lambda issue: CONCERN_ORDER[issue[0]], default=("", ""))[1]


def card_state(entry):
    """(level, badge, outcome) for one subtitle: how it looks, its one-word state, and what Apply will do to it."""
    content = content_level(entry)
    if entry.blocking:
        return "red", tr("Needs attention"), tr("Not renamed until this is fixed")
    if entry.destination is None:
        return "muted", tr("Not renamed"), entry.message
    outcome = tr("Name is already right") if entry.destination == entry.path else "→ " + entry.destination.name
    level = max(subtitle_link_concern(entry), content, key=CONCERN_ORDER.get)
    if level == "red":
        return "red", tr("File problem"), outcome
    if level == "orange":
        return "orange", tr("Check"), outcome
    if level == "yellow":
        return "yellow", tr("Note"), outcome
    if entry.destination == entry.path:
        return "ready", tr("Ready"), outcome
    return "rename", tr("Will rename"), outcome


def summary_state(entries):
    """(level, headline, counts) for the banner above the cards."""
    total = len(entries)
    blocked = sum(entry.blocking for entry in entries)
    renamed = sum(entry.destination is not None and entry.destination != entry.path and not entry.blocking for entry in entries)
    ready = sum(entry.destination == entry.path and not entry.blocking for entry in entries)
    skipped = total - blocked - renamed - ready
    states = [card_state(entry)[0] for entry in entries]
    checks = sum(state in ("red", "orange", "yellow") for state in states) - blocked
    counts =" · ".join(text.format(v0=count) for count, text in (
        (renamed, tr("{v0} will be renamed")), (ready, tr("{v0} already named")),
        (skipped, tr("{v0} not renamed")), (blocked, tr("{v0} need attention"))) if count)
    if blocked:
        headline = plural(blocked, "{v0} subtitle needs attention. This video is not applied until it is fixed.",
                          "{v0} subtitles need attention. This video is not applied until they are fixed.").format(v0=blocked)
        return "red", headline, counts
    if checks:
        level = max((state for state in states if state in ("red", "orange", "yellow")), key=CONCERN_ORDER.get)
        issue = max((issue for entry in entries if card_state(entry)[0] in ("red", "orange", "yellow")
                     for issue in entry.issues), key=lambda value: CONCERN_ORDER[value[0]], default=("", ""))[1]
        headline = issue or plural(checks, "Ready to apply, but {v0} subtitle should be checked.",
                                   "Ready to apply, but {v0} subtitles should be checked.").format(v0=checks)
        return level, headline, counts
    if not renamed and not ready:
        return "muted", plural(total, "The linked subtitle will not be renamed.", "None of the {v0} linked subtitles will be renamed.").format(v0=total), counts
    return "ready", plural(total, "The linked subtitle is ready.", "All {v0} linked subtitles are ready.").format(v0=total), counts


def own_summary_state(entry):
    """(level, headline, details) for the banner above the card of a subtitle listed on its own."""
    if entry.blocking:
        return "red", tr("This subtitle is not applied until its language is set."), ""
    level = card_state(entry)[0]
    outcome = card_state(entry)[2]
    issue = content_message(entry)
    if issue:
        return level, issue, outcome
    if entry.destination == entry.path:
        return level, tr("This subtitle's name is already right."), ""
    return level, tr("This subtitle is renamed on its own, not with a video."), outcome
