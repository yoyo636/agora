"""Domain packs: specialist training that compounds.

A general coding agent stalls in three arenas for different reasons: scripted
3D work fails silently unless an artefact is re-opened and measured, game
engines punish GUI assumptions in headless runs, and backend tasks fail on
invariants (transaction boundaries, idempotency, authorisation) that no unit
test in the starter repo checks.

Each pack carries three things:

- a **playbook** injected into the kernel's system prompt when a session runs
  in that domain (`agora code --domain blender ...`);
- **failure signatures** that LessonMiner turns into procedure skills, so a
  mistake made in one session becomes a rule carried into the next;
- the **verification contract** the agent is expected to satisfy before it
  declares the task done.

Nothing here is model-specific: the same packs sharpen a 3B local model and a
frontier model, which is what makes the training harness in ``training/``
comparable across agents.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class DomainPack:
    id: str
    title: str
    aliases: Tuple[str, ...]
    tools: Tuple[str, ...]
    verify: str
    playbook: str
    lesson_rules: Tuple[Dict[str, str], ...] = ()


DOMAINS: Dict[str, DomainPack] = {}


def _register(pack: DomainPack) -> None:
    DOMAINS[pack.id] = pack


_register(
    DomainPack(
        id="blender",
        title="Blender / scripted 3D modelling",
        aliases=("blender", "bpy", "3d", "modeling"),
        tools=("BlenderRun", "BlenderInspect", "BlenderRender"),
        verify=(
            "re-open every artefact in a fresh `blender --background --factory-startup` process "
            "and measure it (dimensions, topology, materials, pixels); never trust the build script's own print"
        ),
        playbook="""Domain pack — Blender (scripted 3D modelling):

1. You are always headless. `bpy` exists only inside Blender: run every script with BlenderRun
   (`blender --background --factory-startup --python-exit-code 1 --python build.py`), never with plain
   `python3`. Without `--python-exit-code 1` a script exception still exits 0; never judge by exit code alone.
2. Start from an empty scene (`bpy.ops.wm.read_factory_settings(use_empty=True)`) so the script
   is idempotent: running it twice in a row must produce the same scene.
3. Prefer the data API (`bpy.data.*`, `bmesh`, `mesh.from_pydata`) over GUI-only `bpy.ops`.
   When an operator needs a selection / active object / mode, set them explicitly or wrap the
   call in `bpy.context.temp_override(...)`; never assume the default context.
4. Name objects deliberately and link them into the scene collection. Follow the brief's
   transform convention exactly, and re-check it before exporting:
   - "fully applied" / "identity" transforms (the usual case for exact dims/centres) means
     `bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)` on every object,
     so `matrix_world` is identity and the mesh vertices carry the world coordinates.
   - Only keep `obj.location` unapplied when the brief explicitly places objects by position
     (e.g. "the gem must sit at (0, 0, 0.5)") and says nothing about applying transforms.
   After saving, re-open the artefact and print each object's `matrix_world` and `dimensions` to
   confirm the convention you shipped matches the brief; bounding boxes are measured in world space.
5. Mesh hygiene before export: `mesh.validate()`, normals recalculated outward, closed solids
   with zero non-manifold edges, no loose vertices, and respect any triangle budget.
6. Materials are node materials: a Principled BSDF with explicit Base Color / Metallic /
   Roughness; do not rely on viewport-only colour.
7. Export with `bpy.ops.export_scene.gltf(filepath=..., export_format='GLB', export_apply=True)`;
   select explicitly (`use_selection=True` or collection export) when helpers exist.
8. Verify in a second process with BlenderInspect: load the `.blend` or import the `.glb` into a
   fresh Blender and read back dimensions, world bbox, names, materials, triangle count, manifold
   edges, UVs, animation. glTF splits vertices at hard edges, so manifold checks belong on the
   `.blend` mesh, never on the re-imported GLB.
9. Renders: use BlenderRender (Cycles CPU, low samples is deterministic headless) to write the PNG
   and read back coverage, mean/background colour and dominant palette; pass auto_camera when the
   scene has no camera or lights. Judge the numbers, not the exit code.
