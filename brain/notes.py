"""Turn a sorted message into vault files. No network or disk access."""
import re

FOLDERS = {
    "inbox": "Inbox",
    "goal": "Goals",
    "idea": "Ideas",
    "inspiration": "Inspirations",
    "thought": "Thoughts",
    "task": "Tasks",
}


NEW_TOPIC = "---\ntype: topic\n---\n"
QUICK = "reminder"  # sent once and never saved as a note


def clean_name(text):
    """Make text safe as a filename and as an Obsidian [[link]]."""
    text = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]', " ", str(text))
    text = " ".join(text.split())[:80]
    return text.strip(" .")


def build(message, note, created, existing_paths):
    """Return {path: content} for the note and any new topics."""
    if note.type == QUICK:
        return {}
    used = {p.rsplit("/", 1)[-1].removesuffix(".md").casefold() for p in existing_paths}
    used_topics = used | {t.casefold() for t in note.topics}

    # Obsidian resolves links by filename, so names must be unique across the vault.
    title, n = note.title, 2
    while title.casefold() in used_topics:
        title, n = f"{note.title} {n}", n + 1

    meta = [f"type: {note.type}", f"created: {created.isoformat(timespec='seconds')}"]
    if note.remind_at:
        meta.append(f"remind_at: {note.remind_at.isoformat(timespec='seconds')}")
    meta.append("source: telegram")

    text = "---\n" + "\n".join(meta) + "\n---\n\n" + message.strip() + "\n"
    if note.topics:
        text += "\nRelated: " + ", ".join(f"[[{t}]]" for t in note.topics) + "\n"

    files = {f"{FOLDERS[note.type]}/{title}.md": text}
    for topic in note.topics:
        if topic.casefold() not in used:
            files[f"Topics/{topic}.md"] = NEW_TOPIC
    return files
