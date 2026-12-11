#!/usr/bin/env python3
"""Make the README images in docs/img from screenshots of `kevlens ui`.

1. Start the UI on the golden captures:   kevlens ui --no-open
2. Screenshot each view with headless Chrome (any OS), at 1440 px and 2x:

     chrome --headless=new --hide-scrollbars --force-prefers-reduced-motion \\
       --window-size=1440,2600 --force-device-scale-factor=2 \\
       --virtual-time-budget=20000 --screenshot=raw-<view>.png \\
       "http://127.0.0.1:8765/#<hash>"

   views and hashes:
     inversion    run=c004-prio-inversion-none&s=high_ctrl&seq=194
     inheritance  run=c004-prio-inversion-inherit&s=high_ctrl&seq=110
     chain        run=c006-msg-chain-fixed&s=ctrl_request&seq=216
     compare      run=c007-healthy-loop-base&tab=compare

3. python3 tools/ui-screenshots.py DIR_WITH_RAW_PNGS docs/img

Panels are found by their border colour, so the crops follow the real
layout. Needs Pillow.
"""
import sys
from pathlib import Path

from PIL import Image

RULE = (0xC9, 0xD0, 0xD6)   # --rule in app.css: the border of every panel
M = 28                      # page margin kept around a crop (2x pixels)


def near(p, c, tol=6):
    return all(abs(a - b) <= tol for a, b in zip(p[:3], c))


def panels(img):
    """Left and right border columns of the main area, and each panel's rows."""
    w, h = img.size
    px = img.load()
    count = lambda x: sum(near(px[x, y], RULE) for y in range(0, h, 4))
    left = max(range(600, 760), key=count)
    right = max(range(w - 160, w), key=count)
    runs, start = [], None
    for y in range(h):
        on = near(px[left, y], RULE)
        if on and start is None:
            start = y
        elif not on and start is not None:
            if y - start > 120:
                runs.append((start, y))
            start = None
    return left, right, runs


def save(img, path: Path, box, width=1600):
    im = img.crop(box)
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    # UI colours are flat: a 256-colour palette is visually lossless and ~3x smaller
    im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(path, optimize=True)
    print(f"{path.name}: {im.width}x{im.height}, {path.stat().st_size // 1024} KB")


def main(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    inv = Image.open(src / "raw-inversion.png").convert("RGB")
    l, r, runs = panels(inv)
    save(inv, dst / "ui-overview.png", (0, 0, inv.width, runs[0][1] + M), width=1800)
    save(inv, dst / "ui-inversion.png", (l - M, runs[1][0] - M, r + M, runs[1][1] + M))
    for key in ("inheritance", "chain"):
        im = Image.open(src / f"raw-{key}.png").convert("RGB")
        l, r, runs = panels(im)
        save(im, dst / f"ui-{key}.png", (l - M, runs[1][0] - M, r + M, runs[1][1] + M))
    cmp_ = Image.open(src / "raw-compare.png").convert("RGB")
    l, r, runs = panels(cmp_)
    save(cmp_, dst / "ui-compare.png", (l - M, 132, r + M, runs[0][1] + M))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