10. When a run fails, read the traceback line naming your script, fix that line, and re-run
    the whole script from a clean scene.""",
        lesson_rules=(
            {
                "id": "blender-run-inside-blender",
                "match": r"No module named 'bpy'",
                "title": "Run bpy inside Blender",
                "body": (
                    "`bpy` is importable only inside Blender: run `blender --background --factory-startup "
                    "--python script.py`. Never run a bpy script with plain `python3`; use python3 only for "
                    "external checks on the exported files."
                ),
            },
            {
                "id": "blender-operator-context",
                "match": r"context is incorrect|poll\(\) failed|context\.active_object|Operator bpy\.ops\..* could not be called",
                "title": "Give operators a real context",
                "body": (
                    "Object operators (bpy.ops.object.*, bpy.ops.mesh.*, transform_apply) need the right mode, "
                    "selection and active object. Set them explicitly or use `bpy.context.temp_override(...)`; "
                    "prefer the data API (bpy.data, bmesh) when no operator is required."
                ),
            },
            {
                "id": "blender-close-solids",
                "match": r"non[- ]manifold|boundary edge|not manifold",
                "title": "Close solids before export",
                "body": (
                    "A solid mesh must have every edge manifold and no boundary edges. Build closed geometry, "
                    "merge duplicate vertices (`bmesh.ops.remove_doubles`), recalculate normals, and run the "
                    "manifold check on the `.blend` mesh (a GLB re-import splits vertices by design)."
                ),
            },
            {
                "id": "blender-check-names",
                "match": r"(Object|object|Material|material) .*not found|KeyError: .*(objects|materials)",
                "title": "Look objects up defensively",
                "body": (
                    "Do not index `bpy.data.objects[name]` for objects you have not just created or verified. "
                    "Use `.get(name)`, check for None, and print the names you do have before assuming one exists."
                ),
            },
            {
                "id": "blender-read-traceback",
                "match": r"RuntimeError: Error: Python: Traceback|bpy\.ops\..*Error",
                "title": "Fix the named line, not the symptom",
                "body": (
                    "Blender wraps script tracebacks inside `Error: Python: Traceback`; read the deepest frame "
                    "that names your script and the exact exception before changing code, then re-run the "
                    "whole script from a clean factory scene."
                ),
            },
        ),
    )
)

_register(
    DomainPack(
        id="game",
        title="3D games (Godot 4, headless)",
        aliases=("game", "godot", "gamedev", "3dgame"),
        tools=("GodotRun", "GodotCheck"),
        verify=(
            "run the project with `godot --headless --path <project> --quit-after <frames>` and a "
            "headless test script; assert scene tree, physics state and exported files, never the editor view"
        ),
        playbook="""Domain pack — 3D games (Godot 4, headless):

1. Everything must work with `godot --headless --path <project>`: no editor, no window, no mouse.
   Use `--import` once to build `.godot/`, `--quit-after N` (or `--script` with a SceneTree) to
   bound automated runs, and `--headless` on every command.
2. A project is `project.godot` + scenes (`.tscn`) + scripts (`.gd`). Keep files small, reference
   resources by `res://` paths that exist, and set `run/main_scene` explicitly.
3. In Godot 4 the character controller is `CharacterBody3D` with
   `velocity` + `move_and_slide()`; gravity comes from `ProjectSettings.get_setting("physics/3d/default_gravity")`
   or an explicit constant — never the removed Godot 3 API (`move_and_slide(velocity, up_direction)`).
4. Prefer scenes composed from typed nodes and `@export` / `@onready` wiring over one giant script.
   Typed variables (`var speed: float = 5.0`) catch errors at parse time under headless runs.
5. Signals connect gameplay to presentation; use `await` only with a bounded timer or a signal
   that will certainly fire, otherwise headless tests hang.
6. Imported 3D assets: put `.glb` under `res://assets/`, add collision (`StaticBody3D` +
   `CollisionShape3D`) and navigation explicitly; verify by loading the scene and checking node
   types and `AABB`, not by eyeballing the editor.
7. Tests: a `SceneTree` script (`extends SceneTree`, `_initialize()`) instantiates the scene,
   steps physics (`await physics_frame`), asserts state, prints `ORACLE_RESULT {...}` and calls
   `quit(code)`. Use GodotCheck for project health (main scene, references, headless boot) and
   GodotRun for arbitrary headless argv; both surface the first SCRIPT ERROR / ERROR lines.
8. Movement is tested by simulation: set `Input.action_press`, await a fixed number of physics
   frames, then assert position deltas within tolerance. Do not test by inspecting constants.
9. Headless warnings about missing displays or audio are harmless; parse errors, missing
   resources and failed loads are not — read the first `SCRIPT ERROR` / `ERROR` line first.
