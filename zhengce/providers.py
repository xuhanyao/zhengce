"""大模型通道：多 provider 抽象 + 自动降级。

只依赖标准库 urllib。任何 provider 挂掉，自动按优先级试下一个，
全部失败时抛 ``NoProviderError``，由上层回退到规则通道。

环境变量
--------
ZHENGCE_PROVIDERS   逗号分隔的优先级，如 ``xai,nvidia,gemini,ollama``
XAI_API_KEY         x.ai 的 key（首选通道）
XAI_BASE_URL        默认 https://api.x.ai/v1
XAI_MODEL           默认 grok-4.7-build-fast（500K 上下文，低延迟档）
NVIDIA_API_KEY      build.nvidia.com 的 key
NVIDIA_MODEL        默认 meta/llama-3.3-70b-instruct
GEMINI_API_KEY      Google AI Studio 的 key
GEMINI_MODEL        默认 gemini-2.0-flash
OPENAI_API_KEY      任意 OpenAI 兼容服务的 key（硅基流动、火山方舟等）
OPENAI_BASE_URL     默认 https://api.openai.com/v1，必须自己指定，否则会打到 OpenAI 官方
OPENAI_MODEL        默认 gpt-4o-mini
OLLAMA_HOST         默认 http://localhost:11434
OLLAMA_MODEL        默认 qwen2.5:7b
"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable, Optional

DEFAULT_ORDER = ("xai", "nvidia", "gemini", "openai", "ollama")
TIMEOUT = int(os.getenv("ZHENGCE_TIMEOUT", "180"))
MAX_RETRY = int(os.getenv("ZHENGCE_RETRY", "2"))


class NoProviderError(RuntimeError):
    """没有任何可用的模型通道。"""


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    elapsed: float = 0.0


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _xai(messages: list[dict[str, str]], temperature: float) -> LLMResult:
    """xAI Grok。OpenAI 兼容协议，直接走 /v1/chat/completions。

    默认 grok-4.7-build-fast：低延迟档，500K 上下文，单份政策含附件也够用。
    想省钱可改 XAI_MODEL=grok-4.3（1M 上下文，单价约为其四分之一）。
    """
    key = os.environ["XAI_API_KEY"]
    base = os.getenv("XAI_BASE_URL", "https://api.x.ai/v1").rstrip("/")
    model = os.getenv("XAI_MODEL", "grok-4.7-build-fast")
    data = _post_json(
        f"{base}/chat/completions",
        {"model": model, "messages": messages, "temperature": temperature,
         "response_format": {"type": "json_object"}, "stream": False},
        {"Authorization": f"Bearer {key}"},
    )
    return LLMResult(data["choices"][0]["message"]["content"], "xai", model)


def _nvidia(messages: list[dict[str, str]], temperature: float) -> LLMResult:
    key = os.environ["NVIDIA_API_KEY"]
    model = os.getenv("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct")
    data = _post_json(
        "https://integrate.api.nvidia.com/v1/chat/completions",
        {"model": model, "messages": messages, "temperature": temperature,
         "max_tokens": 4096, "stream": False},
        {"Authorization": f"Bearer {key}"},
    )
    return LLMResult(data["choices"][0]["message"]["content"], "nvidia", model)


def _gemini(messages: list[dict[str, str]], temperature: float) -> LLMResult:
    key = os.environ["GEMINI_API_KEY"]
    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    merged = "\n\n".join(m["content"] for m in messages)
    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": merged}]}],
        "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
    }
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent?key={key}")
    data = _post_json(url, payload, {})
    parts = data["candidates"][0]["content"]["parts"]
    return LLMResult("".join(p.get("text", "") for p in parts), "gemini", model)


def _openai_compat(messages: list[dict[str, str]], temperature: float) -> LLMResult:
    key = os.environ["OPENAI_API_KEY"]
    base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    data = _post_json(
        f"{base}/chat/completions",
        {"model": model, "messages": messages, "temperature": temperature, "stream": False},
        {"Authorization": f"Bearer {key}"},
    )
    return LLMResult(data["choices"][0]["message"]["content"], "openai", model)


def _ollama(messages: list[dict[str, str]], temperature: float) -> LLMResult:
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
    data = _post_json(
        f"{host}/api/chat",
        {"model": model, "messages": messages, "stream": False,
         "options": {"temperature": temperature}},
        {},
    )
    return LLMResult(data["message"]["content"], "ollama", model)


_HANDLERS = {"xai": _xai, "nvidia": _nvidia, "gemini": _gemini,
             "openai": _openai_compat, "ollama": _ollama}
_REQUIRED_ENV = {
    "xai": "XAI_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "ollama": "",  # 本地服务，无需 key
}


def _reachable(host: str, timeout: float = 0.4) -> bool:
    """本地服务不能只看「有没有配」，得看「有没有起来」。

    没有这一步，auto 模式会在没装 ollama 的机器上一直等到超时，
    命令行看起来就像卡死了。
    """
    from urllib.parse import urlparse

    parsed = urlparse(host if "//" in host else f"//{host}")
    try:
        with socket.create_connection(
            (parsed.hostname or "localhost", parsed.port or 11434), timeout=timeout
        ):
            return True
    except OSError:
        return False


def configured_providers() -> list[str]:
    """返回当前环境下可用的 provider，顺序即优先级。"""
    explicit = os.getenv("ZHENGCE_PROVIDERS", "").strip()
    order: Iterable[str] = (
        [p.strip() for p in explicit.split(",") if p.strip()] if explicit else DEFAULT_ORDER
    )
    out = []
    for name in order:
        if name not in _HANDLERS:
            continue
        env = _REQUIRED_ENV[name]
        if env and not os.getenv(env):
            continue
        if name == "ollama" and not _reachable(os.getenv("OLLAMA_HOST", "http://localhost:11434")):
            continue
        out.append(name)
    return out


def chat(messages: list[dict[str, str]], temperature: float = 0.0) -> LLMResult:
    """按优先级调用，任一成功即返回；全部失败抛 NoProviderError。"""
    providers = configured_providers()
    if not providers:
        raise NoProviderError(
            "没有配置任何模型通道。设置 XAI_API_KEY（首选）/ NVIDIA_API_KEY / GEMINI_API_KEY "
            "/ OPENAI_API_KEY，或启动本地 ollama；不配也能用 `--engine rule` 跑规则通道。"
        )

    errors: list[str] = []
    for name in providers:
        for attempt in range(MAX_RETRY + 1):
            started = time.time()
            try:
                res = _HANDLERS[name](messages, temperature)
                res.elapsed = round(time.time() - started, 2)
                return res
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "ignore")[:200]
                errors.append(f"{name} HTTP {exc.code}: {detail}")
                if exc.code in (400, 401, 403, 404):
                    break  # 配置问题，重试没意义，换下一个
            except Exception as exc:  # 网络抖动、超时、解析失败
                errors.append(f"{name} {type(exc).__name__}: {exc}")
            time.sleep(min(2 ** attempt, 8))

    raise NoProviderError("所有模型通道均失败：\n" + "\n".join(errors))
