"""Run:  .venv/bin/python -m unittest discover tests   (Windows: .venv\\Scripts\\python)"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mtool import detect, render  # noqa: E402
from mtool.fonts import find_font  # noqa: E402
from mtool.manual import new_strokes  # noqa: E402
from mtool.inpaint import apply_strokes  # noqa: E402
from mtool.symbols import runs  # noqa: E402


class Smoke(unittest.TestCase):
    def test_desktop_package_imports(self):
        import mtool.app
        import mtool.gui.canvas
        import mtool.gui.project
        self.assertEqual(mtool.__version__, "0.10.1")

    def test_detect_and_render(self):
        page = np.full((1500, 1100, 3), 200, np.uint8)
        cv2.ellipse(page, (550, 750), (230, 190), 0, 0, 360, (255, 255, 255), -1)
        cv2.ellipse(page, (550, 750), (230, 190), 0, 0, 360, (0, 0, 0), 4)
        for col in range(4):
            for row in range(6):
                cv2.putText(page, "EHKM"[row % 4], (470 + col * 45, 670 + row * 32), 0, 0.9, (0, 0, 0), 2)
        bubbles = detect(page, detector="classic")
        self.assertEqual(len(bubbles), 1)
        bubbles[0]["en"] = "Hello there"
        self.assertEqual(render(page, bubbles).size, (1100, 1500))

    def test_brush_erases_only_where_painted(self):
        page = np.full((300, 300, 3), 255, np.uint8)
        cv2.circle(page, (100, 100), 6, (0, 0, 0), -1)
        cv2.circle(page, (220, 220), 6, (0, 0, 0), -1)
        out = apply_strokes(page, [{"points": [[100, 100]], "size": 30}])
        self.assertGreater(out[100, 100, 0], 240)
        self.assertEqual(out[220, 220, 0], 0)

    def test_only_new_lines_are_used(self):
        used = np.zeros((200, 200), np.uint8)
        cv2.line(used, (10, 100), (190, 100), 1, 8)  # an old red line
        both = used.copy()
        cv2.line(both, (100, 10), (100, 190), 1, 8)  # a new one crossing it
        new = new_strokes(both, used)
        self.assertEqual(new[100, 30], 0)  # old line ignored
        self.assertEqual(new[100, 100], 1)  # no gap where they cross
        self.assertEqual(new[30, 100], 1)

    def test_text_is_kept_when_split_by_font(self):
        font = find_font()
        parts = runs(font, "Yes~ \u2665")
        self.assertEqual("".join(piece for _, piece in parts), "Yes~ \u2665")

    def test_canvas_zoom_controls_and_anchor(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication
        from mtool.gui.canvas import Canvas

        app = QApplication.instance() or QApplication([])
        view = Canvas()
        view.resize(640, 480)
        view.scene().setSceneRect(0, 0, 3000, 3000)
        view.scene().addRect(0, 0, 3000, 3000)
        view.show()
        app.processEvents()

        anchor = QPoint(300, 220)
        before = view.mapToScene(anchor)
        view.zoom_in()
        app.processEvents()
        self.assertGreater(view.transform().m11(), 1.0)
        after = view.mapToScene(anchor)
        self.assertAlmostEqual(before.x(), after.x(), delta=2.0)
        self.assertAlmostEqual(before.y(), after.y(), delta=2.0)

        view.zoom_out()
        self.assertAlmostEqual(view.transform().m11(), 1.0, delta=0.02)
        view.zoom_by(1000)
        self.assertLessEqual(view.transform().m11(), 8.0001)
        view.zoom_by(0.00001)
        self.assertGreaterEqual(view.transform().m11(), 0.0499)
        view.close()

    def test_merge_split_pieces_keeps_first_translation(self):
        from mtool.split import merge_pieces

        first = {
            "id": 1, "kind": "bubble", "group": 1, "en": "Good | morning",
            "active": True, "bbox": [10, 10, 21, 21],
            "contour": [[10, 10], [30, 10], [30, 30], [10, 30]],
            "text_boxes": [],
        }
        second = {
            "id": 2, "kind": "bubble", "group": 1, "en": "",
            "active": True, "bbox": [32, 10, 21, 21],
            "contour": [[32, 10], [52, 10], [52, 30], [32, 30]],
            "text_boxes": [],
        }
        merged = merge_pieces([first, second])
        self.assertEqual(merged["id"], 1)
        self.assertEqual(merged["en"], "Good | morning")
        self.assertEqual(merged["active"], True)


if __name__ == "__main__":
    unittest.main()
