from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from fablun_client import FablunClient


class GenerateVideoTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        creds = self.runtime.credentials
        client = FablunClient(
            api_key=str(creds.get("api_key") or ""),
            base_url=str(creds.get("base_url") or "https://fablun.com"),
        )
        created = client.generate_video(
            model=str(tool_parameters.get("model") or "h3-max-turbo").strip(),
            prompt=str(tool_parameters.get("prompt") or "").strip(),
            resolution=str(tool_parameters.get("resolution") or "").strip(),
            duration=int(tool_parameters.get("duration") or 5),
            aspect_ratio=str(tool_parameters.get("aspect_ratio") or "16:9").strip(),
            image_url=str(tool_parameters.get("image_url") or "").strip(),
            last_image_url=str(tool_parameters.get("last_image_url") or "").strip(),
        )
        task_id = str(created.get("id") or created.get("request_id") or "")
        wait = tool_parameters.get("wait", True)
        if not wait:
            yield self.create_json_message({"task_id": task_id, **created})
            yield self.create_text_message(f"Queued video generation task {task_id}.")
            return

        task = client.wait_for_task(task_id)
        media_url = client.resolve_media_url(task_id, task) if task.get("status") == "succeeded" else None
        payload = {"task_id": task_id, "status": task.get("status"), "video_url": media_url, "task": task}
        yield self.create_json_message(payload)
        if media_url:
            yield self.create_text_message(f"Video ready ({task_id}): {media_url}")
        else:
            yield self.create_text_message(f"Task {task_id} ended with status {task.get('status')}.")
