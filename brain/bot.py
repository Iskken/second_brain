"""Handle one Telegram update."""
import hashlib
import json
import re
import traceback
import urllib.request
from datetime import datetime

from . import links, priority, properties
from .github import Conflict
from .notes import FOLDERS, NEW_TOPIC, QUICK, build, describe_topics
from .sorter import TIMEZONE, Sorted, SortError

REMINDERS = ".brain/reminders.json"
UNSORTED = "Unsorted"
UNSORTED_REPLY = "Saved to Inbox. I couldn't sort this yet, so no reminder is set. I'll keep trying."
ATTEMPTS = 5
ASK_PROMPT = "What would you like to know?"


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

    def send(self, chat, text, update_id=None, level=None):
        """Send a message. Given the update it confirms, add buttons for it."""
        extra = {} if update_id is None else {"reply_markup": buttons(update_id, level)}
        self.call("sendMessage", chat_id=chat, text=text, **extra)

    def send_repeating(self, chat, text, update_id):
        """Send a reminder that will come back, with a button to stop it."""
        stop = {"text": "Stop repeating", "callback_data": f"stop:{update_id}"}
        self.call("sendMessage", chat_id=chat, text=text, reply_markup={"inline_keyboard": [[stop]]})

    def prompt(self, chat, text):
        """Send a message that opens the reply box, so the answer arrives as a reply to it."""
        markup = {"force_reply": True, "input_field_placeholder": "Ask about your notes"}
        self.call("sendMessage", chat_id=chat, text=text, reply_markup=markup)

    def typing(self, chat):
        self.call("sendChatAction", chat_id=chat, action="typing")

    def answer_button(self, query, text):
        """Stop the button's spinner and replace its message."""
        self.call("answerCallbackQuery", callback_query_id=query["id"])
        message = query["message"]
        self.call("editMessageText", chat_id=message["chat"]["id"], message_id=message["message_id"], text=text)

    def update_buttons(self, query, text, update_id, level):
        """Say what changed, and move the tick to match the note."""
        self.call("answerCallbackQuery", callback_query_id=query["id"], text=text)
        message = query["message"]
        self.call(
            "editMessageReplyMarkup",
            chat_id=message["chat"]["id"],
            message_id=message["message_id"],
            reply_markup=buttons(update_id, level),
        )

    def alert(self, query, text):
        self.call("answerCallbackQuery", callback_query_id=query["id"], text=text, show_alert=True)


def buttons(update_id, level):
    """Undo, plus the priorities unless level is None (a quick reminder has no note to mark)."""
    rows = [[{"text": "Undo", "callback_data": f"undo:{update_id}"}]]
    if level is not None:
        choices = [
            {"text": f"✓ {label}" if name == level else label, "callback_data": f"priority:{update_id}:{name}"}
            for name, label in priority.LEVELS.items()
        ]
        rows = [choices[:2], choices[2:], *rows]  # two per row, to fit on a phone
    return {"inline_keyboard": rows}


def handle(update, user_id, vault, telegram, sort, ask=None):
    """Save the update's message as a note. Raising makes Telegram retry."""
    if "callback_query" in update:
        return press(update["callback_query"], user_id, vault, telegram)

    message = update.get("message") or {}
    if message.get("from", {}).get("id") != user_id or message["chat"]["type"] != "private":
        return

    text = message.get("text", "").strip()
    if not text:
        reply(telegram, user_id, "I can only save text for now, so this wasn't saved.")
        return
    if text == "/start":
        reply(telegram, user_id, "Send me anything, and I'll file it in your vault. Use /ask to ask about your notes.")
        return
    replied_to = message.get("reply_to_message", {})
    if replied_to.get("text") == ASK_PROMPT and replied_to.get("from", {}).get("is_bot") and not text.startswith("/"):
        return answer(text, user_id, vault, telegram, ask)
    if match := re.match(r"/ask(@\w+)?(\s+|$)", text, re.IGNORECASE):
        return answer(text[match.end():], user_id, vault, telegram, ask)

    result = save(update["update_id"], text, datetime.fromtimestamp(message["date"], TIMEZONE), vault, sort)
    if result:
        text, level = result
        reply(telegram, user_id, text, update["update_id"], level)


