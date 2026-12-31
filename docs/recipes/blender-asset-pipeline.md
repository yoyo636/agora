# Blender asset pipeline (`--domain blender`)

Build a small 3D asset with a headless Blender script, export it as `.blend` + `.glb`, and verify the artefact in a *fresh* Blender process — because a build script's own `print("done")` proves nothing.

## Verified environment

- macOS (Apple silicon), Python 3.13.12, Blender 5.2.2 LTS on `PATH` (`blender --version` works headless).
- Live run: `sensenova-6.9-flash`, `--protocol anthropic --think-budget 8000`, `--model-tier auto` → `medium` (15 active tools incl. `BlenderRun`, `BlenderInspect`, `BlenderRender`, `ViewImage`), prices `1,0.1,4`, `--max-iterations 40`. Date 2026-12-31; the run and the manual check below were executed on this machine.
- Expected verification signal: `BlenderInspect` reports on both `.blend` and `.glb`, a `BlenderRender` pixel summary, and `ok=True reason=model finished` with `out/crate.blend`, `out/crate.glb`, `out/crate.png` on disk.

## Prerequisites

- Blender 4.x or 5.x available as `blender` on `PATH`, or point `AGORA_BLENDER_BIN` at the binary, e.g. `export AGORA_BLENDER_BIN=/Applications/Blender.app/Contents/MacOS/Blender`.
- A model endpoint (Anthropic protocol with thinking, or a strong OpenAI-compatible model).

## 1. Set up a workspace

```bash
mkdir -p /tmp/agora-blender/out && cd /tmp/agora-blender
export AGORA_LLM_BASE_URL=https://your-endpoint/v1
export AGORA_LLM_API_KEY=sk-...
```

## 2. Run the asset task

```bash
agora code "Build a wooden crate: 1.2m x 0.8m x 0.8m, origin at the base centre, scale (1,1,1), closed manifold mesh under 2000 triangles, one Principled BSDF material with a brown base colour and roughness 0.7. Save out/crate.blend and export out/crate.glb. Then re-open the .blend and the .glb in a fresh Blender, report dimensions, triangle count, non-manifold edges and materials, and render a 480x360 Cycles PNG to out/crate.png." \
  --cwd /tmp/agora-blender --domain blender --model sensenova-6.9-flash \
  --protocol anthropic --think-budget 8000 --prices 1,0.1,4 --verbose
```

### Measured on this recipe (one live run)

`ok=True reason=model finished` in **6 iterations / 7 tool calls**, `usage: input=18,675 cache_read=16,384 output=5,787  est_cost=¥0.0435`. The tool transcript:

```
[ok ] Write          Wrote 124 lines to /private/tmp/agora-blender/build.py (created)
[ok ] BlenderRun     Blender script finished (exit 0) in 3.2s -> out/crate.blend, out/crate.glb
[ok ] BlenderInspect INSPECT out/crate.blend: 1 mesh object, 264 triangles, 0 non-manifold edges,
                     material CrateWood (Principled, base_color [0.36, 0.2, 0.09], roughness 0.7)
[ok ] BlenderInspect INSPECT out/crate.glb: 264 triangles, same material; 528 non-manifold edges after
                     glTF import (expected: glTF splits vertices at hard edges)
[ok ] BlenderRender  Rendered 480x360 PNG in 2.0s -> out/crate.png (122.1 KB); coverage 42.9%,
                     mean RGB [0.209, 0.157, 0.105], dominant palette #775533 / #775544 / #886644
[ok ] ViewImage      Image attached: crate.png (480x360) — the model looked at the render itself
```

The model's summary reported world bbox min `[-0.6, -0.4, 0.0]` max `[0.6, 0.4, 0.8]` and explicitly listed what it left alone (no UVs, bevels, texture, or saved camera/lights — none were requested). The script starts from `read_factory_settings(use_empty=True)` and builds with `bmesh`, one node material, `export_apply=True`.

What the `blender` domain pack gives the model (from `agora domains blender`):

