"""Screen capture: dxcam (DXGI desktop duplication) with an mss/GDI fallback."""
import time

import numpy as np

from .logutil import note


class Capture:
    def __init__(self, backend: str = "auto", output_idx=None):
        self.backend = None
        self.target_hwnd = None
        self._dxcam = None
        self._sct = None
        if backend in ("auto", "dxcam"):
            try:
                import dxcam
                self._dxcam = dxcam.create(output_idx=output_idx, output_color="BGR")
                if self._dxcam is None:
                    raise RuntimeError("dxcam.create returned None")
                self.backend = "dxcam"
            except Exception as e:  # noqa: BLE001
                note(f"[capture] dxcam unavailable ({type(e).__name__}: {e}), falling back to mss")
                self._dxcam = None
        if self._dxcam is None:
            import mss
            self._sct = mss.mss()
            self.backend = "mss"

    def grab(self, box):
        """box=(left, top, right, bottom) physical px -> BGR uint8 array or None."""
        left, top, right, bottom = [int(v) for v in box]
        w, h = right - left, bottom - top
        if w <= 0 or h <= 0:
            return None
        if self._dxcam is not None:
            frame = self._dxcam.grab(region=(left, top, right, bottom))
            return frame  # None when nothing changed since last grab
        img = np.asarray(self._sct.grab({"left": left, "top": top, "width": w, "height": h}))
        return np.ascontiguousarray(img[:, :, :3])

    def is_active(self) -> bool:
        """Screen grabbing only sees the game while it is in front."""
        if self.target_hwnd is None or self._sct is None:
            return True
        from . import win_utils
        return win_utils.is_foreground(self.target_hwnd)

    def close(self):
        try:
            if self._dxcam is not None:
                del self._dxcam
            if self._sct is not None:
                self._sct.close()
        except Exception:
            pass


class FixedSource:
    """Replays a directory of images (for offline testing without the game)."""
    def __init__(self, images):
        self.images = list(images)
        self.i = 0
        self.backend = "images"
        self.target_hwnd = None

    def is_active(self) -> bool:
        return True

    @property
    def exhausted(self) -> bool:
        return self.i >= len(self.images)

    def grab(self, box=None):
        if not self.images or self.i >= len(self.images):
            return None
        path = self.images[self.i]
        from PIL import Image
        img = np.array(Image.open(path).convert("RGB"))[:, :, ::-1].copy()
        self.i += 1
        time.sleep(0.05)
        return img

    def close(self):
        pass
