import json
import unittest
from datetime import datetime, timedelta

from brain import properties, repeats
from brain.bot import REMINDERS, confirmation, handle, undo
from brain.notes import build
from brain.reminders import tick
from brain.repeats import Repeat
from brain.sorter import TIMEZONE, parse
from tests.test_bot import ME, FakeTelegram, FakeVault, broken, update

NOW = datetime(2026, 12, 22, 19, 0, tzinfo=TIMEZONE)  # a Tuesday
THURSDAY = datetime(2026, 12, 24, 13, 0, tzinfo=TIMEZONE)
WEEK = timedelta(days=7)


def at(*parts):
    return datetime(*parts, tzinfo=TIMEZONE)


def sorted_as(**kw):
    data = {"type": "task", "title": "T", "topics": [], "remind_at": ["2026-12-24T13:00"], "repeat": "weekly",
            "repeat_every": 1, "repeat_until": "", **kw}
    return parse(data, [], NOW)


class RepeatTests(unittest.TestCase):
    def test_next_time(self):
        for unit, every, start, now, expected in (
            ("day", 1, at(2026, 1, 1, 9), at(2026, 1, 1, 9), at(2026, 1, 2, 9)),
            ("day", 2, at(2026, 1, 1, 9), at(2026, 1, 4, 9), at(2026, 1, 5, 9)),
            ("week", 2, at(2026, 1, 1, 9), at(2026, 1, 1, 9), at(2026, 1, 15, 9)),
            ("month", 1, at(2026, 1, 31, 9), at(2026, 1, 31, 9), at(2026, 2, 28, 9)),
            ("month", 1, at(2026, 1, 31, 9), at(2026, 2, 28, 9), at(2026, 3, 31, 9)),
            ("month", 3, at(2026, 11, 5, 9), at(2026, 11, 5, 9), at(2027, 2, 5, 9)),
            ("year", 1, at(2028, 2, 29, 9), at(2028, 2, 29, 9), at(2029, 2, 28, 9)),
        ):
            self.assertEqual(Repeat(unit, every).after(start, now), expected)

    def test_same_local_time_after_the_clocks_change(self):
        following = Repeat("week").after(at(2027, 3, 25, 13), at(2027, 3, 25, 13))
        self.assertEqual(following.isoformat(), "2027-04-01T13:00:00+02:00")

    def test_end_and_round_trip(self):
        repeat = Repeat("week", 2, THURSDAY + WEEK)
        self.assertIsNone(repeat.after(THURSDAY, THURSDAY))
        self.assertEqual(repeats.load(repeat.dump()), repeat)
        self.assertEqual(str(repeat), "every 2 weeks until 31 Dec 2026")


class ParseTests(unittest.TestCase):
    def test_weekly_is_kept_as_a_task_and_shown(self):
        note = sorted_as(type="reminder", remind_at=["2026-12-23T13:00"])
        self.assertEqual((note.type, str(note.repeat)), ("task", "every week"))
        self.assertIn("\nRepeats every week", confirmation(note, True))
        text = build("x", note, NOW, [])["Tasks/T.md"]
        self.assertIn("\ndue: 2026-12-23\nrepeat: every week at 13:00\n", text)
        self.assertNotIn("remind_at", text)

    def test_past_start_moves_to_the_next_one(self):
        self.assertEqual(sorted_as(remind_at=["2026-12-17T13:00"]).remind_at, [THURSDAY])

    def test_last_day_is_included(self):
        self.assertEqual(sorted_as(repeat_until="2026-12-24").remind_at, [THURSDAY])
        self.assertEqual(sorted_as(repeat_until="2026-12-23").remind_at, [])

    def test_not_repeating(self):
        self.assertIsNone(sorted_as(repeat="none").repeat)
        self.assertIsNone(sorted_as(type="idea").repeat)
        other = sorted_as(repeat="other")
        self.assertIsNone(other.repeat)
        self.assertIn("can't repeat", confirmation(other, True))

    def test_bad_values_are_refused(self):
        for bad in ({"repeat_every": -1}, {"repeat_every": 10**9}, {"repeat_until": "June"}):
            with self.assertRaises(ValueError):
                sorted_as(**bad)


class RepeatingReminderTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()

    def add(self, **kw):
        handle(update("call"), ME, self.vault, FakeTelegram(), lambda *a: sorted_as(**kw))

    def tick(self, now):
        tick(ME, self.vault, self.telegram, broken, now)

    def pending(self):
        return [datetime.fromisoformat(r["remind_at"]) for r in json.loads(self.vault.store[REMINDERS])]

    def note(self):
        return self.vault.store["Tasks/T.md"]

    def finish(self):
        self.vault.store["Tasks/T.md"] = properties.write(self.note(), "done", "true")

    def tap_stop(self, sender=ME):
        query = {"id": "q", "from": {"id": sender}, "data": "stop:7", "message": {}}
        handle({"update_id": 99, "callback_query": query}, ME, self.vault, self.telegram, broken)

    def test_comes_back_every_week(self):
        self.add()
        for week in range(3):
            self.tick(THURSDAY + week * WEEK)
            self.tick(THURSDAY + week * WEEK + timedelta(minutes=1))
        self.assertEqual(len(self.telegram.sent), 3)
        self.assertEqual(self.telegram.sent[0], "⏰ T\n\ncall\n\nNext: Thu 31 Dec 2026, 13:00")
        self.assertEqual(self.pending(), [THURSDAY + 3 * WEEK])

    def test_missed_ones_are_sent_once(self):
        self.add()
        self.tick(THURSDAY + 2 * WEEK + timedelta(days=1))
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertEqual(self.pending(), [THURSDAY + 3 * WEEK])

    def test_several_days_repeat_separately(self):
        self.add(remind_at=["2026-12-24T13:00", "2026-12-28T13:00"])
        self.tick(THURSDAY)
        self.assertEqual(sorted(self.pending()), [at(2026, 12, 28, 13), THURSDAY + WEEK])

    def test_last_one_has_no_stop_button_and_ends(self):
        self.add(repeat_until="2026-12-31")
        self.tick(THURSDAY)
        self.tick(THURSDAY + WEEK)
        self.assertEqual((len(self.telegram.sent), self.telegram.repeating, self.pending()), (2, [7], []))

    def test_stop_finishes_the_note(self):
        self.add()
        self.tick(THURSDAY)
        self.tap_stop(sender=2)
        self.assertEqual(len(self.pending()), 1)
        self.tap_stop()
        self.tap_stop()
        self.assertEqual(self.telegram.edits, ["Stopped repeating: T", "This reminder has already stopped."])
        self.assertEqual(self.pending(), [])
        self.assertIn("done: true", self.note())
        self.assertNotIn("repeat:", self.note())
        self.assertIn("Note removed", undo(7, self.vault))

    def test_undo_cancels(self):
        self.add()
        self.assertIn("Reminder cancelled", undo(7, self.vault))
        self.assertEqual(self.pending(), [])

    def test_done_is_for_one_day_only(self):
        self.add()
        self.finish()  # before 13:00, so no reminder is needed today
        self.tick(THURSDAY)
        self.assertEqual((self.telegram.sent, self.pending()), ([], [THURSDAY + WEEK]))
        self.tick(THURSDAY + timedelta(days=6))
        self.assertIn("done: true", self.note())
        self.tick(THURSDAY + WEEK - timedelta(hours=12, minutes=59))
        self.assertNotIn("done", self.note())
        self.assertIn("due: 2026-12-31\n", self.note())
        self.tick(THURSDAY + WEEK)
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertIn("due: 2026-12-31\n", self.note())  # still listed after it was sent

    def test_done_long_ago_does_not_hide_a_missed_day(self):
        self.add()
        self.finish()
        self.tick(THURSDAY)
        self.tick(THURSDAY + WEEK + timedelta(days=1))
        self.assertEqual(len(self.telegram.sent), 1)

    def test_twice_a_day_is_one_task(self):
        self.add(remind_at=["2026-12-23T09:00", "2026-12-23T18:00"], repeat="daily")
        self.assertIn("repeat: every day at 09:00, 18:00\n", self.note())
        self.tick(at(2026, 12, 23, 9))
        self.finish()
        self.tick(at(2026, 12, 23, 18))
        self.assertEqual(len(self.telegram.sent), 1)
        self.tick(at(2026, 12, 24, 0, 1))
        self.assertIn("due: 2026-12-24\n", self.note())
        self.assertNotIn("done", self.note())

    def test_day_starts_once_and_survives_a_deleted_note(self):
        self.add()
        self.tick(THURSDAY)
        version = self.vault.version
        for minute in (1, 2, 3):
            self.tick(at(2026, 12, 31, 0, minute))
        self.assertEqual(self.vault.version, version + 1)
        del self.vault.store["Tasks/T.md"]
        self.tick(THURSDAY + WEEK)
        self.tick(THURSDAY + 2 * WEEK)
        self.assertEqual(len(self.telegram.sent), 3)

    def test_bot_changes_do_not_count_as_edits(self):
        self.add()
        self.tick(THURSDAY)
        self.tick(THURSDAY + WEEK)
        self.assertIn("Note removed", undo(7, self.vault))

    def test_conflict_does_not_resend(self):
        self.add()
        self.vault.conflicts = 2
        self.tick(THURSDAY)
        self.assertEqual((len(self.telegram.sent), self.pending()), (1, [THURSDAY + WEEK]))


if __name__ == "__main__":
    unittest.main()