- **Three tools:** `BlenderRun` (runs a `.py` script with `blender --background --factory-startup --python-exit-code 1`), `BlenderInspect` (re-opens `.blend`/`.glb`/`.gltf`/`.obj`/`.fbx`/`.stl` in a fresh headless Blender and reports measured geometry, topology, materials, cameras, lights, animation), `BlenderRender` (Cycles CPU at low samples, reads back pixel coverage and palette).
- **Verification contract:** re-open every artefact in a fresh `blender --background --factory-startup` process and measure it; never trust the build script's own print.
- **Playbook rules the model is held to:** always headless and always through `BlenderRun`; start from `read_factory_settings(use_empty=True)` so re-runs are idempotent; prefer the data API over GUI-only `bpy.ops`; keep clean transforms (`obj.location` for placement — never apply location, which bakes offsets into vertices); validate meshes, recalc normals, check manifold edges and triangle budget before export; node materials only; export GLB with `export_apply=True`; run manifold checks on the `.blend` mesh because glTF splits vertices at hard edges; judge renders by measured pixels, not exit codes.

## 3. Check the result yourself

```bash
ls -la /tmp/agora-blender/out
blender --background --factory-startup --python-expr "
import bpy
bpy.ops.wm.open_mainfile(filepath='/tmp/agora-blender/out/crate.blend')
o = bpy.data.objects['crate'] if 'crate' in bpy.data.objects else [x for x in bpy.data.objects if x.type=='MESH'][0]
print('DIM', tuple(round(v,3) for v in o.dimensions), 'LOC', tuple(round(v,3) for v in o.location))
print('MATS', [m.name for m in o.data.materials])
" 2>&1 | grep -E "^(DIM|MATS)"
```

Observed for the run above: `DIM (1.2, 0.8, 0.8) LOC (0.0, 0.0, 0.0)` and `MATS ['CrateWood']`.

What good output looks like: dimensions `(1.2, 0.8, 0.8)`; the mesh sits on the ground with the base centre at the world origin (`BlenderInspect` world bbox `min [-0.6, -0.4, 0.0]`, `max [0.6, 0.4, 0.8]`; `obj.location == (0,0,0)` is fine when the base centre *is* the world origin — the failure mode to catch is an offset applied into vertices while the brief asked for a different `obj.location`); one node material with the requested colour/roughness; `0` non-manifold edges on the `.blend` mesh (ignore the higher count glTF reports after vertex splitting); and an `out/crate.png` with non-zero, non-100% coverage. For a quicker look at the PNG yourself, `ViewImage` inside Agora or any image viewer will do.

## Cost, safety and speed knobs

```bash
agora code "<task>" --cwd /tmp/agora-blender --domain blender \
  --protocol anthropic --think-budget 8000 \
  --prices 1,0.1,4 --max-cost 0.50
```

- Blender starts are the expensive part of the loop (a few seconds each): every `BlenderRun`, `BlenderInspect` and `BlenderRender` call spawns one fresh headless process — that is intentional, because the verification must not share state with the build.
- `--max-cost` stops before new tool work, e.g. if the model keeps rebuilding the same mesh.
- `--prices` prints the end-of-run `usage:` line so you see what the run cost.
- Snapshots: `out/` is inside `--cwd`, so `agora rollback <session-id> --cwd /tmp/agora-blender` restores the workspace if an iteration destroys the scene.
- `--resume <session-id>` continues a stopped run with the workspace and session state intact.

## Troubleshooting

- `Error: Blender binary not found. Install Blender or set AGORA_BLENDER_BIN.` — install Blender or export the variable above.
- A script exception still exiting 0 in your own manual runs means you forgot `--python-exit-code 1`; `BlenderRun` passes it for you.
- glTF reports more vertices/triangles than the `.blend`: that is expected (glTF splits vertices at UV/normal seams). Check manifold edges on the `.blend` mesh.
- Render is black: pass `auto_camera` (via the model's `BlenderRender` call) so a camera and key light are added when the scene has none, or ask the model to add them explicitly.

## Why this domain exists

For a paired same-model comparison on Blender tasks (and the playbook bug it caught — applying location moved object origins into mesh vertices, failing the hidden oracle), see `docs/BENCHMARKS.md` §2–§4.
