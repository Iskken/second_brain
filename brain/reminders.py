"""Work done every minute: send due reminders and retry unsorted notes."""
import json
from datetime import datetime, timedelta

from . import repeats
from .bot import REMINDERS, dump, edit, reply, retry, show
from .properties import is_finished
from .properties import start_day as reopen
from .resort import choose, move, stuck, update_id
from .sorter import TIMEZONE

LATE = timedelta(minutes=3)
MAX_TEXT = 3500  # Telegram allows 4096


def tick(user_id, vault, telegram, sort, now):
    start_day(vault, now)
    send_due(user_id, vault, telegram, now)
    # One note at a time, to finish within cron-job.org's 30 seconds.
    if path := choose(stuck(vault.load()), now):
        if result := move(vault, path, sort):
            text, level = result
            reply(telegram, user_id, f"Sorted a note from Inbox.\n{text}", update_id(path), level)


def start_day(vault, now):
    """When a repeating reminder's day comes, make its note due and unfinished again, so it can be ticked anew."""
    today = f"{now.astimezone(TIMEZONE):%Y-%m-%d}"

    def update(s):
        reminders, days = load(s), {}
        for r in reminders:
            day = r["remind_at"][:10]
            if r.get("repeat") and r["day"] < day <= today:
                days[r["id"]] = max(day, days.get(r["id"], ""))
        if not days:
            return
        files = {}
        for r in reminders:
            if r["id"] in days:
                r["day"] = days[r["id"]]
        for id, day in days.items():
            files.update(edit(s, id, lambda text: reopen(text, day)) or {})
        s.commit({**files, REMINDERS: dump(reminders)}, "Start the day's repeating tasks")

    retry(vault, update)


def send_due(user_id, vault, telegram, now):
    sent = []  # or skipped, because the note is done
    failed = None
    snapshot = vault.load()
    for r in load(snapshot):
        if datetime.fromisoformat(r["remind_at"]) > now:
            continue
        try:
            if not note_is_done(snapshot, r["id"]):
                if upcoming := following(r, now):
                    telegram.send_repeating(user_id, f"{message(r, now)}\n\nNext: {show([upcoming])}", r["id"])
                else:
                    telegram.send(user_id, message(r, now))
            sent.append(r)
        except OSError as e:
            failed = e  # stays in the list, so the next check tries again

    if sent:
        # Removed only after sending: a crash here repeats a reminder rather than losing it.
        def update(s):
            left = []
            for r in load(s):
                if r not in sent:
                    left.append(r)
                elif upcoming := following(r, now):
                    left.append({**r, "remind_at": upcoming.isoformat()})
            s.commit({REMINDERS: dump(left)}, "Send reminder")

        retry(vault, update)
    if failed:
        raise failed


def load(snapshot):
    return json.loads(snapshot.read(REMINDERS)) if REMINDERS in snapshot.files else []


def following(reminder, now):
    """Return when a repeating reminder is next due, skipping any that were missed, or None."""
    if not (repeat := reminder.get("repeat")):
        return None
    start = datetime.fromisoformat(repeat["start"]).astimezone(TIMEZONE)
    return repeats.load(repeat).after(start, now.astimezone(TIMEZONE))


def note_is_done(snapshot, id):
    """Checked only when a reminder is due, so it also covers notes marked done in Obsidian."""
    log = f".brain/messages/{id}.json"
    path = json.loads(snapshot.read(log)).get("note") if log in snapshot.files else None
    return path in snapshot.files and is_finished(snapshot.read(path))


def message(reminder, now):
    due = datetime.fromisoformat(reminder["remind_at"])
    late = f"\nLate, sorry: this was due {due:%a %d %b, %H:%M}." if now - due > LATE else ""
    return f"⏰ {reminder.get('title', 'Reminder')}{late}\n\n{reminder['text'][:MAX_TEXT]}"
