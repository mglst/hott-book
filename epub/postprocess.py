#!/usr/bin/env python3
"""Final fixes on tex4ebook's unpacked EPUB, then re-zip it.

These run after all make4ht/tex4ebook filters, so they see the final markup.

Usage: postprocess.py hott-epub-epub3 hott-epub.epub
"""
import functools
import json
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

# hott-cover.png, scaled to 1600px wide and converted from Adobe RGB to sRGB.
COVER = pathlib.Path(__file__).with_name("cover.jpg")

# The title page's torus as SVG, made by torus-svg.py.
TORUS = pathlib.Path(__file__).with_name("torus.svg")
TORUS_IMG = re.compile(r"""<p\b[^>]*>\s*<img\b[^>]*?\bsrc=(['"])(torus-lores-bw\.png)\1[^>]*?/>\s*</p>\s*<p\b""")

# One <math> element, not crossing into the next one.
MATH = r"<math\b(?:(?!</math>).)*</math>"
# A formula with an opening quote before it (an HTML comment from tex4ht may sit
# in between) and/or a closing quote or apostrophe after it.
QUOTED_MATH = re.compile(
    r"([“‘](?:<!--[^>]*?-->)?" + MATH + r"[”’]?|" + MATH + r"[”’])", re.S)

# A sub/superscript or accent whose base is bare text, e.g.
# <msub><mrow>⋅</mrow><mrow>1</mrow></msub>.
BARE_SCRIPT = (r"<(?:msub|mover)\b[^>]*><mrow[^>]*>[^<]*</mrow>"
               r"(?:<mrow[^>]*>[^<]*</mrow>|<mo\b[^>]*>[^<]*</mo>)</(?:msub|mover)>\s*")


def token(m):
    """Wrap the bare text of an <mrow> in <mi>, <mn> or <mo>."""
    text = m.group(2).strip()
    tag = "mi" if text.isalpha() else "mn" if text.isdigit() else "mo"
    return f"{m.group(1)}<{tag}>{text}</{tag}></mrow>"


def unwrap_script(m):
    """Fix a symbol that tex4ht nested inside <mi> or <mo>.

    Those may only contain text, but tex4ht wraps all of \\mathbin{\\ct_1} or
    \\mathrel{\\widetilde{\\in}} in one <mo>.
    """
    return re.sub(r"(<mrow[^>]*>)([^<]+)</mrow>", token, m.group(1)).strip()


FIXES = [
    (re.compile(rf"<(?:mi|mo)\b[^>]*>\s*((?:{BARE_SCRIPT})+)\s*</(?:mi|mo)>"), unwrap_script),
    # make4ht's mathmlfixes DOM filter adds an empty rowlines attribute to
    # every aligned environment without horizontal rules; empty is invalid.
    (re.compile(r"""\s+rowlines=(['"])\1"""), ""),
    # tex4ht writes \big( etc. as a fence pair with an empty body and an empty
    # partner. The empty parts take up operator spacing, which made displays
    # much too wide. Use one stretched <mo>.
    (re.compile(r"<mstyle mathsize='([\d.]+em)'>\s*<mrow>\s*<mo fence='true' form='prefix'>([^<]+)</mo>"
                r"\s*<mrow>\s*</mrow>\s*<mo fence='true' form='postfix'>\s*</mo>\s*</mrow>\s*</mstyle>"),
     r"<mo fence='true' stretchy='true' symmetric='true' minsize='\1' maxsize='\1' lspace='0em' rspace='0em'>\2</mo>"),
    # tex4ht copies TeX's line breaks into the XHTML as raw newlines
    # ("loosely than\nanything"). Browsers/e-readers collapse them, but
    # copy-paste can keep them as hard breaks, so we strip them:
    # replace any newline directly following text by a space.
    (re.compile(r"(?<=[^>\s])[ \t]*\n[ \t]*"), " "),
    # Same, for a newline that follows a closing tag but precedes text ("</a>\nword").
    (re.compile(r"(?<=>)[ \t]*\n[ \t]*(?=[^<\s])"), " "),
    # A line must not break between a quote mark and the formula it quotes:
    # <math> is an atomic inline, so browsers allow a break right before it.
    (QUOTED_MATH, r"<span style='white-space:nowrap'>\1</span>"),
    # Nav labels use \texorpdfstring's PDF-string argument; inputenc leaves its
    # internal token "\u8:Π" (+ the space TeX adds after it) in the output.
    (re.compile(r"\\u8:(\S)\s?"), r"\1"),
]