10. Export presets and build output must be checked as files (exists, non-empty, correct targets).""",
        lesson_rules=(
            {
                "id": "godot-headless-import",
                "match": r"Failed loading resource|No loader found|Error opening file: res://|Failed to load script",
                "title": "Import before headless runs",
                "body": (
                    "Run `godot --headless --import` once so `.godot/` exists, then check that every `res://` "
                    "path you reference is on disk with a matching case; Godot paths are case-sensitive even on macOS."
                ),
            },
            {
                "id": "godot-needs-headless",
                "match": r"Unable to create window|Couldn't initialize|DisplayServer.*(failed|error)|X11|display.*not found",
                "title": "Use headless flags",
                "body": (
                    "Automated runs must pass `--headless` (and `--path <project>`); never invoke the Godot binary "
                    "bare or rely on an editor window, and bound runtime with `--quit-after` or `quit()`."
                ),
            },
            {
                "id": "godot-api-godot4",
                "match": r"Invalid call|Nonexistent function|too many arguments.*move_and_slide|Identifier .* not declared",
                "title": "Check the Godot 4 API",
                "body": (
                    "Godot 4 differs from Godot 3 (CharacterBody3D.move_and_slide() takes no arguments, "
                    "Node3D not Spatial, @export not export). Read the exact error, verify the class and method "
                    "signature against the version in `project.godot`, then fix the call."
                ),
            },
        ),
    )
)

_register(
    DomainPack(
        id="backend",
        title="Backend engineering (HTTP APIs, SQL, concurrency)",
        aliases=("backend", "server", "api", "web"),
        tools=("ProcessStart", "ProcessLogs", "HttpRequest", "SqliteQuery"),
        verify=(
            "start the real server on a scratch database, drive it through HTTP, and assert the "
            "invariants directly in the store (row counts, totals, uniqueness, status codes)"
        ),
        playbook="""Domain pack — Backend engineering (HTTP APIs, SQL, concurrency):

1. Read the brief and the starter code completely, then run the existing server/tests before editing.
   Reproduce the bug against a scratch database with a short script or curl transcript before changing a line.
2. Decide the invariant, not just the happy path: exactly-once effects, conservation of totals,
   ownership, ordering, status codes. The hidden checks drive the API concurrently and inspect
   the database, so a fix that only works sequentially is not a fix.
3. Transactions: every read-check-write sequence runs inside one transaction. In SQLite use
   `BEGIN IMMEDIATE` (or a single guarded `UPDATE ... WHERE balance >= ?` with `rowcount`),
   `busy_timeout`, and WAL; keep transactions short. Never do `SELECT` then `UPDATE` in autocommit.
4. Idempotency: a client-supplied key plus a UNIQUE constraint is the only race-free way to make a
   retried POST safe. `INSERT ... ON CONFLICT DO NOTHING` then read back; replay the stored response;
   a reused key with a different payload is a 409, not a new resource.
5. SQL security: parameterise every value (`?` placeholders); never build SQL with f-strings or `%`.
   Authorisation is checked server-side on every request from the presented token, and an object
   you do not own is a 404/403 — never leak whether it exists to someone who may not see it.
6. Validate inputs at the boundary (types, ranges, malformed JSON → 400) and translate failures into
   JSON error bodies with the right status code; never return a stack trace or a 500 for bad input.
7. Cursor pagination: order by a total key such as `(created_at, id)` and encode the last row's key
   as an opaque cursor; turning the cursor into a WHERE clause is stable under inserts and deletes.
   OFFSET skips or repeats rows as soon as the table changes.
