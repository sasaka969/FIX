# Changelog

## 0.10.1 — stability and responsiveness

- Restore the documented `mtool/` package and `mtool/gui/` layout; keep the launcher and requirements at the repository root.
- Move page decoding, cleanup rebuilds, brush inpainting, and translation preview rendering off the Qt UI thread.
- Keep the editor responsive during background work and avoid decoding every page thumbnail when opening a folder.
- Cache repeated text-bound calculations and preview pixmaps; avoid launching duplicate preview jobs.
- Include full Python tracebacks in background-task error messages.


## 0.10.0

- New dark theme with icons and a colour per step, one Export button, sectioned side panel that scrolls.

## 0.9.0

- Reorder bubbles: drag in the list, Alt+Up / Down, or the Order tool (N). Numbers stay 1..n.
- Text colour, outline and line spacing per bubble.

## 0.8.0

- Click a bubble number to select that bubble.
- Selecting a bubble no longer re-renders the page.
- Desktop code split into `mtool/gui/`.

## 0.7.1

- Each bubble has its number on the page (View > Show bubble numbers).

## 0.7.0

- Copy all Japanese and Paste translations buttons beside the text boxes.
- Translate from Japanese, Korean or Chinese into other languages; a font with the needed letters is picked.
- The window opens maximized; the bubble list shows one line each.

## 0.6.0

- Move text by hand: drag to move, corner to resize, knob to rotate, arrow keys to nudge.
- New layout: menus, a workflow bar, a Move / Box / Brush / Hand tool strip and page thumbnails.
- Dragging with the Move tool no longer creates stray bubbles.

## 0.5.1

- Fixed: the window could hang on Read Japanese. The reader now runs in its own process, with a timer, Stop, and a way to quit.

## 0.5.0

- Each bubble's picture is shown beside its Japanese. Read Japanese (Ctrl+R) installs the reader if needed.
- Translate page / all with an online API key or a local model (OpenAI-compatible).
- Copy Japanese, Paste English, PDF export, right-to-left switch.

## 0.4.0

- Cleanup brush (Ctrl+B): paint over leftover text. Saved with the page, undoable, used by export and `render`.
- AI cleanup: optional LaMa inpainting for text over artwork.
- The Japanese box says how to install the reader when it is missing.

## 0.3.1

- Fixed: the program did not start (syntax error), and the page canvas crashed.

## 0.3.0

- Desktop app is now the default: page list, CBZ/ZIP import, drag to add bubbles, live preview, autosave, export.
- The web UI is optional: `python mangatool.py ui`.
- Fixed: the 0.2.4 symbol fallback was uploaded outside `mtool/` and never ran.

## 0.2.4

### Added
- `♥`, `♪`, `~` and other characters missing from your font are borrowed from another font.

## 0.2.3

### Added
- **Font** menu in the web page listing every font in `fonts/`.

### Changed
- CC Wild Words or Anime Ace are used by default when you have them in `fonts/`.
- A long dash is written as `--`, because many comic fonts lack that character.

## 0.2.2

### Fixed
- The **Draw here** box could stay loading for ever after adding a drawn bubble or splitting one, and the next line could be lost. The program no longer writes the page back into the box.

### Changed
- Red lines that were already used stay on screen and are ignored. **Undo** or the eraser removes them.
- Drawing the same spot again shows a warning until the old line is removed.

### Added
- Detailed user guide (`docs/GUIDE.md`).
- A test for the new line handling.

## 0.2.1

### Added
- Log file `logs/mangatool.log` with date and time: messages, warnings, errors and crash details, including warnings shown in the browser.
- Each run starts with your system, Python version and command.
- The log is limited to about 1 MB, with one older copy. Public share links are not saved.

## 0.2.0

- Start with `python mangatool.py`, `run.bat` or `run.sh`; automatic setup of a private environment.
- Works for users on a very new Python: setup fetches Python 3.13 by itself.
- Faster: cached text fitting, parallel folder rendering, quicker row scanning.
- Better Auto split (several ways to find the join) and a new Undo split button.
- Missed clicks and drawing mistakes now show a warning without clearing your work.
- Lossless PNG in the web UI. Falls back to the classic detector if the AI one is unavailable.
- Code reorganised into the `mtool/` package; `--version` added.

## 0.1.0

- First public version (single `mangatool.py` file).
