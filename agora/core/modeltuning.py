"""Model-tier recognition and per-tier harness profiles.

Not every model should be driven the same way by the same kernel:

* ``strong`` (frontier coding models): give broad tools, low temperature is
  unnecessary, minimal nudging, compact nudges that never nag a model into loops.
* ``medium`` (fast flagship / Flash-class models such as SenseNova 6.9 Flash,
  Gemini Flash, Haiku): these write working code quickly but tend to run endless
  verification sweeps or aesthetic tweaks. Give them a tight stop contract, a
  moderate curated tool set, and an explicit post-verification plateau stop.
* ``weak`` (small local models, roughly 1B-14B, or weak instruction followers):
  give the smallest viable tool set, concrete tool-choice examples, higher nudge
  tolerance for "promised but did not call a tool", and compact tool outputs.

Auto-detection is deterministic and offline by default (model id rules + optional
endpoint model metadata). An optional 2-question live micro-probe can refine a
shaky classification and caches its result on disk. Everything is overridable.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TIERS = ("strong", "medium", "weak")

# Tools that count as verification evidence for _verification_gap and nudges.
VERIFY_TOOLS = (
    "Bash",
    "TestRun",
    "BlenderRun",
    "BlenderInspect",
    "BlenderRender",
    "GodotRun",
    "GodotCheck",
)

# Domain packs whose verification contract names concrete evidence tools: a
# plain Bash exit 0 (for example `python -m py_compile`) is not proof after the
# last edit; one of these tools must have succeeded after it. Domains not listed
# keep the generic VERIFY_TOOLS rule.
DOMAIN_EVIDENCE_TOOLS: Dict[str, Tuple[str, ...]] = {
    "backend": ("HttpRequest", "HttpBatch", "SqliteQuery", "TestRun"),
    "blender": ("BlenderRun", "BlenderInspect", "BlenderRender"),
    "game": ("GodotRun", "GodotCheck"),
}

# Tools that are never exposed by default under a tier profile, so they stay
# reachable through ToolLoad (or auto-load if called directly by name).
_ALWAYS_DEFERRED = ("Forge", "Talos")

_BASE_ACTIVE: Dict[str, Tuple[str, ...]] = {
    "weak": ("Read", "Write", "Edit", "Glob", "Grep", "Bash", "TodoWrite", "TestRun"),
    "medium": ("Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "Bash", "TodoWrite", "TestRun", "SyntaxCheck"),
    "strong": (),  # strong gets everything except _ALWAYS_DEFERRED
}

_DOMAIN_ACTIVE: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "weak": {
        "backend": ("ProcessStart", "ProcessLogs", "ProcessStop", "HttpRequest"),
        "blender": ("BlenderRun", "BlenderInspect", "BlenderRender"),
        "game": ("GodotRun", "GodotCheck"),
        "default": ("ProcessStart", "ProcessLogs", "ProcessStop"),
    },
    "medium": {
        "backend": ("ProcessStart", "ProcessLogs", "ProcessStop", "HttpRequest", "HttpBatch", "SqliteQuery"),
        "blender": ("BlenderRun", "BlenderInspect", "BlenderRender"),
        "game": ("GodotRun", "GodotCheck"),
        "default": ("ProcessStart", "ProcessLogs", "ProcessStop", "HttpRequest", "HttpBatch"),
    },
    "strong": {
        "backend": (),
        "blender": (),
        "game": (),
        "default": (),
    },
}

VERIFY_HINTS = {
    "blender": "BlenderInspect / BlenderRender after the last edit (BlenderRun to build)",
    "game": "GodotCheck / GodotRun after the last edit",
    "backend": "HttpRequest / HttpBatch against the running server, plus SqliteQuery to read the store back (or TestRun)",
    "default": "Bash or TestRun",
}

_STOP_CONTRACT = (
    "\n\nConvergence & scope contract (highest priority):\n"
    "- Implement ONLY what the task explicitly asks for. Domain playbook items that are not part of "
    "this request (for example idempotency keys, cursor pagination, extra auth schemes) are reference only — ignore them.\n"
    "- Once every stated requirement has passed ONE clean end-to-end verification, STOP verifying and "
    "answer immediately. Do not invent additional stress tests, edge cases, restart checks, camera tweaks "
    "or cosmetic polish unless a stated requirement failed.\n"
    "- Keep each turn purposeful: batch independent reads/checks in one turn instead of drip-feeding single calls."
)

_STRONG_OVERLAY = (
    "\n\nModel profile (strong / frontier coding model):\n"
    "- You have broad tool access. Use parallel tool calls for independent reads and edits.\n"
    "- Skip ceremony: read the relevant code, make a clean minimal change, verify once with the project's "
    "checks or the domain verification tools, then write a concise factual summary.\n"
    "- You do not need TodoWrite for small two-step tasks; do not call Forge or Talos unless you genuinely "
    "lack a tool or need a destructive grant (use ToolLoad if you ever need them).\n"
) + _STOP_CONTRACT

_MEDIUM_OVERLAY = (
    "\n\nModel profile (medium / fast Flash-class model):\n"
    "- Batch related tool calls in a single turn (several Read/HttpBatch/checks together) to save rounds.\n"
    "- Use MultiEdit for multiple changes to the same file rather than many small Edit turns.\n"
    "- Run ONE compact verification pass covering all stated requirements (TestRun for tests, HttpBatch "
    "for HTTP APIs, BlenderInspect/BlenderRender for Blender, GodotCheck for Godot). A single failing check "
    "means fix the code first — do not start a new verification sweep while checks are failing.\n"
    "- Extra tools (WebFetch, GitDiff, JsonQuery, FindSymbol, ImageStats, SqliteQuery, etc.) can be enabled "
    "with ToolLoad when you actually need them.\n"
) + _STOP_CONTRACT

_WEAK_OVERLAY = (
    "\n\nModel profile (weak / small local model — follow these steps literally):\n"
    "1. Work in small steps. Use Read or Grep to find the exact code before editing; never guess file paths.\n"
    "2. To edit an existing file, call Edit (or Write for a brand-new file). Use Bash ONLY for running "
    "commands/tests, never for viewing files you can read with Read.\n"
    "3. After editing, run one check (TestRun, Bash, or the domain check tool listed in the workspace notes). "
    "If it prints exit 0 (or no error), your job is done — write 2-4 plain sentences about what changed.\n"
    "4. Never output a promise like 'I will now...' without calling the tool in the same turn. If a tool "
    "fails twice with the same error, Read the file again and try a different argument, do not repeat it.\n"
    "5. Only use the tools listed. If you truly need an unlisted tool, call ToolLoad with its name first.\n"
) + _STOP_CONTRACT

_PROFILE_SPECS: Dict[str, Dict[str, Any]] = {
    "strong": {
        "label": "strong / flagship coding model",
        "temperature": 0.2,
        "max_iterations": 50,
        "max_nudges": 2,
        "compact_ratio": 0.78,
        "max_tool_result_chars": 12000,
        "plateau_grace": 3,
        "vision": True,
        "overlay": _STRONG_OVERLAY,
    },
    "medium": {
        "label": "medium / fast Flash-class model",
        "temperature": 0.15,
        "max_iterations": 60,
        "max_nudges": 4,
        "compact_ratio": 0.65,
        "max_tool_result_chars": 8000,
        "plateau_grace": 2,
        "vision": True,
        "overlay": _MEDIUM_OVERLAY,
    },
    "weak": {
        "label": "weak / small local model",
        "temperature": 0.1,
        "max_iterations": 70,
        "max_nudges": 6,
        "compact_ratio": 0.55,
        "max_tool_result_chars": 5000,
        "plateau_grace": 2,
        "vision": False,
        "overlay": _WEAK_OVERLAY,
    },
}


@dataclass
class ModelProfile:
    tier: str
    model: str = ""
    domain: str = ""
    source: str = "rules"
    reasons: Tuple[str, ...] = ()
    score: float = 0.0

    @property
    def spec(self) -> Dict[str, Any]:
        return _PROFILE_SPECS[self.tier]

    @property
    def label(self) -> str:
        return str(self.spec["label"])

    @property
    def temperature(self) -> float:
        return float(self.spec["temperature"])

    @property
    def max_iterations(self) -> int:
        return int(self.spec["max_iterations"])

    @property
    def max_nudges(self) -> int:
        return int(self.spec["max_nudges"])

    @property
    def compact_ratio(self) -> float:
        return float(self.spec["compact_ratio"])

    @property
    def max_tool_result_chars(self) -> int:
        return int(self.spec["max_tool_result_chars"])

    @property
    def plateau_grace(self) -> int:
        return int(self.spec["plateau_grace"])

    @property
    def vision(self) -> bool:
        """Whether this tier's typical models accept image input by default."""
        return bool(self.spec.get("vision", False))

    @property
    def system_overlay(self) -> str:
        return str(self.spec["overlay"])

    @property
    def verify_hint(self) -> str:
        if self.domain in VERIFY_HINTS:
            return VERIFY_HINTS[self.domain]
        return VERIFY_HINTS["default"]

    def active_tool_names(self, available: List[str]) -> List[str]:
        avail = set(available)
        if self.tier == "strong":
            names = [n for n in available if n not in _ALWAYS_DEFERRED]
        else:
            chosen = list(_BASE_ACTIVE[self.tier])
            dom_map = _DOMAIN_ACTIVE[self.tier]
            chosen += list(dom_map.get(self.domain or "default", dom_map["default"]))
            names = []
            for n in chosen:
                if n in avail and n not in names:
                    names.append(n)
            for n in available:
                if n in _DOMAIN_ACTIVE[self.tier].get("blender", ()) + _DOMAIN_ACTIVE[self.tier].get("game", ()):
                    # domain-specific tool groups are always active together in their own domain
                    if n not in names and self.domain in ("blender", "game"):
                        names.append(n)
            if self.vision and "ViewImage" in avail and "ViewImage" not in names:
                names.append("ViewImage")
        return names

    def as_dict(self) -> Dict[str, Any]:
        return {
            "tier": self.tier,
            "label": self.label,
            "model": self.model,
            "domain": self.domain,
            "source": self.source,
            "score": round(self.score, 1),
            "reasons": list(self.reasons),
            "temperature": self.temperature,
            "max_iterations": self.max_iterations,
            "max_nudges": self.max_nudges,
            "compact_ratio": self.compact_ratio,
            "max_tool_result_chars": self.max_tool_result_chars,
            "plateau_grace": self.plateau_grace,
            "vision": self.vision,
        }


