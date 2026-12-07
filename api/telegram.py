"""Vercel function that Telegram calls for each message."""
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from brain.ask import ask
from brain.auth import matches
from brain.bot import Telegram, handle
from brain.github import Vault
from brain.sorter import sort

MAX_BODY = 1_000_000


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if not matches("TELEGRAM_WEBHOOK_SECRET", self.headers.get("X-Telegram-Bot-Api-Secret-Token")):
            return self.finish_with(401)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= MAX_BODY:
                return self.finish_with(400)
            handle(
                json.loads(self.rfile.read(length)),
                int(os.environ["TELEGRAM_USER_ID"]),
                Vault(os.environ.get("VAULT_REPO", "Iskken/Memory_Vault"), os.environ["GITHUB_TOKEN"]),
                Telegram(os.environ["TELEGRAM_BOT_TOKEN"]),
                lambda text, topics, now: sort(text, topics, os.environ["GEMINI_API_KEY"], now),
                lambda question, notes, reminders: ask(question, notes, reminders, os.environ["GEMINI_API_KEY"]),
            )
        except Exception:
            traceback.print_exc()
            return self.finish_with(500)
        self.finish_with(200)

    def finish_with(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()