def answer(question, user_id, vault, telegram, ask):
    """Answer from the notes, saving nothing. Never raises: a retry would answer twice."""
    if not question:
        try:
            telegram.prompt(user_id, ASK_PROMPT)
        except OSError:
            pass
        return
    try:
        telegram.typing(user_id)
    except OSError:
        pass
    try:
        snapshot = vault.load()
        reminders = json.loads(snapshot.read(REMINDERS)) if REMINDERS in snapshot.files else []
        text = ask(question, snapshot.read_all(), reminders)
    except Exception:
        traceback.print_exc()
        text = "I couldn't answer that just now. Please try again in a minute."
    reply(telegram, user_id, text)


def press(query, user_id, vault, telegram):
    """Handle a tap on a button."""
    pattern = rf"(undo|stop):(\d+)|priority:(\d+):({'|'.join(priority.LEVELS)})"
    match = re.fullmatch(pattern, query.get("data", ""))
    if query["from"]["id"] != user_id or not match or "message" not in query:
        return
    action, action_id, update_id, level = match.groups()
    if action:
        result = (undo if action == "undo" else stop)(int(action_id), vault)
    else:
        result = set_priority(int(update_id), level, vault)
    try:
        if action:
            telegram.answer_button(query, result)
        elif result:
            telegram.update_buttons(query, f"Priority: {level}", int(update_id), level)
        else:
            telegram.alert(query, "That note was moved or deleted. If it still exists, change it in Obsidian.")
    except OSError:
        pass


def set_priority(update_id, level, vault):
    """Change a saved note's priority. Return False if the note is gone."""
    def change(s):
        # The level is also kept in the record, for when an unsorted note is sorted later.
        files = edit(s, update_id, lambda text: priority.write(text, level), priority=level)
        if files:
            s.commit(files, f"Set priority to {level}")
        return files is not None

    return retry(vault, change)


def edit(snapshot, update_id, change, **record_changes):
    """Return what to commit to change a message's note, or None if the note is gone."""
    log = f".brain/messages/{update_id}.json"
    record = json.loads(snapshot.read(log)) if log in snapshot.files else {}
    path = record.get("note")
    if not path or path not in snapshot.files:
        return None
    old = snapshot.read(path)
    new = change(old)
    record.update(record_changes)
    if fingerprint(old) == record.get("hash"):
        record["hash"] = fingerprint(new)  # not if edited by hand, so Undo still protects that
    return {p: t for p, t in ((path, new), (log, dump(record))) if t != snapshot.read(p)}


def stop(update_id, vault):
    """Cancel a message's reminders and mark its note as done, and return what to tell the user."""
    def remove(s):
        reminders = json.loads(s.read(REMINDERS)) if REMINDERS in s.files else []
        left = [r for r in reminders if r["id"] != update_id]
        if left == reminders:
            return "This reminder has already stopped."
        title = next(r["title"] for r in reminders if r["id"] == update_id)
        s.commit({REMINDERS: dump(left), **(edit(s, update_id, properties.end_repeat) or {})}, "Stop reminder")
        return f"Stopped repeating: {title}"

    return retry(vault, remove)


def undo(update_id, vault):
    """Remove everything a message created, and return what to tell the user."""
    log = f".brain/messages/{update_id}.json"

    def remove(s):
        record = json.loads(s.read(log)) if log in s.files else {"undone": True}
        if "undone" in record:
            return "Already undone."
        files, results = {}, []

        reminders = json.loads(s.read(REMINDERS)) if REMINDERS in s.files else []
        left = [r for r in reminders if r["id"] != update_id]
        if left != reminders:
            files[REMINDERS] = dump(left)
            results.append("Reminder cancelled." if len(reminders) - len(left) == 1 else "Reminders cancelled.")

        path = record.get("note")
        if path and path not in s.files:
            results.append("The note was moved or already deleted, so I left it alone.")
        elif path and fingerprint(s.read(path)) != record.get("hash"):
            results.append(f"You've edited the note, so I kept it. You can delete it in Obsidian: {path}")
        else:
            if path:
                files[path] = None
                results.append(f"Note removed: {path}")
                for topic in unused_topics(s, record.get("topics", []), path):
                    files[topic] = None
            # The text goes too, but the entry stays so that Telegram can't deliver it again.
            files[log] = dump({"created": record["created"], "note": None, "undone": True})

        if files:
            s.commit(files, "Undo")
        return "\n".join(results) or "That reminder was already sent."

    return retry(vault, remove)


