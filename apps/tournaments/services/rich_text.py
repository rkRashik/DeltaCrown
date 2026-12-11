"""Sanitize editor HTML and render legacy tournament Markdown for display."""
import html
import re

import bleach
from django.utils.safestring import mark_safe
from markdown_it import MarkdownIt


RICH_TEXT_FIELDS = ("description", "rules_text", "refund_policy_text", "support_info")
ALLOWED_TAGS = {
    "p", "br", "ul", "ol", "li", "strong", "b", "em", "i", "u", "s",
    "h1", "h2", "h3", "h4", "h5", "h6", "a", "span", "div",
    "table", "thead", "tbody", "tr", "th", "td", "blockquote", "hr",
    "pre", "code", "img", "sub", "sup",
}
ALLOWED_ATTRIBUTES = {
    "a": ["href", "title"],
    "img": ["src", "alt", "width", "height"],
    "ol": ["start"],
    "td": ["colspan", "rowspan"],
    "th": ["colspan", "rowspan"],
}
HTML_TAG = re.compile(r"</?(?:" + "|".join(sorted(ALLOWED_TAGS)) + r")(?=[\s/>])", re.I)
LEADING_ESCAPED_TAG = re.compile(r"^(?:&(?:amp;){0,2}lt;|&#0*60;|&#x0*3c;)/?[a-z]", re.I)
MARKDOWN = MarkdownIt("commonmark", {"html": False, "breaks": True})


def _decode_legacy_html(value):
    # Only decode whole documents from the old escaped-HTML editor. Keep
    # entities inside real HTML intact so literal text survives another save.
    for _ in range(3):
        if not LEADING_ESCAPED_TAG.match(value):
            break
        value = html.unescape(value)
    return value


def sanitize_html(value):
    return mark_safe(bleach.clean(
        value, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES, strip=True,
    ))


def clean_rich_text_source(value):
    """Keep legacy Markdown/plain text in its original format on API writes."""
    if not isinstance(value, str) or not value.strip():
        return value
    decoded = _decode_legacy_html(value.strip())
    if HTML_TAG.search(decoded) or decoded.startswith("<"):
        return str(sanitize_html(decoded))
    return value


def render_rich_text(value):
    text = _decode_legacy_html(str(value or "").strip())
    if not text:
        return ""
    if not HTML_TAG.search(text) and not text.startswith("<"):
        text = MARKDOWN.render(text)
    return sanitize_html(text)
