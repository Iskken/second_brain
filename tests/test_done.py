import json
import unittest
from datetime import datetime, timedelta

from brain import properties
from brain.bot import REMINDERS, buttons, handle, undo
from brain.reminders import tick
from brain.sorter import TIMEZONE, Sorted
from tests.test_bot import ME, FakeTelegram, FakeVault, broken, idea, update

DUE = datetime(2027, 1, 1, 9, 1, tzinfo=TIMEZONE)
NOTE = "Ideas/Title.md"


class DoneTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()

    def send(self, text="hello", sort=idea):
        handle(update(text), ME, self.vault, self.telegram, sort)

    def press(self, data, sender=ME):
        query = {"id": "q", "from": {"id": sender}, "data": data, "message": {}}
        handle({"update_id": 99, "callback_query": query}, ME, self.vault, self.telegram, idea)

    def test_button_marks_and_unmarks(self):
        self.send()
        before = self.vault.store[NOTE]
        self.press("done:7:yes")
        self.press("done:7:yes")  # Telegram may deliver twice
        self.assertIn("\ndone: true\n---\n", self.vault.store[NOTE])
        self.press("done:7:no")
        self.assertEqual(self.vault.store[NOTE], before)
        self.assertEqual([m[2] for m in self.telegram.marked], [True, True, False])

    def test_done_and_priority_keep_each_other(self):
        self.send("hello !high")
        self.press("done:7:yes")
        self.press("priority:7:low")
        self.assertEqual(self.telegram.marked, [(7, "high", True), (7, "low", True)])
        self.assertIn("done: true\npriority: low\n", self.vault.store[NOTE])

    def test_buttons_show_what_was_set_in_obsidian(self):
        self.send()
        self.vault.store[NOTE] = properties.write(self.vault.store[NOTE], "priority", "high")
        self.press("done:7:yes")
        self.assertEqual(self.telegram.marked, [(7, "high", True)])

    def test_undo_still_works_but_protects_edits(self):
        self.send()
        self.press("done:7:yes")
        self.assertIn("Note removed", undo(7, self.vault))
        handle(update(id=8), ME, self.vault, self.telegram, idea)
        self.vault.store[NOTE] += "mine"
        self.press("done:8:yes")
        self.assertIn("kept it", undo(8, self.vault))

    def test_survives_sorting_later(self):
        self.send(sort=broken)
        self.press("done:7:yes")
        tick(ME, self.vault, self.telegram, idea, DUE.replace(minute=0))
        self.assertIn("done: true", self.vault.store[NOTE])
        self.assertEqual(self.telegram.done, [False, True])

    def test_missing_note_others_and_bad_data(self):
        self.send()
        before = dict(self.vault.store)
        self.press("done:7:yes", sender=2)
        self.press("done:7:maybe")
        self.assertEqual(self.vault.store, before)
        self.press("done:12345:yes")
        self.assertEqual(len(self.telegram.alerts), 1)

    def test_button_offers_the_opposite(self):
        for done, text, data in ((False, "Done", "done:7:yes"), (True, "✓ Done", "done:7:no")):
            self.assertEqual(buttons(7, "none", done)["inline_keyboard"][-1][0], {"text": text, "callback_data": data})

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
        self.vault.store["Tasks/T.md"] = properties.set_finished(self.vault.store["Tasks/T.md"], value)

    def tick(self, now):
        tick(ME, self.vault, self.telegram, broken, now)

    def test_done_note_is_not_reminded_but_unmarking_brings_later_ones_back(self):
        self.finish(True)
        self.tick(DUE)
        self.assertEqual(self.telegram.sent, [])
        self.assertEqual(len(json.loads(self.vault.store[REMINDERS])), 1)
        self.finish(False)
        self.tick(DUE + timedelta(days=1))
        self.assertEqual(len(self.telegram.sent), 1)

    def test_moved_note_is_still_reminded(self):
        del self.vault.store["Tasks/T.md"]
        self.tick(DUE)
        self.assertEqual(len(self.telegram.sent), 1)


if __name__ == "__main__":
    unittest.main()
