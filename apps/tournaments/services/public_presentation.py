import re


def public_description(value):
    """Drop the organizer-only appendix created by earlier versions of the wizard."""
    return re.split(r'(?m)^\[Organizer Metadata\][ \t]*\r?$', str(value or ''), maxsplit=1)[0].strip()