IMG_SVG = re.compile(r"""<img\b[^>]*?\bsrc=(['"])(hott-epub\d+x\.svg)\1[^>]*?/>""")
ALT = re.compile(r"""\balt=(['"])(.*?)\1""", re.S)
PAGE_BACKGROUND = re.compile(r"""(<g id='page1'[^>]*>\s*)<rect [^>]*fill='#fff'/>\s*""")


def inline_svg(oebps, name, alt):
    """Return the SVG `name` as inline markup that follows the text colour.

    Diagrams as <img> can't inherit the reader's text colour, and Apple Books'
    night themes ignored both prefers-color-scheme and its own theme
    attribute, leaving black-on-white boxes. Inline, with black drawn as
    currentColor, they follow whatever theme is active.
    """
    svg = (oebps / name).read_text(encoding="utf-8")
    svg = re.sub(r"<\?xml.*?\?>\s*", "", svg)
    svg = re.sub(r"<!--.*?-->\s*", "", svg, flags=re.S)
    # dvisvgm paints main.tex's \pagecolor{white} as a white rect, the first
    # child of its page group.
    svg = PAGE_BACKGROUND.sub(r"\1", svg)
    # Glyph ids (g51-72, ...) repeat across files; make them unique per page.
    prefix = name.removesuffix(".svg") + "-"
    svg = re.sub(r"""\bid='([^']+)'""", rf"id='{prefix}\1'", svg)
    svg = re.sub(r"""href='#([^']+)'""", rf"href='#{prefix}\1'", svg)
    svg = re.sub(r"url\(#([^)]+)\)", rf"url(#{prefix}\1)", svg)
    svg = svg.replace("stroke='#000'", "stroke='currentColor'")
    svg = svg.replace("fill='#000'", "fill='currentColor'")
    # Unattributed paths and glyphs default to black; inherit from the root.
    label = alt.replace("'", "&#39;")
    svg = svg.replace("<svg ", f"<svg fill='currentColor' role='img' aria-label='{label}' class='diagram' ", 1)
    return svg.strip()

def apply_fixes(text):
    for pattern, repl in FIXES:
        text = pattern.sub(repl, text)
    return text

DISPLAY = re.compile(
    r"""(?P<table><table class=(['"])equation(?:-star)?\2.*?</table>)"""
    r"""|<math\b[^>]*\bdisplay=(['"])block\3.*?</math>""", re.S)


def wrap_display(m):
    """Put a displayed formula in a table header cell.

    Apple Books opens an element full screen on tap only if it is an image or
    a table, and it never scrolls sideways, so this is the only way to read a
    formula wider than the page. Books also caps the width of every <td>
    (`td { max-width: ... !important }`), which cuts wide formulas off; it
    leaves <th> alone.
    """
    table = m.group("table")
    if not table:
        return (f"<table class='equation-star display' role='presentation'>"
                f"<tr><th>{m.group(0)}</th></tr></table>")
    table = re.sub(r"class=(['\"])(equation(?:-star)?)\1", r"class='\2 display' role='presentation'", table, count=1)
    # Only the formula's cell, not the equation number's.
    return re.sub(r"<td>(.*?)</td>", r"<th>\1</th>", table, count=1, flags=re.S)


# Displays narrower than this (in em) fit any page at a normal text size.
ALWAYS_FITS = 10
# MathJax's widths are typically 4% over WebKit's, but sometimes a little under.
MARGIN = 1.03
# Room for the equation number, e.g. "(10.1.12)".
NUMBER_EM = 5


@functools.cache
def can_measure():
    """Whether Node.js and MathJax are there; warn once if not."""
    installed = pathlib.Path(__file__).with_name("node_modules").joinpath("mathjax-full").is_dir()
    if installed and shutil.which("node"):
        return True
    print("postprocess.py: wide formulas will not shrink to fit the page.\n"
          "  That needs Node.js and `npm ci --prefix epub`.", file=sys.stderr)
    return False


