from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from fablun_client import FablunClient


class GenerateImageTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        creds = self.runtime.credentials
        client = FablunClient(
            api_key=str(creds.get("api_key") or ""),
            base_url=str(creds.get("base_url") or "https://fablun.com"),
        )
        created = client.generate_image(
            model=str(tool_parameters.get("model") or "flux-3").strip(),
            prompt=str(tool_parameters.get("prompt") or "").strip(),
            aspect_ratio=str(tool_parameters.get("aspect_ratio") or "1:1").strip(),
            reference_image_url=str(tool_parameters.get("reference_image_url") or "").strip(),
        )
        task_id = str(created.get("id") or created.get("request_id") or "")
        task = client.wait_for_task(task_id)
        image_url = client.resolve_media_url(task_id, task) if task.get("status") == "succeeded" else None
        payload = {"task_id": task_id, "status": task.get("status"), "image_url": image_url, "task": task}
        yield self.create_json_message(payload)
        if image_url:
            yield self.create_text_message(f"Image ready ({task_id}): {image_url}")
        else:
            yield self.create_text_message(f"Image task {task_id} ended with status {task.get('status')}.")
