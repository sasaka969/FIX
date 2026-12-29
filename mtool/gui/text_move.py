"""Dragging, resizing and rotating the translated text."""
import json
import math

import cv2
import numpy as np
from PIL import Image, ImageChops
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPen, QPixmap
from PySide6.QtWidgets import QApplication

from .. import inpaint
from ..clean import erase_text
from ..render import render
from ..split import resolve_text
from ..typeset import draw_layout, layout


class TextMove:
    def pixmap(self, rgb):
        h, w = rgb.shape[:2]
        return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy())

    def pen(self, color, width):
        pen = QPen(QColor(color), width)
        pen.setCosmetic(True)
        return pen

    # ---- moving text by hand
    def text_of(self, b):
        t = resolve_text([c for c in self.page.bubbles if c.get("active", True)]).get(b["id"], "")
        return "" if t == "-" else t

    def text_rect(self, b):
        """Find the rendered text bounds, caching repeated selections of the same bubble."""
        text = self.text_of(b)
        if not text:
            return None
        font = self.font.currentData()
        key = (b.get("id"), text, str(font), tuple(b["bbox"]),
               tuple(map(tuple, b["contour"])), json.dumps(b.get("adj") or {}, sort_keys=True))
        cache = getattr(self, "_text_rect_cache", None)
        if cache is None:
            cache = self._text_rect_cache = {}
        if key in cache:
            return cache[key]
        blank = Image.new("RGB", (self.img.shape[1], self.img.shape[0]), (128, 128, 128))
        draw_layout(blank, layout(b, text, font, True), font)
        box = ImageChops.difference(blank, Image.new("RGB", blank.size, (128, 128, 128))).getbbox()
        result = (box[0], box[1], box[2] - box[0], box[3] - box[1]) if box else None
        if len(cache) >= 256:
            cache.clear()
        cache[key] = result
        return result

    def handles(self):
        x, y, w, h = self.rect_
        s = 6 / max(self.canvas.transform().m11(), 0.05)
        pts = {
            "nw": QPointF(x, y), "n": QPointF(x + w / 2, y), "ne": QPointF(x + w, y),
            "e": QPointF(x + w, y + h / 2), "se": QPointF(x + w, y + h),
            "s": QPointF(x + w / 2, y + h), "sw": QPointF(x, y + h),
            "w": QPointF(x, y + h / 2),
        }
        return s, pts

    def frame(self):
        scene = self.canvas.scene()
        for item in self.overlay:
            scene.removeItem(item)
        self.overlay = []
        if not self.rect_:
            return
        x, y, w, h = self.rect_
        s, pts = self.handles()
        pen = self.pen("#2f9bff", 2)
        self.overlay = [scene.addRect(x, y, w, h, pen)]
        for point in pts.values():
            self.overlay.append(scene.addRect(point.x() - s, point.y() - s, 2 * s, 2 * s, pen, QColor("#ffffff")))
        # Rotation knob remains above the centre of the top edge.
        knob = QPointF(x + w / 2, y - 4 * s)
        self.overlay.extend([scene.addLine(x + w / 2, y, knob.x(), knob.y(), pen),
                             scene.addEllipse(knob.x() - s, knob.y() - s, 2 * s, 2 * s, pen, QColor("#ffffff"))])

    def grab_text(self, x, y):
        self.drag = None
        if not self.page or self.job:
            return
        reach = 14 / max(self.canvas.transform().m11(), 0.05)
        for i, c in enumerate(self.page.bubbles if self.numbers.isChecked() else []):
            bx, by, bw, _ = c["bbox"]
            if math.hypot(x - (bx + bw), y - by) < reach:
                return self.list.setCurrentRow(i)
        mode = None
        if self.rect_:
            s, pts = self.handles()
            bx, by, w, h = self.rect_
            knob = QPointF(bx + w / 2, by - 4 * s)
            for name, point in pts.items():
                if math.hypot(x - point.x(), y - point.y()) < 2 * s:
                    mode = "resize_" + name
                    break
            if not mode and math.hypot(x - knob.x(), y - knob.y()) < 2 * s:
                mode = "turn"
            elif not mode and bx <= x <= bx + w and by <= y <= by + h:
                mode = "move"
        if not mode:
            def inside(c):
                adj = c.get("adj") or {}
                point = (float(x - adj.get("dx", 0)), float(y - adj.get("dy", 0)))
                return cv2.pointPolygonTest(np.array(c["contour"], np.int32), point, False) >= 0
            hits = [i for i, c in enumerate(self.page.bubbles) if inside(c)]
            if not hits:
                return
            self.list.setCurrentRow(min(hits, key=lambda i: np.prod(self.page.bubbles[i]["bbox"][2:])))
            mode = "move"
        self.drag = {"mode": mode, "from": (x, y), "adj": dict(self.bubble().get("adj") or {}), "rect": tuple(self.rect_) if self.rect_ else None, "back": None}

    def prepare_drag(self):
        b, font = self.bubble(), self.font.currentData()
        text = self.text_of(b)
        if not text or not self.preview.isChecked():
            self.statusBar().showMessage("Type the English and turn on Show translation, then drag it.")
            return False
        self.page.keep()
        rest = render(self.base, [c for c in self.page.bubbles if c is not b], font)
        bgr = cv2.cvtColor(np.asarray(rest), cv2.COLOR_RGB2BGR)
        erase_text(bgr, b, bool((b.get("adj") or {}).get("fill")))
        self.drag["back"] = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        self.drag["lay"] = layout(b, text, font, True)
        return True

    def drag_text(self, x, y):
        if self.job:
            self.drag = None
            return
        d = self.drag
        if not d:
            return
        x0, y0 = d["from"]
        if d["back"] is None:
            if math.hypot(x - x0, y - y0) < 4 / max(self.canvas.transform().m11(), 0.05):
                return  # a click, not a drag
            if not self.prepare_drag():
                self.drag = None
                return
        b, old = self.bubble(), d["adj"]
        adj = dict(old)
        if d["mode"] == "move":
            adj.update(dx=round(old.get("dx", 0) + x - x0), dy=round(old.get("dy", 0) + y - y0))
        elif d.get("rect"):
            rx, ry, w, h = d["rect"]
            cx, cy = d.setdefault("centre", (rx + w / 2, ry + h / 2))
            if d["mode"].startswith("resize_"):
                handle = d["mode"].split("_", 1)[1]
                left, right = handle in ("nw", "w", "sw"), handle in ("ne", "e", "se")
                top, bottom = handle in ("nw", "n", "ne"), handle in ("sw", "s", "se")
                anchor_x = rx + w if left else rx if right else cx
                anchor_y = ry + h if top else ry if bottom else cy
                start_w = max(1.0, abs(x0 - anchor_x)) if left or right else w
                start_h = max(1.0, abs(y0 - anchor_y)) if top or bottom else h
                factor_x = abs(x - anchor_x) / start_w if left or right else 1.0
                factor_y = abs(y - anchor_y) / start_h if top or bottom else 1.0
                if getattr(self, "lock_ratio", None) and self.lock_ratio.isChecked():
                    factor = factor_x if left or right else factor_y
                    if (left or right) and (top or bottom):
                        factor = min(factor_x, factor_y) if (factor_x < 1 or factor_y < 1) else max(factor_x, factor_y)
                    factor_x = factor_y = factor
                adj["scale_x"] = round(min(4, max(0.2, old.get("scale_x", 1) * factor_x)), 3)
                adj["scale_y"] = round(min(4, max(0.2, old.get("scale_y", 1) * factor_y)), 3)
            else:
                turn = math.degrees(math.atan2(y - cy, x - cx) - math.atan2(y0 - cy, x0 - cx))
                adj["angle"] = round((old.get("angle", 0) - turn + 180) % 360 - 180)
        b["adj"] = adj
        frame = d["back"].copy()
        draw_layout(frame, {**d["lay"], "adj": adj}, self.font.currentData())
        self.pix.setPixmap(self.pixmap(np.ascontiguousarray(frame)))
        self.rect_ = self.text_rect(b)
        self.frame()

    def drop_text(self):
        if self.job:
            self.drag = None
            return
        d, self.drag = self.drag, None
        if d and d["back"] is not None:
            self.load_bubble()
            self.save()

    def nudge(self, dx, dy):
        b = self.bubble()
        if b and not self.job:
            adj = b.get("adj") or {}
            b["adj"] = {**adj, "dx": adj.get("dx", 0) + dx, "dy": adj.get("dy", 0) + dy}
            self.load_bubble()
            self.timer.start()

    def reset_text(self):
        b = self.bubble()
        if b and not self.job:
            self.page.keep()
            b["adj"] = {k: v for k, v in (b.get("adj") or {}).items() if k not in ("dx", "dy", "scale", "scale_x", "scale_y", "angle")}
            self.load_bubble()
            self.save()

    # ---- cleanup
    def rebuild(self, redraw=True):
        if not self.page or self.job:
            return
        page, img, strokes = self.page, self.img, list(self.page.erase)

        def done(base):
            if self.page is page:
                self.base = base
                self.cache = None
                self._display_pixmap_key = None
                if redraw:
                    self.load_bubble()
                else:
                    self.draw()

        self.run("Rebuilding cleaned page...", lambda: inpaint.apply_strokes(img, strokes), done)

