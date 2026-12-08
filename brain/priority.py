"""Note priorities, stored as an Obsidian property. No priority means no property."""
import re

LEVELS = {"high": "🔴 High", "medium": "🟡 Medium", "low": "🔵 Low", "none": "⚪ None"}
MARK = r"(?<!\S)!(high|medium|med|low|none)(?!\S)"


def read(text):
    """Return the level written in a message, like "!high"."""
    found = re.findall(MARK, text, re.IGNORECASE)
    return {"med": "medium"}.get(found[-1].lower(), found[-1].lower()) if found else "none"


def strip(text):
    return re.sub(MARK + r"[ \t]*", "", text, flags=re.IGNORECASE).strip()


def write(text, level):
    """Return a note's text with its priority property set, leaving everything else as it is."""
    end = "\r\n" if "\r\n" in text else "\n"
    front = re.match(r"---\r?\n(.*?)^---[ \t]*(\r?\n|\Z)", text, re.DOTALL | re.MULTILINE)
    line = "" if level == "none" else f"priority: {level}{end}"
    if not front:
        return f"---{end}{line}---{end}{end}{text}" if line else text
    old = r"^priority:.*(\r?\n[ \t]+.*|\r?\n-[ \t].*)*\r?\n"
    properties = re.sub(old, "", front[1], flags=re.MULTILINE)
    return f"{text[:front.start(1)]}{properties}{line}{text[front.end(1):]}"
