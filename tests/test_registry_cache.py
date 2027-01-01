"""ToolRegistry read cache and Ollama resident-model preference.

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core import models  # noqa: E402
from agora.core.tools import Tool, ToolRegistry  # noqa: E402


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-reg-"))


def make_tool(name: str = "cap_csv_aggregate", version: int = 1) -> Tool:
    return Tool(
        name=name,
        version=version,
        source="def run(args):\n    return {'ok': True, 'value': 1}\n",
        capabilities=["csv.aggregate"],
    )


class RegistryCacheTest(unittest.TestCase):
    def test_repeat_reads_are_served_from_cache(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool())
        registry.get("cap_csv_aggregate")
        with mock.patch("agora.core.tools.read_json", side_effect=AssertionError("disk read")):
            again = registry.get("cap_csv_aggregate")
            caps = registry.capability_map()
        self.assertIsNotNone(again)
        self.assertEqual(caps["csv.aggregate"], ["cap_csv_aggregate"])

    def test_returned_versions_list_is_a_copy(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool())
        first = registry.versions("cap_csv_aggregate")
        first.clear()
        self.assertEqual(len(registry.versions("cap_csv_aggregate")), 1)

    def test_add_invalidates_and_new_version_wins(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool())
        self.assertEqual(registry.get("cap_csv_aggregate").version, 1)
        registry.add(make_tool(version=2))
        self.assertEqual(registry.get("cap_csv_aggregate").version, 2)

    def test_remove_invalidates(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool(version=1))
        registry.add(make_tool(version=2))
        self.assertEqual(registry.get("cap_csv_aggregate").version, 2)
        self.assertTrue(registry.remove("cap_csv_aggregate", 2))
        self.assertEqual(registry.get("cap_csv_aggregate").version, 1)

    def test_external_write_is_picked_up_by_directory_fingerprint(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool())
        registry.capability_map()
        time.sleep(0.02)
        outside = make_tool(version=3)
        d = registry.root / outside.name
        (d / "v3.json").write_text(json.dumps(outside.as_dict()), encoding="utf-8")
        (d / "v3.py").write_text(outside.source, encoding="utf-8")
        self.assertEqual(registry.get("cap_csv_aggregate").version, 3)

    def test_in_place_edit_of_a_version_file_is_picked_up(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool())
        self.assertIn("'value': 1", registry.get("cap_csv_aggregate").source)
        registry.capability_map()
        time.sleep(0.02)
        d = registry.root / "cap_csv_aggregate"
        (d / "v1.py").write_text("def run(args):\n    return {'ok': True, 'value': 2}\n", encoding="utf-8")
        self.assertIn("'value': 2", registry.get("cap_csv_aggregate").source)

    def test_new_tool_directory_changes_names(self):
        registry = ToolRegistry(temp_home())
        registry.add(make_tool())
        self.assertEqual(registry.names(), ["cap_csv_aggregate"])
        time.sleep(0.02)
        registry.add(make_tool(name="cap_data_hash"))
        self.assertEqual(registry.names(), ["cap_csv_aggregate", "cap_data_hash"])


class OllamaResidentTest(unittest.TestCase):
    def test_resident_models_parses_both_name_fields(self):
        payload = {"models": [{"name": "llama3:8b"}, {"model": "qwen2.5:3b"}]}
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(payload).encode("utf-8")
        with mock.patch("agora.core.models.urllib.request.urlopen", return_value=response) as opened:
            resident = models._resident_ollama_models("http://localhost:11434/v1")
        self.assertEqual(resident, {"llama3:8b", "qwen2.5:3b"})
        self.assertTrue(opened.call_args[0][0].startswith("http://localhost:11434/api/ps"))

    def test_resident_models_is_empty_when_endpoint_is_not_ollama(self):
        with mock.patch("agora.core.models.urllib.request.urlopen", side_effect=OSError("404")):
            self.assertEqual(models._resident_ollama_models("https://token.sensenova.cn/v1"), set())

    def test_detect_prefers_the_resident_model_over_the_preference_order(self):
        calls = []

        class FakeResponse:
            def __init__(self, payload):
                self._body = json.dumps(payload).encode("utf-8")

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(req, timeout=0):
            url = req if isinstance(req, str) else req.full_url
            calls.append(url)
            if url.endswith("/models"):
                return FakeResponse({"data": [{"id": "qwen2.5:3b"}, {"id": "qwen3:4b"}]})
            if url.endswith("/api/ps"):
                return FakeResponse({"models": [{"name": "qwen3:4b"}]})
            if url.endswith("/chat/completions"):
                return FakeResponse({"choices": [{"message": {"content": "ok"}}]})
            raise OSError("unexpected " + url)

        fresh = models.detect_ollama_model.__globals__
        with mock.patch.object(fresh["urllib"].request, "urlopen", side_effect=fake_urlopen):
            models._OLLAMA_MODEL_CACHE = None
            picked = models.detect_ollama_model()

        self.assertEqual(picked, "qwen3:4b")
        chat_calls = [u for u in calls if u.endswith("/chat/completions")]
        self.assertEqual(len(chat_calls), 1)
        models._OLLAMA_MODEL_CACHE = None


if __name__ == "__main__":
    unittest.main()
