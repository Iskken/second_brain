"""Call Gemini for a JSON answer."""
import json
import time
import urllib.error
import urllib.request

MODEL = "gemini-3.5-flash-lite"
BACKUP_MODEL = "gemini-3.6-flash"  # used when the main model is overloaded
URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"


class GeminiError(Exception):
    """Gemini gave no usable answer."""


def generate(system, text, schema, api_key, model, attempts=2, timeout=20):
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": schema,
            # Below medium, Flash-Lite often skips topics.
            "thinkingConfig": {"thinkingLevel": "medium"},
        },
    }
    request = urllib.request.Request(
        URL.format(model),
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    for attempt in range(attempts):
        if attempt:
            time.sleep(2)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                answer = json.load(response)
            parts = answer["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
        except urllib.error.HTTPError as e:
            error = GeminiError(f"Gemini returned {e.code}: {e.read().decode(errors='replace')[:300]}")
            if e.code not in (429, 500, 503):
                raise error from e
        except OSError as e:
            error = GeminiError(f"could not reach Gemini: {e}")
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise GeminiError("Gemini returned no answer") from e
    raise error
