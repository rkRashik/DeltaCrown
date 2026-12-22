"""Parse organizer-entered links without requesting any external resource."""

import re
from urllib.parse import parse_qs, urlsplit


VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def parse_video_id(value: str) -> str:
    """Return a canonical YouTube video ID or raise for unsupported links."""
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError("Enter a YouTube video URL.")
    try:
        url = urlsplit(value.strip())
    except ValueError:
        raise ValueError("Enter a YouTube video URL.") from None
    host = url.netloc.lower()
    parts = url.path.strip("/").split("/")
    video_id = ""
    if url.scheme == "https":
        if host == "youtu.be" and len(parts) == 1:
            video_id = parts[0]
        elif host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
            if parts == ["watch"]:
                ids = parse_qs(url.query, keep_blank_values=True).get("v", [])
                if len(ids) == 1:
                    video_id = ids[0]
            elif len(parts) == 2 and parts[0] in {"shorts", "embed", "live"}:
                video_id = parts[1]
        elif host == "www.youtube-nocookie.com" and len(parts) == 2 and parts[0] == "embed":
            video_id = parts[1]
    if not VIDEO_ID.fullmatch(video_id):
        raise ValueError("Enter an HTTPS YouTube link to a single video.")
    return video_id
