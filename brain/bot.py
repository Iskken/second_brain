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

    def send(self, chat, text, update_id=None, level=None, done=False):
        """Send a message. Given the update it confirms, add buttons for it."""
        extra = {} if update_id is None else {"reply_markup": buttons(update_id, level, done)}
        self.call("sendMessage", chat_id=chat, text=text, **extra)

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

    def update_buttons(self, query, text, update_id, level, done):
        """Say what changed, and move the ticks to match the note."""
        self.call("answerCallbackQuery", callback_query_id=query["id"], text=text)
        message = query["message"]
        self.call(
            "editMessageReplyMarkup",
            chat_id=message["chat"]["id"],
            message_id=message["message_id"],
            reply_markup=buttons(update_id, level, done),
        )

    def alert(self, query, text):
        self.call("answerCallbackQuery", callback_query_id=query["id"], text=text, show_alert=True)


def buttons(update_id, level, done=False):
    """Undo, plus the priorities and Done unless level is None (a quick reminder has no note to mark)."""
    rows = [[{"text": "Undo", "callback_data": f"undo:{update_id}"}]]
    if level is not None:
        choices = [
            {"text": f"✓ {label}" if name == level else label, "callback_data": f"priority:{update_id}:{name}"}
            for name, label in priority.LEVELS.items()
        ]
        # The button says what to change to, so a tap delivered twice does not flip it back.
        toggle = {"text": "✓ Done" if done else "Done", "callback_data": f"done:{update_id}:{'no' if done else 'yes'}"}
        rows = [choices[:2], choices[2:], [toggle, *rows[0]]]  # two per row, to fit on a phone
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
        text, *marks = result
        reply(telegram, user_id, text, update["update_id"], *marks)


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
    pattern = rf"undo:(\d+)|(?:priority:(\d+):({'|'.join(priority.LEVELS)})|done:(\d+):(yes|no))"
    match = re.fullmatch(pattern, query.get("data", ""))
    if query["from"]["id"] != user_id or not match or "message" not in query:
        return
    undo_id, priority_id, level, done_id, done = match.groups()
    if undo_id:
        result = undo(int(undo_id), vault)
    elif priority_id:
        marks = mark(int(priority_id), {"priority": level}, vault)
        text = f"Priority: {level}"
    else:
        marks = mark(int(done_id), {"done": done == "yes"}, vault)
        text = "Marked as done" if done == "yes" else "No longer done"
    try:
        if undo_id:
            telegram.answer_button(query, result)
        elif marks:
            telegram.update_buttons(query, text, int(priority_id or done_id), *marks)
        else:
            telegram.alert(query, "That note was moved or deleted. If it still exists, change it in Obsidian.")
    except OSError:
        pass


def mark(update_id, choice, vault):
    """Set a saved note's "priority" or "done". Return the note's (priority, done), or None if it is gone."""
    log = f".brain/messages/{update_id}.json"

    def change(s):
        record = json.loads(s.read(log)) if log in s.files else {}
        path = record.get("note")
        if not path or path not in s.files:
            return None
        old = new = s.read(path)
        if "priority" in choice:
            new = priority.write(new, choice["priority"])
        if "done" in choice:
            new = properties.set_finished(new, choice["done"])
        record.update(choice)  # kept for when an unsorted note is sorted later
        if fingerprint(old) == record.get("hash"):
            record["hash"] = fingerprint(new)  # not if edited by hand, so Undo still protects that
        files = {p: t for p, t in ((path, new), (log, dump(record))) if t != s.read(p)}
        if files:
            s.commit(files, "Set " + ", ".join(f"{k} to {str(v).lower()}" for k, v in choice.items()))
        return priority.current(new), properties.is_finished(new)

    return retry(vault, change)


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
    """Return (confirmation, priority, done), or None if this update was already saved."""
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
    return confirmation(note, sorted_ok), shown_priority(note), note.done


def classify(text, notes, created, sort):
    body, tags = links.split(text)
    return links.apply(sort(body, describe_topics(notes), created), tags, notes)


def note_files(snapshot, log, record, note):
    """Everything to commit for a note: the note, new topics, its reminder and its log entry."""
    created = datetime.fromisoformat(record["created"])
    note.priority = record.get("priority") or priority.read(record["message"])
    note.done = record.get("done", False)
    body = links.split(record["message"])[0]
    files = build(body, note, created, [p for p in snapshot.paths if p.endswith(".md")])
    path = next(iter(files), None)  # None for a quick reminder
    if note.remind_at:
        reminders = json.loads(snapshot.read(REMINDERS)) if REMINDERS in snapshot.files else []
        update_id = int(log.rsplit("/", 1)[-1].removesuffix(".json"))
        for at in note.remind_at:
            reminders.append({"id": update_id, "title": note.title, "text": body, "remind_at": at.isoformat()})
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
    return text


def shown_priority(note):
    return None if note.type == QUICK else note.priority


def show(times):
    return "; ".join(f"{t:%a %d %b %Y, %H:%M}" for t in times)


def reply(telegram, chat, text, update_id=None, level=None, done=False):
    try:
        telegram.send(chat, text, update_id, level, done)
    except OSError:
        pass  # The note is safe; a retry would not help.


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
