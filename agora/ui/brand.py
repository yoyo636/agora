"""Agora brand identity — the handwritten signature on forge fire.

One white brush signature ``agora`` laid over a diffuse flame gradient of
rose, coral, amber and violet (forge-fire, chrysopoeia). The same field is
rendered three ways from this single source of truth:

* ``assets/agora-signature.svg`` — transparent vector signature
* ``assets/agora-logo.svg`` — 1600x1000 flame banner with the signature
* terminal banner (TUI Rich cells + plain 24-bit ANSI), sampled cell-by-cell

Standard library only: the plain line mode imports this without Textual.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from . import theme

SIGNATURE = "agora"
# Terminal wordmarks use Unicode mathematical bold script so terminals render
# the brand in a calligraphic face instead of the plain system monospace.
WORDMARK = "𝓪 𝓰 𝓸 𝓻 𝓪"
SCRIPT_BRAND = "𝓐𝓰𝓸𝓻𝓪"
TAGLINE_GREEK = "Ἀγορά τοῦ Λόγου"
TAGLINE_EN = "Assembly of Logos"
TAGLINE = f"{TAGLINE_GREEK} · {TAGLINE_EN}"

WHITE = "#ffffff"
BASE_HEX = "#b3134a"

# Flame blobs: (centre_u, centre_v, radius_u, radius_v, hex, weight) in a
# 1600x1000 frame normalised to 0..1. Mirrors the ellipses in the SVG logo.
FLAME_BLOBS: Tuple[Tuple[float, float, float, float, str, float], ...] = (
    (700 / 1600, 560 / 1000, 900 / 1600, 640 / 1000, "#ff4a2a", 0.95),
    (260 / 1600, 940 / 1000, 640 / 1600, 460 / 1000, "#ff9a2e", 0.90),
    (200 / 1600, 120 / 1000, 620 / 1600, 470 / 1000, "#ff2266", 0.85),
    (1380 / 1600, 130 / 1000, 660 / 1600, 520 / 1000, "#7b22d6", 0.90),
    (1560 / 1600, 640 / 1000, 520 / 1600, 470 / 1000, "#e01a55", 0.85),
    (1150 / 1600, 1010 / 1000, 620 / 1600, 420 / 1000, "#ff5a36", 0.75),
    (1240 / 1600, 40 / 1000, 420 / 1600, 280 / 1000, "#52154f", 0.55),
    (470 / 1600, 860 / 1000, 300 / 1600, 220 / 1000, "#ffc24a", 0.45),
)

BANNER_COLS = 64
BANNER_ROWS = 9
TAGLINE_INDENT = max(0, (BANNER_COLS - len(TAGLINE)) // 2)


def _hex_to_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _rgb_to_hex(rgb: Tuple[float, float, float]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return "#%02x%02x%02x" % (r, g, b)


def flame_rgb(u: float, v: float) -> Tuple[int, int, int]:
    """Sample the flame gradient at ``(u, v)`` in ``[0, 1]`` x ``[0, 1]``."""
    r, g, b = _hex_to_rgb(BASE_HEX)
    for cx, cy, rx, ry, hex_color, weight in FLAME_BLOBS:
        dx = (u - cx) / rx
        dy = (v - cy) / ry
        dist = (dx * dx + dy * dy) ** 0.5
        if dist >= 1.0:
            continue
        alpha = weight * (1.0 - dist) ** 1.25
        br, bg, bb = _hex_to_rgb(hex_color)
        r = r * (1.0 - alpha) + br * alpha
        g = g * (1.0 - alpha) + bg * alpha
        b = b * (1.0 - alpha) + bb * alpha
    return int(round(r)), int(round(g)), int(round(b))


def flame_hex(u: float, v: float) -> str:
    return _rgb_to_hex(flame_rgb(u, v))


def banner_cells(
    cols: int = BANNER_COLS, rows: int = BANNER_ROWS, wordmark: str = WORDMARK
) -> List[List[Tuple[str, Optional[str], str]]]:
    """Return the banner as rows of ``(glyph, fg_hex_or_None, bg_hex)`` cells.

    The wordmark is overlaid in white across the middle row.
    """
    grid: List[List[List[object]]] = []
    for row in range(rows):
        v = row / max(1, rows - 1)
        line: List[List[object]] = []
        for col in range(cols):
            u = col / max(1, cols - 1)
            line.append([" ", None, flame_hex(u, v)])
        grid.append(line)
    start = (cols - len(wordmark)) // 2
    mid = rows // 2
    for i, glyph in enumerate(wordmark):
        col = start + i
        if 0 <= col < cols and glyph != " ":
            grid[mid][col][0] = glyph
            grid[mid][col][1] = WHITE
    return [[(c[0], c[1], c[2]) for c in line] for line in grid]


def _fallback_lines(cols: int, rows: int, wordmark: str) -> List[str]:
    inner = cols - 2
    lines = ["╭" + "─" * inner + "╮"]
    for row in range(rows - 2):
        if row == (rows - 2) // 2:
            lines.append("│" + wordmark.center(inner) + "│")
        else:
            lines.append("│" + " " * inner + "│")
    lines.append("╰" + "─" * inner + "╯")
    return lines


def banner_ansi(color: bool = True, cols: int = BANNER_COLS, rows: int = BANNER_ROWS) -> List[str]:
    """Render the flame banner for a plain terminal (24-bit ANSI background)."""
    if not color:
        return _fallback_lines(cols, rows, WORDMARK)
    out: List[str] = []
    for line in banner_cells(cols, rows):
        buf: List[str] = []
        for glyph, fg, bg in line:
            r, g, b = _hex_to_rgb(bg)
            if fg:
                fr, fg_, fb = _hex_to_rgb(fg)
                buf.append("\x1b[1;38;2;%d;%d;%d;48;2;%d;%d;%dm%s" % (fr, fg_, fb, r, g, b, glyph))
            else:
                buf.append("\x1b[48;2;%d;%d;%dm%s" % (r, g, b, glyph))
        out.append("".join(buf) + "\x1b[0m")
    return out


def tagline_ansi(color: bool = True) -> str:
    """Greek in italic gold, separator in bronze, English in marble."""
    if not color:
        return TAGLINE
    return "".join(
        (
            "\x1b[3;1;38;2;242;197;114m" + TAGLINE_GREEK + "\x1b[0m",
            "\x1b[38;2;212;160;86m · \x1b[0m",
            "\x1b[38;2;232;225;210m" + TAGLINE_EN + "\x1b[0m",
        )
    )
