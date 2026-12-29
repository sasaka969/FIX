"""manga-ocr in its own process: loading PyTorch inside the Qt window can hang it."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np

from .config import HERE

_proc = None


def read(image_path, bubbles):
    """Return the bubbles with 'jp' filled. The model stays loaded in the helper for the next call."""
    global _proc
    if _proc is None or _proc.poll() is not None:
        _proc = subprocess.Popen([sys.executable, "-u", "-m", "mtool.reader"], cwd=HERE,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    proc = _proc
    try:
        proc.stdin.write(json.dumps({"image": os.path.abspath(image_path), "bubbles": bubbles}) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
    except OSError:
        line = ""
    if not line:
        raise RuntimeError("The Japanese reader stopped. The black window shows why.")
    reply = json.loads(line)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["bubbles"]


def stop():
    if _proc is not None and _proc.poll() is None:
        _proc.kill()


def serve():
    out, sys.stdout = sys.stdout, sys.stderr  # library messages must not mix into the replies
    from .ocr import ocr_bubbles
    for line in sys.stdin:
        try:
            req = json.loads(line)
            img = cv2.imdecode(np.fromfile(req["image"], np.uint8), cv2.IMREAD_COLOR)
            ocr_bubbles(img, req["bubbles"])
            reply = {"bubbles": req["bubbles"]}
        except Exception as e:
            reply = {"error": f"{type(e).__name__}: {e}"}
        out.write(json.dumps(reply) + "\n")
        out.flush()


if __name__ == "__main__":
    serve()
