"""Minimal OpenAI-compatible chat client (urllib only)."""
from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

RETRY_STATUS = (408, 409, 429, 500, 502, 503, 504)


class LLMError(RuntimeError):
    pass


class ChatClient(object):
    def __init__(self, base_url: Optional[str] = None, model: Optional[str] = None,
                 api_key: Optional[str] = None, timeout: float = 120.0, max_retries: int = 4,
                 backoff: float = 1.5, seed: Optional[int] = None, max_tokens: int = 8192,
                 extra_body: Optional[Dict[str, Any]] = None):
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or "").rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL") or ""
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        if not self.base_url:
            raise LLMError("LLM_BASE_URL is not set (e.g. http://host:8000/v1)")
        if not self.model:
            raise LLMError("LLM_MODEL is not set")
        self.timeout, self.max_retries, self.backoff = timeout, max_retries, backoff
        self.seed, self.max_tokens = seed, max_tokens
        self.extra_body = dict(extra_body or {})

    def chat(self, messages: List[Dict[str, Any]], temperature: float = 0.7,
             max_tokens: Optional[int] = None, seed: Optional[int] = None) -> Tuple[str, Dict[str, int]]:
        # Only role/content go to the server; extra keys we record locally
        # (reasoning, finish_reason) are stripped.
        clean = [{"role": m["role"], "content": m.get("content") or ""} for m in messages]
        body = {
            "model": self.model,
            "messages": clean,
            "temperature": temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        s = seed if seed is not None else self.seed
        if s is not None:
            body["seed"] = s
        body.update(self.extra_body)
        data = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        url = self.base_url + "/chat/completions"
        last_err = ""
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                choice = payload["choices"][0]
                msg = choice.get("message") or {}
                text = msg.get("content") or ""
                usage = payload.get("usage") or {}
                # finish_reason == "length" means the reply hit max_tokens. Reasoning
                # models (e.g. Qwen3 via vLLM's reasoning parser) return their thinking
                # in reasoning_content; if it is cut off, content is EMPTY.
                return text, {"prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
                              "completion_tokens": int(usage.get("completion_tokens", 0) or 0),
                              "finish_reason": choice.get("finish_reason") or "",
                              "reasoning": msg.get("reasoning_content") or msg.get("reasoning") or ""}
            except urllib.error.HTTPError as e:
                last_err = "HTTP %d: %s" % (e.code, e.read()[:300].decode("utf-8", "replace"))
                if e.code not in RETRY_STATUS:
                    raise LLMError(last_err)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                last_err = "connection error: %s" % e
            except (ValueError, KeyError, IndexError) as e:
                last_err = "bad response: %s" % e
            if attempt < self.max_retries:
                time.sleep(self.backoff * (2 ** attempt) * (0.5 + random.random()))
        raise LLMError("giving up after %d attempts: %s" % (self.max_retries + 1, last_err))
