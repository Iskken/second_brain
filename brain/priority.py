"""Note priorities, stored as an Obsidian property. No priority means no property."""
import re

from . import properties

LEVELS = {"high": "🔴 High", "medium": "🟡 Medium", "low": "🔵 Low", "none": "⚪ None"}
MARK = r"(?<!\S)!(high|medium|med|low|none)(?!\S)"


def read(text):
    """Return the level written in a message, like "!high"."""
    found = re.findall(MARK, text, re.IGNORECASE)
    return {"med": "medium"}.get(found[-1].lower(), found[-1].lower()) if found else "none"


def strip(text):
    return re.sub(MARK + r"[ \t]*", "", text, flags=re.IGNORECASE).strip()


def current(text):
    """Return the level in a note's priority property."""
    level = properties.read(text, "priority")
    return level if level in LEVELS else "none"


def write(text, level):
    """Return a note's text with its priority property set, leaving everything else as it is."""
    return properties.write(text, "priority", None if level == "none" else level)
