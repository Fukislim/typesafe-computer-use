# Linux (experimental)

`linux.py` provides the desktop adapter on an X11 session: xdotool and xprop for input and
windows, Pillow for the screen, RapidOCR for text, and AT-SPI for the accessibility tree. It is
picked on Linux when `DISPLAY` is set and both tools are installed. Wayland is not supported.

```
sudo apt install xdotool x11-utils python3-gi gir1.2-atspi-2.0 at-spi2-core
uv sync --extra rapidocr
```

AT-SPI comes from the system's PyGObject, so the environment must see the system packages and
use a system Python of 3.12 or newer (Debian 13, Ubuntu 24.04). What was checked:

```
uv venv --system-site-packages --python /usr/bin/python3
uv pip install ".[rapidocr]"
```

Without PyGObject the adapter still runs: every item then comes from OCR and a click always
lands on its pixel.

Checked in a Debian 13 container (Xvfb, Openbox, AT-SPI 2.56, a GTK 3 dialog): the step loop
read the dialog through OCR and AT-SPI, pressed its button through accessibility, and the dialog
answered. Not yet run on a desktop session with a real window manager and compositor.

What differs from macOS:

- An app is its window class (`WM_CLASS`), exact and case-blind, or a known browser by its
  product name (`Google Chrome` is `google-chrome`). Window titles never count.
- GTK 3 can report every screen position as 0,0, so element frames are read relative to their
  window and placed with the window's origin. Elements are read from the active window only.
- A click reads the cursor back first and refuses to press when it did not get there.
- Command is Control, and Command-[ (back) is Alt-Left. There is no Accessibility permission to
  grant; `accessibility_trusted` checks that xdotool can reach the display.
- `switch_app` offers every titled window other than the frontmost one, so `focus_window` and
  `open_app` are never offered; neither is `press_menu`, since only macOS reads the menu bar.
  Named keys, double clicks (`click --repeat 2`) and right clicks work.
- The browser URL is read off an editable field named for the address bar, through AT-SPI.

The [sandbox](sandbox.md) image has all of it: Chromium there shows up in the AT-SPI tree, and
`scripts/sandbox run clicker-inspect` reads its controls and address bar.
