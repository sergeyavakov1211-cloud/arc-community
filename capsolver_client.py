"""
CapSolver API: Cloudflare Turnstile и Challenge (5s).

Документация: https://docs.capsolver.com/
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse
from urllib.error import HTTPError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

CAPSOLVER_API = "https://api.capsolver.com"

SITEKEY_PATTERNS = (
    re.compile(r'data-sitekey=["\']([^"\']+)["\']', re.I),
    re.compile(r"""sitekey["']?\s*[:=]\s*["']([^"']+)["']""", re.I),
    re.compile(r"(0x4[A-Fa-f0-9]{20,})"),
)

CHALLENGE_MARKERS = (
    "just a moment",
    "cf-challenge",
    "challenge-platform",
    "checking your browser",
    "__cf_chl",
)

TURNSTILE_MARKERS = (
    "turnstile",
    "challenges.cloudflare.com/turnstile",
    "cf-turnstile",
)


class CapSolverError(RuntimeError):
    pass


def prepare_challenge_html(html: str, *, max_len: int = 50000) -> str:
    """Обрезает HTML до размера, приемлемого для CapSolver AntiCloudflareTask."""
    if not html:
        return ""
    low = html.lower()
    if "just a moment" in low:
        idx = low.find("just a moment")
        start = max(0, idx - 5000)
        chunk = html[start : start + max_len]
        return chunk
    return html[:max_len]


def proxy_url_to_capsolver(proxy_url: str) -> str:
    """http://user:pass@host:port → host:port:user:pass"""
    if not proxy_url:
        raise CapSolverError("Для AntiCloudflareTask нужен прокси")
    if "://" in proxy_url:
        u = urlparse(proxy_url)
        if u.hostname and u.port and u.username is not None:
            password = u.password or ""
            return f"{u.hostname}:{u.port}:{u.username}:{password}"
    # уже host:port:user:pass
    return proxy_url.strip()


def extract_turnstile_sitekey(html: str, fallback: str = "") -> str:
    for pattern in SITEKEY_PATTERNS:
        m = pattern.search(html)
        if m:
            return m.group(1)
    return fallback.strip()


def is_api_forbidden_not_cf(status_code: int, html: str) -> bool:
    """JSON Forbidden без HTML Cloudflare — это не повторная капча."""
    if status_code not in (403, 503):
        return False
    low = (html or "")[:2000].lower().strip()
    if classify_captcha_page(html):
        return False
    return low.startswith("{") and "forbidden" in low


def classify_captcha_page(html: str) -> str | None:
    """turnstile | cloudflare_challenge | None"""
    low = (html or "")[:12000].lower()
    if not low:
        return None
    if any(m in low for m in CHALLENGE_MARKERS):
        return "cloudflare_challenge"
    if any(m in low for m in TURNSTILE_MARKERS):
        return "turnstile"
    if "captcha" in low and ("cloudflare" in low or "turnstile" in low):
        return "turnstile"
    return None


class CapSolverClient:
    def __init__(
        self,
        api_key: str,
        *,
        poll_interval: float = 2.0,
        max_wait: float = 120.0,
    ) -> None:
        if not api_key:
            raise CapSolverError("CAPSOLVER_API_KEY не задан")
        self.api_key = api_key
        self.poll_interval = poll_interval
        self.max_wait = max_wait

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        data = json.dumps(body).encode("utf-8")
        req = Request(
            f"{CAPSOLVER_API}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=90) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                raise CapSolverError(f"CapSolver HTTP {exc.code}: {raw[:400]}") from exc
            msg = payload.get("errorDescription") or payload.get("errorCode") or raw[:400]
            raise CapSolverError(f"CapSolver HTTP {exc.code}: {msg}") from exc

    def create_task(self, task: dict[str, Any]) -> str:
        result = self._post(
            "/createTask",
            {"clientKey": self.api_key, "task": task},
        )
        if result.get("errorId", 0) != 0:
            raise CapSolverError(
                result.get("errorDescription") or result.get("errorCode") or str(result)
            )
        task_id = result.get("taskId")
        if not task_id:
            raise CapSolverError(f"CapSolver: нет taskId — {result}")
        return str(task_id)

    def get_task_result(self, task_id: str) -> dict[str, Any]:
        return self._post(
            "/getTaskResult",
            {"clientKey": self.api_key, "taskId": task_id},
        )

    def wait_solution(self, task_id: str) -> dict[str, Any]:
        deadline = time.time() + self.max_wait
        while time.time() < deadline:
            result = self.get_task_result(task_id)
            if result.get("errorId", 0) != 0:
                raise CapSolverError(
                    result.get("errorDescription") or result.get("errorCode") or str(result)
                )
            status = result.get("status")
            if status == "ready":
                solution = result.get("solution") or {}
                logger.info("CapSolver: задача %s готова", task_id[:8])
                return solution
            if status == "failed":
                raise CapSolverError(
                    result.get("errorDescription") or "CapSolver task failed"
                )
            time.sleep(self.poll_interval)
        raise CapSolverError(f"CapSolver: таймаут {self.max_wait}s (task {task_id})")

    def solve_task(self, task: dict[str, Any]) -> dict[str, Any]:
        task_id = self.create_task(task)
        logger.info("CapSolver: type=%s taskId=%s", task.get("type"), task_id[:8])
        return self.wait_solution(task_id)

    def solve_turnstile(
        self,
        *,
        website_url: str,
        website_key: str,
        proxy: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        task_type = "AntiTurnstileTask" if proxy else "AntiTurnstileTaskProxyLess"
        task: dict[str, Any] = {
            "type": task_type,
            "websiteURL": website_url,
            "websiteKey": website_key,
        }
        if proxy:
            task["proxy"] = proxy_url_to_capsolver(proxy)
        if metadata:
            task["metadata"] = metadata
        return self.solve_task(task)

    def solve_cloudflare_challenge(
        self,
        *,
        website_url: str,
        proxy: str,
        user_agent: str,
        html: str,
    ) -> dict[str, Any]:
        proxy_fmt = proxy_url_to_capsolver(proxy)
        html_payload = prepare_challenge_html(html)
        task: dict[str, Any] = {
            "type": "AntiCloudflareTask",
            "websiteURL": website_url,
            "proxy": proxy_fmt,
            "userAgent": user_agent,
            "html": html_payload,
        }
        logger.debug(
            "AntiCloudflareTask html=%s байт proxy=%s",
            len(html_payload),
            proxy_fmt.split(":")[0] if proxy_fmt else "?",
        )
        return self.solve_task(task)

    def get_balance(self) -> float | None:
        try:
            result = self._post("/getBalance", {"clientKey": self.api_key})
            if result.get("errorId", 0) == 0:
                return float(result.get("balance", 0))
        except Exception as exc:
            logger.debug("CapSolver balance: %s", exc)
        return None
