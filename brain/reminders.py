"""Work done every minute: send due reminders, and now and then retry unsorted notes."""
import json
from datetime import datetime

from .bot import REMINDERS, dump, reply, retry
from .resort import resort

RESORT_EVERY = 15  # minutes, to spare Gemini's free quota during an outage
MAX_TEXT = 3500  # Telegram allows 4096


def tick(user_id, vault, telegram, sort, now):
    send_due(user_id, vault, telegram, now)
    if now.minute % RESORT_EVERY == 0:
        # One at a time, so a slow Gemini cannot run out the clock.
        for text in resort(vault, sort, save=True, limit=1):
            reply(telegram, user_id, f"Sorted a note from Inbox.\n{text}")


def send_due(user_id, vault, telegram, now):
    sent = []
    failed = None
    for r in load(vault.load()):
        if datetime.fromisoformat(r["remind_at"]) > now:
            continue
        try:
            telegram.send(user_id, message(r))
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


def message(reminder):
    title = reminder["note"].rsplit("/", 1)[-1].removesuffix(".md")
    return f"⏰ {title}\n\n{reminder['text'][:MAX_TEXT]}"
