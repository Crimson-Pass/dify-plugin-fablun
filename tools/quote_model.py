from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from fablun_client import FablunClient


class QuoteModelTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        creds = self.runtime.credentials
        client = FablunClient(
            api_key=str(creds.get("api_key") or ""),
            base_url=str(creds.get("base_url") or "https://fablun.com"),
        )
        dur_raw = tool_parameters.get("duration")
        quote = client.quote_model(
            model=str(tool_parameters.get("model") or "h3-pro").strip(),
            resolution=str(tool_parameters.get("resolution") or "").strip(),
            duration=int(dur_raw) if dur_raw is not None else None,
            aspect_ratio=str(tool_parameters.get("aspect_ratio") or "16:9").strip(),
        )
        yield self.create_json_message(quote)
        usd = quote.get("estimated_usd")
        if usd is None and isinstance(quote.get("estimated_cost_micros"), int):
            usd = quote["estimated_cost_micros"] / 1_000_000.0
        yield self.create_text_message(f"Estimated USD cost for {quote.get('model')}: ${usd}")
