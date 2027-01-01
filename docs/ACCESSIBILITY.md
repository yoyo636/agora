# Accessibility: the measurable part of "美观"

Aesthetics claims should be testable, not vibes. This document records the
WCAG 2.1 contrast audit of the two colour systems Agora ships, what was
found, what was fixed, and how to re-run the audit. It is enforced by
`tests/test_site_a11y.py` (11 checks).

## Method

WCAG 2.1 relative luminance over sRGB, contrast ratio
`(L1 + 0.05) / (L2 + 0.05)`. Thresholds:

- **AA normal text** — ≥ 4.5:1
- **AA large text** (≥ 24px or ≥ 18.66px bold) — ≥ 3:1
- **AA non-text** (focus rings, state indicators) — ≥ 3:1

For `rgba(fg, a)` text over an opaque plate we audit the *blended* colour
(`fg·a + bg·(1−a)`), which is what the reader actually sees.

## Findings (before the fix)

### Site — Greek two-palette layer (`site/index.html`)

The layer ships parchment/marble paper surfaces and obsidian plates with a
single antique-gold accent `--gold: #C6A15B`. Gold works beautifully on
obsidian (8.04:1) but was also used as *text* on the paper surfaces:

| Pair | Ratio | Verdict |
|---|---|---|
| gold text on parchment (`#C6A15B` on `#F7F1E3`) | **2.16:1** | fails AA normal, AA large, and non-text |
| gold-hover on parchment (`#A8843F`) | 3.09:1 | fails AA normal |
| ivory at α=0.32 (terminal row gutters) on obsidian | 2.56:1 | fails AA |
| ivory at α=0.45 (code comments, footer base) on obsidian | 3.98:1 | fails AA |
| ink on parchment, ivory on obsidian, muted on parchment | 15.97 / 16.49 / 6.91 | pass |

### TUI — `agora/ui/theme.py`

| Pair | Ratio | Verdict |
|---|---|---|
| `MUTED` (`#636b80`) on `BG` / `PANEL` / `PANEL_ALT` | 3.63 / 3.40 / 3.17 | fails AA everywhere it is used for hints |

## Fixes

1. **`--gold-ink: #765927`** (with `--gold-ink-hover: #5E4620`): a darker tone
   of the *same* antique-gold hue (~38°), used for gold text on light
   surfaces (`.display em`, `.ch__no`, `.item__no`, figure captions,
   `.get__side b`, `.comm-card .sub`) and the default focus ring. Pure
   `--gold` remains for hairlines, fills and text on obsidian. This keeps the
   two-palette promise — the accent family is unchanged, only the text-safe
   tone is new.
2. **Per-surface focus ring**: `.plate :focus-visible, footer :focus-visible`
   override back to `--gold` (8.04:1 on obsidian).
3. **Low-alpha ivory raised to α=0.52** (blends to ≥ 4.9:1): terminal row
   gutters, code comments in `.cblock`, footer base line.
4. **TUI `MUTED` `#636b80` → `#7c859b`**: 5.23 / 4.90 / 4.57 on BG / PANEL /
   PANEL_ALT, still visibly dimmer than `DIM` (`#949bb0`) so the text
   hierarchy survives.

## After the fix (asserted values)

| Pair | Ratio |
|---|---|
| ink on parchment | 15.97 |
| muted on parchment / marble / tint | 6.91 / 6.39 / 5.57 |
| gold-ink on parchment / marble / tint | 5.78 / 5.34 / 4.66 |
| ivory on obsidian / obsidian-2 | 16.49 / 15.61 |
| gold on obsidian / obsidian-2 | 8.04 / 7.61 |
| gold-hover on obsidian / obsidian-2 | 5.61 / 5.31 |
| TUI `MUTED` on BG / PANEL / PANEL_ALT | 5.23 / 4.90 / 4.57 |

All other semantic TUI foregrounds (BRONZE, GOLD, AEGEAN, LAUREL, TERRA,
MARBLE, DIM, ORACLE) are ≥ 5.55:1 on every panel background.

## Re-run

```bash
python3 -m unittest tests.test_site_a11y
```

## Limits (what this does *not* claim)

- Only the palette pairs listed in the test are covered; rendered output can
  still layer images/gradients the audit cannot see.
- Contrast ratio measures legibility, not beauty. It is the *floor* under the
  design, not a substitute for taste.
- The audit is static CSS/token math; no pixel-diff screenshots are asserted.
