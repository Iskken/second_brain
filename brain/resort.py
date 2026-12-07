"""Sort notes that failed the first time:  python3 -m brain.resort [--save]"""
import json
import os
import re
import sys
from datetime import datetime

from .__main__ import load_env
from .bot import UNSORTED, confirmation, note_files, retry
from .github import Vault
from .notes import QUICK, build
from .sorter import TIMEZONE, Sorted, SortError, sort


def resort(vault, sort, save, limit=None):
    """Return (confirmation, update id) for each note sorted."""
    done = []
    for old in sorted(p for p in vault.load().paths if re.fullmatch(rf"Inbox/{UNSORTED} \d+\.md", p))[:limit]:
        if text := retry(vault, lambda s: move(s, old, sort, save)):
            done.append((text, int(re.search(r"\d+", old)[0])))
    return done


def move(s, old, sort, save):
    title = old.removeprefix("Inbox/").removesuffix(".md")
    log = f".brain/messages/{title.removeprefix(UNSORTED + ' ')}.json"
    if old not in s.files or log not in s.files:
        return None
    record = json.loads(s.read(log))
    created = datetime.fromisoformat(record["created"])
    original = build(record["message"], Sorted("inbox", title), created, [])[old]
    if s.read(old).strip() != original.strip():
        return None  # edited by hand, so leave it alone

    topics = sorted(p[7:-3] for p in s.paths if p.startswith("Topics/") and p.endswith(".md"))
    try:
        note = sort(record["message"], topics, created)
    except SortError:
        return None
    if note.remind_at and note.remind_at <= datetime.now(TIMEZONE):
        note.remind_at = None
        if note.type == QUICK:
            note.type = "task"  # too late to send, so keep it as a note
    if save:
        s.commit({**note_files(s, log, record, note), old: None}, "Sort note from Inbox")
    return confirmation(note, True)


if __name__ == "__main__":
    load_env()
    save = "--save" in sys.argv[1:]
    for line, _ in resort(
        Vault(os.environ.get("VAULT_REPO", "Iskken/Memory_Vault"), os.environ["GITHUB_TOKEN"]),
        lambda text, topics, now: sort(text, topics, os.environ["GEMINI_API_KEY"], now),
        save,
    ):
        print(line)
    if not save:
        print("Preview only. Add --save to move the notes.")
