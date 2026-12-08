import unittest
from datetime import datetime

from brain.notes import NEW_TOPIC, build, clean_name, describe_topics
from brain.sorter import TIMEZONE, Sorted, parse

NOW = datetime(2026, 12, 7, 10, 30, tzinfo=TIMEZONE)


def answer(**kw):
    return {"type": "task", "title": "T", "topics": [], "remind_at": [], **kw}


class Tests(unittest.TestCase):
    def test_names_cannot_escape_the_vault(self):
        self.assertEqual(clean_name("../../.brain/x"), "brain x")
        self.assertEqual(clean_name("a [[b]]#c|d"), "a b c d")
        self.assertEqual(parse(answer(title="///"), [], NOW).title, "Untitled")

    def test_topics_reuse_existing_spelling(self):
        self.assertEqual(parse(answer(topics=["fitness", "Fitness"]), ["Fitness"], NOW).topics, ["Fitness"])

    def test_reminder_follows_summer_time(self):
        r = parse(answer(remind_at=["2027-04-05T09:00"]), [], NOW)
        self.assertEqual(r.remind_at[0].isoformat(), "2027-04-05T09:00:00+02:00")

    def test_past_or_non_task_reminders_are_dropped(self):
        self.assertEqual(parse(answer(remind_at=["2020-01-01T09:00"]), [], NOW).remind_at, [])
        self.assertEqual(parse(answer(type="idea", remind_at=["2027-04-05T09:00"]), [], NOW).remind_at, [])

    def test_quick_reminder_becomes_a_task_unless_it_will_be_sent_soon(self):
        def kind(at):
            return parse(answer(type="reminder", remind_at=[at] if at else [], topics=["X"]), [], NOW).type

        self.assertEqual(kind("2026-12-07T10:33"), "reminder")
        for at in ("", "2026-12-07T10:00", "2026-12-09T10:00"):
            self.assertEqual(kind(at), "task")

    def test_topic_descriptions(self):
        notes = {
            "Topics/A.md": "---\ntype: topic\n---\n\nMy job\n\nRelated: [[B]]\n",
            "Topics/B.md": "Handwritten",
            "Topics/C.md": NEW_TOPIC,
            "Ideas/D.md": "no",
        }
        self.assertEqual(describe_topics(notes), {"A": "My job", "B": "Handwritten", "C": ""})

    def test_several_reminders(self):
        r = parse(answer(remind_at=["2027-01-03T13:00", "2027-01-02T13:00", "2027-01-02T13:00"]), [], NOW)
        self.assertEqual([t.day for t in r.remind_at], [2, 3])
        text = build("x", r, NOW, [])["Tasks/T.md"]
        self.assertIn("remind_at:\n  - 2027-01-02T13:00:00+01:00\n  - 2027-01-03T13:00:00+01:00\nsource", text)

    def test_unknown_type_is_rejected(self):
        with self.assertRaises(ValueError):
            parse(answer(type="../x"), [], NOW)

    def test_note_never_overwrites_or_shadows(self):
        files = build("hi", Sorted("idea", "Travel", ["Travel"]), NOW, ["Goals/Travel 2.md"])
        self.assertEqual(list(files), ["Ideas/Travel 3.md", "Topics/Travel.md"])

    def test_note_keeps_wording_and_links(self):
        text = build("My *exact* words", Sorted("idea", "X", ["Tech"]), NOW, ["Topics/Tech.md"])["Ideas/X.md"]
        self.assertIn("\nMy *exact* words\n\nRelated: [[Tech]]\n", text)


if __name__ == "__main__":
    unittest.main()
