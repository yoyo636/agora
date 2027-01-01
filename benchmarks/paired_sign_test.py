"""Paired sign test over ab_compare result directories.

Scores every same-seed pair (agora arm vs claude arm) on two outcomes:

  * oracle pass    — the oracle's pass/fail verdict
  * clean finish   — oracle pass AND the run did not lean on a wall
                     (900 s timeout) or other rescue; ab_compare records
                     ``clean`` per run when available, else wall < timeout

and reports a two-sided binomial (sign) test over the discordant pairs on
each outcome, plus Fisher exact on the pooled pass counts. The sign test is
the honest paired instrument: seeds where both arms agree carry no
information about which arm is better, only the splits do.

Usage:
    python3 benchmarks/paired_sign_test.py results/2027-01-02-g13-ab \
        results/2027-01-02-g13-ab-seeds456 results/2027-01-02-g13-ab-seeds789

Accepts any number of result directories; per-task JSON files inside each
are read and de-duplicated by (task, seed, arm) with later directories
winning (so an extension batch supersedes an earlier one).
"""

import json
import math
import sys
from pathlib import Path


def _binom_two_sided(k, n):
    """Two-sided binomial p under p=0.5, exact for small n."""
    if n == 0:
        return 1.0
    k = min(k, n - k)
    total = sum(math.comb(n, i) for i in range(n + 1))
    tail = sum(math.comb(n, i) for i in range(0, k + 1))
    p = min(1.0, 2.0 * tail / total)
    return p


def _fisher_two_sided(a, b, c, d):
    """Two-sided Fisher exact for [[a, b], [c, d]] (agora pass/fail x claude)."""
    row1, row2 = a + b, c + d
    col1, col2 = a + c, b + d
    n = row1 + row2
    if min(col1, col2, row1, row2) == 0:
        return 1.0
    total = math.comb(n, row1)
    obs = math.comb(col1, a) * math.comb(col2, row1 - a)
    p_obs = obs / total
    p_acc = 0.0
    for x in range(max(0, col1 - row2), min(col1, row1) + 1):
        p = math.comb(col1, x) * math.comb(col2, row1 - x) / total
        if p <= p_obs * (1 + 1e-9):
            p_acc += p
    return min(1.0, p_acc)


def collect(dirs):
    """Yield deduped run records keyed by (task, seed, arm)."""
    seen = {}
    for d in dirs:
        for f in sorted(Path(d).glob("*.json")):
            if f.name in ("summary.json", "run_metadata.json"):
                continue
            try:
                data = json.loads(f.read_text())
            except ValueError:
                continue
            runs = data.get("runs") if isinstance(data, dict) else data
            if not isinstance(runs, list):
                continue
            for run in runs:
                if isinstance(run, dict) and "agora" in run and "claude" in run:
                    for arm in ("agora", "claude"):
                        rec = dict(run[arm])
                        rec["task"] = f.stem
                        rec["seed"] = run.get("seed")
                        seen[(f.stem, run.get("seed"), arm)] = rec
                elif isinstance(run, dict) and run.get("arm"):
                    seen[(f.stem, run.get("seed"), run["arm"])] = run
    return seen


def score(records, timeout_s=900.0):
    """Group into per-(task, seed) pairs and compute both outcomes."""
    pairs = {}
    for (task, seed, arm), rec in records.items():
        pairs.setdefault((task, seed), {})[arm] = rec
    out = []
    for (task, seed), arms in sorted(pairs.items()):
        if "agora" not in arms or "claude" not in arms:
            continue
        row = {"task": task, "seed": seed}
        for arm in ("agora", "claude"):
            rec = arms[arm]
            oracle = rec.get("oracle") or {}
            ok = rec.get("oracle_ok", oracle.get("ok"))
            wall = rec.get("wall_s") or 0.0
            clean = bool(ok) and wall < timeout_s * 0.999 and not rec.get("timed_out")
            row[arm] = {"pass": bool(ok), "clean": clean, "wall": wall}
        out.append(row)
    return out


def report(pairs):
    lines = []
    for outcome in ("pass", "clean"):
        disc_for_agora = disc_for_claude = both = neither = 0
        agora_wins_wall = 0
        for p in pairs:
            a, c = p["agora"][outcome], p["claude"][outcome]
            if a and not c:
                disc_for_agora += 1
            elif c and not a:
                disc_for_claude += 1
            elif a and c:
                both += 1
            else:
                neither += 1
            if p["agora"]["wall"] < p["claude"]["wall"]:
                agora_wins_wall += 1
        n_disc = disc_for_agora + disc_for_claude
        p_sign = _binom_two_sided(disc_for_agora, n_disc)
        p_wall = _binom_two_sided(len(pairs) - agora_wins_wall, agora_wins_wall)
        lines.append("%s: discordant %d (agora-only %d, claude-only %d), "
                     "both %d, neither %d — sign test p = %.4f"
                     % (outcome, n_disc, disc_for_agora, disc_for_claude,
                        both, neither, p_sign))
        lines.append("  agora faster in %d/%d pairs — wall sign test p = %.2e"
                     % (agora_wins_wall, len(pairs), p_wall))
    ap = sum(1 for p in pairs if p["agora"]["pass"])
    cp = sum(1 for p in pairs if p["claude"]["pass"])
    ac = sum(1 for p in pairs if p["agora"]["clean"])
    cc = sum(1 for p in pairs if p["claude"]["clean"])
    lines.append("pass   : agora %d/%d vs claude %d/%d — Fisher p = %.4f"
                 % (ap, len(pairs), cp, len(pairs),
                    _fisher_two_sided(ap, len(pairs) - ap, cp, len(pairs) - cp)))
    lines.append("clean  : agora %d/%d vs claude %d/%d — Fisher p = %.4f"
                 % (ac, len(pairs), cc, len(pairs),
                    _fisher_two_sided(ac, len(pairs) - ac, cc, len(pairs) - cc)))
    return "\n".join(lines)


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    records = collect(argv)
    pairs = score(records)
    if not pairs:
        print("no paired records found in: %s" % ", ".join(argv))
        return 1
    print("%d paired runs across %d directories" % (len(pairs), len(argv)))
    print(report(pairs))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
