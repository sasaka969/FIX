"""Desktop app. All image work is done by the same engine as the web UI and the commands."""
import copy
import json
import os
import sys
import time
import traceback
import zipfile
from pathlib import Path
import cv2
import numpy as np
from PySide6.QtCore import QSettings, Qt, QTimer, QPointF, QSize
from PySide6.QtGui import QActionGroup, QIcon, QAction, QColor, QImage, QKeySequence, QPen, QPixmap, QPolygonF, QShortcut
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsSimpleTextItem, QHBoxLayout, QToolBar, QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QLabel, QListWidget, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget)
from . import inpaint, reader
from .classic import bubble_at
from .gui.canvas import Canvas
from .gui.export import Export
from PySide6.QtWidgets import QMenu, QScrollArea, QSizePolicy, QToolButton
from .gui import theme
from .gui.job import Job
from .gui.order import BubbleList, Order, number
from .gui.project import Page, natural, read, unpack
from .gui.text_actions import TextActions
from .gui.text_move import TextMove
from .config import IMAGE_EXT
from .detect import detect
from .fonts import find_font, list_fonts
from .manual import custom_region
from .ocr import _ocr_crop, ocr_available
from .render import render
from .split import auto_cut, merge_pieces, resolve_text, split_bubble

class Window(Order, TextMove, TextActions, Export, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("mangatool")
        self.resize(1360, 880)
        self.setAcceptDrops(True)
        self.pages, self.page, self.img, self.current, self.job, self.loading = [], None, None, -1, None, False
        self._pending_page_row = None
        self.drag, self.rect_, self.pix, self.overlay = None, None, None, []
        self.cache = None
        self._display_pixmap_key, self._display_pixmap = None, None
        self.preview_job, self._preview_pending, self._preview_key, self._preview_active_key = None, None, None, None
        self.clicked = []
        self.store = QSettings("mangatool", "mangatool")
        self.timer = QTimer(singleShot=True, interval=400)
        self.timer.timeout.connect(self.refresh)

        def act(text, key, fn=None, **kw):
            a = QAction(text, self, **kw)
            if key:
                a.setShortcut(QKeySequence(key))
                a.setToolTip(f"{text} ({key})")
            if fn:
                a.triggered.connect(lambda _=False, f=fn: f())
            return a

        openf = act("Open files", "Ctrl+O", self.open_files)
        opend = act("Open folder", "Ctrl+Shift+O", self.open_folder)
        det = act("Detect", "Ctrl+D", self.detect_page)
        jp = act("Read Japanese", "Ctrl+R", self.read_japanese)
        tr = act("Translate", "Ctrl+G", lambda: self.translate_pages(False))
        run = act("Translate all pages", "Ctrl+Shift+G", lambda: self.translate_pages(True))
        exports = [act("Export images", "Ctrl+E", self.export), act("Export CBZ", "Ctrl+Shift+E", lambda: self.export(True)),
                   act("Export PDF", "Ctrl+Shift+P", lambda: self.export("pdf"))]
        zoom_out = act("Zoom out", "Ctrl+-", lambda: self.canvas.zoom_out())
        zoom_in = act("Zoom in", "Ctrl+=", lambda: self.canvas.zoom_in())
        fit_page = act("Fit page", "Ctrl+0", lambda: self.canvas.fit())
        merge = act("Merge split bubble", "Ctrl+Shift+J", self.merge_split)
        self.preview = act("Show translation", "Ctrl+T", checkable=True, checked=True)
        self.preview.toggled.connect(lambda _: self.draw())
        self.numbers = act("Show bubble numbers", "", checkable=True, checked=True)
        self.numbers.toggled.connect(lambda _: self.draw())
        self.rtl = act("Right-to-left reading", "", checkable=True, checked=True)
        self.ai = act("AI cleanup (LaMa)", "", checkable=True)
        self.ai.toggled.connect(self.set_ai)
        self.lock_ratio = act("Lock transform proportions", "", checkable=True)
        menus = (("File", [openf, opend, *exports]),
                 ("Edit", [act("Undo", "Ctrl+Z", self.undo), act("Split bubble", "Ctrl+J", self.split), merge,
                           act("Copy Japanese", "Ctrl+Shift+C", self.copy_jp), act("Paste translations", "Ctrl+Shift+V", self.paste_en), self.lock_ratio]),
                 ("Page", [det, act("Detect all pages", "Ctrl+Shift+D", self.detect_all), jp, tr, run, self.rtl]),
                 ("View", [zoom_in, zoom_out, fit_page, self.preview, self.numbers]),
                 ("Settings", [act("Translation settings", "Ctrl+,", self.settings), self.ai]))
        for name, actions in menus:
            self.menuBar().addMenu(name).addActions(actions)
        for a, name, colour, short in ((openf, "open", theme.AMBER, "Open"), (opend, "folder", theme.AMBER, "Folder"),
                                       (det, "detect", theme.SKY, "Detect"), (jp, "read", theme.VIOLET, "Read Japanese"),
                                       (tr, "translate", theme.PINK, "Translate"), (run, "run", theme.DARK, "Translate all"),
                                       (self.preview, "eye", theme.TEXT, "Show translation")):
            a.setIcon(theme.icon(name, colour))
            a.setIconText(short)
        top = self.addToolBar("Workflow")
        top.setMovable(False)
        top.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        top.addActions([openf, opend])
        top.addSeparator()
        top.addActions([det, jp, tr, run])
        top.widgetForAction(run).setObjectName("primary")
        top.addSeparator()
        export = QToolButton(text="Export", popupMode=QToolButton.InstantPopup,
                             toolButtonStyle=Qt.ToolButtonTextBesideIcon)
        export.setIcon(theme.icon("export", theme.GREEN))
        menu = QMenu(export)
        menu.addActions(exports)
        export.setMenu(menu)
        top.addWidget(export)
        gap = QWidget()
        gap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        top.addWidget(gap)
        top.addAction(self.preview)
        top.addSeparator()
        top.addActions([zoom_out, zoom_in, fit_page])

        self.thumbs = QListWidget()
        self.thumbs.setIconSize(QSize(56, 80))
        self.thumbs.currentRowChanged.connect(self.show_page)
        self.canvas = Canvas()
        rail = QToolBar()
        rail.setOrientation(Qt.Vertical)
        rail.setObjectName("rail")
        rail.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        group, self.tools = QActionGroup(self), {}
        for name, text, key in (("move", "Move", "V"), ("box", "Box", "M"), ("brush", "Brush", "B"), ("hand", "Hand", "H"), ("order", "Order", "N")):
            a = self.tools[name] = act(text, key, checkable=True)
            a.toggled.connect(lambda on, n=name: on and self.set_tool(n))
            a.setIcon(theme.icon(name))
            group.addAction(a)
            rail.addAction(a)
        self.brush = self.tools["brush"]
        self.brush_size = QSpinBox(minimum=4, maximum=200, value=20, prefix="Brush ", suffix=" px  ([ ])", buttonSymbols=QSpinBox.NoButtons)
        self.brush_size.valueChanged.connect(lambda v: setattr(self.canvas, "brush_px", v))
        self.canvas.picked.connect(self.pick)
        self.canvas.boxed.connect(self.add_box)
        self.canvas.stroked.connect(self.add_stroke)
        self.canvas.grabbed.connect(self.grab_text)
        self.canvas.dragged.connect(self.drag_text)
        self.canvas.dropped.connect(self.drop_text)
        self.canvas.nudged.connect(self.nudge)
        middle = QWidget()
        mid = QVBoxLayout(middle)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.addWidget(self.brush_size)
        row = QHBoxLayout()
        row.addWidget(rail)
        row.addWidget(self.canvas, 1)
        mid.addLayout(row)

        self.crop = QLabel(alignment=Qt.AlignCenter)
        read_crop_button = QPushButton("Read any text from clipboard crop")
        read_crop_button.setToolTip("Copy a crop with Win+Shift+S, then read floating text and sound effects.")
        read_crop_button.clicked.connect(self.read_clipboard_crop)
        self.list = BubbleList()
        self.list.reordered.connect(self.apply_list_order)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self.load_bubble)
        self.jp, self.en = QPlainTextEdit(readOnly=True), QPlainTextEdit()
        self.jp.setMaximumHeight(70)
        self.en.setMaximumHeight(90)
        self.jp.setPlaceholderText("Press Read Japanese (Ctrl+R). It installs the reader the first time.")
        self.en.setPlaceholderText("Translation. Ctrl+Enter goes to the next bubble. - protects it, | breaks a split.")
        self.en.textChanged.connect(self.edit)
        self.use = QCheckBox("Use this bubble")
        self.use.toggled.connect(self.edit)
        self.font = QComboBox()
        first = find_font()
        system = [Path("C:/Windows/Fonts") / n for n in ("comicbd.ttf", "arialbd.ttf")]
        for f in [*(list_fonts() or [Path(first)]), *(p for p in system if p.exists())]:
            self.font.addItem(f.stem.replace("_", " "), str(f))
        self.font.currentIndexChanged.connect(lambda _: self.draw())
        form = QFormLayout()
        self.spins = {}
        for key, label, lo, hi in (("scale", "Text size %", 20, 400), ("angle", "Rotate", -180, 180),
                                   ("dx", "Move right", -5000, 5000), ("dy", "Move down", -5000, 5000)):
            sp = self.spins[key] = QSpinBox(minimum=lo, maximum=hi, buttonSymbols=QSpinBox.NoButtons)
            sp.valueChanged.connect(self.edit)
            form.addRow(label, sp)
        sp = self.spins["spacing"] = QSpinBox(minimum=60, maximum=200, value=100, buttonSymbols=QSpinBox.NoButtons)
        sp.valueChanged.connect(self.edit)
        self.color, self.outline = QComboBox(), QComboBox()
        self.color.addItems(["black", "white"])
        self.outline.addItems(["auto", "on", "off"])
        for box in (self.color, self.outline):
            box.currentTextChanged.connect(self.edit)
        for label, w in (("Line spacing %", sp), ("Text colour", self.color), ("Outline", self.outline),
                         ("Font", self.font)):
            form.addRow(label, w)
        reset, delete = QPushButton("Reset text position"), QPushButton("Delete bubble")
        reset.clicked.connect(self.reset_text)
        delete.clicked.connect(self.delete)
        side = QWidget()
        col = QVBoxLayout(side)
        copy_button, paste_button = QPushButton("Copy all Japanese"), QPushButton("Paste translations")
        copy_button.clicked.connect(lambda _=False: self.copy_jp())
        paste_button.clicked.connect(lambda _=False: self.paste_en())
        buttons = QHBoxLayout()
        buttons.addWidget(copy_button)
        buttons.addWidget(paste_button)
        moves = QHBoxLayout()
        for text, step in (("Move up  (Alt+↑)", -1), ("Move down  (Alt+↓)", 1)):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, v=step: self.move_bubble(v))
            moves.addWidget(button)
        for key, step in (("Alt+Up", -1), ("Alt+Down", 1)):
            QShortcut(QKeySequence(key), self, lambda v=step: self.move_bubble(v))
        def section(title):
            col.addWidget(QLabel(title, objectName="section"))
        self.list.setMinimumHeight(150)
        delete.setObjectName("danger")
        section("Bubbles")
        col.addWidget(self.list)
        col.addLayout(moves)
        section("Original")
        for w in (self.crop, self.jp):
            col.addWidget(w)
        col.addWidget(read_crop_button)
        col.addLayout(buttons)
        section("Translation")
        col.addWidget(self.en)
        col.addWidget(self.use)
        section("Text style")
        col.addLayout(form)
        col.addWidget(reset)
        col.addWidget(delete)
        scroll = QScrollArea(widgetResizable=True)  # short screens scroll instead of clipping
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(side)
        scroll.setMinimumWidth(320)
        split = QSplitter()
        for w in (self.thumbs, middle, scroll):
            split.addWidget(w)
        split.setSizes([200, 820, 340])
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)
        QShortcut(QKeySequence(Qt.Key_Delete), self.canvas, self.delete, context=Qt.WidgetShortcut)
        for key, step in (("[", -4), ("]", 4)):
            QShortcut(QKeySequence(key), self.canvas, lambda v=step: self.brush_size.setValue(
                self.brush_size.value() + v), context=Qt.WidgetShortcut)
        for key, step in (("Ctrl+Return", 1), ("Ctrl+Shift+Return", -1)):
            QShortcut(QKeySequence(key), self, lambda v=step: self.select(self.list.currentRow() + v))
        QShortcut(QKeySequence("Ctrl+Up"), self, lambda: self.canvas.horizontalScrollBar().setValue(
            self.canvas.horizontalScrollBar().value() - max(40, self.canvas.horizontalScrollBar().singleStep() * 5)))
        QShortcut(QKeySequence("Ctrl+Down"), self, lambda: self.canvas.horizontalScrollBar().setValue(
            self.canvas.horizontalScrollBar().value() + max(40, self.canvas.horizontalScrollBar().singleStep() * 5)))
        for key, step in (("Alt+Right", 1), ("Alt+Left", -1)):
            QShortcut(QKeySequence(key), self, lambda v=step: self.thumbs.setCurrentRow(
                max(0, min(len(self.pages) - 1, self.current + v))))
        self.stop_button = QPushButton("Stop reading", visible=False)
        self.stop_button.clicked.connect(lambda _=False: reader.stop())
        self.zoom = QLabel()
        self.canvas.zoomed.connect(lambda: self.zoom.setText(f"{self.canvas.transform().m11():.0%}"))
        self.statusBar().addPermanentWidget(self.stop_button)
        self.statusBar().addPermanentWidget(self.zoom)
        self.set_tool("move")
        self.statusBar().showMessage("Drop pages, a folder or a CBZ here.")

    # ---- opening
    def open_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open pages", "", "Pages (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.cbz *.zip)")
        self.load(files)

    def open_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Open folder")
        if folder:
            self.load([folder])

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load([u.toLocalFile() for u in e.mimeData().urls()])

    def load(self, names):
        if not names or self.job:
            return
        found = []
        try:
            for p in map(Path, names):
                if p.is_dir():
                    found += sorted((q for q in p.iterdir() if q.suffix.lower() in IMAGE_EXT
                                     and not q.stem.endswith(("_en", "_preview"))), key=natural)
                elif p.suffix.lower() in (".cbz", ".zip"):
                    found += unpack(p)
                elif p.suffix.lower() in IMAGE_EXT:
                    found.append(p)
        except (OSError, zipfile.BadZipFile, RuntimeError) as e:
            return self.error(str(e))
        if not found:
            return self.error("No pages found there.")
        self.save()
        self.page, self.current = None, -1
        self.pages = [Page(p) for p in found]
        self.thumbs.clear()
        for p in self.pages:
            self.thumbs.addItem(p.path.name)
            item = self.thumbs.item(self.thumbs.count() - 1)
            # Let Qt load a thumbnail when the row is painted; do not decode every page up front.
            item.setIcon(QIcon(str(p.path)))
            self.tag(item, p)
        self.thumbs.setCurrentRow(0)

    def show_page(self, row):
        if not 0 <= row < len(self.pages):
            return
        if self.job:
            # Keep the newest requested page; do not silently discard navigation
            # while a previous page is loading, detecting, or being read.
            self._pending_page_row = row
            return
        self.timer.stop()
        self.save()
        self._preview_key = None
        self._preview_pending = None
        self.cache = None
        self._display_pixmap_key = None
        page = self.pages[row]
        previous = (self.page, self.img, self.base if hasattr(self, "base") else None, self.current)
        self.page, self.current = page, row

        def work():
            img = read(page.path)
            return img, inpaint.apply_strokes(img, page.erase)

        def done(result):
            if self.page is not page:
                return
            self.img, self.base = result
            self.cache = None
            self._display_pixmap_key = None
            self.fill()
            self.canvas.fit()
            if page.locked:
                self.error(f"{page.json.name} is not readable. Changes to this page will not be saved.")

        def failed():
            self.page, self.img, old_base, self.current = previous
            if old_base is not None:
                self.base = old_base
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(self.current)
            self.thumbs.blockSignals(False)

        self.run(f"Loading {page.path.name}...", work, done, failed)

    # ---- view
    def label(self, b):
        return f"{b['id']}.  {' '.join((b.get('en') or b.get('jp') or '(empty)').split())[:40]}"

    def fill(self, row=0):
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([self.label(b) for b in self.page.bubbles])
        for i, b in enumerate(self.page.bubbles):
            self.list.item(i).setData(Qt.UserRole, b["id"])
        self.list.blockSignals(False)
        self.list.setCurrentRow(min(row, len(self.page.bubbles) - 1))
        self.load_bubble()

    def bubble(self):
        row = self.list.currentRow()
        return self.page.bubbles[row] if self.page and 0 <= row < len(self.page.bubbles) else None

    def select(self, row):
        if 0 <= row < self.list.count():
            self.list.setCurrentRow(row)
            self.en.setFocus()

    def load_bubble(self, *_):
        if self.job:
            return
        b, self.loading = self.bubble(), True
        adj = (b or {}).get("adj") or {}
        self.jp.setPlainText((b or {}).get("jp", ""))
        self.crop.clear()
        if b:
            c = np.ascontiguousarray(_ocr_crop(self.img, b))
            img = QImage(c.data, c.shape[1], c.shape[0], 3 * c.shape[1], QImage.Format_RGB888).copy()
            self.crop.setPixmap(QPixmap.fromImage(img).scaled(300, 170, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.en.setPlainText((b or {}).get("en", ""))
        self.use.setChecked(bool(b) and b.get("active", True))
        self.spins["scale"].setValue(round(adj.get("scale", 1) * 100))
        for k in ("dx", "dy", "angle"):
            self.spins[k].setValue(round(adj.get(k, 0)))
        self.spins["spacing"].setValue(round(adj.get("spacing", 1) * 100))
        self.color.setCurrentText(adj.get("color", "black"))
        self.outline.setCurrentText(adj.get("outline", "auto"))
        self.loading = False
        self.draw()

    def _queue_preview(self, key):
        self._preview_key = key
        page = self.page
        if self.preview_job is not None and self._preview_active_key == (page, key):
            return
        if self._preview_pending is not None and self._preview_pending[:2] == (page, key):
            return
        self._preview_pending = (page, key, self.base, copy.deepcopy(page.bubbles), self.font.currentData())
        if self.preview_job is None:
            self._start_preview()

    def _start_preview(self):
        if self._preview_pending is None:
            return
        page, key, base, bubbles, font = self._preview_pending
        self._preview_pending = None
        job = Job(lambda: np.ascontiguousarray(render(base, bubbles, font)))
        self.preview_job = job
        self._preview_active_key = (page, key)
        job.done.connect(lambda image, j=job, p=page, k=key, b=base: self._preview_finished(j, p, k, b, image, None))
        job.failed.connect(lambda error, j=job, p=page, k=key, b=base: self._preview_finished(j, p, k, b, None, error))
        job.start()

    def _preview_finished(self, job, page, key, base, image, error):
        job.wait()
        if self.preview_job is job:
            self.preview_job = None
            self._preview_active_key = None
        if self._preview_pending is not None and self._preview_pending[:2] == (page, key):
            self._preview_pending = None
        if error:
            if page is self.page and key == self._preview_key:
                self.statusBar().showMessage(f"Preview failed: {error}")
        elif page is self.page and base is self.base and key == self._preview_key:
            self.cache = (base, key, image)
            self.draw()
        if self._preview_pending is not None:
            self._start_preview()

    def draw(self):
        if not self.page:
            return
        rgb = None
        display_key = ("original", id(self.img))
        if self.preview.isChecked():
            try:
                key = (json.dumps(self.page.bubbles, sort_keys=True), self.font.currentData())
                self._preview_key = key
                if self.cache and self.cache[0] is self.base and self.cache[1] == key:
                    rgb = self.cache[2]
                    display_key = ("preview", id(self.base), key)
                else:
                    self._queue_preview(key)
            except Exception as e:
                self.statusBar().showMessage(f"Preview failed: {e}")
        else:
            self._preview_key = None
            self._preview_pending = None
        if rgb is None:
            rgb = cv2.cvtColor(self.img, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        scene = self.canvas.scene()
        scene.clear()
        self.canvas.band = self.canvas.item = None
        if self._display_pixmap_key != display_key or self._display_pixmap is None:
            self._display_pixmap = self.pixmap(rgb)
            self._display_pixmap_key = display_key
        self.pix = scene.addPixmap(self._display_pixmap)
        scene.setSceneRect(0, 0, w, h)
        self.overlay = []
        b = self.bubble()
        self.rect_ = self.text_rect(b) if b and self.preview.isChecked() else None
        for c in self.page.bubbles:
            if c is b and self.rect_:
                continue  # its text frame is shown instead
            if self.preview.isChecked() and c.get("en") and c is not b:
                continue  # translated: show it clean
            color = "#ff5d8f" if c is b else "#22b573" if c.get("active", True) else "#888888"
            scene.addPolygon(QPolygonF([QPointF(x, y) for x, y in c["contour"]]), self.pen(color, 3 if c is b else 2))
        self.frame()
        if self.numbers.isChecked():
            for c in self.page.bubbles:
                self.badge(c, c is b)

    def badge(self, b, chosen):
        """The bubble's list number at its top right corner. Editor only, never exported."""
        x, y, w, h = b["bbox"]
        color = QColor("#e8336d" if chosen else "#157347")
        dot = self.canvas.scene().addEllipse(-12, -12, 24, 24, QPen(QColor("#ffffff"), 2), color)
        dot.setPos(x + w, y)
        dot.setFlag(QGraphicsItem.ItemIgnoresTransformations)  # same size at any zoom
        dot.setZValue(2)
        label = QGraphicsSimpleTextItem(str(b["id"]), dot)
        label.setBrush(QColor("#ffffff"))
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        box = label.boundingRect()
        label.setPos(-box.width() / 2, -box.height() / 2)

    def set_tool(self, name):
        self.clicked = []
        self.canvas.tool = name
        self.tools[name].setChecked(True)
        self.brush_size.setVisible(name == "brush")
        self.canvas.setCursor({"move": Qt.ArrowCursor, "hand": Qt.OpenHandCursor}.get(name, Qt.CrossCursor))
        if name == "brush":
            self.preview.setChecked(True)
        hints = {"move": "Drag text to move it. Edge/corner handles stretch width and height; lock proportions in Edit. Round knob rotates.",
                 "box": "Drag a box around missed text, or click inside a bubble.",
                 "brush": "Paint over leftover text. Ctrl+Z undoes.", "hand": "Drag to pan. Ctrl/Alt+wheel or the toolbar zooms; Ctrl+Up/Down pans left/right.",
                 "order": "Click the bubbles in reading order: first, second, third..."}
        self.statusBar().showMessage(hints[name])

    def tag(self, item, p):
        done = sum(1 for b in p.bubbles if b.get("en"))
        item.setText(f"{p.path.name}\n{done}/{len(p.bubbles)} translated" if p.bubbles else p.path.name)

    def set_ai(self, on):
        if self.job:
            previous = self.ai.blockSignals(True)
            self.ai.setChecked(not on)  # restore the previous state without triggering another toggle
            self.ai.blockSignals(previous)
            return
        if not on:
            inpaint.unload()
            return self.rebuild()
        self.run("Loading AI cleanup. The first time downloads 208 MB.", inpaint.load,
                 lambda _: self.rebuild(), lambda: self.ai.setChecked(False))

    def add_stroke(self, points):
        if not self.page or self.job:
            return
        self.page.keep()
        stroke = {"points": points, "size": self.brush_size.value()}
        self.page.erase.append(stroke)
        page, base = self.page, self.base.copy()

        def done(result):
            if self.page is page:
                self.base = result
                self.cache = None
                self._display_pixmap_key = None
                self.draw()
                self.save()

        def failed():
            if page.erase and page.erase[-1] is stroke:
                page.erase.pop()
                page.save()

        self.run("Cleaning page...", lambda: inpaint.apply_strokes(base, [stroke]), done, failed)

    # ---- editing
    def edit(self, *_):
        b = self.bubble()
        if self.loading or self.job or not b:
            return
        b["en"], b["active"] = self.en.toPlainText(), self.use.isChecked()
        adj = dict(b.get("adj") or {})
        adj.update(scale=self.spins["scale"].value() / 100, dx=self.spins["dx"].value(), dy=self.spins["dy"].value(),
                   angle=self.spins["angle"].value(),
                   spacing=self.spins["spacing"].value() / 100, color=self.color.currentText(),
                   outline=self.outline.currentText())
        b["adj"] = adj
        self.list.currentItem().setText(self.label(b))
        self.timer.start()

    def refresh(self):
        self.save()
        self.draw()

    def save(self):
        if self.page:
            try:
                self.page.save()
                if self.thumbs.item(self.current):
                    self.tag(self.thumbs.item(self.current), self.page)
            except OSError as e:
                self.statusBar().showMessage(f"Could not save: {e}")

    def pick(self, x, y):
        if not self.page or self.job:
            return
        if self.canvas.tool == "order":
            return self.order_click(x, y)
        for i, b in sorted(enumerate(self.page.bubbles), key=lambda t: t[1]["bbox"][2] * t[1]["bbox"][3]):
            if cv2.pointPolygonTest(np.array(b["contour"], np.int32), (x, y), False) >= 0:
                return self.select(i)
        b = bubble_at(self.img, x, y)
        if b:
            self.add(b)

    def add_box(self, x0, y0, x1, y1):
        if not self.page or self.job:
            return
        mask = np.zeros(self.img.shape[:2], np.uint8)
        cv2.rectangle(mask, (int(x0), int(y0)), (int(x1), int(y1)), 1, 3)
        try:
            self.add(custom_region(self.img, mask, "Area / outline I drew"))
        except ValueError as e:
            self.statusBar().showMessage(str(e))

    def add(self, b):
        self.page.keep()
        b["id"] = max((c["id"] for c in self.page.bubbles), default=0) + 1
        self.page.bubbles.append(b)
        self.fill(len(self.page.bubbles) - 1)
        self.save()
        self.en.setFocus()
        if ocr_available():
            self.read_japanese()  # in the background

    def delete(self):
        b, row = self.bubble(), self.list.currentRow()
        if b and not self.job:
            self.page.keep()
            self.page.bubbles.remove(b)
            number(self.page.bubbles)
            self.fill(row)
            self.save()

    def split(self):
        b = self.bubble()
        if not b or self.job:
            return
        page, img = self.page, self.img
        row = self.list.currentRow()
        bubble = copy.deepcopy(b)
        next_id = max((c["id"] for c in page.bubbles), default=0) + 1

        def work():
            cut, _ = auto_cut(img, bubble)
            if cut is None:
                raise ValueError("No join found. Delete it and drag two boxes instead.")
            return split_bubble(img, bubble, cut, next_id)

        def done(parts):
            if self.page is not page:
                return
            page.keep()
            page.bubbles[row:row + 1] = parts
            number(page.bubbles)
            self.fill(row)
            self.save()

        def failed():
            # ValueError is reported by run(); leave the original bubble untouched.
            return

        self.run("Splitting bubble...", work, done, failed)

    def merge_split(self):
        b = self.bubble()
        if not self.page or self.job or not b:
            return
        group = b.get("group")
        if group is None:
            return self.statusBar().showMessage("Select one half of a split bubble first.")
        members = [c for c in self.page.bubbles if c.get("group") == group]
        if len(members) < 2:
            return self.statusBar().showMessage("This split bubble has no other part to merge.")
        row = min(self.page.bubbles.index(c) for c in members)
        merged = merge_pieces(members)
        merged["jp"] = " ".join(c.get("jp", "").strip() for c in members if c.get("jp", "").strip())
        merged["en"] = resolve_text(members).get(members[0]["id"], merged.get("en", ""))
        self.page.keep()
        self.page.bubbles = [c for c in self.page.bubbles if c.get("group") != group]
        self.page.bubbles.insert(row, merged)
        number(self.page.bubbles)
        self.fill(row)
        self.save()
        self.statusBar().showMessage("Split bubble merged back into one.")

    def undo(self):
        if self.page and self.page.undo and not self.job:
            self.page.bubbles, self.page.erase = self.page.undo.pop()
            self.rebuild()
            self.fill()
            self.save()

    # ---- long jobs
    def run(self, message, fn, done, failed=None):
        if self.job:
            return
        self.timer.stop()
        self.save()
        self.statusBar().showMessage(message)
        started = time.monotonic()
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(lambda: self.statusBar().showMessage(f"{message}  ({time.monotonic() - started:.0f} s)"))
        self.clock.start()
        # Keep the window responsive while the worker runs. Mutating handlers check self.job.
        self.stop_button.setVisible(message.startswith("Reading"))
        self.job = Job(fn)

        def finish(result=None, error=None):
            self.clock.stop()
            self.job.wait()
            self.job = None
            self.stop_button.setVisible(False)
            pending_row, self._pending_page_row = self._pending_page_row, None
            if error:
                if failed:
                    try:
                        failed()
                    except Exception:
                        error += "\n\nFailure while recovering:\n" + traceback.format_exc()
                if pending_row is not None and pending_row != self.current:
                    QTimer.singleShot(0, lambda r=pending_row: self.show_page(r))
                return self.error(error)
            try:
                done(result)
            except Exception:
                self.error(traceback.format_exc())
            finally:
                if pending_row is not None and pending_row != self.current:
                    QTimer.singleShot(0, lambda r=pending_row: self.show_page(r))

        self.job.done.connect(lambda r: finish(r))
        self.job.failed.connect(lambda e: finish(error=e))
        self.job.start()

    def find(self, pages):
        rtl = self.rtl.isChecked()

        def work():
            out = []
            for p in pages:
                img = read(p.path)
                bubbles = detect(img, rtl=rtl)
                if ocr_available():
                    try:
                        bubbles = reader.read(p.path, bubbles)
                    except RuntimeError as e:
                        print("warning:", e)  # keep the detected bubbles
                out.append((p, bubbles))
            return out

        def done(out):
            for p, bubbles in out:
                p.keep()
                p.bubbles = bubbles
                p.save()
                self.tag(self.thumbs.item(self.pages.index(p)), p)
            self.fill()
            self.statusBar().showMessage(f"Detected {sum(len(b) for _, b in out)} bubbles on {len(out)} page(s).")

        self.run(f"Detecting {len(pages)} page(s). The first run downloads the model.", work, done)

    def detect_page(self):
        if self.job or not self.page:
            return
        if not any(b.get("en") for b in self.page.bubbles) or QMessageBox.question(
                self, "Detect again?", "This replaces the bubbles and translations on this page.") == QMessageBox.Yes:
            self.find([self.page])

    def detect_all(self):
        if self.job:
            return
        todo = [p for p in self.pages if not p.bubbles and not p.locked]  # never replace existing work
        if todo:
            self.find(todo)

    def error(self, text):
        print("warning:", text, file=sys.stderr)
        QMessageBox.warning(self, "mangatool", text)

    def closeEvent(self, e):
        if self.job or self.preview_job:
            if QMessageBox.question(self, "mangatool", "A background task is still working. Quit anyway?") != QMessageBox.Yes:
                return e.ignore()
            self.save()
            reader.stop()
            os._exit(0)  # a busy thread cannot be closed politely
        self.save()
        reader.stop()
        e.accept()

def launch_app(paths=()):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply(app)
    win = Window()
    win.showMaximized()
    win.load(list(paths))
    app.exec()
