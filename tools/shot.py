"""Screenshot helper: python tools/shot.py out.png [x y w h]"""
import sys

import cv2
import mss
import numpy as np

out = sys.argv[1] if len(sys.argv) > 1 else "out/shot.png"
with mss.mss() as s:
    img = np.array(s.grab(s.monitors[1]))[:, :, :3]
if len(sys.argv) >= 6:
    x, y, w, h = (int(v) for v in sys.argv[2:6])
    img = img[y:y + h, x:x + w]
cv2.imwrite(out, img)
print(f"{out} {img.shape[1]}x{img.shape[0]}")
