"""刮削源 HTTP 客户端：公开 https 白名单、插件代理、限流/冷却与响应上限。"""
from __future__ import annotations

import ipaddress
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, Optional
from urllib.parse import urlsplit

from .models import scrub_secrets, safe_log_url

USER_AGENT = "AVHelper/1.3 (+MoviePilot plugin; metadata reader)"
DEFAULT_MAX_BYTES = 2_000_000
_HOST_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_BLOCKED_SUFFIXES = (".local", ".internal", ".localhost", ".home.arpa")


@dataclass
class HttpResult:
    status: int = 0
    text: str = ""
    content: bytes = b""
    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    error: str = ""


def _valid_host(host: str) -> str:
    host = str(host or "").strip().lower().rstrip(".")
    if not host or len(host) > 253:
        return ""
    if host == "localhost" or host.endswith(_BLOCKED_SUFFIXES):
        return ""
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        if not ip.is_global:
            return ""
        return str(ip)
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) < 2 or not all(_HOST_LABEL.match(label) for label in labels):
        return ""
    return host


def host_allowed(host: str, allowed_hosts: Iterable[str]) -> bool:
    host = str(host or "").strip().lower().rstrip(".")
    for pattern in allowed_hosts or ():
        pattern = str(pattern or "").strip().lower().rstrip(".")
        if not pattern:
            continue
        if pattern.startswith("*."):
            suffix = pattern[1:]
            if host.endswith(suffix) and host != pattern[2:]:
                return True
        elif host == pattern:
            return True
    return False


def safe_public_url(url: Any, allowed_hosts: Iterable[str]) -> str:
    """校验并返回可请求的 https URL；不合规返回空串。"""
    text = str(url or "").strip()
    if not text or len(text) > 2048 or any(ch in text for ch in ("\r", "\n", "\x00")):
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme.lower() != "https" or not parts.hostname:
        return ""
    if parts.username is not None or parts.password is not None:
        return ""
    try:
        port = parts.port
    except ValueError:
        return ""
    if port not in (None, 443):
        return ""
    host = _valid_host(parts.hostname)
    if not host or not host_allowed(host, allowed_hosts):
        return ""
    return text


def _to_text(content: bytes, encoding: str = "utf-8") -> str:
    for name in (encoding, "utf-8", "gb18030"):
        try:
            return content.decode(name, errors="replace")
        except LookupError:
            continue
    return content.decode("utf-8", errors="replace")


def _urllib_transport(url: str, headers: Dict[str, str], timeout: float, proxy: str,
                      max_bytes: int) -> HttpResult:
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            content = response.read(max_bytes + 1)
            status = int(getattr(response, "status", 0) or 0)
            final_url = str(response.geturl() or url)
            response_headers = {str(k): str(v) for k, v in response.headers.items()}
    except urllib.error.HTTPError as error:
        try:
            content = error.read(max_bytes + 1)
        except Exception:
            content = b""
        status = int(error.code or 0)
        final_url = str(getattr(error, "url", "") or url)
        response_headers = {str(k): str(v) for k, v in (error.headers or {}).items()}
    except Exception as error:  # URLError / timeout / SSL
        return HttpResult(status=0, url=url, error=scrub_secrets(f"{type(error).__name__}: {str(error)[:180]}"))
    if len(content) > max_bytes:
        return HttpResult(status=413, content=b"", url=final_url, headers=response_headers,
                          error=f"response_too_large:{max_bytes}")
    encoding = "utf-8"
    for key, value in response_headers.items():
        if key.lower() == "content-type":
            hit = re.search(r"charset=([A-Za-z0-9_\-]+)", value)
            if hit:
                encoding = hit.group(1)
    return HttpResult(status=status, text=_to_text(content, encoding), content=content,
                      url=final_url, headers=response_headers)


def _default_transport(url: str, headers: Dict[str, str], timeout: float, proxy: str,
                       max_bytes: int) -> HttpResult:
    """优先使用 MoviePilot RequestUtils；独立运行/单测环境退回 urllib。"""
    try:
        from app.sdk.network import RequestUtils  # type: ignore
    except Exception:
        return _urllib_transport(url, headers, timeout, proxy, max_bytes)
    try:
        proxies = {"http": proxy, "https": proxy} if proxy else {}
        client = RequestUtils(headers=headers, proxies=proxies, timeout=timeout, verify=True)
        response = client.get_res(url=url, raise_exception=True)
        status = int(getattr(response, "status_code", 0) or 0)
        content = getattr(response, "content", b"") or b""
        if isinstance(content, str):
            content = content.encode("utf-8", errors="replace")
        text = str(getattr(response, "text", "") or "")
        final_url = str(getattr(response, "url", "") or url)
        response_headers = {str(k): str(v) for k, v in dict(getattr(response, "headers", {}) or {}).items()}
    except Exception as error:
        return HttpResult(status=0, url=url, error=scrub_secrets(f"{type(error).__name__}: {str(error)[:180]}"))
    if len(content) > max_bytes:
        return HttpResult(status=413, content=b"", url=final_url, headers=response_headers,
                          error=f"response_too_large:{max_bytes}")
    if not text and content:
        text = content.decode("utf-8", errors="replace")
    return HttpResult(status=status, text=text, content=content, url=final_url, headers=response_headers)