def math_widths(formulas):
    """Natural widths of MathML formulas in em, or None where unknown."""
    if not formulas or not can_measure():
        return [None] * len(formulas)
    script = pathlib.Path(__file__).with_name("math-widths.js")
    run = subprocess.run(["node", str(script)], input=json.dumps(formulas),
                         encoding="utf-8", stdout=subprocess.PIPE, check=True)
    return json.loads(run.stdout)


def fit_displays(text):
    """Let wide displayed formulas shrink to the width of the page.

    CSS knows the page width (100cqw) but not the formula's, so supply that.
    Reading systems without container units ignore the rule.
    """
    tables = re.compile(r"<table class='equation(?:-star)? display'.*?</table>", re.S)
    # Diagrams are images; MathJax can't measure them.
    found = [t for t in tables.findall(text) if "<img" not in t]
    widths = iter(math_widths([re.search(MATH, t, re.S).group(0) for t in found]))

    def fit(m):
        table = m.group(0)
        if "<img" in table:
            return table
        em = next(widths)
        if em is None or em < ALWAYS_FITS:
            return table
        room = f"97cqw - {NUMBER_EM}em" if "eq-no" in table else "97cqw"
        size = f"clamp(0.6em, calc(({room}) / {em * MARGIN:.1f}), 1em)"
        return f"<div class='fit'>{table.replace('<th>', f'<th style="font-size:{size}">', 1)}</div>"

    return tables.sub(fit, text)


NAV_TOC = re.compile(r"""<nav\b[^>]*\bepub:type=(['"])toc\1.*?</nav>""", re.S)


def plain_nav(m):
    """Drop the font <span>s from the titles in the navigation page.

    When a title contains both markup and a "<", Apple Books' contents panel
    pastes it into an XHTML page without escaping the "<", and shows an XML
    error instead of the title (section 8.3).
    """
    return re.sub(r"</?span\b[^>]*>", "", m.group(0))


def torus():
    """Return the title page's torus, in the text colour.

    The book's PNG is black on transparent, so it vanished in dark themes. The
    table lets Apple Books open the picture on tap (see wrap_display).

    As in the PDFs, it fills the text width and the copyright notice starts a
    new page. Readers that paginate with CSS columns ignore `page` breaks, and
    others ignore `column`, so use both. The empty <div> keeps them apart: at a
    single break, Chrome lets `page` win and then ignores it. Ends with the start
    of the notice's <p> tag, which TORUS_IMG also matches.

    Books forces `max-height: 95%` on every <svg>, which in a table cell came to
    95% of the default 150px. So the SVG sits in a box whose height is set by the
    page width: 75.72% is the picture's height/width (4590/6381) divided by 0.95.
    The 97vh limit keeps the picture under about 70% of the screen height.
    """
    svg = TORUS.read_text(encoding="utf-8").strip()
    svg = svg.replace("<svg ", "<svg fill='currentColor' role='img' class='diagram' "
                      "style='position:absolute;top:0;left:0;width:100%;height:95%' "
                      "aria-label='A torus made of the symbols Σ, Π, λ, × and ≃' ", 1)
    svg = re.sub(r"(\bid='|href='#)", r"\1torus-", svg)
    return (f"<table class='torus' role='presentation' style='width:100%;margin:1.5em 0;break-inside:avoid;break-after:column'>"
            "<tr><th><div style='max-width:97vh;margin:0 auto'>"
            f"<div style='position:relative;height:0;padding-bottom:75.72%'>{svg}</div></div></th></tr></table>\n<div></div>\n<p style='break-before:page'")


def fix_xhtml(path, inlined):
    text = path.read_text(encoding="utf-8")
    new = NAV_TOC.sub(plain_nav, apply_fixes(text))

    def repl(m):
        alt = ALT.search(m.group(0))
        inlined.add(m.group(2))
        return inline_svg(path.parent, m.group(2), " ".join(alt.group(2).split()) if alt else "")

    new = DISPLAY.sub(wrap_display, new)
    new = fit_displays(new)
    new = IMG_SVG.sub(repl, new)
    if path.name == "hott-epub.xhtml":
        new, count = TORUS_IMG.subn(lambda m: torus(), new)
        if count != 1:
            sys.exit(f"{path}: expected the torus image once, found {count}")
        # The title, subtitle and authors, up to the torus; centred by the .cfg.
        new = re.sub(r"(<body[^>]*>)(.*?)(?=<table class='torus')",
                     r"\1<div class='titlepage'>\2</div>\n", new, count=1, flags=re.S)
        inlined.add("torus-lores-bw.png")
    if new != text:
        path.write_text(new, encoding="utf-8")
    return "<svg" in new


