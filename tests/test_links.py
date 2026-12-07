import unittest
from datetime import datetime
from unittest import mock

from brain.bot import handle
from brain.links import aliases, resolve, split
from brain.resort import resort
from brain.sorter import TIMEZONE, Sorted
from tests.test_bot import ME, FakeTelegram, FakeVault, broken, idea, update

NOTES = {
    "Topics/Acme Energy AI.md": "---\naliases:\n  - job\n  - work stuff\n---\n",
    "Topics/Career.md": "", "Topics/Finances.md": "", "Topics/MSc Applications.md": "", "Topics/Tech.md": "",
    "Tasks/Plan the robot arm.md": "", "Tasks/Buy robot parts.md": "", "Ideas/Tech.md": "", "README.md": "",
}


class LinkTests(unittest.TestCase):
    def test_split(self):
        for text, expected in {
            "fix bug #tech #job": ("fix bug", ["tech", "job"]),
            "#tech fix #job bug": ("tech fix job bug", ["tech", "job"]),
            "two\nlines\n\n#tech": ("two\nlines", ["tech"]),
            "купить книгу #учёба": ("купить книгу", ["учёба"]),
            "be #1, use C# and http://a.b/#c": ("be #1, use C# and http://a.b/#c", []),
            "a #x #x": ("a", ["x"]),
            "#tech": ("#tech", []),
        }.items():
            self.assertEqual(split(text), expected)

    def test_resolve(self):
        for tag, name in {
            "tech": "Tech", "TECH": "Tech", "msc": "MSc Applications", "acme": "Acme Energy AI", "energyai": "Acme Energy AI",
            "acme_energy_ai": "Acme Energy AI", "job": "Acme Energy AI", "workstuff": "Acme Energy AI",
            "finance": "Finances", "robotarm": "Plan the robot arm",
            "car": "Car", "ai": "Ai", "machine_learning": "Machine learning", "readme": "Readme",
        }.items():
            self.assertEqual(resolve([tag], NOTES), ([name], []), tag)

    def test_ambiguous_tag_is_not_guessed(self):
        links, unclear = resolve(["robot", "tech"], NOTES)
        self.assertEqual(links, ["Tech"])
        self.assertIn("Buy robot parts, Plan the robot arm", unclear[0])

    def test_aliases(self):
        self.assertEqual(aliases("---\naliases: [a, 'b c']\n---\n"), ["a", "b c"])
        self.assertEqual(aliases("---\naliases: a\ntype: x\n---\n"), ["a"])
        self.assertEqual(aliases("---\naliases:\ntype: x\n---\n"), [])
        self.assertEqual(aliases("aliases: a"), [])


class BotLinkTests(unittest.TestCase):
    def setUp(self):
        self.vault, self.telegram = FakeVault(), FakeTelegram()
        self.vault.store.update(NOTES)

    def send(self, text, sort=idea):
        handle(update(text), ME, self.vault, self.telegram, sort)

    def test_only_mentioned_links_are_used(self):
        self.send("hello #career #robotarm")
        note = self.vault.store["Ideas/Title.md"]
        self.assertIn("\nhello\n\nRelated: [[Career]], [[Plan the robot arm]]\n", note)
        self.assertNotIn("Topics/Plan the robot arm.md", self.vault.store)

    def test_guesses_without_tags(self):
        self.send("hello")
        self.assertIn("Related: [[Tech]]", self.vault.store["Ideas/Title.md"])

    def test_unknown_tag_creates_a_topic(self):
        self.send("hello #guitar")
        self.assertIn("Topics/Guitar.md", self.vault.store)

    def test_ambiguity_is_reported(self):
        self.send("hello #robot")
        self.assertIn("Not linked, because #robot could be", self.telegram.sent[0])
        self.assertNotIn("Related", self.vault.store["Ideas/Title.md"])

    def test_links_survive_failed_sorting(self):
        self.send("hello #career", broken)
        self.assertIn("[[Career]]", self.vault.store["Inbox/Unsorted 7.md"])
        resort(self.vault, idea, save=True)
        self.assertIn("\nhello\n\nRelated: [[Career]]\n", self.vault.store["Ideas/Title.md"])

    def test_tagged_quick_reminder_keeps_a_note(self):
        at = datetime(2027, 1, 1, 9, tzinfo=TIMEZONE)
        self.send("stretch #career", lambda *a: Sorted("reminder", "Stretch", [], at))
        self.assertIn("Tasks/Stretch.md", self.vault.store)

    def test_sorter_does_not_see_tags(self):
        seen = mock.Mock(return_value=Sorted("idea", "X"))
        self.send("hello #career", seen)
        self.assertEqual(seen.call_args[0][0], "hello")


if __name__ == "__main__":
    unittest.main()
