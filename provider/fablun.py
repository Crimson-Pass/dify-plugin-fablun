from collections.abc import Mapping
from typing import Any

from dify_plugin import ToolProvider
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

from fablun_client import FablunApiError, FablunClient


class FablunProvider(ToolProvider):
    def _validate_credentials(self, credentials: Mapping[str, Any]) -> None:
        api_key = str(credentials.get("api_key") or "").strip()
        base_url = str(credentials.get("base_url") or "https://fablun.com").strip()
        if not api_key:
            raise ToolProviderCredentialValidationError("Fablun API key is required.")
        try:
            FablunClient(api_key=api_key, base_url=base_url).validate_credentials()
        except FablunApiError as exc:
            raise ToolProviderCredentialValidationError(str(exc)) from exc
        except Exception as exc:
            raise ToolProviderCredentialValidationError(f"Failed to validate Fablun credentials: {exc}") from exc