class HttpClient:
    """带白名单校验、代理、限流与冷却的最小 GET 客户端。"""

    def __init__(self, *, proxy: str = "", limiter: Any = None,
                 timeout: float = 15, min_interval_seconds: float = 2.0,
                 max_bytes: int = DEFAULT_MAX_BYTES,
                 transport: Optional[Callable[..., HttpResult]] = None):
        self.proxy = str(proxy or "")
        self.limiter = limiter
        self.timeout = float(timeout)
        self.min_interval_seconds = float(min_interval_seconds)
        self.max_bytes = int(max_bytes)
        self._transport = transport or _default_transport

    def _rate_gate(self, host: str) -> Optional[HttpResult]:
        limiter = self.limiter
        if limiter is None:
            return None
        cooling = getattr(limiter, "cooling", None)
        if callable(cooling):
            try:
                if float(cooling(host) or 0) > 0:
                    return HttpResult(status=0, error="cooldown")
            except Exception:
                pass
        throttle = getattr(limiter, "throttle", None)
        if callable(throttle):
            try:
                throttle()
            except Exception:
                pass
        wait_host = getattr(limiter, "wait_host", None)
        if callable(wait_host):
            try:
                wait_host(host, interval=self.min_interval_seconds)
            except Exception:
                pass
        return None

    def note_blocked(self, url: str, reason: str = "") -> None:
        if self.limiter is None:
            return
        try:
            host = urlsplit(str(url or "")).hostname or ""
            note = getattr(self.limiter, "note_blocked", None)
            if host and callable(note):
                note(host, reason=scrub_secrets(reason)[:120])
        except Exception:
            pass

    def get(self, url: str, *, allowed_hosts: Iterable[str], headers: Optional[Dict[str, str]] = None,
            timeout: Optional[float] = None, max_bytes: Optional[int] = None) -> HttpResult:
        safe = safe_public_url(url, allowed_hosts)
        if not safe:
            return HttpResult(status=0, url=safe_log_url(url), error="invalid_url")
        host = urlsplit(safe).hostname or ""
        gate = self._rate_gate(host)
        if gate is not None:
            return HttpResult(status=0, url=safe, error=gate.error)
        limit = int(max_bytes or self.max_bytes)
        req_headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/html;q=0.9, */*;q=0.5",
            "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8,en;q=0.6",
        }
        for key, value in (headers or {}).items():
            if key and value is not None:
                req_headers[str(key)] = str(value)
        try:
            result = self._transport(safe, req_headers, float(timeout or self.timeout), self.proxy, limit)
        except Exception as error:
            return HttpResult(status=0, url=safe, error=scrub_secrets(f"{type(error).__name__}: {str(error)[:180]}"))
        if not isinstance(result, HttpResult):
            return HttpResult(status=0, url=safe, error="transport_invalid")
        final_url = result.url or safe
        # 重定向最终地址也必须在来源白名单内，防止公网页面把请求引向内网/第三方。
        if not safe_public_url(final_url, allowed_hosts):
            return HttpResult(status=result.status, url=safe_log_url(final_url), error="redirect_blocked")
        if len(result.content) > limit or len(result.text.encode("utf-8", errors="ignore")) > limit:
            return HttpResult(status=413, url=safe_log_url(final_url), error=f"response_too_large:{limit}")
        if result.error:
            result.error = scrub_secrets(result.error)[:200]
        result.url = safe_log_url(final_url)
        return result

    def get_json(self, url: str, *, allowed_hosts: Iterable[str],
                 headers: Optional[Dict[str, str]] = None, timeout: Optional[float] = None,
                 max_bytes: Optional[int] = None):
        """返回 ``(数据, HttpResult)``；非 2xx 或非 JSON 时数据为 None。"""
        result = self.get(url, allowed_hosts=allowed_hosts, headers=headers, timeout=timeout, max_bytes=max_bytes)
        if result.error or not (200 <= result.status < 300):
            return None, result
        try:
            return json.loads(result.text), result
        except Exception:
            result.error = "invalid_json"
            return None, result
