import unittest
from unittest import mock

from brain import ask as module
from brain.ask import gather, present
from brain.bot import ASK_PROMPT, handle
from tests.test_bot import ME, FakeTelegram, FakeVault, idea, update


class AskTests(unittest.TestCase):
    def run_bot(self, text, ask, sender=ME):
        vault, telegram = FakeVault(), FakeTelegram()
        vault.store["Ideas/A.md"] = "a"
        handle(update(text, sender=sender), ME, vault, telegram, idea, ask)
        return vault.store, telegram

    def test_answers_without_saving_or_undo(self):
        for text in ("/ask what?", "/ASK what?", "/ask\nwhat?", "/ask@my_bot what?"):
            store, telegram = self.run_bot(text, lambda q, notes, reminders: f"{q} {list(notes)}")
            self.assertEqual(telegram.sent, ["what? ['Ideas/A.md']"])
            self.assertEqual(telegram.buttons, [None])
            self.assertEqual(list(store), ["Ideas/A.md"])

    def test_bare_ask_prompts_and_the_reply_is_the_question(self):
        self.assertEqual(self.run_bot("/ask", None)[1].sent, [ASK_PROMPT])
        for is_bot, text, saved in ((True, ASK_PROMPT, False), (True, "Saved to Ideas", True), (False, ASK_PROMPT, True)):
            vault, telegram = FakeVault(), FakeTelegram()
            u = update("what?")
            u["message"]["reply_to_message"] = {"text": text, "from": {"is_bot": is_bot}}
            handle(u, ME, vault, telegram, idea, lambda q, *a: f"answer to {q}")
            self.assertEqual(bool(vault.store), saved)
            self.assertEqual(telegram.sent[0] == "answer to what?", not saved)

    def test_similar_word_is_a_normal_note(self):
        self.assertIn("Saved", self.run_bot("/asking around", None)[1].sent[0])

    def test_strangers_get_nothing(self):
        self.assertEqual(self.run_bot("/ask x", lambda *a: "secret", sender=2)[1].sent, [])

    def test_failure_is_reported_not_retried(self):
        def fail(*a):
            raise RuntimeError

        with mock.patch("brain.bot.traceback"):
            self.assertIn("try again", self.run_bot("/ask x", fail)[1].sent[0])

    def test_tries_again_when_both_models_fail(self):
        answers = [module.GeminiError(), module.GeminiError(), '{"answer": "Yes", "sources": []}']
        with mock.patch.object(module, "generate", side_effect=answers), mock.patch("builtins.print"):
            self.assertEqual(module.ask("q", {}, [], "k"), "Yes")

    def test_gives_up_in_time(self):
        with mock.patch.object(module, "generate", side_effect=module.GeminiError()) as g, \
             mock.patch.object(module, "LAST_START", -1), mock.patch("builtins.print"):
            with self.assertRaises(module.GeminiError):
                module.ask("q", {}, [], "k")
        self.assertEqual(g.call_count, 1)

    def test_invented_sources_are_dropped(self):
        text = present({"answer": "Yes", "sources": ["Ideas/A.md", "Ideas/Fake.md", "Ideas/A.md"]}, {"Ideas/A.md": ""}, 0)
        self.assertEqual(text, "Yes\n\nFrom your notes:\n• A")

    def test_long_answer_fits_telegram(self):
        notes = {f"Ideas/{i:080}.md": "" for i in range(50)}
        self.assertLess(len(present({"answer": "word " * 5000, "sources": list(notes)}, notes, 3)), 4096)

    def test_oldest_notes_are_dropped_first(self):
        notes = {f"Ideas/{y}.md": f"created: {y}-01-01\n" + "x" * 50 for y in (2025, 2027, 2026)}
        with mock.patch.object(module, "MAX_NOTES", 250):
            text, left_out = gather("q", notes, [])
        self.assertEqual(left_out, 1)
        self.assertNotIn("2025", text)

    def test_hidden_files_are_not_sent(self):
        self.assertNotIn("zzz", gather("q", {".trash/x.md": "zzz", "README.md": "zzz"}, [])[0])


if __name__ == "__main__":
    unittest.main()
