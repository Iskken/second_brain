import unittest
from datetime import datetime

from brain import links, priority
from brain.bot import buttons, handle, undo
from brain.sorter import TIMEZONE, Sorted
from tests.test_bot import ME, FakeTelegram, FakeVault, broken, idea, resort, update

NOTE = "---\ntype: task\nsource: telegram\n---\n\nbody\n"


class PriorityTextTests(unittest.TestCase):
    def test_reading_and_stripping(self):
        for text, level, body in (
            ("pay rent !high", "high", "pay rent"), ("!LOW pay rent", "low", "pay rent"), ("pay !med rent", "medium", "pay rent"),
            ("pay !low !high", "high", "pay"), ("wow! so !important and !highly", "none", "wow! so !important and !highly"),
        ):
            self.assertEqual((priority.read(text), priority.strip(text)), (level, body))

    def test_works_with_hashtags_in_any_order(self):
        for text in ("x #a !high", "x !high #a", "!high x #a", "x #a !high #b"):
            body, tags = links.split(text)
            self.assertEqual((body, tags[0]), ("x", "a"))

    def test_write(self):
        high = priority.write(NOTE, "high")
        self.assertEqual(high, "---\ntype: task\nsource: telegram\npriority: high\n---\n\nbody\n")
        self.assertEqual(priority.write(high, "low"), high.replace("high", "low"))
        self.assertEqual(priority.write(high, "none"), NOTE)
        self.assertEqual(priority.write(NOTE, "none"), NOTE)

    def test_write_handles_handmade_notes(self):
        self.assertEqual(priority.write("hi", "low"), "---\npriority: low\n---\n\nhi")
        self.assertEqual(priority.write("hi", "none"), "hi")
        self.assertEqual(priority.write("---\n---\nhi", "low"), "---\npriority: low\n---\nhi")
        self.assertEqual(priority.write("---\r\na: b\r\n---\r\nhi", "low"), "---\r\na: b\r\npriority: low\r\n---\r\nhi")
        self.assertEqual(priority.write("---\npriority:\n  - x\n  - y\na: b\n---\nhi", "low"), "---\na: b\npriority: low\n---\nhi")
        self.assertEqual(priority.write("---\na: b\n---\npriority: x\n", "none"), "---\na: b\n---\npriority: x\n")


class PriorityBotTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()

    def send(self, text="hello", sort=idea):
        handle(update(text), ME, self.vault, self.telegram, sort)

    def tap(self, level, id=7, sender=ME):
        query = {"id": "q", "from": {"id": sender}, "data": f"priority:{id}:{level}", "message": {}}
        handle({"update_id": 99, "callback_query": query}, ME, self.vault, self.telegram, idea)

    def note(self):
        return self.vault.store["Ideas/Title.md"]

    def test_default_is_none(self):
        self.send()
        self.assertNotIn("priority", self.note())
        self.assertEqual(self.telegram.levels, ["none"])

    def test_typed(self):
        self.send("hello !high")
        self.assertIn("priority: high\n", self.note())
        self.assertIn("\nhello\n", self.note())
        self.assertEqual(self.telegram.levels, ["high"])

    def test_buttons_change_it_and_undo_still_works(self):
        self.send()
        self.tap("high")
        self.tap("low")
        self.assertIn("priority: low\n", self.note())
        self.assertEqual(self.telegram.marked, [(7, "high", False), (7, "low", False)])
        self.assertIn("Note removed", undo(7, self.vault))

    def test_button_keeps_edits_and_undo_still_protects_them(self):
        self.send()
        self.vault.store["Ideas/Title.md"] += "mine"
        self.tap("high")
        self.assertIn("priority: high", self.note())
        self.assertTrue(self.note().endswith("mine"))
        self.assertIn("kept it", undo(7, self.vault))

    def test_same_level_writes_nothing(self):
        self.send()
        self.tap("high")
        version = self.vault.version
        self.tap("high")
        self.assertEqual(self.vault.version, version)

    def test_survives_resorting(self):
        self.send("hello !low", broken)
        resort(self.vault)
        self.assertIn("priority: low", self.note())

    def test_button_on_unsorted_note_survives_resorting(self):
        self.send("hello !low", broken)
        self.tap("none")
        self.tap("high")
        resort(self.vault)
        self.assertIn("priority: high", self.note())

    def test_removing_a_typed_priority_survives_resorting(self):
        self.send("hello !low", broken)
        self.tap("none")
        resort(self.vault)
        self.assertNotIn("priority", self.note())

    def test_missing_note_is_explained(self):
        self.send()
        del self.vault.store["Ideas/Title.md"]
        self.tap("high")
        self.tap("high", id=12345)
        self.assertEqual(len(self.telegram.alerts), 2)

    def test_ignores_others_and_bad_levels(self):
        self.send()
        before = dict(self.vault.store)
        self.tap("high", sender=2)
        self.tap("urgent")
        self.assertEqual(self.vault.store, before)

    def test_quick_reminder_has_only_undo(self):
        at = datetime(2027, 1, 1, 9, tzinfo=TIMEZONE)
        self.send("x", lambda *a: Sorted("reminder", "X", [], [at]))
        self.assertEqual(self.telegram.levels, [None])
        self.assertEqual(len(buttons(7, None)["inline_keyboard"]), 1)

    def test_current_level_is_ticked(self):
        labels = [b["text"] for row in buttons(7, "low")["inline_keyboard"] for b in row]
        self.assertEqual(labels, ["🔴 High", "🟡 Medium", "✓ 🔵 Low", "⚪ None", "Done", "Undo"])


if __name__ == "__main__":
    unittest.main()
