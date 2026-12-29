"""The page view and mouse tools."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

class Canvas(QGraphicsView):
    """The page. What a left drag does depends on the tool: move, box, brush or hand."""
    picked = Signal(float, float)
    boxed = Signal(float, float, float, float)
    stroked = Signal(list)
    grabbed = Signal(float, float)
    dragged = Signal(float, float)
    dropped = Signal()
    nudged = Signal(int, int)
    zoomed = Signal()

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))  # parented, or Python frees it
        self.setRenderHints(QPainter.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.tool, self.brush_px = "move", 20
        self.start = self.last = self.band = self.item = None
        self.trail = []

    def at(self, e):
        return self.mapToScene(e.position().toPoint())

    def drawForeground(self, painter, rect):
        if not self.scene().items():  # nothing open yet: say what to do
            painter.resetTransform()
            painter.setPen(QColor("#9aa0b4"))
            painter.drawText(self.viewport().rect(), Qt.AlignCenter, "Drop pages, a folder or a CBZ here")

    def fit(self):
        if not self.scene().items():
            return
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
        self.zoomed.emit()

    def zoom_by(self, factor, anchor=None):
        """Zoom around a viewport point while keeping that exact page point under it."""
        current = self.transform().m11()
        if current <= 0:
            return
        target = max(0.05, min(8.0, current * float(factor)))
        ratio = target / current
        if abs(ratio - 1.0) < 1e-6:
            return
        anchor = self.viewport().rect().center() if anchor is None else anchor
        scene_point = self.mapToScene(anchor)
        self.scale(ratio, ratio)
        shifted = self.mapFromScene(scene_point)
        delta = shifted - anchor
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + delta.y())
        self.zoomed.emit()

    def zoom_in(self):
        self.zoom_by(1.2)

    def zoom_out(self):
        self.zoom_by(1 / 1.2)

    def wheelEvent(self, e):
        if e.modifiers() & (Qt.AltModifier | Qt.ControlModifier):
            delta = e.angleDelta().y() or e.pixelDelta().y()
            if e.inverted():
                delta = -delta
            if delta:
                self.zoom_by(1.15 ** (delta / 120), e.position().toPoint())
            e.accept()
        else:
            super().wheelEvent(e)

    def keyPressEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            if e.key() in (Qt.Key_Plus, Qt.Key_Equal):
                self.zoom_in()
                e.accept()
                return
            if e.key() == Qt.Key_Minus:
                self.zoom_out()
                e.accept()
                return
        step = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if step and self.tool == "move" and not (e.modifiers() & Qt.ControlModifier):
            k = 10 if e.modifiers() & Qt.ShiftModifier else 1
            self.nudged.emit(step[0] * k, step[1] * k)
            e.accept()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.tool == "hand"):
            self.last = e.position()
        elif e.button() == Qt.LeftButton:
            p = self.start = self.at(e)
            if self.tool == "brush":
                self.trail, self.item = [[int(p.x()), int(p.y())]], None
            elif self.tool == "move":
                self.grabbed.emit(p.x(), p.y())
            elif self.tool == "order":
                self.picked.emit(p.x(), p.y())

    def mouseMoveEvent(self, e):
        if self.last is not None:
            d, self.last = e.position() - self.last, e.position()
            for bar, v in ((self.horizontalScrollBar(), d.x()), (self.verticalScrollBar(), d.y())):
                bar.setValue(bar.value() - int(v))
            return
        if self.start is None:
            return
        p = self.at(e)
        if self.tool == "move":
            self.dragged.emit(p.x(), p.y())
        elif self.tool == "box":
            r = QRectF(self.start, p).normalized()
            if self.band is None:
                pen = QPen(QColor("#ff5d8f"), 2)
                pen.setCosmetic(True)
                self.band = self.scene().addRect(r, pen)
            self.band.setRect(r)
        elif self.tool == "brush":
            self.trail.append([int(p.x()), int(p.y())])
            path = QPainterPath(QPointF(*self.trail[0]))
            for q in self.trail[1:]:
                path.lineTo(*q)
            if self.item is None:
                pen = QPen(QColor(255, 93, 143, 140), self.brush_px, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                self.item = self.scene().addPath(path, pen)
            self.item.setPath(path)

    def mouseReleaseEvent(self, e):
        self.last = None
        if e.button() != Qt.LeftButton or self.start is None:
            return
        a, b = self.start, self.at(e)
        self.start = None
        if self.tool == "brush":
            self.stroked.emit(self.trail)
        elif self.tool == "move":
            self.dropped.emit()
        elif self.tool == "box":
            if self.band is not None:
                self.scene().removeItem(self.band)
                self.band = None
            if abs(a.x() - b.x()) < 8 and abs(a.y() - b.y()) < 8:
                self.picked.emit(a.x(), a.y())
            else:
                self.boxed.emit(a.x(), a.y(), b.x(), b.y())