8. Finish with a verification transcript: start the server on a fresh DB with ProcessStart, exercise
   every requirement with HttpRequest (including one concurrent or repeat request), read the state
   back with SqliteQuery (read-only by default), then stop the server with ProcessStop. The tools
   return status codes and rows directly; do not hand-parse curl output.""",
        lesson_rules=(
            {
                "id": "backend-sqlite-concurrency",
                "match": r"database is locked|SQLITE_BUSY|OperationalError: database",
                "title": "Configure SQLite for concurrent writers",
                "body": (
                    "Set `PRAGMA journal_mode=WAL` and a `busy_timeout`, open one connection per request (or a "
                    "proper pool), and wrap read-check-write work in `BEGIN IMMEDIATE`; keep the transaction "
                    "short and never hold it across network or sleep."
                ),
            },
            {
                "id": "backend-unique-retry",
                "match": r"UNIQUE constraint failed|IntegrityError: UNIQUE",
                "title": "Treat a unique violation as a retry",
                "body": (
                    "A UNIQUE violation on an idempotency key or username means the write already happened: use "
                    "`INSERT ... ON CONFLICT DO NOTHING` (or catch it) and read the existing row back; on a reuse "
                    "with different payload answer 409."
                ),
            },
            {
                "id": "backend-authz-server-side",
                "match": r"Unauthorized|Forbidden|HTTP 40[13]|status(?: code)? 40[13]|\b40[13] (?:Unauthorized|Forbidden)",
                "title": "Authorise on the server from the token",
                "body": (
                    "Derive the caller from the presented credentials (e.g. `Authorization: Bearer <token>`) on "
                    "every request, scope every query by the owner id, and answer 401 when unauthenticated and "
                    "404 (or 403) for objects the caller does not own."
                ),
            },
            {
                "id": "backend-parameterise-sql",
                "match": r"sqlite3\.OperationalError: near|syntax error near|unrecognized token",
                "title": "Parameterise SQL",
                "body": (
                    "Never interpolate values into SQL strings. Use `?` placeholders and pass a tuple; an input "
                    "value must never be able to change the statement's structure, and errors like 'near' or "
                    "'unrecognized token' usually come from broken quoting."
                ),
            },
        ),
    )
)


def resolve_domain(name: str) -> Optional[DomainPack]:
    """Return the pack for a name or alias (case-insensitive), or None."""
    key = (name or "").strip().lower()
    if not key or key == "none":
        return None
    if key in DOMAINS:
        return DOMAINS[key]
    for pack in DOMAINS.values():
        if key in pack.aliases:
            return pack
    return None


def infer_domain(working_dir: Any) -> str:
    """Guess the domain pack from the files a workspace actually contains.

    Explicit ``--domain`` always wins; this only saves the user from having to
    name the pack when the project already makes it obvious (a Godot project,
    a Blender build script, a saved .blend).
    """
    try:
        root = Path(working_dir)
        if not root.is_dir():
            return ""
        if (root / "project.godot").exists():
            return "game"
        if any(root.glob("*.blend")):
            return "blender"
        for script in list(root.glob("*.py"))[:12]:
            try:
                head = script.read_text(encoding="utf-8", errors="replace")[:4000]
            except OSError:
                continue
            if re.search(r"^\s*(import bpy|from bpy)", head, re.MULTILINE):
                return "blender"
    except OSError:
        return ""
    return ""


_TASK_CLASS_PATTERNS = (
    ("backend", "http-service", r"python3?\s+app\.py\s+--port|app\.py.*--port"),
    ("backend", "sqlite-migration", r"migrate\.py|legacy SQLite|backfill"),
    ("blender", "build-script", r"build\.py"),
    ("game", "godot-project", r"project\.godot"),
)


def classify_task(task: str, domain: str = "") -> str:
    """Coarse task class shared by tasks of the same shape.

    Task-class procedures are mined from passing sessions and only injected
    into sessions of the same class, so the class has to be derivable from the
    brief alone (no task ids, no workspace paths). Examples: a standard-library
    HTTP service task with an ``app.py`` becomes ``backend/http-service``; a
    ``build.py`` Blender script becomes ``blender/build-script``.
    """
    pack = resolve_domain(domain)
    key = pack.id if pack is not None else ((domain or "").strip().lower() or "general")
    text = task or ""
    for wanted, name, pattern in _TASK_CLASS_PATTERNS:
        if wanted == key and re.search(pattern, text, re.IGNORECASE):
            return "%s/%s" % (key, name)
    return "%s/general" % key


def domain_prompt(name: str) -> str:
    """Render the prompt block for a domain, or an empty string for none/unknown."""
    pack = resolve_domain(name)
    if pack is None:
        return ""
    return "Domain: %s\nVerification contract: %s\n\n%s" % (pack.title, pack.verify, pack.playbook)


def domain_lesson_rules() -> List[Dict[str, Any]]:
    """All failure signatures from every pack, in registration order."""
    out: List[Dict[str, Any]] = []
    for pack in DOMAINS.values():
        for rule in pack.lesson_rules:
            entry = dict(rule)
            entry["domain"] = pack.id
            out.append(entry)
    return out


def domain_catalog() -> List[Dict[str, Any]]:
    """Compact description for `agora domains` and the training arena."""
    return [
        {
            "id": pack.id,
            "title": pack.title,
            "aliases": list(pack.aliases),
            "tools": list(pack.tools),
            "verify": pack.verify,
        }
        for pack in DOMAINS.values()
    ]
