"""Handle one Telegram update."""
import json
import urllib.request
from datetime import datetime

from .github import Conflict
from .notes import FOLDERS, build
from .sorter import TIMEZONE, Sorted, SortError

REMINDERS = ".brain/reminders.json"
ATTEMPTS = 5


class Telegram:
    def __init__(self, token):
        self.token = token

    def call(self, method, **body):
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)["result"]

    def send(self, chat, text):
        self.call("sendMessage", chat_id=chat, text=text)


def handle(update, user_id, vault, telegram, sort):
    """Save the update's message as a note. Raising makes Telegram retry."""
    message = update.get("message") or {}
    if message.get("from", {}).get("id") != user_id or message["chat"]["type"] != "private":
        return

    text = message.get("text", "").strip()
    if not text:
        reply(telegram, user_id, "I can only save text for now, so this wasn't saved.")
        return
    if text == "/start":
        reply(telegram, user_id, "Send me anything, and I'll file it in your vault.")
        return

    result = save(update["update_id"], text, datetime.fromtimestamp(message["date"], TIMEZONE), vault, sort)
    if result:
        reply(telegram, user_id, result)


def save(update_id, text, created, vault, sort):
    """Return the confirmation to send, or None if this update was already saved."""
    log = f".brain/messages/{update_id}.json"
    record = {"message": text, "created": created.isoformat()}

    # Store the original first, so it survives anything that goes wrong below.
    snapshot = retry(vault, lambda s: s if log in s.files else store(s, log, record))
    if is_done(snapshot, log):
        return None

    topics = sorted(p[7:-3] for p in snapshot.paths if p.startswith("Topics/") and p.endswith(".md"))
    try:
        note, sorted_ok = sort(text, topics, created), True
    except SortError:
        note, sorted_ok = Sorted("inbox", created.strftime("Unsorted %Y-%m-%d %H.%M.%S")), False

    def write(s):
        if is_done(s, log):
            return None
        files = build(text, note, created, [p for p in s.paths if p.endswith(".md")])
        path = next(iter(files))
        if note.remind_at:
            reminders = json.loads(s.read(REMINDERS)) if REMINDERS in s.files else []
            reminders.append({"id": update_id, "note": path, "text": text, "remind_at": note.remind_at.isoformat()})
            files[REMINDERS] = dump(reminders)
        files[log] = dump({**record, "note": path})
        s.commit(files, f"Add note to {FOLDERS[note.type]}")
        return path

    if retry(vault, write) is None:
        return None
    return confirmation(note, sorted_ok)


def store(snapshot, log, record):
    snapshot.commit({log: dump(record)}, "Receive message")
    return snapshot


def is_done(snapshot, log):
    return log in snapshot.files and "note" in json.loads(snapshot.read(log))


def retry(vault, action):
    for _ in range(ATTEMPTS):
        try:
            return action(vault.load())
        except Conflict:
            pass
    raise RuntimeError("the vault kept changing")


def confirmation(note, sorted_ok):
    if not sorted_ok:
        return "Saved to Inbox. I couldn't sort this one."
    text = f"Saved to {FOLDERS[note.type]}: {note.title}"
    if note.topics:
        text += f"\nLinked to {', '.join(note.topics)}"
    if note.remind_at:
        text += f"\nReminder: {note.remind_at:%a %d %b %Y, %H:%M}"
    return text


def reply(telegram, chat, text):
    try:
        telegram.send(chat, text)
    except OSError:
        pass  # The note is safe; a retry would not help.


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
