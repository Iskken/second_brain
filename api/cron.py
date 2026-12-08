"""Vercel function that cron-job.org calls every minute."""
import os
import sys
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from brain.auth import matches
from brain.bot import Telegram
from brain.gemini import BACKUP_MODEL, MODEL
from brain.github import Vault
from brain.reminders import tick
from brain.sorter import TIMEZONE, sort


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if not matches("CRON_SECRET", (self.headers.get("Authorization") or "").removeprefix("Bearer ")):
            return self.finish_with(401)
        try:
            now = datetime.now(TIMEZONE)
            # cron-job.org allows 30 seconds and may disable a job that keeps overrunning,
            # so try one model for a short time, alternating each minute.
            model = (MODEL, BACKUP_MODEL)[now.minute % 2]
            tick(
                int(os.environ["TELEGRAM_USER_ID"]),
                Vault(os.environ.get("VAULT_REPO", "Iskken/Memory_Vault"), os.environ["GITHUB_TOKEN"]),
                Telegram(os.environ["TELEGRAM_BOT_TOKEN"]),
                lambda text, topics, created: sort(
                    text, topics, os.environ["GEMINI_API_KEY"], created, [model], attempts=1, timeout=15
                ),
                now,
            )
        except Exception:
            traceback.print_exc()
            return self.finish_with(500)
        self.finish_with(200)

    def finish_with(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
