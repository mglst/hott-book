#!/usr/bin/env python3
"""Redraw the title page's torus as SVG: writes epub/torus.svg.

The build does not run this; torus.svg is committed. It needs Pillow, NumPy,
latex and dvisvgm.

torus-hires-bw.png is a mosaic of 128px tiles, each blank or one of five
symbols (see cover/torus/README.md). Find the symbol in each tile, then draw
it from the font's own outline, stretched to the tile as in the PNG.
"""
import pathlib
import re
import subprocess
import tempfile

import numpy as np
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
TILE = 128
OFFSET = 10  # the first tile starts this far outside the image, on both axes
# As in cover/torus/symbols.py. The ids are used in the SVG.
SYMBOLS = {"s": r"\sum", "p": r"\prod", "l": r"\lambda", "x": r"\times", "e": r"\simeq"}
TEX = r"""\documentclass{article}
\usepackage{palatino}
\usepackage{amsmath,amssymb,amsfonts}
\pagestyle{empty}
\begin{document}
%s
\end{document}"""


def outlines():
    """Return {id: (path data, x, y, width, height)}, one per symbol."""
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        pages = r"\newpage ".join(f"$${s}$$" for s in SYMBOLS.values())
        pathlib.Path(tmp, "s.tex").write_text(TEX % pages)
        for cmd in (["latex", "-interaction=batchmode", "s.tex"],
                    ["dvisvgm", "--no-fonts", "--exact-bbox", "-p1-", "-os%p.svg", "s.dvi"]):
            subprocess.run(cmd, cwd=tmp, check=True, capture_output=True)
        for page, name in enumerate(SYMBOLS, 1):
            svg = pathlib.Path(tmp, f"s{page}.svg").read_text()
            x, y, w, h = map(float, re.search(r"viewBox='([^']+)'", svg).group(1).split())
            ux, uy = map(float, re.search(r"<use x='([^']+)' y='([^']+)'", svg).groups())
            result[name] = re.search(r" d='([^']+)'", svg).group(1), x - ux, y - uy, w, h
    return result


def tiles(alpha):
    """Yield (row, column, pixels) for each tile that is not blank."""
    padded = np.pad(alpha, ((OFFSET, TILE), (OFFSET, TILE)))
    for r in range(padded.shape[0] // TILE):
        for c in range(padded.shape[1] // TILE):
            t = padded[r * TILE:(r + 1) * TILE, c * TILE:(c + 1) * TILE]
            if t.mean() > 5:
                yield r, c, t


def main():
    Image.MAX_IMAGE_PIXELS = None
    alpha = np.asarray(Image.open(ROOT / "torus-hires-bw.png").getchannel("A")).astype(float)
    groups = []
    for r, c, t in tiles(alpha):
        for sample, cells in groups:
            if abs(sample - t).mean() < 12:
                cells.append((r, c))
                break
        else:
            groups.append((t, [(r, c)]))
    # Order of first appearance in the image, which starts ΣΠΣΠ×.
    order = "spxle"
    assert len(groups) == len(order), len(groups)

    paths = outlines()
    defs, uses = [], []
    for name, (sample, cells) in zip(order, groups):
        ys, xs = np.where(sample > 127)
        d, x, y, w, h = paths[name]
        sx, sy = (np.ptp(xs) + 1) / w, (np.ptp(ys) + 1) / h
        defs.append(f"<path id='{name}' transform='matrix({sx:.4f} 0 0 {sy:.4f} "
                    f"{xs.min() - x * sx:.2f} {ys.min() - y * sy:.2f})' d='{d}'/>")
        uses += [(r, c, name) for r, c in cells]
    body = "\n".join(f"<use x='{c * TILE}' y='{r * TILE}' xlink:href='#{n}'/>" for r, c, n in sorted(uses))
    height, width = alpha.shape
    (ROOT / "epub/torus.svg").write_text(
        "<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' "
        f"viewBox='{OFFSET} {OFFSET} {width} {height}'>\n"
        "<defs>\n" + "\n".join(defs) + f"\n</defs>\n{body}\n</svg>\n")
    print({n: len(cells) for n, (_, cells) in zip(order, groups)})


if __name__ == "__main__":
    main()
