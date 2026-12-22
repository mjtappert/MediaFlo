"""Status banners for the review tabs: a level, a bold headline, and a line of detail."""

import html


def set_banner(label, level, headline, details=""):
    label.setProperty("bannerLevel", level)
    label.setProperty("bannerHeadline", headline)
    label.setProperty("bannerDetails", details)
    label.setText(f"<b>{html.escape(headline)}</b>" + (f"<br>{html.escape(details).replace(chr(10), '<br>')}" if details else ""))
