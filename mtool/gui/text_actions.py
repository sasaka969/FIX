"""Reading Japanese, translating, copying and pasting."""
import copy
import re

import numpy as np
from PIL import Image
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from .. import reader, translate
from ..detect import detect
from ..ocr import install_ocr, ocr_available, read_any
from ..symbols import has_glyph
from .project import read
from .settings import Settings


class TextActions:
    # ---- text
    def read_clipboard_crop(self):
        """Run the web UI's multi-variant OCR on an image crop copied to the clipboard."""
        if self.job:
            return
        image = QApplication.clipboard().image()
        if image.isNull():
            return self.statusBar().showMessage("Copy a text crop first (for example with Win+Shift+S), then try again.")
        image = image.convertToFormat(QImage.Format_RGB888)
        raw = np.frombuffer(image.bits(), dtype=np.uint8, count=image.sizeInBytes())
        rgb = raw.reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3]
        crop = Image.fromarray(rgb.reshape(image.height(), image.width(), 3).copy())
        if not ocr_available() and QMessageBox.question(
                self, "Install the Japanese reader?", "A large one-time download (manga-ocr and PyTorch). "
                "It can take many minutes; progress shows in the black window.") != QMessageBox.Yes:
            return

        def work():
            if not ocr_available():
                install_ocr()
            return read_any(crop)

        def done(result):
            if not result:
                return self.statusBar().showMessage("No text was recognized in that crop.")
            QApplication.clipboard().setText(result)
            QMessageBox.information(self, "Japanese OCR results",
                                    result + "\n\nAll distinct readings were copied to the clipboard.")

        self.run("Reading text crop (trying several image variants)...", work, done)

    def read_japanese(self):
        if not self.page or self.job:
            return
        source = self.store.value("source", "Japanese")
        if source != "Japanese":
            return self.statusBar().showMessage(f"The reader is Japanese only. Translate reads {source} from the picture.")
        if not self.page.bubbles:
            return self.statusBar().showMessage("Detect or draw bubbles first.")
        if not ocr_available() and QMessageBox.question(
                self, "Install the Japanese reader?", "A large one-time download (manga-ocr and PyTorch). "
                "It can take many minutes; progress shows in the black window.") != QMessageBox.Yes:
            return
        page, bubbles, row = self.page, copy.deepcopy(self.page.bubbles), self.list.currentRow()

        def work():
            if not ocr_available():
                install_ocr()
            return reader.read(page.path, bubbles)

        def done(result):
            page.keep()
            page.bubbles = result
            page.save()
            self.fill(row)
            read_count = sum(bool(b.get("jp", "").strip()) for b in result)
            if read_count:
                self.statusBar().showMessage(f"Japanese OCR read {read_count}/{len(result)} bubbles. Check any empty results manually.")
            else:
                self.statusBar().showMessage("OCR returned empty text for every bubble. Check the selected bubble crops and MangaTool log; the reader may not have recognized this page.")

        self.run("Reading Japanese. The first time downloads the model; see the black window.", work, done)

    def settings(self):
        return Settings(self, self.store).exec() == QDialog.Accepted

    def translate_pages(self, everything):
        if not self.page or self.job:
            return
        if not self.store.value("model", "") and not (self.settings() and self.store.value("model", "")):
            return
        cfg = [self.store.value(k, "") for k in ("url", "key", "model")]
        languages = {"source": self.store.value("source", "Japanese"), "target": self.store.value("target", "English")}
        rtl = self.rtl.isChecked()
        pages = [p for p in (self.pages if everything else [self.page]) if not p.locked]
        work_on = [(p, copy.deepcopy(p.bubbles)) for p in pages]

        def work():
            out, context = [], ""
            for p, bubbles in work_on:
                try:
                    img = read(p.path)
                    bubbles = bubbles or detect(img, rtl=rtl)
                    translate.translate(img, bubbles, *cfg, context=context, **languages)
                except Exception as e:
                    return out, f"{p.path.name}: {e}"  # keep the pages already finished
                context = "\n".join(b.get("en", "") for b in bubbles)
                out.append((p, bubbles))
            return out, None

        def done(result):
            out, problem = result
            for p, bubbles in out:
                p.keep()
                p.bubbles = bubbles
                p.save()
                self.tag(self.thumbs.item(self.pages.index(p)), p)
            self.fill()
            self.preview.setChecked(True)
            self.fit_font()
            self.statusBar().showMessage(f"Translated {len(out)} page(s). Check them before exporting.")
            if problem:
                self.error(problem)

        self.run(f"Translating {len(pages)} page(s)...", work, done)

    def copy_jp(self):
        lines = [f"{b['id']}. {b['jp']}" for b in (self.page.bubbles if self.page else []) if b.get("jp")]
        if not lines:
            return self.statusBar().showMessage("Nothing to copy yet. Press Read Japanese first.")
        QApplication.clipboard().setText("\n".join(lines))
        self.statusBar().showMessage(f"Copied {len(lines)} of {len(self.page.bubbles)} bubbles.")

    def fit_font(self):
        """Switch to a font that has the letters of the translation, if the chosen one does not."""
        chars = {c for b in self.page.bubbles for c in b.get("en", "").upper() if c.isalpha()}
        def covers(path):
            return all(has_glyph(path, c) for c in chars)
        if covers(self.font.currentData()):
            return
        for i in range(self.font.count()):
            if covers(self.font.itemData(i)):
                return self.font.setCurrentIndex(i)
        self.error("No listed font has all these letters. Put a suitable font in the fonts folder and restart.")

    def paste_en(self):
        if not self.page or self.job:
            return
        lines = dict(re.findall(r"^\s*(\d+)\s*[.):]\s*(.+?)\s*$", QApplication.clipboard().text(), re.M))
        if not lines:
            return self.statusBar().showMessage("Copy numbered lines first, like: 1. Hello")
        self.page.keep()
        for b in self.page.bubbles:
            b["en"] = lines.get(str(b["id"]), b.get("en", ""))
        self.fill()
        self.save()

