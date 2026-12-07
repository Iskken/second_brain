"""Sort notes that failed the first time:  python3 -m brain.resort [--save]"""
import json
import os
import sys
from datetime import datetime

from .__main__ import load_env
from .bot import UNSORTED, note_files, retry
from .github import Vault
from .notes import FOLDERS, build
from .sorter import TIMEZONE, Sorted, SortError, sort


def resort(vault, sort, save):
    stuck = f"Inbox/{UNSORTED} "
    logs = [p for p in vault.load().paths if p.startswith(".brain/messages/")]
    for log in sorted(logs):

        def move(s):
            record = json.loads(s.read(log))
            old = record.get("note", "")
            if not old.startswith(stuck) or old not in s.files:
                return
            created = datetime.fromisoformat(record["created"])
            title = old.removeprefix("Inbox/").removesuffix(".md")
            original = build(record["message"], Sorted("inbox", title), created, [])
            if s.read(old).strip() != original[old].strip():
                print(f"Skipped, edited since: {old}")
                return
            topics = sorted(p[7:-3] for p in s.paths if p.startswith("Topics/") and p.endswith(".md"))
            try:
                note = sort(record["message"], topics, created)
            except SortError:
                print(f"Still can't sort: {old}")
                return
            if note.remind_at and note.remind_at <= datetime.now(TIMEZONE):
                note.remind_at = None
            files = note_files(s, log, record, note)
            print(f"{old} -> {next(iter(files))} {note.topics} {note.remind_at or ''}")
            if save:
                s.commit({**files, old: None}, f"Move note to {FOLDERS[note.type]}")

        retry(vault, move)


if __name__ == "__main__":
    load_env()
    save = "--save" in sys.argv[1:]
    resort(
        Vault(os.environ.get("VAULT_REPO", "Iskken/Memory_Vault"), os.environ["GITHUB_TOKEN"]),
        lambda text, topics, now: sort(text, topics, os.environ["GEMINI_API_KEY"], now),
        save,
    )
    if not save:
        print("Preview only. Add --save to move the notes.")
