"""Score the sorter on samples.jsonl:  python3 -m tests.score [model]   (calls Gemini)"""
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from brain.__main__ import load_env
from brain.sorter import MODEL, SortError, sort

TOPICS = {
    "Acme Robotics": "Everything related to my job and obligations",
    "Career": "Work, jobs, skills, and where I'm heading.",
    "Cooking": "Recipes, food, and nutrition.",
    "Finances": "Saving, spending, and investing.",
    "Fitness": "Training, sport, and physical health.",
    "MSc Applications": "Programmes, deadlines, documents, and scholarships.",
    "Mental Wellbeing": "Mood, habits, stress, and rest.",
    "Tech": "Programming, tools, AI, and projects.",
}

load_env()
model = sys.argv[1] if len(sys.argv) > 1 else MODEL
samples = [json.loads(l) for l in (Path(__file__).parent / "samples.jsonl").open()]
good = errors = 0
took = []
for s in samples:
    start = time.time()
    try:
        r = sort(s["message"], TOPICS, os.environ["GEMINI_API_KEY"], datetime.fromisoformat(s["now"]), [model])
    except SortError as e:
        errors += 1
        print(f"ERROR {s['message'][:60]!r}: {e}")
        continue
    took.append(time.time() - start)
    want = s["remind_at"] or []
    want = [datetime.fromisoformat(t) for t in ([want] if isinstance(want, str) else want)]
    bad = []
    if r.type not in s["types"]:
        bad.append(f"type {r.type}, wanted {'/'.join(s['types'])}")
    if r.type != "reminder" and (missing := set(s["topics"]) - set(r.topics)):
        bad.append(f"missing topics {sorted(missing)}")
    if extra := set(s.get("not_topics", [])) & set(r.topics):
        bad.append(f"wrong topics {sorted(extra)}")
    if r.type != "reminder" and not r.topics and not {"inbox", "inspiration"} & set(s["types"]):
        bad.append("no topics")
    if r.remind_at != want:
        bad.append(f"reminder {r.remind_at}, wanted {want}")
    # Samples without "repeat" must not repeat.
    if (repeat := str(r.repeat or ("other" if r.cannot_repeat else "none"))) != s.get("repeat", "none"):
        bad.append(f"repeat {repeat}, wanted {s.get('repeat', 'none')}")
    good += not bad
    new = [t for t in r.topics if t not in TOPICS]
    print("FAIL" if bad else "ok  ", f"{s['message'][:50]!r} -> {r.type} | {r.title} | {r.topics}",
          f"NEW {new}" if new else "", "; ".join(bad))
    time.sleep(5)  # free-tier rate limit
print(f"\n{model}: {good}/{len(samples)} correct, {errors} errors",
      f"{sum(took) / len(took):.1f}s average" if took else "")
