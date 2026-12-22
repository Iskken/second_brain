"""Links the user asks for with hashtags."""
import re

from . import priority
from .notes import QUICK, clean_name

# Must start with a letter, so "#1" stays as text, and follow a space, so web addresses do too.
TAG = r"(?<!\S)#([^\W\d_][\w-]*)"


def split(text):
    """Separate a message from its priority and hashtags. Hashtags at the end are removed; others lose their "#"."""
    plain = priority.strip(text)
    tags = re.findall(TAG, plain)
    body = re.sub(rf"(\s*{TAG})+\s*$", "", plain)
    body = re.sub(TAG, r"\1", body).strip()
    return (body, list(dict.fromkeys(tags))) if body else (text, [])


def apply(note, tags, notes):
    """Replace the note's guessed topics with the ones asked for, if any. A repeating reminder has no note to link."""
    if tags and not note.repeat:
        note.topics, note.unclear = resolve(tags, notes)
        if note.type == QUICK:
            note.type = "task"  # links need a note
    return note


def resolve(tags, notes):
    """Return the names to link to, and an explanation for each tag that fits several."""
    links, unclear = [], []
    for tag in tags:
        found = find(tag, notes)
        if len(found) > 1:
            unclear.append(f"#{tag} could be {', '.join(found[:4])}")
            continue
        name = found[0] if found else clean_name(tag.replace("_", " ").replace("-", " "))
        name = name if found else name[:1].upper() + name[1:]
        if name and name.casefold() not in {n.casefold() for n in links}:
            links.append(name)
    return links, unclear


def find(tag, notes):
    """Return the notes a tag could mean: exact names before partial ones, topics before other notes."""
    key = squash(tag)
    topics, others = {}, {}
    for path, text in sorted(notes.items()):
        if path.startswith(".") or path == "README.md" or path.startswith("Inbox/Unsorted "):
            continue
        name = path.rsplit("/", 1)[-1].removesuffix(".md")
        (topics if path.startswith("Topics/") else others)[name] = [name, *aliases(text)]
    for test in (exact, partial):
        for group in (topics, others):
            if found := [name for name, names in group.items() if any(test(key, n) for n in names)]:
                return found
    return []


def exact(key, name):
    return squash(name) == key


def partial(key, name):
    """Match whole words ("digital" or "energyai" in "Digital Energy AI"), or the start of a word if long enough."""
    words = [squash(w) for w in re.split(r"[\W_]+", name) if w]
    for i in range(len(words)):
        if len(key) >= 5 and "".join(words[i:]).startswith(key):
            return True
        if len(key) >= 3 and any("".join(words[i:j]) == key for j in range(i + 1, len(words) + 1)):
            return True
    return False


def squash(text):
    return re.sub(r"[\W_]+", "", text).casefold()


def aliases(text):
    """Read Obsidian's "aliases" property."""
    front = re.match(r"---\r?\n(.*?)\r?\n---", text, re.DOTALL)
    match = front and re.search(r"^aliases:[ \t]*(.*(?:\r?\n[ \t]*-[ \t].*)*)", front[1], re.MULTILINE)
    if not match:
        return []
    items = re.split(r"\r?\n[ \t]*-[ \t]|,", match[1].strip().strip("[]"))
    return [a for a in (i.strip().strip("\"'") for i in items) if a]
