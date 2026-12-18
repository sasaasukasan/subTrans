"""Decide when an on-screen subtitle has finished "typing out".

Games reveal dialogue character by character (typewriter effect).  Translating
the first stable-looking frame is wrong: at 180 ms polling a pause of two
frames happens all the time, and we end up translating half a sentence.

The rule here is time based instead: a line is ready when its text has stopped
changing for `hold_ms`.  Lines that end with sentence punctuation may finish
sooner, because doubt about "is more coming?" is much smaller then.
"""
TERMINATORS = ".!?\"'…)]}」』】）"


class Settler:
    def __init__(self, hold_ms: float = 500.0, hold_no_end_ms: float = 1000.0,
                 min_chars: int = 2, min_hits: int = 2):
        self.hold_ms = float(hold_ms)
        self.hold_no_end_ms = float(hold_no_end_ms)
        self.min_chars = int(min_chars)
        self.min_hits = int(min_hits)
        self.text = ""
        self.since = 0.0
        self.hits = 0
        self.committed = ""

    @staticmethod
    def _grew(old: str, new: str) -> bool:
        """True when `new` looks like the same line, revealed further."""
        if not old or not new:
            return True
        if old == new:
            return False
        if old.startswith(new) or new.startswith(old):
            return True
        if len(old) != len(new):
            return True
        # same length, at most two characters differ -> OCR jitter
        diff = sum(1 for a, b in zip(old, new) if a != b)
        return diff > 2

    def feed(self, text: str, now: float) -> bool:
        """Feed one OCR sample; True when `self.text` should be translated."""
        text = (text or "").strip()
        if not text:
            self.text = ""
            self.hits = 0
            return False
        if self._grew(self.text, text):
            self.text = text
            self.since = now
            self.hits = 1
        else:
            self.text = text
            self.hits += 1
        if text == self.committed:
            return False
        if len(text) < self.min_chars or self.hits < self.min_hits:
            return False
        quiet_ms = (now - self.since) * 1000.0
        need = self.hold_ms if text[-1] in TERMINATORS else self.hold_no_end_ms
        return quiet_ms >= need

    def mark_committed(self, text: str):
        self.committed = text

    def reset(self):
        self.text = ""
        self.hits = 0
        self.since = 0.0
