"""Read and write Obsidian properties, the block between "---" lines at the top of a note."""
import re

FRONT = re.compile(r"---\r?\n(.*?)^---[ \t]*(\r?\n|\Z)", re.DOTALL | re.MULTILINE)


def read(text, name):
    """Return a property's one-line value, or None."""
    front = FRONT.match(text)
    match = front and re.search(rf"^{name}:[ \t]*(.*?)[ \t]*\r?$", front[1], re.MULTILINE)
    return match[1] if match else None


def write(text, name, value):
    """Return the text with a property set, or removed if value is None, leaving everything else as it is."""
    end = "\r\n" if "\r\n" in text else "\n"
    front = FRONT.match(text)
    line = "" if value is None else f"{name}: {value}{end}"
    if not front:
        return f"---{end}{line}---{end}{end}{text}" if line else text
    old = rf"^{name}:.*(\r?\n[ \t]+.*|\r?\n-[ \t].*)*\r?\n"
    properties = re.sub(old, "", front[1], flags=re.MULTILINE)
    return f"{text[:front.start(1)]}{properties}{line}{text[front.end(1):]}"


def is_finished(text):
    return read(text, "done") == "true"


def start_day(text, day):
    """Return a repeating note's text, unfinished and due on this day."""
    return write(write(text, "done", None), "due", day)


def end_repeat(text):
    """Return a repeating note's text as a finished, ordinary note."""
    return write(write(text, "repeat", None), "done", "true")
