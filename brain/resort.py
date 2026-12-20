"""Sort notes that failed the first time:  python3 -m brain.resort [--save]"""
import json
import os
import re
import sys
from datetime import datetime, timedelta

from .__main__ import load_env
from .bot import UNSORTED, classify, confirmation, fingerprint, note_files, retry, shown_priority
from .github import Vault
from .sorter import SortError, sort

FRESH = timedelta(minutes=15)  # how long a note is retried every minute, as it may hold an urgent reminder
SLOW = 15  # minutes between retries after that


def stuck(snapshot):
    """Return {path: created} for unsorted notes, except any edited by hand."""
    found = {}
    for path in sorted(snapshot.paths):
        if re.fullmatch(rf"Inbox/{UNSORTED} \d+\.md", path) and log_path(path) in snapshot.files:
            record = json.loads(snapshot.read(log_path(path)))
            if record.get("note") == path and fingerprint(snapshot.read(path)) == record.get("hash"):
                found[path] = datetime.fromisoformat(record["created"])
    return found


def choose(notes, now):
    """Pick the one note to retry this minute, if any."""
    if fresh := [p for p in notes if now - notes[p] < FRESH]:
        return fresh[now.minute % len(fresh)]
    if notes and now.minute % SLOW == 0:
        # Take turns, so one note that never sorts cannot block the rest.
        return list(notes)[(now.hour * 60 + now.minute) // SLOW % len(notes)]
    return None


def move(vault, old, sort, save=True):
    """Sort one note. Return (confirmation, priority, done), or None if it still cannot be sorted."""
    def attempt(s):
        if old not in stuck(s):
            return None
        record = json.loads(s.read(log_path(old)))
        created = datetime.fromisoformat(record["created"])
        try:
            note = classify(record["message"], s.read_all(), created, sort)
        except SortError:
            return None
        # A reminder that is already overdue is kept: the next check sends it, marked as late.
        if save:
            s.commit({**note_files(s, log_path(old), record, note), old: None}, "Sort note from Inbox")
        return confirmation(note, True), shown_priority(note), note.done

    return retry(vault, attempt)


def log_path(path):
    return f".brain/messages/{update_id(path)}.json"


def update_id(path):
    return int(re.search(r"\d+", path)[0])


if __name__ == "__main__":
    load_env()
    save = "--save" in sys.argv[1:]
    vault = Vault(os.environ.get("VAULT_REPO", "Iskken/Memory_Vault"), os.environ["GITHUB_TOKEN"])
    for path in stuck(vault.load()):
        result = move(vault, path, lambda text, topics, now: sort(text, topics, os.environ["GEMINI_API_KEY"], now), save)
        print(result[0] if result else f"Still can't sort: {path}")
    if not save:
        print("Preview only. Add --save to move the notes.")
