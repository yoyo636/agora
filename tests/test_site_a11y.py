"""WCAG 2.1 contrast audits for the shipped visual identity.

"美观" claims should be measurable. This module computes WCAG 2.1 relative
luminance / contrast ratios for the two colour systems that ship with Agora:

* the Greek two-palette layer of the public site (``site/index.html``), and
* the terminal-UI theme (``agora/ui/theme.py``).

Every foreground/background pair a reader actually meets as text must clear
WCAG AA (4.5:1 for normal text, 3:1 for large text, 3:1 for non-text UI such
as focus rings).  If someone re-tunes a colour and drops below the threshold,
these tests fail with the computed ratio in the message.
"""

import math
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site" / "index.html"
THEME = ROOT / "agora" / "ui" / "theme.py"


def _srgb_channel(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * _srgb_channel(r) + 0.7152 * _srgb_channel(g) + 0.0722 * _srgb_channel(b)


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = sorted((relative_luminance(fg), relative_luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def blend(fg: str, bg: str, alpha: float) -> str:
    """Effective colour of ``fg`` at ``alpha`` over an opaque ``bg``."""
    f = [int(fg.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    b = [int(bg.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    mixed = [round(alpha * x + (1 - alpha) * y) for x, y in zip(f, b)]
    return "#{:02x}{:02x}{:02x}".format(*mixed)


def parse_palette(css: str) -> dict:
    return {
        name.strip(): value.strip()
        for name, value in re.findall(r"--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\s*;", css)
    }


def last_rule(css: str, selector: str) -> str:
    """Body of the last rule whose selector (CSS comments stripped) matches
    exactly; later rules win the cascade."""
    hits = []
    for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", css):
        sel = re.sub(r"/\*.*?\*/", "", sel, flags=re.S).strip()
        if sel == selector:
            hits.append(body.strip())
    if not hits:
        raise AssertionError(f"selector not found: {selector}")
    return hits[-1]


def site_css() -> str:
    return SITE.read_text(encoding="utf-8")


def site_palette() -> dict:
    css = site_css()
    marker = "Greek two-palette layer"
    block = css[css.index(marker) :]
    block = block[block.index(":root{") :]
    block = block[: block.index("}")]
    palette = parse_palette(block)
    assert palette, "no palette variables parsed from the two-palette layer"
    return palette


AA_NORMAL = 4.5
AA_LARGE = 3.0


class TestContrastMath(unittest.TestCase):
    def test_known_ratios(self):
        self.assertAlmostEqual(contrast_ratio("#000000", "#ffffff"), 21.0, places=2)
        self.assertAlmostEqual(contrast_ratio("#ffffff", "#ffffff"), 1.0, places=2)

    def test_blend(self):
        self.assertEqual(blend("#ffffff", "#000000", 0.5), "#808080")


class TestSitePaletteContrast(unittest.TestCase):
    """Text pairs of the Greek two-palette layer must clear WCAG AA."""

    PAIRS_AA_NORMAL = [
        # (foreground token, background token)
        ("ink", "parchment"),
        ("muted", "parchment"),
        ("ink", "marble"),
        ("muted", "marble"),
        ("ink", "tint"),
        ("muted", "tint"),
        ("gold-ink", "parchment"),
        ("gold-ink", "marble"),
        ("gold-ink", "tint"),
        ("ivory", "obsidian"),
        ("ivory", "obsidian-2"),
        ("gold", "obsidian"),
        ("gold", "obsidian-2"),
        ("gold-hover", "obsidian"),
        ("gold-hover", "obsidian-2"),
    ]
    PAIRS_AA_LARGE = [("gold-ink", "parchment")]  # .display em is large display text

    def test_palette_parses(self):
        p = site_palette()
        for token in ("parchment", "marble", "tint", "ink", "muted", "gold",
                      "gold-ink", "obsidian", "obsidian-2", "ivory"):
            self.assertIn(token, p, f"missing palette token --{token}")

    def test_normal_text_pairs_clear_aa(self):
        p = site_palette()
        for fg, bg in self.PAIRS_AA_NORMAL:
            ratio = contrast_ratio(p[fg], p[bg])
            self.assertGreaterEqual(
                ratio, AA_NORMAL, f"--{fg} on --{bg} is {ratio:.2f}:1 (< {AA_NORMAL}:1)"
            )

    def test_large_text_pairs_clear_aa_large(self):
        p = site_palette()
        for fg, bg in self.PAIRS_AA_LARGE:
            ratio = contrast_ratio(p[fg], p[bg])
            self.assertGreaterEqual(ratio, AA_LARGE, f"--{fg} on --{bg} is {ratio:.2f}:1")

    def test_alpha_text_on_obsidian_clears_aa(self):
        """rgba(243,235,221,a) text over the obsidian plates resolves to a
        blended colour; the shipped alphas must still clear AA after blending."""
        p = site_palette()
        ivory, ob = p["ivory"], p["obsidian"]
        for alpha in (0.52, 0.58, 0.6, 0.68, 0.7, 0.78, 0.9):
            ratio = contrast_ratio(blend(ivory, ob, alpha), ob)
            self.assertGreaterEqual(
                ratio, AA_NORMAL, f"ivory at alpha {alpha} over obsidian is {ratio:.2f}:1"
            )

    def test_light_surface_gold_text_uses_gold_ink(self):
        css = site_css()
        for selector in (
            ".display em",
            ".ch__no",
            ".item__no",
            ".figterm figcaption b",
            ".figreal figcaption b",
            ".get__side b",
            ".comm-card .sub",
        ):
            body = last_rule(css, selector)
            self.assertIn(
                "color:var(--gold-ink)",
                body.replace(" ", ""),
                f"{selector} must set text colour with --gold-ink on a light surface",
            )

    def test_focus_ring_is_visible_on_both_surfaces(self):
        css = site_css()
        base = last_rule(css, ":focus-visible")
        self.assertIn("var(--gold-ink)", base)  # light parchment default
        dark = last_rule(css, ".plate :focus-visible,footer :focus-visible")
        self.assertIn("var(--gold)", dark)  # obsidian plate / footer override

    def test_gold_ink_is_a_darker_tone_of_the_same_gold(self):
        """Keep the two-palette promise: --gold-ink stays in the antique-gold
        hue family (hue ~38° in HSL) rather than drifting to another colour."""
        import colorsys

        p = site_palette()
        hue_gold = colorsys.rgb_to_hls(
            int(p["gold"][1:3], 16) / 255, int(p["gold"][3:5], 16) / 255, int(p["gold"][5:7], 16) / 255
        )[0]
        hue_ink = colorsys.rgb_to_hls(
            int(p["gold-ink"][1:3], 16) / 255,
            int(p["gold-ink"][3:5], 16) / 255,
            int(p["gold-ink"][5:7], 16) / 255,
        )[0]
        self.assertLess(abs(hue_gold - hue_ink), 0.01)
        self.assertLess(relative_luminance(p["gold-ink"]), relative_luminance(p["gold"]))


class TestTuiThemeContrast(unittest.TestCase):
    """Every semantic foreground in the terminal theme must clear AA on all
    three panel backgrounds (BG, PANEL, PANEL_ALT)."""

    FOREGROUNDS = ["BRONZE", "GOLD", "AEGEAN", "LAUREL", "TERRA", "MARBLE", "DIM", "MUTED", "ORACLE"]
    BACKGROUNDS = ["BG", "PANEL", "PANEL_ALT"]

    def theme_colors(self) -> dict:
        src = THEME.read_text(encoding="utf-8")
        colors = dict(re.findall(r'^([A-Z_]+) = "(#[0-9a-fA-F]{6})"', src, re.M))
        for name in self.FOREGROUNDS + self.BACKGROUNDS:
            self.assertIn(name, colors, f"theme.py is missing {name}")
        return colors

    def test_semantic_foregrounds_clear_aa(self):
        colors = self.theme_colors()
        for fg in self.FOREGROUNDS:
            for bg in self.BACKGROUNDS:
                ratio = contrast_ratio(colors[fg], colors[bg])
                self.assertGreaterEqual(
                    ratio,
                    AA_NORMAL,
                    f"{fg} ({colors[fg]}) on {bg} ({colors[bg]}) is {ratio:.2f}:1",
                )

    def test_muted_stays_dimmer_than_dim(self):
        """MUTED is for secondary text: it must still read *dimmer* than DIM so
        the hierarchy survives the accessibility fix."""
        colors = self.theme_colors()
        self.assertLess(relative_luminance(colors["MUTED"]), relative_luminance(colors["DIM"]))


if __name__ == "__main__":
    unittest.main()