def fix_opf(opf, svg_docs, inlined):
    """Declare inline SVG on content documents; drop inlined SVG files."""
    text = opf.read_text(encoding="utf-8")

    def item(m):
        tag = m.group(0)
        href = re.search(r"""href=['"]([^'"]+)['"]""", tag).group(1)
        if href in inlined:
            return ""
        if href in svg_docs:
            if re.search(r"""properties=['"]""", tag):
                tag = re.sub(r"""properties=(['"])""", r"properties=\1svg ", tag, count=1)
            else:
                tag = tag.replace("<item ", "<item properties='svg' ", 1)
        return tag

    text = re.sub(r"<item\b[^>]*?(?:/>|></item>)\s*", item, text)
    opf.write_text(text, encoding="utf-8")


def add_cover(oebps):
    """Add the cover image and declare it, for readers' library thumbnails.

    `properties` is the EPUB 3 marker; the <meta> is the EPUB 2 convention,
    which some readers still use.
    """
    shutil.copyfile(COVER, oebps / COVER.name)
    opf = oebps / "content.opf"
    text = opf.read_text(encoding="utf-8")
    for old, new in (
        ("</metadata>", "<meta name='cover' content='cover-image'/></metadata>"),
        ("</manifest>", f"<item id='cover-image' href='{COVER.name}' "
                        "media-type='image/jpeg' properties='cover-image'/></manifest>"),
    ):
        if text.count(old) != 1:
            sys.exit(f"{opf}: expected exactly one {old}")
        text = text.replace(old, new)
    opf.write_text(text, encoding="utf-8")


BLACK_BORDER = re.compile(r"(\bsolid\s+)(?:black|#000(?:000)?)\b")


# booktabs rules, set on table rows.
ROW_RULE = re.compile(r"^(tr#TBL-\d+-\d+-) \{(border-(?:top|bottom)):([\d.]+em)", re.M)


def fix_css(path):
    """Draw rules and boxes in the text colour, and table rules on cells.

    tex4ht (\\hline, \\fbox, ...) and its booktabs support hardcode black
    borders, which are nearly invisible on a dark reader theme. WebKit does
    not draw collapsed borders thinner than about 0.7px on 3x screens, so the rule under the
    header row vanished when Apple Books shrank a table to fit the screen. Use
    separate borders on the cells, at least 1px thick.
    """
    text = path.read_text(encoding="utf-8")
    text = BLACK_BORDER.sub(r"\1currentColor", text)
    text = ROW_RULE.sub(r"\1 > td {\2:max(1px, \3)", text)
    text = text.replace("table.tabular{border-collapse: collapse;", "table.tabular{border-collapse: separate;")
    # `black solid`/`solid 1px black` orderings would slip past the pattern.
    left = re.findall(r"border[^;}]*(?:\bblack\b|#000\b)[^;}]*", text)
    if left:
        sys.exit(f"{path}: hardcoded black borders remain: {left[:3]}")
    path.write_text(text, encoding="utf-8")


def rezip(src, out):
    out.unlink(missing_ok=True)
    with zipfile.ZipFile(out, "w") as z:
        # The mimetype entry must come first and be stored uncompressed.
        z.write(src / "mimetype", "mimetype", compress_type=zipfile.ZIP_STORED)
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src).as_posix()
            # tex4ebook leaves its own copy of the .epub in this directory.
            if path.is_file() and rel != "mimetype" and path.suffix != ".epub":
                z.write(path, rel, compress_type=zipfile.ZIP_DEFLATED)


def main():
    src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    oebps = src / "OEBPS"
    for path in oebps.glob("*.css"):
        fix_css(path)
    inlined, svg_docs = set(), set()
    for path in oebps.glob("*.xhtml"):
        if fix_xhtml(path, inlined):
            svg_docs.add(path.name)
    ncx = oebps / "hott-epub.ncx"
    ncx.write_text(apply_fixes(ncx.read_text(encoding="utf-8")), encoding="utf-8")
    fix_opf(oebps / "content.opf", svg_docs, inlined)
    add_cover(oebps)
    for name in inlined:
        (oebps / name).unlink()
    rezip(src, out)


if __name__ == "__main__":
    main()