def unused_topics(snapshot, topics, removed):
    """Of the topics a removed note created, those untouched and linked from nowhere else."""
    topics = [t for t in topics if t in snapshot.files]
    if not topics:
        return []
    notes = snapshot.read_all()
    others = "\n".join(text for path, text in notes.items() if path != removed).casefold()
    return [
        t for t in topics
        if notes.get(t) == NEW_TOPIC and not re.search(rf"\[\[(topics/)?{re.escape(t[7:-3].casefold())}\s*[\]|#]", others)
    ]


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


def save(update_id, text, created, vault, sort):
    """Return (confirmation, priority), or None if this update was already saved."""
    log = f".brain/messages/{update_id}.json"
    record = {"message": text, "created": created.isoformat()}

    # Store the original first, so it survives anything that goes wrong below.
    snapshot = retry(vault, lambda s: s if log in s.files else store(s, log, record))
    if is_done(snapshot, log):
        return None

    notes = snapshot.read_all()
    try:
        note, sorted_ok = classify(text, notes, created, sort), True
    except SortError:
        note, sorted_ok = Sorted("inbox", f"{UNSORTED} {update_id}"), False
        links.apply(note, links.split(text)[1], notes)

    def write(s):
        if is_done(s, log):
            return None
        files = note_files(s, log, record, note)
        s.commit(files, "Add reminder" if note.type == QUICK else f"Add note to {FOLDERS[note.type]}")
        return True

    if retry(vault, write) is None:
        return None
    return confirmation(note, sorted_ok), shown_priority(note)


def classify(text, notes, created, sort):
    body, tags = links.split(text)
    return links.apply(sort(body, describe_topics(notes), created), tags, notes)


def note_files(snapshot, log, record, note):
    """Everything to commit for a note: the note, new topics, its reminder and its log entry."""
    created = datetime.fromisoformat(record["created"])
    note.priority = record.get("priority") or priority.read(record["message"])
    body = links.split(record["message"])[0]
    files = build(body, note, created, [p for p in snapshot.paths if p.endswith(".md")])
    path = next(iter(files), None)  # None for a quick reminder
    if note.remind_at:
        reminders = json.loads(snapshot.read(REMINDERS)) if REMINDERS in snapshot.files else []
        update_id = int(log.rsplit("/", 1)[-1].removesuffix(".json"))
        for at in note.remind_at:
            reminder = {"id": update_id, "title": note.title, "text": body, "remind_at": at.isoformat()}
            if note.repeat:
                reminder["repeat"] = {**note.repeat.dump(), "start": at.isoformat()}
                reminder["day"] = f"{note.remind_at[0]:%Y-%m-%d}"  # the day its note is due
            reminders.append(reminder)
        files[REMINDERS] = dump(reminders)
    files[log] = dump({
        **record,
        "note": path,
        "hash": path and fingerprint(files[path]),  # so Undo can tell if it was edited
        "topics": [p for p in files if p.startswith("Topics/")],
    })
    return files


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
    if note.type == QUICK:
        return f"I'll remind you: {note.title}\n{show(note.remind_at)} (no note saved)"
    text = f"Saved to {FOLDERS[note.type]}: {note.title}" if sorted_ok else UNSORTED_REPLY
    if note.topics:
        text += f"\nLinked to {', '.join(note.topics)}"
    if note.unclear:
        text += f"\nNot linked, because {'; '.join(note.unclear)}"
    if note.remind_at:
        text += f"\nReminder{'s' if len(note.remind_at) > 1 else ''}: {show(note.remind_at)}"
    if note.repeat:
        text += f"\nRepeats {note.repeat}"
    if note.cannot_repeat:
        text += "\nI can't repeat reminders in that pattern, so this won't come back."
    return text


def shown_priority(note):
    return None if note.type == QUICK else note.priority


def show(times):
    return "; ".join(f"{t:%a %d %b %Y, %H:%M}" for t in times)


def reply(telegram, chat, text, update_id=None, level=None):
    try:
        telegram.send(chat, text, update_id, level)
    except OSError:
        pass  # The note is safe; a retry would not help.


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
