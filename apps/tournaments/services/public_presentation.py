import re


_METADATA = re.compile(
    r'(?m)^\[Organizer Metadata\][ \t]*\r?$'
    r'|<(?:p|div)>\s*\[Organizer Metadata\]\s*</(?:p|div)>',
)


def public_description(value):
    """Drop the organizer-only appendix created by earlier versions of the wizard."""
    return _METADATA.split(str(value or ''), maxsplit=1)[0].strip()
