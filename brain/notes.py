"""Turn a sorted message into vault files. No network or disk access."""
import re

from . import priority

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


def describe_topics(notes):
    """Given {path: text}, return {topic: description} from what each topic note says about itself."""
    topics = {}
    for path, text in sorted(notes.items()):
        if path.startswith("Topics/") and path.endswith(".md"):
            text = re.sub(r"\A---\n.*?\n---(\n|\Z)", "", text.replace("\r\n", "\n"), flags=re.DOTALL)
            text = re.sub(r"^Related:.*$", "", text, flags=re.MULTILINE)
            topics[path[7:-3]] = " ".join(text.split())[:200]
    return topics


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
    if note.repeat:
        # "due" is moved to each new day by the bot; see reminders.start_day.
        clock = ", ".join(sorted({f"{t:%H:%M}" for t in note.remind_at}))
        meta += [f"due: {note.remind_at[0]:%Y-%m-%d}", f"repeat: {note.repeat} at {clock}"]
    elif note.remind_at:
        times = [t.isoformat(timespec="seconds") for t in note.remind_at]
        meta.append("remind_at:" + (f" {times[0]}" if len(times) == 1 else "".join(f"\n  - {t}" for t in times)))
    meta.append("source: telegram")

    text = "---\n" + "\n".join(meta) + "\n---\n\n" + message.strip() + "\n"
    if note.topics:
        text += "\nRelated: " + ", ".join(f"[[{t}]]" for t in note.topics) + "\n"

    files = {f"{FOLDERS[note.type]}/{title}.md": priority.write(text, note.priority)}
    for topic in note.topics:
        if topic.casefold() not in used:
            files[f"Topics/{topic}.md"] = NEW_TOPIC
    return files
