"""Lightweight Fablun /api/v3/* client for the Dify tool plugin."""
from __future__ import annotations

import os
import time
from typing import Any
import uuid

import requests

DEFAULT_BASE_URL = "https://fablun.com"
USER_AGENT = "dify-plugin-fablun/0.1.0"
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled", "expired"})
NATIVE_VIDEO_MODELS = frozenset({"h3-pro", "h3-standard"})
NATIVE_IMAGE_MODELS = frozenset({"h3-image"})
H3_PRO_RATES_USD_PER_SEC = {"480p": 0.025, "720p": 0.052}


class FablunApiError(RuntimeError):
    """Structured error raised on Fablun API errors."""

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: str = "api_error",
        request_id: str = "",
        topup_url: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.request_id = request_id
        self.topup_url = topup_url


def detect_task_kind(task_id: str) -> str:
    clean = str(task_id or "").strip()
    if clean.startswith("cgt-"):
        return "ark"
    if clean.startswith("gen_"):
        return "router"
    if clean.startswith("img_"):
        return "image"
    raise ValueError(f'Unrecognized task ID "{clean}". Expected prefix cgt-, gen_, or img_.')


class FablunClient:
    """Thin client wrapping Fablun's canonical /api/v3/* HTTP endpoints."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        *,
        max_retries: int = 2,
        timeout_sec: float = 60.0,
        session: requests.Session | None = None,
    ) -> None:
        self.api_key = (api_key or os.environ.get("FABLUN_API_KEY") or "").strip()
        clean_base = (base_url or os.environ.get("FABLUN_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
        if clean_base.endswith("/api/v3"):
            clean_base = clean_base[: -len("/api/v3")]
        self.base_url = clean_base or DEFAULT_BASE_URL
        self.max_retries = max(0, int(max_retries))
        self.timeout_sec = float(timeout_sec)
        self.session = session or requests.Session()

    def require_key(self) -> None:
        if not self.api_key:
            raise FablunApiError(
                "Missing Fablun API key (get $1.00 free H3 Pro credit at https://fablun.com/dashboard).",
                status=401,
                code="missing_api_key",
            )

    def request(
        self,
        method: str,
        api_path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        self.require_key()
        url = f"{self.base_url}{api_path if api_path.startswith('/') else '/' + api_path}"
        headers: dict[str, str] = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": USER_AGENT,
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        attempt = 0
        while True:
            res = self.session.request(
                method,
                url,
                headers=headers,
                json=json_body,
                params=params,
                timeout=self.timeout_sec,
            )
            if res.status_code in (429, 502, 503) and attempt < self.max_retries:
                attempt += 1
                time.sleep(min(2.0 ** (attempt - 1), 8.0))
                continue

            try:
                payload = res.json() if res.text else {}
            except ValueError:
                payload = {}

            if not res.ok:
                err_obj = payload.get("error") if isinstance(payload, dict) and isinstance(payload.get("error"), dict) else (payload if isinstance(payload, dict) else {})
                msg = str(err_obj.get("message") or err_obj.get("detail") or (res.text or f"HTTP {res.status_code}")[:300])
                code = str(err_obj.get("code") or f"http_{res.status_code}")
                req_id = str(err_obj.get("request_id") or res.headers.get("x-request-id") or "")
                topup_url = f"{self.base_url}/topup" if res.status_code == 402 else None
                if res.status_code == 402:
                    msg += f" (Top up pay-as-you-go from $5 at {topup_url}.)"
                raise FablunApiError(msg, status=res.status_code, code=code, request_id=req_id, topup_url=topup_url)

            return payload if isinstance(payload, dict) else {"data": payload}

    def validate_credentials(self) -> dict[str, Any]:
        return self.request("GET", "/api/v3/balance")

    def quote_model(
        self,
        *,
        model: str,
        resolution: str = "",
        duration: int | None = None,
        aspect_ratio: str = "16:9",
        prompt: str = "",
    ) -> dict[str, Any]:
        slug = str(model or "").strip()
        if not slug:
            raise ValueError("model is required")
        if slug in NATIVE_VIDEO_MODELS:
            res = (resolution or "480p").lower()
            dur = int(duration or 5)
            rate = H3_PRO_RATES_USD_PER_SEC.get(res)
            if rate is None:
                raise ValueError(f'Unsupported resolution "{resolution}" for {slug}. Use 480p or 720p.')
            est = round(rate * dur, 6)
            return {
                "model": slug,
                "protocol": "ark",
                "resolution": res,
                "duration": dur,
                "aspect_ratio": aspect_ratio or "16:9",
                "currency": "USD",
                "rate_per_second_usd": rate,
                "estimated_usd": est,
                "amount_micros": round(est * 1_000_000),
            }
        if slug in NATIVE_IMAGE_MODELS:
            return self.request("GET", "/api/v3/images/models")

        body: dict[str, Any] = {"model": slug}
        if resolution:
            body["resolution"] = resolution
        if duration:
            body["duration"] = int(duration)
        if aspect_ratio:
            body["aspect_ratio"] = aspect_ratio
        if prompt:
            body["prompt"] = prompt
            return self.request("POST", "/api/v3/generations/quote", json_body=body)
        return self.request("GET", "/api/v3/generations/quote", params=body)

    def generate_video(
        self,
        *,
        model: str,
        prompt: str,
        resolution: str = "",
        duration: int = 5,
        aspect_ratio: str = "16:9",
        image_url: str = "",
        last_image_url: str = "",
        generate_audio: bool = True,
    ) -> dict[str, Any]:
        slug = str(model or "").strip()
        idem = f"dify-{uuid.uuid4()}"
        if slug in NATIVE_VIDEO_MODELS:
            content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            if image_url:
                content.append({"type": "image_url", "image_url": {"url": image_url}, "role": "first_frame"})
            if last_image_url:
                content.append({"type": "image_url", "image_url": {"url": last_image_url}, "role": "last_frame"})
            return self.request(
                "POST",
                "/api/v3/contents/generations/tasks",
                json_body={
                    "model": slug,
                    "content": content,
                    "resolution": (resolution or "480p").lower(),
                    "duration": int(duration or 5),
                    "ratio": aspect_ratio or "16:9",
                    "generate_audio": bool(generate_audio),
                    "seed": -1,
                },
                idempotency_key=idem,
            )

        body: dict[str, Any] = {"model": slug, "prompt": prompt}
        if resolution:
            body["resolution"] = resolution
        if duration:
            body["duration"] = int(duration)
        if aspect_ratio:
            body["aspect_ratio"] = aspect_ratio
        if image_url:
            body["image_url"] = image_url
        if last_image_url:
            body["last_image_url"] = last_image_url
        return self.request("POST", "/api/v3/generations", json_body=body, idempotency_key=idem)

    def swap_video(
        self,
        *,
        video_url: str,
        ref_image_urls: list[str],
        mode: str = "object_swap",
        target: str = "",
        prompt: str = "",
        resolution: str = "480p",
        duration: int = 5,
        ratio: str = "16:9",
        generate_audio: bool = True,
    ) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        if prompt.strip():
            content.append({"type": "text", "text": prompt.strip()})
        content.append({"type": "video_url", "video_url": {"url": video_url}, "role": "reference_video"})
        for u in ref_image_urls:
            content.append({"type": "image_url", "image_url": {"url": u}, "role": "reference_image"})
        body: dict[str, Any] = {
            "model": "h3-pro",
            "reference_mode": mode or "object_swap",
            "content": content,
            "resolution": (resolution or "480p").lower(),
            "duration": int(duration or 5),
            "ratio": ratio or "16:9",
            "generate_audio": bool(generate_audio),
            "seed": -1,
        }
        if mode != "character_swap" and target.strip():
            body["reference_target"] = target.strip()[:200]
        return self.request(
            "POST",
            "/api/v3/contents/generations/tasks",
            json_body=body,
            idempotency_key=f"dify-{uuid.uuid4()}",
        )

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        size: str = "1k-square",
        aspect_ratio: str = "1:1",
        resolution: str = "",
        reference_image_url: str = "",
    ) -> dict[str, Any]:
        slug = str(model or "").strip()
        idem = f"dify-{uuid.uuid4()}"
        if slug in NATIVE_IMAGE_MODELS:
            body: dict[str, Any] = {
                "model": "h3-image",
                "prompt": prompt,
                "size": size or "1k-square",
                "output_format": "png",
            }
            if reference_image_url:
                body["reference_image"] = reference_image_url
            return self.request("POST", "/api/v3/images/generations", json_body=body, idempotency_key=idem)

        body = {"model": slug, "prompt": prompt}
        if aspect_ratio:
            body["aspect_ratio"] = aspect_ratio
        if resolution:
            body["resolution"] = resolution
        if reference_image_url:
            body["image_url"] = reference_image_url
        return self.request("POST", "/api/v3/generations", json_body=body, idempotency_key=idem)

    def get_task(self, task_id: str) -> dict[str, Any]:
        kind = detect_task_kind(task_id)
        if kind == "ark":
            return self.request("GET", f"/api/v3/contents/generations/tasks/{task_id}")
        if kind == "router":
            return self.request("GET", f"/api/v3/generations/{task_id}")
        return self.request("GET", f"/api/v3/images/tasks/{task_id}")

    def wait_for_task(self, task_id: str, *, poll_interval_sec: float = 3.0, timeout_sec: float = 900.0) -> dict[str, Any]:
        deadline = time.monotonic() + float(timeout_sec)
        while True:
            task = self.get_task(task_id)
            if task.get("status") in TERMINAL_STATUSES:
                return task
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for task {task_id}")
            wait_s = max(0.05, float(task.get("poll_after_seconds") or poll_interval_sec))
            time.sleep(wait_s)

    def resolve_media_url(self, task_id: str, task: dict[str, Any]) -> str | None:
        kind = detect_task_kind(task_id)
        if kind == "router":
            return f"{self.base_url}/api/v3/generations/{task_id}/media"
        if kind == "ark":
            return (task.get("content") or {}).get("video_url")
        return task.get("image_url")
