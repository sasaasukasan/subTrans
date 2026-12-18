"""stdout-safe notes: pythonw.exe has sys.stdout/stderr set to None."""
from __future__ import annotations

import sys


def note(msg: str) -> None:
    try:
        stream = sys.stderr or sys.stdout
        if stream is not None:
            stream.write(str(msg) + "\n")
            stream.flush()
    except Exception:
        pass
