import http.client
import json
import os
import threading
import unittest
from datetime import datetime
from http.server import HTTPServer
from unittest import mock

import api.telegram as endpoint
from brain.bot import REMINDERS, handle
from brain.github import Conflict
from brain.resort import move, stuck
from brain.sorter import BACKUP_MODEL, TIMEZONE, Sorted, SortError
from brain.sorter import sort as real_sort

ME = 1


class FakeVault:
    def __init__(self):
        self.store, self.version, self.conflicts = {}, 0, 0

    def load(self):
        return FakeSnapshot(self)


class FakeSnapshot:
    def __init__(self, vault):
        self.vault, self.files, self.version = vault, dict(vault.store), vault.version

    paths = property(lambda self: list(self.files))

    def read(self, path):
        return self.files[path]

    def read_all(self):
        return {p: t for p, t in self.files.items() if p.endswith(".md")}

    def commit(self, files, message):
        if self.vault.conflicts:
            self.vault.conflicts -= 1
            self.vault.version += 1
        if self.version != self.vault.version:
            raise Conflict
        for path, text in files.items():
            if text is None:
                del self.vault.store[path]
            else:
                self.vault.store[path] = text
        self.vault.version += 1


class FakeTelegram:
    def __init__(self):
        self.sent, self.buttons, self.edits = [], [], []

        self.levels, self.marked, self.alerts, self.repeating = [], [], [], []

    def send(self, chat, text, update_id=None, level=None):
        self.sent.append(text)
        self.buttons.append(update_id)
        self.levels.append(level)

    def send_repeating(self, chat, text, update_id):
        self.sent.append(text)
        self.repeating.append(update_id)

    def update_buttons(self, query, text, update_id, level):
        self.marked.append((update_id, level))

    def alert(self, query, text):
        self.alerts.append(text)

    def prompt(self, chat, text):
        self.sent.append(text)

    def typing(self, chat):
        pass

    def answer_button(self, query, text):
        self.edits.append(text)


def update(text="hello", sender=ME, id=7, chat="private"):
    return {"update_id": id, "message": {"from": {"id": sender}, "chat": {"type": chat}, "date": 1796635800, "text": text}}


def idea(text, topics, now):
    return Sorted("idea", "Title", ["Tech"])


def broken(text, topics, now):
    raise SortError


def resort(vault, save=True):
    for path in stuck(vault.load()):
        move(vault, path, idea, save)


class BotTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()

    def run_bot(self, u, sort=idea):
        handle(u, ME, self.vault, self.telegram, sort)

    def test_saves_and_confirms(self):
        self.run_bot(update())
        self.assertIn("hello", self.vault.store["Ideas/Title.md"])
        self.assertIn("Topics/Tech.md", self.vault.store)
        self.assertEqual(self.telegram.sent, ["Saved to Ideas: Title\nLinked to Tech"])

    def test_ignores_everyone_else(self):
        for u in (update(sender=2), update(chat="group"), {"update_id": 1}):
            self.run_bot(u)
        self.assertEqual((self.vault.store, self.telegram.sent), ({}, []))

    def test_repeated_update_saves_once(self):
        self.run_bot(update())
        self.run_bot(update())
        self.assertEqual(sum(p.startswith("Ideas/") for p in self.vault.store), 1)
        self.assertEqual(len(self.telegram.sent), 1)

    def test_unsorted_goes_to_inbox(self):
        self.run_bot(update(), broken)
        self.assertEqual(sum(p.startswith("Inbox/") for p in self.vault.store), 1)

    def test_crash_keeps_the_message_and_a_retry_finishes(self):
        with self.assertRaises(ZeroDivisionError):
            self.run_bot(update(), lambda *a: 1 / 0)
        self.assertIn("hello", self.vault.store[".brain/messages/7.json"])
        self.run_bot(update())
        self.assertIn("Ideas/Title.md", self.vault.store)

    def test_conflicts_are_retried(self):
        self.vault.conflicts = 3
        self.run_bot(update())
        self.assertIn("Ideas/Title.md", self.vault.store)

    def test_second_note_does_not_overwrite(self):
        self.run_bot(update("one", id=1))
        self.run_bot(update("two", id=2))
        self.assertIn("one", self.vault.store["Ideas/Title.md"])
        self.assertIn("two", self.vault.store["Ideas/Title 2.md"])

    def test_reminders_accumulate(self):
        at = datetime(2027, 1, 1, 9, tzinfo=TIMEZONE)
        for i in (1, 2):
            self.run_bot(update(id=i), lambda *a: Sorted("task", "T", [], [at]))
        self.assertEqual([r["id"] for r in json.loads(self.vault.store[REMINDERS])], [1, 2])

    def test_resort_moves_failed_notes_only(self):
        self.run_bot(update("a", id=1), broken)
        self.run_bot(update("b", id=2))
        with mock.patch("builtins.print"):
            resort(self.vault, save=False)
            self.assertEqual(sum(p.startswith("Inbox/") for p in self.vault.store), 1)
            resort(self.vault)
        self.assertEqual(sum(p.startswith("Inbox/") for p in self.vault.store), 0)
        self.assertIn("\na\n", self.vault.store["Ideas/Title 2.md"])
        self.assertIn("Ideas/Title 2.md", self.vault.store[".brain/messages/1.json"])

    def test_resort_leaves_edited_notes(self):
        self.run_bot(update("a"), broken)
        path = next(p for p in self.vault.store if p.startswith("Inbox/"))
        self.vault.store[path] += "my edit"
        with mock.patch("builtins.print"):
            resort(self.vault)
        self.assertIn(path, self.vault.store)

    def test_photo_is_not_silently_lost(self):
        u = update()
        del u["message"]["text"]
        self.run_bot(u)
        self.assertIn("wasn't saved", self.telegram.sent[0])


class UndoTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()

    def send(self, id=7, sort=idea):
        handle(update("secret", id=id), ME, self.vault, self.telegram, sort)

    def undo(self, id=7, sender=ME, data=None):
        query = {"id": "q", "from": {"id": sender}, "data": data or f"undo:{id}", "message": {}}
        handle({"update_id": 99, "callback_query": query}, ME, self.vault, self.telegram, idea)
        return self.telegram.edits[-1] if self.telegram.edits else None

    def markdown(self):
        return sorted(p for p in self.vault.store if p.endswith(".md"))

    def test_removes_note_new_topic_and_text(self):
        self.send()
        self.assertEqual(self.telegram.buttons, [7])
        self.assertIn("Note removed", self.undo())
        self.assertEqual(self.markdown(), [])
        self.assertNotIn("secret", str(self.vault.store))

    def test_second_tap_and_redelivery_do_nothing(self):
        self.send()
        self.undo()
        self.assertEqual(self.undo(), "Already undone.")
        self.send()
        self.assertEqual(self.markdown(), [])

    def test_keeps_topics_still_in_use(self):
        self.send(1)
        self.send(2)
        self.undo(1)
        self.assertEqual(self.markdown(), ["Ideas/Title 2.md", "Topics/Tech.md"])

    def test_keeps_edited_topics_and_notes(self):
        self.send()
        self.vault.store["Topics/Tech.md"] += "mine"
        self.undo()
        self.assertEqual(self.markdown(), ["Topics/Tech.md"])
        self.send(8)
        self.vault.store["Ideas/Title.md"] += "mine"
        self.assertIn("kept it", self.undo(8))
        self.assertIn("Ideas/Title.md", self.vault.store)

    def test_cancels_reminders_with_and_without_a_note(self):
        at = datetime(2027, 1, 1, 9, tzinfo=TIMEZONE)
        for id, kind in ((1, "task"), (2, "reminder"), (3, "task")):
            self.send(id, lambda *a: Sorted(kind, "T", [], [at]))
        for id in (1, 2):
            self.assertIn("Reminder cancelled", self.undo(id))
        self.assertEqual([r["id"] for r in json.loads(self.vault.store[REMINDERS])], [3])

    def test_works_after_resort(self):
        self.send(sort=broken)
        resort(self.vault)
        self.undo()
        self.assertEqual(self.markdown(), [])

    def test_ignores_others_and_bad_data(self):
        self.send()
        before = dict(self.vault.store)
        self.undo(sender=2)
        self.undo(data="undo:../../x")
        self.undo(id=12345)
        self.assertEqual(self.vault.store, before)

    def test_conflict_is_retried(self):
        self.send()
        self.vault.conflicts = 2
        self.undo()
        self.assertEqual(self.markdown(), [])


class BackupModelTests(unittest.TestCase):
    def test_backup_is_used_when_main_model_fails(self):
        def ask(message, topics, key, now, model, **limits):
            if model != BACKUP_MODEL:
                raise SortError("503")
            return '{"type": "idea", "title": "T", "topics": [], "remind_at": []}'

        with mock.patch("brain.sorter._ask", ask), mock.patch("builtins.print"):
            self.assertEqual(real_sort("x", [], "k").title, "T")


class EndpointTests(unittest.TestCase):
    ENV = {"TELEGRAM_WEBHOOK_SECRET": "s", "TELEGRAM_USER_ID": "1", "GITHUB_TOKEN": "x",
           "TELEGRAM_BOT_TOKEN": "x", "GEMINI_API_KEY": "x"}

    def post(self, secret, env=None, error=None):
        server = HTTPServer(("127.0.0.1", 0), endpoint.handler)
        threading.Thread(target=server.handle_request, daemon=True).start()
        with mock.patch.dict(os.environ, self.ENV | (env or {})), \
             mock.patch.object(endpoint, "handle", side_effect=error) as h, \
             mock.patch.object(endpoint.traceback, "print_exc"), \
             mock.patch.object(endpoint.handler, "log_message"):
            c = http.client.HTTPConnection(*server.server_address)
            c.request("POST", "/api/telegram", "{}", {"X-Telegram-Bot-Api-Secret-Token": secret} if secret else {})
            status = c.getresponse().status
            c.close()
        server.server_close()
        return status, h.called

    def test_secret_is_required(self):
        self.assertEqual(self.post("s"), (200, True))
        self.assertEqual(self.post("wrong"), (401, False))
        self.assertEqual(self.post(None), (401, False))
        self.assertEqual(self.post(None, {"TELEGRAM_WEBHOOK_SECRET": ""}), (401, False))

    def test_failure_makes_telegram_retry(self):
        self.assertEqual(self.post("s", error=OSError), (500, True))


if __name__ == "__main__":
    unittest.main()
