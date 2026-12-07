"""Open allowlisted websites, and searches on them, in the default browser.

URLs are always built here from fixed templates. The model (or the intent
router) only chooses a site id from ``WEBSITE_URLS`` and, for searches, a
plain-text query that is URL-encoded before use. A model-provided URL is
never opened.
"""

import webbrowser
from urllib.parse import quote, quote_plus


class BrowserManagerError(Exception):
    """Raised when an allowlisted website cannot be opened."""


MAX_SEARCH_QUERY_LENGTH = 200

WEBSITE_URLS = {
    "youtube": "https://www.youtube.com/",
    "google": "https://www.google.com/",
    "chatgpt": "https://chatgpt.com/",
    "instagram": "https://www.instagram.com/",
    "tiktok": "https://www.tiktok.com/",
    "facebook": "https://www.facebook.com/",
    "x": "https://x.com/",
    "reddit": "https://www.reddit.com/",
    "github": "https://github.com/",
    "linkedin": "https://www.linkedin.com/",
    "wikipedia": "https://www.wikipedia.org/",
    "gmail": "https://mail.google.com/",
    "whatsapp": "https://web.whatsapp.com/",
}

WEBSITE_LABELS = {
    "youtube": "YouTube",
    "google": "Google",
    "chatgpt": "ChatGPT",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "facebook": "Facebook",
    "x": "X",
    "reddit": "Reddit",
    "github": "GitHub",
    "linkedin": "LinkedIn",
    "wikipedia": "Wikipedia",
    "gmail": "Gmail",
    "whatsapp": "WhatsApp Web",
}

# "{q}" is replaced with the URL-encoded query. Sites without a search page
# (Gmail, WhatsApp) are intentionally absent.
SEARCH_URL_TEMPLATES = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "chatgpt": "https://chatgpt.com/?q={q}",
    "instagram": "https://www.instagram.com/explore/search/keyword/?q={q}",
    "tiktok": "https://www.tiktok.com/search?q={q}",
    "facebook": "https://www.facebook.com/search/top/?q={q}",
    "x": "https://x.com/search?q={q}",
    "reddit": "https://www.reddit.com/search/?q={q}",
    "github": "https://github.com/search?q={q}",
    "linkedin": "https://www.linkedin.com/search/results/all/?keywords={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
}

SEARCHABLE_WEBSITE_IDS = tuple(SEARCH_URL_TEMPLATES)


def build_search_url(site, query):
    """Return the fixed search URL for ``site`` with ``query`` safely encoded."""
    if site not in SEARCH_URL_TEMPLATES:
        raise BrowserManagerError("Website search is not supported for that site.")
    if not isinstance(query, str) or not query.strip():
        raise BrowserManagerError("Search text must not be empty.")
    text = " ".join(query.split())
    if len(text) > MAX_SEARCH_QUERY_LENGTH:
        raise BrowserManagerError(
            "Search text is too long (maximum {} characters).".format(
                MAX_SEARCH_QUERY_LENGTH
            )
        )
    encoder = quote if site == "chatgpt" else quote_plus
    return SEARCH_URL_TEMPLATES[site].format(q=encoder(text, safe=""))


class BrowserManager:
    """Open known URLs only; never accepts a model-provided URL."""

    def __init__(self, launcher=None):
        self.launcher = launcher or webbrowser.open

    def _launch(self, url, label):
        try:
            opened = self.launcher(url, new=2)
        except (OSError, webbrowser.Error) as exc:
            raise BrowserManagerError(
                "Could not open {} in the default browser: {}".format(label, exc)
            ) from exc
        if not opened:
            raise BrowserManagerError(
                "Could not open {} in the default browser.".format(label)
            )

    def open_website(self, destination):
        if not isinstance(destination, str) or destination not in WEBSITE_URLS:
            raise BrowserManagerError(
                "Website destination is not allowlisted."
            )
        label = WEBSITE_LABELS[destination]
        self._launch(WEBSITE_URLS[destination], label)
        return "{} open kar diya hai.".format(label)

    def search_website(self, site, query):
        url = build_search_url(site, query)
        label = WEBSITE_LABELS[site]
        self._launch(url, label)
        return "{} par '{}' search kar diya hai.".format(
            label, " ".join(query.split())
        )
