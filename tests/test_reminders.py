import http.client
import json
import os
import threading
import unittest
from datetime import datetime, timedelta
from http.server import HTTPServer
from unittest import mock

import api.cron as endpoint
from brain.bot import REMINDERS, handle
from brain.reminders import tick
from brain.sorter import TIMEZONE, Sorted
from tests.test_bot import ME, FakeTelegram, FakeVault, broken, idea, update

DUE = datetime(2027, 1, 1, 9, 1, tzinfo=TIMEZONE)


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()

    def add(self, id, at):
        handle(update(f"text {id}", id=id), ME, self.vault, FakeTelegram(), lambda *a: Sorted("task", f"Task {id}", [], at))

    def tick(self, now=DUE, sort=broken):
        tick(ME, self.vault, self.telegram, sort, now)

    def pending(self):
        return [r["id"] for r in json.loads(self.vault.store[REMINDERS])]

    def test_sends_only_what_is_due_and_only_once(self):
        self.add(1, DUE)
        self.add(2, DUE + timedelta(minutes=1))
        self.tick()
        self.tick()
        self.assertEqual(self.telegram.sent, ["⏰ Task 1\n\ntext 1"])
        self.assertEqual(self.pending(), [2])

    def test_quick_reminder_is_sent_without_leaving_a_note(self):
        u, bot = update("drink"), FakeTelegram()
        for _ in range(2):  # Telegram may deliver twice
            handle(u, ME, self.vault, bot, lambda *a: Sorted("reminder", "Drink", [], DUE))
        self.assertEqual(len(bot.sent), 1)
        self.assertIn("no note saved", bot.sent[0])
        self.tick()
        self.assertEqual(self.telegram.sent, ["⏰ Drink\n\ndrink"])
        self.assertFalse([p for p in self.vault.store if p.endswith(".md")])

    def test_late_quick_reminder_from_inbox_is_kept_as_a_task(self):
        handle(update("drink"), ME, self.vault, FakeTelegram(), broken)
        past = datetime(2020, 1, 1, tzinfo=TIMEZONE)
        self.tick(DUE.replace(minute=15), lambda *a: Sorted("reminder", "Drink", [], past))
        self.assertIn("Tasks/Drink.md", self.vault.store)

    def test_missed_checks_catch_up(self):
        self.add(1, DUE)
        self.tick(DUE + timedelta(days=2))
        self.assertEqual(len(self.telegram.sent), 1)

    def test_failed_send_is_kept_but_does_not_block_others(self):
        self.add(1, DUE)
        self.add(2, DUE)
        real = self.telegram.send

        def flaky(chat, text, undo=None):
            if "Task 1" in text:
                raise OSError
            real(chat, text)

        self.telegram.send = flaky
        with self.assertRaises(OSError):
            self.tick()
        self.assertEqual((self.pending(), len(self.telegram.sent)), ([1], 1))

    def test_conflict_does_not_resend(self):
        self.add(1, DUE)
        self.vault.conflicts = 2
        self.tick()
        self.assertEqual((len(self.telegram.sent), self.pending()), (1, []))

    def test_idle_check_writes_nothing(self):
        before = self.vault.version
        self.tick()
        self.assertEqual(self.vault.version, before)

    def test_unsorted_notes_are_retried_every_15_minutes(self):
        handle(update("a"), ME, self.vault, FakeTelegram(), broken)
        self.tick(sort=idea)
        self.assertEqual(self.telegram.sent, [])
        self.tick(DUE.replace(minute=15), idea)
        self.assertIn("Saved to Ideas: Title", self.telegram.sent[0])
        self.assertIn("Ideas/Title.md", self.vault.store)


class CronEndpointTests(unittest.TestCase):
    ENV = {"CRON_SECRET": "s", "TELEGRAM_USER_ID": "1", "GITHUB_TOKEN": "x", "TELEGRAM_BOT_TOKEN": "x", "GEMINI_API_KEY": "x"}

    def get(self, auth, env=None):
        server = HTTPServer(("127.0.0.1", 0), endpoint.handler)
        threading.Thread(target=server.handle_request, daemon=True).start()
        with mock.patch.dict(os.environ, self.ENV | (env or {})), mock.patch.object(endpoint, "tick") as t, \
             mock.patch.object(endpoint.handler, "log_message"):
            c = http.client.HTTPConnection(*server.server_address)
            c.request("GET", "/api/cron", headers={"Authorization": auth} if auth else {})
            status = c.getresponse().status
            c.close()
        server.server_close()
        return status, t.called

    def test_secret_is_required(self):
        self.assertEqual(self.get("Bearer s"), (200, True))
        for auth in (None, "Bearer wrong", "Bearer "):
            self.assertEqual(self.get(auth), (401, False))
        self.assertEqual(self.get("Bearer ", {"CRON_SECRET": ""}), (401, False))


if __name__ == "__main__":
    unittest.main()
