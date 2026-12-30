"""Domain tools: Blender measurement and Godot headless verification."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core import domaintools  # noqa: E402
from agora.core.devtools import ToolContext  # noqa: E402

BUILD_CRATE = '''
import bpy, bmesh, os
bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new("CrateMesh")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2.0)
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("Crate", mesh)
bpy.context.scene.collection.objects.link(obj)
mat = bpy.data.materials.new("CrateRed")
mat.use_nodes = True
bsdf = mat.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.8, 0.05, 0.03, 1.0)
bsdf.inputs["Roughness"].default_value = 0.8
mesh.materials.append(mat)
os.makedirs("out", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("out/crate.blend"))
bpy.ops.export_scene.gltf(filepath=os.path.abspath("out/crate.glb"), export_format="GLB", export_apply=True)
print("BUILT", obj.name)
'''


class DomainRegistryTest(unittest.TestCase):
    def test_tools_follow_the_domain_pack(self):
        self.assertEqual([t.name for t in domaintools.domain_tools("blender")], ["BlenderRun", "BlenderInspect", "BlenderRender"])
        self.assertEqual([t.name for t in domaintools.domain_tools("bpy")], ["BlenderRun", "BlenderInspect", "BlenderRender"])
        self.assertEqual([t.name for t in domaintools.domain_tools("game")], ["GodotRun", "GodotCheck"])
        self.assertEqual([t.name for t in domaintools.domain_tools("godot")], ["GodotRun", "GodotCheck"])
        self.assertEqual(domaintools.domain_tools("backend"), [])
        self.assertEqual(domaintools.domain_tools(""), [])
        self.assertEqual(domaintools.domain_tools("none"), [])

    def test_missing_binaries_give_actionable_errors(self):
        ctx = ToolContext(working_dir=Path(tempfile.gettempdir()))
        with mock.patch.object(domaintools, "find_blender", return_value=None):
            self.assertIn("AGORA_BLENDER_BIN", domaintools.tool_blender_run({"script": "build.py"}, ctx))
            self.assertIn("AGORA_BLENDER_BIN", domaintools.tool_blender_inspect({"path": "x.blend"}, ctx))
            self.assertIn("AGORA_BLENDER_BIN", domaintools.tool_blender_render({"blend": "x.blend"}, ctx))
        with mock.patch.object(domaintools, "find_godot", return_value=None):
            self.assertIn("AGORA_GODOT_BIN", domaintools.tool_godot_run({}, ctx))
            # static check still runs; with no project it explains what is missing
            self.assertIn("project.godot", domaintools.tool_godot_check({}, ctx))


@unittest.skipUnless(domaintools.find_blender(), "Blender is not installed")
class BlenderToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agora-blender-tools-"))
        (self.tmp / "build.py").write_text(BUILD_CRATE, encoding="utf-8")
        self.ctx = ToolContext(working_dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_run_inspect_render_roundtrip(self):
        ran = domaintools.tool_blender_run({"script": "build.py"}, self.ctx)
        self.assertIn("finished (exit 0)", ran, ran)
        self.assertIn("BUILT Crate", ran)

        blend = domaintools.tool_blender_inspect({"path": "out/crate.blend"}, self.ctx)
        self.assertIn("loaded as blend", blend)
        self.assertIn("size=[2.0, 2.0, 2.0]", blend)
        self.assertIn("non_manifold_edges=0", blend)
        self.assertIn("CrateRed", blend)
        self.assertIn("base_color=[0.8, 0.05, 0.03]", blend)
        self.assertIn("roughness=0.8", blend)

        glb = domaintools.tool_blender_inspect({"path": "out/crate.glb"}, self.ctx)
        self.assertIn("loaded as gltf", glb)
        self.assertIn("World bbox", glb)
        self.assertIn("CrateRed", glb)

        rendered = domaintools.tool_blender_render(
            {"blend": "out/crate.blend", "out": "out/preview.png", "auto_camera": True, "samples": 4, "width": 160, "height": 120},
            self.ctx,
        )
        self.assertIn("Rendered 160x120 PNG", rendered, rendered)
        self.assertIn("Coverage:", rendered)
        self.assertIn("Dominant colours:", rendered)
        self.assertTrue((self.tmp / "out" / "preview.png").exists())

    def test_failing_script_returns_the_traceback(self):
        (self.tmp / "bad.py").write_text("import bpy\nraise ValueError('boom in script')\n", encoding="utf-8")
        result = domaintools.tool_blender_run({"script": "bad.py"}, self.ctx)
        self.assertTrue(result.startswith("Error:"), result)
        self.assertIn("ValueError: boom in script", result)

    def test_inspect_missing_file_is_an_error(self):
        result = domaintools.tool_blender_inspect({"path": "out/nope.blend"}, self.ctx)
        self.assertTrue(result.startswith("Error:"))
        self.assertIn("does not exist", result)


@unittest.skipUnless(domaintools.find_godot(), "Godot is not installed")
class GodotToolsTest(unittest.TestCase):
    GOOD_PROJECT = {
        "project.godot": (
            'config_version=5\n\n[application]\nconfig/name="Mini"\nrun/main_scene="res://main.tscn"\n'
            'config/features=PackedStringArray("4.8")\n'
        ),
        "main.tscn": '[gd_scene format=3]\n\n[node name="Root" type="Node3D"]\n',
    }

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agora-godot-tools-"))
        for name, body in self.GOOD_PROJECT.items():
            (self.tmp / name).write_text(body, encoding="utf-8")
        self.ctx = ToolContext(working_dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_clean_project_passes_check_and_run(self):
        checked = domaintools.tool_godot_check({}, self.ctx)
        self.assertFalse(checked.startswith("Error:"), checked)
        self.assertIn("main scene: res://main.tscn (exists)", checked)
        self.assertIn("Headless boot: exit 0", checked)
        ran = domaintools.tool_godot_run({}, self.ctx)
        self.assertIn("finished cleanly", ran, ran)

    def test_broken_script_and_missing_reference_are_reported(self):
        (self.tmp / "scripts").mkdir()
        (self.tmp / "scripts" / "player.gd").write_text("extends Node\nfunc _ready():\n\tthis is broken\n", encoding="utf-8")
        (self.tmp / "main.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n\n[ext_resource type="Script" path="res://scripts/player.gd" id="1"]\n\n'
            '[node name="Root" type="Node3D"]\nscript = ExtResource("1")\n',
            encoding="utf-8",
        )
        checked = domaintools.tool_godot_check({}, self.ctx)
        self.assertTrue(checked.startswith("Error:"), checked)
        self.assertIn("SCRIPT ERROR", checked)
        self.assertIn("player.gd", checked)

    def test_missing_scene_reference_is_static_error(self):
        (self.tmp / "main.tscn").write_text(
            '[gd_scene format=3]\n\n[ext_resource type="Script" path="res://scripts/missing.gd" id="1"]\n\n'
            '[node name="Root" type="Node3D"]\nscript = ExtResource("1")\n',
            encoding="utf-8",
        )
        checked = domaintools.tool_godot_check({}, self.ctx)
        self.assertTrue(checked.startswith("Error:"), checked)
        self.assertIn("missing.gd", checked)

    def test_import_hint_for_unimported_assets(self):
        (self.tmp / "assets").mkdir()
        (self.tmp / "assets" / "crate.glb").write_bytes(b"glTF\x02\x00\x00\x00")
        (self.tmp / "main.tscn").write_text(
            '[gd_scene load_steps=2 format=3]\n\n[ext_resource type="PackedScene" path="res://assets/crate.glb" id="1"]\n\n'
            '[node name="Root" type="Node3D"]\n\n[node name="Crate" parent="." instance=ExtResource("1")]\n',
            encoding="utf-8",
        )
        checked = domaintools.tool_godot_check({}, self.ctx)
        self.assertTrue(checked.startswith("Error:"), checked)
        self.assertIn("--import", checked)


if __name__ == "__main__":
    unittest.main()
