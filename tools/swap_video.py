from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from fablun_client import FablunClient


class SwapVideoTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        creds = self.runtime.credentials
        client = FablunClient(
            api_key=str(creds.get("api_key") or ""),
            base_url=str(creds.get("base_url") or "https://fablun.com"),
        )
        ref_urls = [s.strip() for s in str(tool_parameters.get("ref_image_url") or "").split(",") if s.strip()]
        created = client.swap_video(
            video_url=str(tool_parameters.get("video_url") or "").strip(),
            ref_image_urls=ref_urls,
            mode=str(tool_parameters.get("mode") or "object_swap").strip(),
            target=str(tool_parameters.get("target") or "").strip(),
            prompt=str(tool_parameters.get("prompt") or "").strip(),
            resolution=str(tool_parameters.get("resolution") or "480p").strip(),
            duration=int(tool_parameters.get("duration") or 5),
            ratio=str(tool_parameters.get("ratio") or "16:9").strip(),
        )
        task_id = str(created.get("id") or created.get("request_id") or "")
        task = client.wait_for_task(task_id)
        media_url = client.resolve_media_url(task_id, task) if task.get("status") == "succeeded" else None
        payload = {"task_id": task_id, "status": task.get("status"), "video_url": media_url, "task": task}
        yield self.create_json_message(payload)
        if media_url:
            yield self.create_text_message(f"Swapped video ready ({task_id}): {media_url}")
        else:
            yield self.create_text_message(f"Swap task {task_id} ended with status {task.get('status')}.")
