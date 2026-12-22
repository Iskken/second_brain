"""Work out when a repeating reminder is next due."""
from calendar import monthrange
from dataclasses import dataclass
from datetime import datetime, timedelta

UNITS = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}
MAX_EVERY = 366


@dataclass
class Repeat:
    unit: str  # one of UNITS' values
    every: int = 1
    until: datetime | None = None  # nothing is sent after this

    def __str__(self):
        text = f"every {self.unit}" if self.every == 1 else f"every {self.every} {self.unit}s"
        return f"{text} until {self.until:%d %b %Y}" if self.until else text

    def after(self, start, now):
        """Return the first time later than now, or None if it has ended.

        Counts from the start, so the 31st becomes the 28th in February but returns to the 31st in March.
        The start's timezone must be a place, not a fixed offset, to stay at the same local time all year.
        """
        n, at = 0, start
        while at <= now:
            n += self.every
            at = add(start, n, self.unit)
        return None if self.until and at > self.until else at

    def dump(self):
        return {"unit": self.unit, "every": self.every, "until": self.until and self.until.isoformat()}


def load(data):
    until = data["until"]
    return Repeat(data["unit"], data["every"], until and datetime.fromisoformat(until))


def add(start, n, unit):
    if unit in ("day", "week"):
        return start + timedelta(days=n * (7 if unit == "week" else 1))
    months = start.year * 12 + start.month - 1 + n * (12 if unit == "year" else 1)
    year, month = months // 12, months % 12 + 1
    return start.replace(year=year, month=month, day=min(start.day, monthrange(year, month)[1]))