_PARAM_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*b(?:$|[^a-z])", re.IGNORECASE)
_MOE_ACTIVE_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*b\s*[-_]?a\s*(\d{1,3}(?:\.\d+)?)\s*b", re.IGNORECASE)
_MOE_EXPERTS_RE = re.compile(r"(?<![\d.])(\d{1,2})\s*x\s*(\d{1,3}(?:\.\d+)?)\s*b", re.IGNORECASE)


def _has_tag(name: str, tag: str) -> bool:
    """Match a variant tag as a whole token ('gemini' must never be read as 'mini')."""
    return re.search(r"(?:^|[-_/:.]|\s)%s(?:$|[-_/:.]|\s)" % re.escape(tag), name) is not None


def _param_billions(model: str) -> Optional[float]:
    """Extract a parameter-count tag like '7b' or '32b' without catching version numbers."""
    name = model.lower()
    # Avoid matching hex-ish model names or digits preceded by letters (e.g. qwen2.5 -> no b anyway).
    for m in _PARAM_RE.finditer(name):
        val = float(m.group(1))
        if 0.2 <= val <= 2000:
            return val
    return None


def _moe_params(model: str) -> Optional[Tuple[float, float]]:
    """Return (total_b, active_b) for MoE ids such as '30b-a3b' or '8x7b'."""
    name = model.lower()
    m = _MOE_ACTIVE_RE.search(name)
    if m:
        total, active = float(m.group(1)), float(m.group(2))
        if 0.2 <= total <= 2000 and 0.2 <= active <= total:
            return total, active
    m = _MOE_EXPERTS_RE.search(name)
    if m:
        experts, each = int(m.group(1)), float(m.group(2))
        if 2 <= experts <= 64 and 0.2 <= each <= 200:
            return experts * each, each
    return None


