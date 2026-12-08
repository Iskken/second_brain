"""Sort a message locally:  python3 -m brain [--save] "your note"

Previews by default; --save writes to the vault.
"""
import argparse
import os
from datetime import datetime
from pathlib import Path

from . import links, priority
from .bot import show
from .notes import QUICK, build, describe_topics
from .sorter import TIMEZONE, Sorted, SortError, sort

ROOT = Path(__file__).resolve().parent.parent


def load_env():
    env = ROOT / ".env"
    for line in env.read_text().splitlines() if env.exists() else []:
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def main():
    parser = argparse.ArgumentParser(prog="python3 -m brain")
    parser.add_argument("message")
    parser.add_argument("--save", action="store_true", help="write the note to the vault")
    parser.add_argument("--vault", type=Path, default=ROOT.parent / "Memory_Vault")
    args = parser.parse_args()

    load_env()
    if not args.message.strip():
        parser.error("the message is empty")
    if not args.vault.is_dir():
        parser.error(f"vault not found: {args.vault}")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        parser.error("GEMINI_API_KEY is missing from .env")

    paths = [p.relative_to(args.vault).as_posix() for p in args.vault.rglob("*.md")]
    notes = {p: (args.vault / p).read_text() for p in paths}
    body, tags = links.split(args.message)
    now = datetime.now(TIMEZONE)
    try:
        note = sort(body, describe_topics(notes), key, now)
    except SortError as e:
        print(f"Could not sort, using Inbox: {e}\n")
        note = Sorted("inbox", now.strftime("Unsorted %Y-%m-%d %H.%M.%S"))

    links.apply(note, tags, notes)
    note.priority = priority.read(args.message)
    for line in note.unclear:
        print(f"Not linked: {line}")
    if note.type == QUICK:
        print(f"Quick reminder, no note: {note.title} at {show(note.remind_at)}. Only the bot can send it.")
        return
    for path, text in build(body, note, now, paths).items():
        print(f"── {path}\n{text}")
        if args.save:
            target = args.vault / path
            target.parent.mkdir(exist_ok=True)
            with target.open("x", encoding="utf-8") as f:
                f.write(text)
    print("Saved." if args.save else "Preview only. Add --save to write it to the vault.")


if __name__ == "__main__":
    main()
