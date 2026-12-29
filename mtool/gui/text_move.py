"""Dragging, resizing and rotating the translated text."""
import json
import math

import cv2
import numpy as np
from PIL import Image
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

    def pixmap_rgba(self, image):
        rgba = np.ascontiguousarray(np.asarray(image.convert("RGBA")))
        h, w = rgba.shape[:2]
        return QPixmap.fromImage(QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy())

    def pen(self, color, width):
        pen = QPen(QColor(color), width)
        pen.setCosmetic(True)
        return pen

    # ---- moving text by hand
    def text_of(self, b):
        t = resolve_text([c for c in self.page.bubbles if c.get("active", True)]).get(b["id"], "")
        return "" if t == "-" else t

    def text_rect(self, b):
        """Find text bounds in a small bubble-local render, not a full-page image."""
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
        lay = layout(b, text, font, True)
        x, y, w, h = b["bbox"]
        adj = b.get("adj") or {}
        cx = lay["cx"] + lay["ox"] + float(adj.get("dx", 0))
        cy = lay["cy"] + lay["oy"] + float(adj.get("dy", 0))
        page_h, page_w = self.img.shape[:2]
        rw, rh = max(w * 5, 320), max(h * 5, 240)
        left = max(0, min(page_w - 1, int(cx - rw / 2)))
        top = max(0, min(page_h - 1, int(cy - rh / 2)))
        right, bottom = min(page_w, left + int(rw)), min(page_h, top + int(rh))
        preview = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
        lay["ox"], lay["oy"] = lay["ox"] - left, lay["oy"] - top
        draw_layout(preview, lay, font)
        box = preview.getchannel("A").getbbox()
        result = (left + box[0], top + box[1], box[2] - box[0], box[3] - box[1]) if box else None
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
        if not self.rect_:
            for item in self.overlay:
                scene.removeItem(item)
            self.overlay = []
            return
        x, y, w, h = self.rect_
        size, pts = self.handles()
        pen = self.pen("#2f9bff", 2)
        if len(self.overlay) != 11:
            for item in self.overlay:
                scene.removeItem(item)
            self.overlay = [scene.addRect(x, y, w, h, pen)]
            for point in pts.values():
                self.overlay.append(scene.addRect(point.x() - size, point.y() - size,
                                                   2 * size, 2 * size, pen, QColor("#ffffff")))
            knob = QPointF(x + w / 2, y - 4 * size)
            self.overlay.extend([scene.addLine(x + w / 2, y, knob.x(), knob.y(), pen),
                                 scene.addEllipse(knob.x() - size, knob.y() - size,
                                                  2 * size, 2 * size, pen, QColor("#ffffff"))])
            return
        self.overlay[0].setRect(x, y, w, h)
        for item, point in zip(self.overlay[1:9], pts.values()):
            item.setRect(point.x() - size, point.y() - size, 2 * size, 2 * size)
        knob = QPointF(x + w / 2, y - 4 * size)
        self.overlay[9].setLine(x + w / 2, y, knob.x(), knob.y())
        self.overlay[10].setRect(knob.x() - size, knob.y() - size, 2 * size, 2 * size)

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
        # Keep the page pixmap fixed during the drag; only redraw a small transparent
        # text layer instead of copying/converting the entire manga page per mouse event.
        self.pix.setPixmap(self.pixmap(np.ascontiguousarray(np.asarray(self.drag["back"]))))
        x, y, w, h = b["bbox"]
        adj = b.get("adj") or {}
        cx = self.drag["lay"]["cx"] + self.drag["lay"]["ox"] + float(adj.get("dx", 0))
        cy = self.drag["lay"]["cy"] + self.drag["lay"]["oy"] + float(adj.get("dy", 0))
        page_h, page_w = self.img.shape[:2]
        rw, rh = max(w * 5, 320), max(h * 5, 240)
        left = max(0, min(page_w - 1, int(cx - rw / 2)))
        top = max(0, min(page_h - 1, int(cy - rh / 2)))
        right, bottom = min(page_w, left + int(rw)), min(page_h, top + int(rh))
        self.drag["crop"] = (left, top, right, bottom)
        self.drag["text_item"] = self.canvas.scene().addPixmap(QPixmap())
        self.drag["text_item"].setTransformationMode(Qt.FastTransformation)
        self.drag["text_item"].setZValue(10)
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
        left, top, right, bottom = d["crop"]
        preview = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
        lay = dict(d["lay"])
        lay["ox"], lay["oy"] = lay["ox"] - left, lay["oy"] - top
        # Translate the small overlay item instead of moving its pixels inside the
        # crop. This keeps long drags smooth without clipping text at the crop edge.
        paint_adj = {**adj, "dx": 0, "dy": 0}
        draw_layout(preview, {**lay, "adj": paint_adj}, self.font.currentData())
        d["text_item"].setPixmap(self.pixmap_rgba(preview))
        d["text_item"].setPos(left + float(adj.get("dx", 0)), top + float(adj.get("dy", 0)))
        # Update the transform frame mathematically; don't scan a full-page image
        # on every mouse movement to find the new text bounds.
        base_rect = d.get("rect")
        if base_rect:
            bx, by, bw, bh = base_rect
            sx = float(adj.get("scale_x", 1.0))
            sy = float(adj.get("scale_y", 1.0))
            cx = bx + bw / 2 + float(adj.get("dx", 0)) - float(old.get("dx", 0))
            cy = by + bh / 2 + float(adj.get("dy", 0)) - float(old.get("dy", 0))
            self.rect_ = (cx - bw * sx / 2, cy - bh * sy / 2, bw * sx, bh * sy)
        self.frame()

    def drop_text(self):
        if self.job:
            self.drag = None
            return
        d, self.drag = self.drag, None
        if d and d["back"] is not None:
            item = d.get("text_item")
            if item is not None:
                self.canvas.scene().removeItem(item)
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