def classify_model(
    model: str,
    metadata: Optional[Dict[str, Any]] = None,
    probe_score: Optional[float] = None,
) -> Tuple[str, float, Tuple[str, ...], str]:
    """Classify into ('strong'|'medium'|'weak', score, reasons, source)."""
    name = (model or "").lower().strip()
    score = 0.0
    reasons: List[str] = []

    def bump(points: float, why: str) -> None:
        nonlocal score
        score += points
        reasons.append(("%s (%+d)" % (why, points)) if points else ("%s (0)" % why))

    moe = _moe_params(name)
    params = None if moe is not None else _param_billions(name)

    # Frontier coding families
    if "opus" in name:
        bump(55, "Claude Opus family")
    if "sonnet" in name and not _has_tag(name, "haiku"):
        if "sonnet-4" in name and not re.search(r"sonnet-4[-.]6", name):
            bump(30, "Claude Sonnet 4.x")
        else:
            bump(42, "Claude Sonnet frontier")
    if re.search(r"\bgpt-5(?:[.-]\d+)?(?:$|[-_:])", name) and not any(
        _has_tag(name, t) for t in ("mini", "nano", "lite")
    ):
        bump(45, "GPT-5 flagship")
    if re.search(r"\bo[34](?:-pro)?\b", name) and not _has_tag(name, "mini"):
        bump(40, "OpenAI o-series reasoning flagship")
    if any(k in name for k in ("deepseek-r1", "deepseek-r2", "deepseek-reasoner")):
        bump(42, "DeepSeek reasoning")
    if re.search(r"deepseek-v[34](?:[.-]\d+)?(?:$|[-_:])", name) and not any(
        _has_tag(name, t) for t in ("flash", "lite")
    ):
        bump(35, "DeepSeek V3/V4 flagship")
    if re.search(r"kimi[-_]?k[23]", name) and not _has_tag(name, "lite"):
        bump(35, "Kimi K2/K3 flagship")
    if "gemini" in name and _has_tag(name, "pro") and not _has_tag(name, "lite"):
        bump(35, "Gemini Pro flagship")
    if re.search(r"\bgrok-[34]\b", name) and not any(_has_tag(name, t) for t in ("fast", "mini", "lite")):
        bump(35, "Grok flagship")
    if re.search(r"minimax[-_]?m2", name) and not _has_tag(name, "lite"):
        bump(30, "MiniMax M2 flagship MoE")
    if any(k in name for k in ("qwen3-max", "qwen-max", "qwen3.5-max", "qwen-plus-max")):
        bump(40, "Qwen Max")
    if "qwen3-coder" in name or "qwen-coder" in name:
        large = (params is None or params >= 60) and (moe is None or moe[0] >= 60)
        if large and not _has_tag(name, "lite"):
            bump(35, "Qwen Coder flagship")
    if "qwq" in name:
        bump(15, "QwQ reasoning family")
    if re.search(r"glm-5(?:[.-]\d+)?(?:$|[-_:])", name) and not _has_tag(name, "air"):
        bump(35, "GLM-5 flagship")
    if re.search(r"glm-4\.[56]", name) and not _has_tag(name, "air"):
        bump(25, "GLM-4.5/4.6 flagship")

    # Mid / fast / flash-class models: strong enough to code, prone to over-verification
    if any(k in name for k in ("sensenova-6.9", "sensenova-6.8", "sensechat")) and not _has_tag(name, "lite"):
        bump(5, "SenseNova fast flagship/flash class")
    elif "flash" in name and not _has_tag(name, "lite"):
        bump(5, "Flash-class fast model")
    if not _has_tag(name, "opus") and any(_has_tag(name, t) for t in ("haiku", "mini", "air", "turbo")):
        if _has_tag(name, "mini") and "gpt-5" in name:
            bump(0, "GPT-5 mini tier")
        elif _has_tag(name, "air") and "glm" in name:
            bump(-5, "GLM Air lightweight variant")
        else:
            bump(-5, "Lightweight/fast variant tag")
    if "deepseek-chat" in name or "deepseek-flash" in name or "v4.1-flash" in name or "v4-flash" in name:
        bump(3, "DeepSeek fast serving tier")

    # Small / lite / weak-model signals
    if "flash-lite" in name or any(_has_tag(name, t) for t in ("nano", "tiny", "edge", "onnx")):
        bump(-40, "Ultra-lightweight tag")
    elif _has_tag(name, "lite"):
        bump(-25, "Lite model tag")

    if moe is not None:
        total, active = moe
        if total >= 100:
            if active >= 8:
                bump(35, "MoE %.0fB total / %.0fB active (flagship-scale)" % (total, active))
            else:
                bump(30, "MoE %.0fB total / %.0fB active (sparse flagship)" % (total, active))
        elif total >= 30:
            bump(0, "MoE %.0fB total / %.0fB active (mid-size)" % (total, active))
        else:
            bump(-30, "MoE %.0fB total / %.0fB active (small)" % (total, active))
    elif params is not None:
        if params <= 4:
            bump(-50, "Parameter size %.1fB (<=4B)" % params)
        elif params <= 14:
            bump(-35, "Parameter size %.1fB (<=14B)" % params)
        elif params <= 35:
            bump(-5, "Parameter size %.1fB (mid-size local)" % params)
        elif params >= 64:
            bump(35, "Parameter size %.0fB (>=64B)" % params)

    # Optional endpoint metadata (context window / param fields if a gateway publishes them)
    source = "rules"
    if metadata:
        meta_str = json.dumps(metadata).lower()
        ctx_val = metadata.get("context_length") or metadata.get("context_window") or 0
        if isinstance(ctx_val, (int, float)) and ctx_val >= 500000 and score < 25 and "flash" not in name:
            bump(8, "Large context metadata %.0f" % ctx_val)
        if "parameter" in meta_str:
            found = _param_billions(meta_str)
            if found is not None and params is None and moe is None:
                if found <= 14:
                    bump(-30, "Metadata params %.1fB" % found)
                elif found >= 64:
                    bump(30, "Metadata params %.1fB" % found)

    if score >= 25:
        tier = "strong"
    elif score >= -12:
        tier = "medium"
    else:
        tier = "weak"

    # Live micro-probe score in 0..100 (None when not run): only nudges shaky cases
    # by at most one tier, and can never push below 'weak'/'medium' boundaries blindly.
    if probe_score is not None:
        source = "probe+rules"
        reasons.append("live micro-probe score %.0f" % probe_score)
        order = ["weak", "medium", "strong"]
        idx = order.index(tier)
        if probe_score < 50 and idx > 0:
            idx -= 1
            reasons.append("probe weak on format/logic, downgraded one tier")
        elif probe_score >= 95 and tier == "weak" and params is not None and params > 20:
            idx += 1
            reasons.append("probe strong on mid-size model, upgraded one tier")
        tier = order[idx]

    return tier, score, tuple(reasons), source


