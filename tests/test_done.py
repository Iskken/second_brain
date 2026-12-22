import json
import unittest
from datetime import datetime, timedelta

from brain import properties
from brain.bot import REMINDERS, handle
from brain.reminders import tick
from brain.sorter import TIMEZONE, Sorted
from tests.test_bot import ME, FakeTelegram, FakeVault, broken, update

DUE = datetime(2027, 1, 1, 9, 1, tzinfo=TIMEZONE)


class DoneTests(unittest.TestCase):
    def test_reading(self):
        for value, finished in (("true", True), ("true ", True), ("false", False), ("", False)):
            self.assertEqual(properties.is_finished(f"---\r\ndone: {value}\r\n---\r\nx"), finished)
        self.assertFalse(properties.is_finished("done: true"))
        self.assertFalse(properties.is_finished("---\na: b\n---\ndone: true\n"))


class DoneReminderTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()
        times = [DUE, DUE + timedelta(days=1)]
        handle(update(), ME, self.vault, FakeTelegram(), lambda *a: Sorted("task", "T", [], times))

    def finish(self, value):
        self.vault.store["Tasks/T.md"] = properties.write(self.vault.store["Tasks/T.md"], "done", value)

    def tick(self, now):
        tick(ME, self.vault, self.telegram, broken, now)

    def test_done_note_is_not_reminded_but_unmarking_brings_later_ones_back(self):
        self.finish("true")
        self.tick(DUE)
        self.assertEqual(self.telegram.sent, [])
        self.assertEqual(len(json.loads(self.vault.store[REMINDERS])), 1)
        self.finish("false")
        self.tick(DUE + timedelta(days=1))
        self.assertEqual(len(self.telegram.sent), 1)

    def test_moved_note_is_still_reminded(self):
        del self.vault.store["Tasks/T.md"]
        self.tick(DUE)
        self.assertEqual(len(self.telegram.sent), 1)


if __name__ == "__main__":
    unittest.main()
