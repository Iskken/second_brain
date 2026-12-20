"""Work done every minute: send due reminders and retry unsorted notes."""
import json
from datetime import datetime, timedelta

from .bot import REMINDERS, dump, reply, retry
from .properties import is_finished
from .resort import choose, move, stuck, update_id

LATE = timedelta(minutes=3)
MAX_TEXT = 3500  # Telegram allows 4096


def tick(user_id, vault, telegram, sort, now):
    send_due(user_id, vault, telegram, now)
    # One note at a time, to finish within cron-job.org's 30 seconds.
    if path := choose(stuck(vault.load()), now):
        if result := move(vault, path, sort):
            text, *marks = result
            reply(telegram, user_id, f"Sorted a note from Inbox.\n{text}", update_id(path), *marks)


def send_due(user_id, vault, telegram, now):
    sent = []  # or skipped, because the note is done
    failed = None
    snapshot = vault.load()
    for r in load(snapshot):
        if datetime.fromisoformat(r["remind_at"]) > now:
            continue
        try:
            if not note_is_done(snapshot, r["id"]):
                telegram.send(user_id, message(r, now))
            sent.append(r)
        except OSError as e:
            failed = e  # stays in the list, so the next check tries again

    if sent:
        # Removed only after sending: a crash here repeats a reminder rather than losing it.
        def remove(s):
            left = [r for r in load(s) if r not in sent]
            s.commit({REMINDERS: dump(left)}, "Send reminder")

        retry(vault, remove)
    if failed:
        raise failed


def load(snapshot):
    return json.loads(snapshot.read(REMINDERS)) if REMINDERS in snapshot.files else []


def note_is_done(snapshot, id):
    """Checked only when a reminder is due, so it also covers notes marked done in Obsidian."""
    log = f".brain/messages/{id}.json"
    path = json.loads(snapshot.read(log)).get("note") if log in snapshot.files else None
    return path in snapshot.files and is_finished(snapshot.read(path))


def message(reminder, now):
    due = datetime.fromisoformat(reminder["remind_at"])
    late = f"\nLate, sorry: this was due {due:%a %d %b, %H:%M}." if now - due > LATE else ""
    return f"⏰ {reminder.get('title', 'Reminder')}{late}\n\n{reminder['text'][:MAX_TEXT]}"