def resolve_profile(
    model: str,
    tier: str = "auto",
    domain: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    probe_score: Optional[float] = None,
) -> ModelProfile:
    """Build a ModelProfile for an explicit tier ('strong'|'medium'|'weak') or 'auto'."""
    tier_clean = (tier or "auto").strip().lower()
    if tier_clean in TIERS:
        t = tier_clean
        prof = ModelProfile(tier=t, model=model, domain=domain, source="override", reasons=("explicit --model-tier",), score=0.0)
        return prof
    t, score, reasons, source = classify_model(model, metadata=metadata, probe_score=probe_score)
    return ModelProfile(tier=t, model=model, domain=domain, source=source, reasons=reasons, score=score)


# ---------------------------------------------------------------------------
# Optional live micro-probe (cached on disk, 2 tiny prompts, no tools)
# ---------------------------------------------------------------------------

_PROBE_FORMAT_Q = 'Reply with ONLY this exact JSON object and nothing else: {"ready": true, "count": 3}'
_PROBE_LOGIC_Q = (
    "The Python function def first(xs):\n    return xs[0]\n"
    "crashes when xs is []. Reply with ONLY the complete corrected function (at most 3 lines) "
    "so first([]) returns None and first([7]) returns 7."
)


def run_micro_probe(client: Any, timeout: float = 60.0) -> Dict[str, Any]:
    """Run two tiny deterministic tasks to check format and basic logic discipline."""
    t0 = time.time()
    format_ok = False
    logic_ok = False
    err = ""
    saved_budget = getattr(client, "thinking_budget", None)
    if saved_budget is not None:
        try:
            client.thinking_budget = 0
        except Exception:
            saved_budget = None
    for q, kind in ((_PROBE_FORMAT_Q, "format"), (_PROBE_LOGIC_Q, "logic")):
        try:
            turn = client.complete(
                [{"role": "user", "content": q}],
                tools=None,
                system="You follow output instructions strictly.",
                max_tokens=512,
                temperature=0.0,
                stream=False,
            )
            txt = (turn.content or "").strip()
            if kind == "format":
                clean = txt[7:-3].strip() if txt.startswith("```") and txt.endswith("```") else txt
                try:
                    obj = json.loads(clean)
                    format_ok = obj.get("ready") is True and obj.get("count") == 3 and txt.startswith("{")
                except ValueError:
                    format_ok = False
            else:
                compact = re.sub(r"\s+", " ", txt).replace("`", "")
                if "def first" in compact and ("if xs" in compact or "len(xs)" in compact or "if len" in compact):
                    logic_ok = "None" in compact and "xs[0]" in compact
        except Exception as exc:
            err = str(exc)[:160]
    if saved_budget is not None:
        try:
            client.thinking_budget = saved_budget
        except Exception:
            pass
    score = (50.0 if format_ok else 0.0) + (50.0 if logic_ok else 0.0)
    return {
        "score": score,
        "format_ok": format_ok,
        "logic_ok": logic_ok,
        "seconds": round(time.time() - t0, 2),
        "error": err,
    }


def load_cached_probe(home: Path, model: str, base_url: str, max_age_s: float = 86400.0) -> Optional[Dict[str, Any]]:
    path = Path(home) / "model_tiers.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rec = (data.get("probes") or {}).get("%s|%s" % (base_url, model))
    if not isinstance(rec, dict):
        return None
    if time.time() - float(rec.get("ts", 0)) > max_age_s:
        return None
    return rec


def save_cached_probe(home: Path, model: str, base_url: str, result: Dict[str, Any]) -> None:
    path = Path(home) / "model_tiers.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        data = {}
    data.setdefault("probes", {})["%s|%s" % (base_url, model)] = dict(result, ts=time.time())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def describe_deferred(available_active: List[str], catalog_names: List[str]) -> List[str]:
    active = set(available_active)
    return [n for n in catalog_names if n not in active and n != "ToolLoad"]
