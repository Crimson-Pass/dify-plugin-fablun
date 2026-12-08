"""Unit tests for dify-plugin-fablun manifests, client, and tool invocations."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import threading
import types
import unittest

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _install_dify_stubs() -> None:
    if "dify_plugin" in sys.modules:
        return
    dp = types.ModuleType("dify_plugin")
    dp_errors = types.ModuleType("dify_plugin.errors")
    dp_errors_tool = types.ModuleType("dify_plugin.errors.tool")
    dp_entities = types.ModuleType("dify_plugin.entities")
    dp_entities_tool = types.ModuleType("dify_plugin.entities.tool")

    class ToolProviderCredentialValidationError(Exception):
        pass

    class ToolProvider:
        pass

    class ToolInvokeMessage(dict):
        pass

    class Tool:
        def __init__(self, runtime=None) -> None:
            self.runtime = runtime

        def create_json_message(self, data: dict) -> ToolInvokeMessage:
            return ToolInvokeMessage({"type": "json", "data": data})

        def create_text_message(self, text: str) -> ToolInvokeMessage:
            return ToolInvokeMessage({"type": "text", "text": text})

    dp.ToolProvider = ToolProvider
    dp.Tool = Tool
    dp_errors_tool.ToolProviderCredentialValidationError = ToolProviderCredentialValidationError
    dp_entities_tool.ToolInvokeMessage = ToolInvokeMessage

    sys.modules["dify_plugin"] = dp
    sys.modules["dify_plugin.errors"] = dp_errors
    sys.modules["dify_plugin.errors.tool"] = dp_errors_tool
    sys.modules["dify_plugin.entities"] = dp_entities
    sys.modules["dify_plugin.entities.tool"] = dp_entities_tool


_install_dify_stubs()

from provider.fablun import FablunProvider  # noqa: E402
from tools.generate_image import GenerateImageTool  # noqa: E402
from tools.generate_video import GenerateVideoTool  # noqa: E402
from tools.quote_model import QuoteModelTool  # noqa: E402
from tools.swap_video import SwapVideoTool  # noqa: E402


def _make_handler(base_url_holder: dict[str, str]):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, obj: dict) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

        def do_POST(self) -> None:  # noqa: N802
            body = self._read_json()
            if self.path == "/api/v3/contents/generations/tasks":
                self._send_json(200, {"id": "cgt-dify001", "status": "queued"})
            elif self.path == "/api/v3/generations":
                self._send_json(200, {"id": "gen_dify002", "status": "queued"})
            elif self.path == "/api/v3/images/generations":
                self._send_json(200, {"id": "img_dify003", "status": "queued"})
            elif self.path == "/api/v3/generations/quote":
                self._send_json(200, {"model": body.get("model"), "estimated_cost_micros": 209000})
            else:
                self._send_json(404, {"error": {"message": "Not found"}})

        def do_GET(self) -> None:  # noqa: N802
            base = base_url_holder["url"]
            if self.path == "/api/v3/balance":
                self._send_json(200, {"available_usd": 10.0})
            elif self.path.startswith("/api/v3/generations/quote"):
                self._send_json(200, {"model": "h3-max-turbo", "estimated_cost_micros": 209000})
            elif self.path == "/api/v3/contents/generations/tasks/cgt-dify001":
                self._send_json(200, {"id": "cgt-dify001", "status": "succeeded", "content": {"video_url": f"{base}/cgt.mp4"}})
            elif self.path == "/api/v3/generations/gen_dify002":
                self._send_json(200, {"id": "gen_dify002", "status": "succeeded"})
            elif self.path == "/api/v3/images/tasks/img_dify003":
                self._send_json(200, {"id": "img_dify003", "status": "succeeded", "image_url": f"{base}/img.png"})
            else:
                self._send_json(404, {"error": {"message": "Not found"}})

    return Handler


class DifyPluginTest(unittest.TestCase):
    def setUp(self) -> None:
        self.url_holder = {"url": ""}
        self.server = HTTPServer(("127.0.0.1", 0), _make_handler(self.url_holder))
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.url_holder["url"] = self.base_url
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.runtime = types.SimpleNamespace(credentials={"api_key": "sk-dify-test", "base_url": self.base_url})

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def test_yaml_manifests_valid(self) -> None:
        manifest = yaml.safe_load((REPO_ROOT / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual(manifest["type"], "plugin")
        self.assertEqual(manifest["name"], "fablun")
        self.assertEqual(manifest["plugins"]["tools"], ["provider/fablun.yaml"])
        self.assertTrue((REPO_ROOT / "_assets" / manifest["icon"]).is_file())

        provider = yaml.safe_load((REPO_ROOT / "provider/fablun.yaml").read_text(encoding="utf-8"))
        self.assertIn("api_key", provider["credentials_for_provider"])
        for tool_rel in provider["tools"]:
            tpath = REPO_ROOT / tool_rel
            self.assertTrue(tpath.is_file(), msg=f"Missing {tool_rel}")
            tool_doc = yaml.safe_load(tpath.read_text(encoding="utf-8"))
            self.assertTrue(tool_doc["identity"]["name"])
            self.assertTrue((REPO_ROOT / tool_doc["extra"]["python"]["source"]).is_file())

    def test_provider_and_all_four_tools(self) -> None:
        provider = FablunProvider()
        provider._validate_credentials({"api_key": "sk-dify-test", "base_url": self.base_url})

        q_msgs = list(QuoteModelTool(self.runtime)._invoke({"model": "h3-pro", "resolution": "480p", "duration": 5}))
        self.assertEqual(q_msgs[0]["data"]["estimated_usd"], 0.125)

        q2_msgs = list(QuoteModelTool(self.runtime)._invoke({"model": "h3-max-turbo", "resolution": "768P", "duration": 5}))
        self.assertEqual(q2_msgs[0]["data"]["estimated_cost_micros"], 209000)

        swap_msgs = list(
            SwapVideoTool(self.runtime)._invoke(
                {
                    "video_url": "https://example.com/in.mp4",
                    "ref_image_url": "https://example.com/prod.png",
                    "mode": "object_swap",
                    "target": "bottle",
                }
            )
        )
        self.assertEqual(swap_msgs[0]["data"]["task_id"], "cgt-dify001")
        self.assertTrue(swap_msgs[0]["data"]["video_url"].endswith("/cgt.mp4"))

        gen_msgs = list(
            GenerateVideoTool(self.runtime)._invoke(
                {"model": "h3-max-turbo", "prompt": "Coastline drone", "resolution": "768P", "duration": 5}
            )
        )
        self.assertEqual(gen_msgs[0]["data"]["task_id"], "gen_dify002")
        self.assertEqual(gen_msgs[0]["data"]["video_url"], f"{self.base_url}/api/v3/generations/gen_dify002/media")

        img_msgs = list(GenerateImageTool(self.runtime)._invoke({"model": "h3-image", "prompt": "Espresso cup"}))
        self.assertEqual(img_msgs[0]["data"]["task_id"], "img_dify003")
        self.assertTrue(img_msgs[0]["data"]["image_url"].endswith("/img.png"))
