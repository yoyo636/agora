# Blender asset pipeline (`--domain blender`)

Build a small 3D asset with a headless Blender script, export it as `.blend` + `.glb`, and verify the artefact in a *fresh* Blender process — because a build script's own `print("done")` proves nothing.

## Prerequisites

- Blender 4.x or 5.x available as `blender` on `PATH`, or point `AGORA_BLENDER_BIN` at the binary, e.g. `export AGORA_BLENDER_BIN=/Applications/Blender.app/Contents/MacOS/Blender`.
- `blender --version` works headless. Verified with Blender 5.2.2 LTS.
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
  --cwd /tmp/agora-blender --domain blender --model your-model --verbose
```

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

What good output looks like: dimensions near `(1.2, 0.8, 0.8)`, `LOC` at the base centre (not `(0,0,0)` with the offset baked into vertices), one material, and an `out/crate.png` that is not blank.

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
