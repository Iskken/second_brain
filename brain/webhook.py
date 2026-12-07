"""Point Telegram at the deployed bot:  python3 -m brain.webhook https://your-app.vercel.app"""
import os
import sys

from .__main__ import load_env
from .bot import Telegram

if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
    sys.exit(__doc__)
load_env()
telegram = Telegram(os.environ["TELEGRAM_BOT_TOKEN"])
first_time = not telegram.call("getWebhookInfo")["url"]
telegram.call(
    "setWebhook",
    url=sys.argv[1].rstrip("/") + "/api/telegram",
    secret_token=os.environ["TELEGRAM_WEBHOOK_SECRET"],
    allowed_updates=["message", "callback_query"],
    max_connections=1,
    drop_pending_updates=first_time,  # discard messages sent during setup
)
telegram.call("setMyCommands", commands=[{"command": "ask", "description": "Ask about your notes"}])
info = telegram.call("getWebhookInfo")
print(info["url"], "| last error:", info.get("last_error_message", "none"))
