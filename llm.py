"""Stdlib LLM client with .env loading, Gemini role routing, and 429 rate-limit safety."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

CREATOR_MODEL_DEFAULT = "gemini-3.5-flash-lite"
PLAYER_MODEL_DEFAULT = "gemini-3.5-flash-lite"

# Call counters for transparent reporting in IMPROVEMENT_LOG.md
STATS = {"calls": 0, "ok": 0, "retries": 0, "fallbacks": 0, "errors": 0, "by_model": {}}
_LAST_CALL_TS = 0.0
_ENV_LOADED = False


def load_dotenv(path: Path = Path(".env")) -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def detect_provider() -> tuple[str, str] | None:
    load_dotenv()
    if os.environ.get("GEMINI_API_KEY"):
        return ("gemini", os.environ["GEMINI_API_KEY"])
    if os.environ.get("ANTHROPIC_API_KEY"):
        return ("anthropic", os.environ["ANTHROPIC_API_KEY"])
    if os.environ.get("OPENAI_API_KEY"):
        return ("openai", os.environ["OPENAI_API_KEY"])
    return None


def active_model_label() -> str:
    det = detect_provider()
    if not det:
        return "offline-deterministic"
    prov, _ = det
    if prov == "gemini":
        c = os.environ.get("GEMINI_CREATOR_MODEL", CREATOR_MODEL_DEFAULT)
        p = os.environ.get("GEMINI_PLAYER_MODEL", PLAYER_MODEL_DEFAULT)
        return f"gemini (creator={c}, player={p})"
    if prov == "anthropic":
        return f"anthropic ({os.environ.get('ANTHROPIC_MODEL', 'claude-sonnet-4-20250514')})"
    return f"openai ({os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')})"


def reset_stats() -> None:
    STATS.update({"calls": 0, "ok": 0, "retries": 0, "fallbacks": 0, "errors": 0, "by_model": {}})


def _call_gemini_once(api_key: str, model: str, prompt: str, max_tokens: int, temperature: float, json_mode: bool, use_thinking_cfg: bool = True) -> str:
    global _LAST_CALL_TS
    min_gap = 1.0
    wait = min_gap - (time.monotonic() - _LAST_CALL_TS)
    if wait > 0:
        time.sleep(wait)

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    gen_cfg: dict = {"maxOutputTokens": max_tokens, "temperature": temperature}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"
    # Disable excessive thinking tokens on flash-lite/flash calls for crisp low-latency JSON/word answers.
    if use_thinking_cfg and ("3.5" in model or "2.5" in model):
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
    body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg}
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    _LAST_CALL_TS = time.monotonic()
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    candidates = payload.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(pt.get("text", "") for pt in parts).strip()


def call_llm(
    prompt: str,
    max_tokens: int = 200,
    temperature: float = 0.2,
    role: str = "creator",
    json_mode: bool = False,
) -> str | None:
    """Send prompt to configured provider with 429 retry/backoff and Gemini flash->lite fallback."""
    detected = detect_provider()
    if detected is None:
        return None
    provider, api_key = detected

    if provider == "gemini":
        primary = (
            os.environ.get("GEMINI_CREATOR_MODEL", CREATOR_MODEL_DEFAULT)
            if role == "creator"
            else os.environ.get("GEMINI_PLAYER_MODEL", PLAYER_MODEL_DEFAULT)
        )
        fallback = os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite")
        models_to_try = [primary] + ([fallback] if primary != fallback else [])

        for m_idx, model in enumerate(models_to_try):
            if m_idx > 0:
                STATS["fallbacks"] += 1
            use_think = False
            for attempt, backoff in enumerate((0, 4, 10, 20)):
                if backoff:
                    STATS["retries"] += 1
                    time.sleep(backoff)
                STATS["calls"] += 1
                try:
                    text = _call_gemini_once(api_key, model, prompt, max_tokens, temperature, json_mode, use_thinking_cfg=use_think)
                    STATS["ok"] += 1
                    STATS["by_model"][model] = STATS["by_model"].get(model, 0) + 1
                    return text
                except urllib.error.HTTPError as exc:
                    if exc.code == 429:
                        print(f"[llm] 429 on {model} (attempt {attempt + 1}), backing off...")
                        continue
                    if exc.code == 400 and use_think:
                        use_think = False
                        # Retry once without thinkingConfig if a model variant rejects it.
                        STATS["retries"] += 1
                        continue
                    if exc.code in (500, 502, 503, 504):
                        continue
                    print(f"[llm] HTTP {exc.code} on {model}, trying fallback/offline")
                    STATS["errors"] += 1
                    break
                except Exception as exc:
                    print(f"[llm] error on {model}: {type(exc).__name__}")
                    STATS["errors"] += 1
                    break
        return None

    # Anthropic / OpenAI optional support
    STATS["calls"] += 1
    if provider == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers = {"Content-Type": "application/json", "x-api-key": api_key, "anthropic-version": "2023-06-01"}
        model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
        body = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": [{"role": "user", "content": prompt}]}
        extract = lambda d: d["content"][0]["text"].strip()
    else:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
        model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        body = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": [{"role": "user", "content": prompt}]}
        extract = lambda d: d["choices"][0]["message"]["content"].strip()

    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            out = extract(json.loads(resp.read().decode("utf-8")))
        STATS["ok"] += 1
        STATS["by_model"][model] = STATS["by_model"].get(model, 0) + 1
        return out
    except Exception as exc:
        print(f"[llm] {provider} failed: {type(exc).__name__}")
        STATS["errors"] += 1
        return None




