# Changelog

## 0.10.1 — stability and responsiveness

- Restore the documented `mtool/` package and `mtool/gui/` layout; keep the launcher and requirements at the repository root.
- Move page decoding, cleanup rebuilds, brush inpainting, and translation preview rendering off the Qt UI thread.
- Keep the editor responsive during background work and avoid decoding every page thumbnail when opening a folder.
- Cache repeated text-bound calculations and preview pixmaps; avoid launching duplicate preview jobs.
- Include full Python tracebacks in background-task error messages.
- Officially target Windows and Linux; macOS is unsupported, blocked by the launcher, and excluded from CI.
- Fix Alt+wheel zoom direction (including natural-scroll devices), with pointer-centred zoom and sensible zoom limits.
- Add Photoshop-style horizontal canvas panning: Ctrl+Up pans left and Ctrl+Down pans right.
- Add explicit toolbar/menu zoom controls and Ctrl+/Alt+wheel zoom with cursor anchoring; Ctrl+= and Ctrl+- are keyboard alternatives.
- Restore the stable web UI's split-merge workflow in the desktop editor, preserving the grouped translation and Japanese readings.
- Add multi-variant OCR for text crops copied from the clipboard, useful for floating dialogue and sound effects.

## 0.10.0
