"""OpenAI-compatible chat client used by COVER and the baselines.

- One backend per run, chosen in the configuration.
- Every call is appended to <run_dir>/llm_calls.jsonl with messages, response, token usage and latency.
- Calls are cached by a hash of model, messages and parameters. Re-running a run id replays finished calls, so an
  interrupted run resumes where it stopped.

With real EHR data the messages contain report text. Use only an endpoint approved for that data.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from openai import OpenAI, APIStatusError, APIConnectionError, APITimeoutError


@dataclass
class LLMResult:
    content: str
    reasoning: str | None = None
    usage: dict = field(default_factory=dict)
    latency: float = 0.0
    cached: bool = False
    finish_reason: str | None = None


def _read_key(cfg: dict) -> str:
    if cfg.get("api_key_env") and os.environ.get(cfg["api_key_env"]):
        return os.environ[cfg["api_key_env"]]
    return "EMPTY"   # local server without a key


class LLMClient:
    def __init__(self, backend_cfg: dict, run_dir: Path):
        self.cfg = backend_cfg
        self.model = backend_cfg["model"]
        self.client = OpenAI(base_url=os.environ.get("COVER_LLM_BASE_URL") or backend_cfg["base_url"],
                             api_key=_read_key(backend_cfg),
                             timeout=backend_cfg.get("timeout", 600), max_retries=0)
        self.params = dict(temperature=backend_cfg.get("temperature", 0.0),
                           top_p=backend_cfg.get("top_p", 1.0))
        self.extra_body = backend_cfg.get("extra_body") or {}
        self.log_path = Path(run_dir) / "llm_calls.jsonl"
        self.lock = threading.Lock()
        self.cache: dict[str, dict] = {}
        if self.log_path.exists():
            for line in self.log_path.open(encoding="utf-8"):
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("error") is None and r.get("content") is not None:
                    self.cache[r["key"]] = r
        self.n_calls = 0
        self.harmony_clean = False         # gpt-oss: keep only the final channel of a reply
        self.reasoning_extra_tokens = 0    # gpt-oss: output budget for the reasoning channel, added to every call

    def _key(self, messages, max_tokens, stop, tag) -> str:
        blob = json.dumps({"model": self.model, "messages": messages, "params": self.params,
                           "extra_body": self.extra_body, "max_tokens": max_tokens, "stop": stop,
                           "tag": tag}, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _clean(self, text: str) -> str:
        return harmony_final(text) if self.harmony_clean else text

    def chat(self, messages: list[dict], *, max_tokens: int = 2048, stop: list[str] | None = None,
             tag: str = "", meta: dict | None = None) -> LLMResult:
        max_tokens = max_tokens + self.reasoning_extra_tokens
        key = self._key(messages, max_tokens, stop, tag)
        hit = self.cache.get(key)
        if hit is not None:
            return LLMResult(self._clean(hit["content"]), hit.get("reasoning"), hit.get("usage") or {},
                             hit.get("latency", 0.0), True, hit.get("finish_reason"))
        tries = self.cfg.get("max_attempts", 6)
        err = None
        for attempt in range(tries):
            t0 = time.time()
            try:
                kwargs = dict(model=self.model, messages=messages, max_tokens=max_tokens, **self.params)
                if stop:
                    kwargs["stop"] = stop
                if self.extra_body:
                    kwargs["extra_body"] = self.extra_body
                resp = self.client.chat.completions.create(**kwargs)
                ch = resp.choices[0]
                msg = ch.message
                reasoning = getattr(msg, "reasoning_content", None) or getattr(msg, "reasoning", None)
                content = msg.content or ""
                usage = resp.usage.model_dump() if resp.usage else {}
                res = LLMResult(content, reasoning, usage, round(time.time() - t0, 3), False, ch.finish_reason)
                self._log(key, messages, max_tokens, stop, tag, meta, res, None, attempt + 1)
                res.content = self._clean(content)   # the log keeps the raw reply
                return res
            except APIStatusError as e:
                body = str(getattr(e, "body", "") or e)[:500]
                err = f"HTTP {e.status_code}: {body}"
                if e.status_code in (400, 401, 403, 404):
                    break
            except (APIConnectionError, APITimeoutError) as e:
                err = f"{type(e).__name__}: {e}"
            time.sleep(min(120, 5 * 2 ** attempt))
        self._log(key, messages, max_tokens, stop, tag, meta, None, err, tries)
        raise RuntimeError(f"LLM call failed after {tries} attempts: {err}")

    def _log(self, key, messages, max_tokens, stop, tag, meta, res: LLMResult | None, err, attempts):
        rec = {"key": key, "utc": _dt.datetime.utcnow().isoformat(timespec="seconds"), "model": self.model,
               "tag": tag, "meta": meta or {}, "messages": messages, "max_tokens": max_tokens, "stop": stop,
               "params": self.params, "attempts": attempts, "error": err}
        if res is not None:
            rec.update(content=res.content, reasoning=res.reasoning, usage=res.usage,
                       latency=res.latency, finish_reason=res.finish_reason)
        with self.lock:
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            if res is not None:
                self.cache[key] = rec
                self.n_calls += 1


_FENCE = re.compile(r"```(?:json|python)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()


def parse_json(text: str):
    """Parse the first JSON object in an LLM reply (tolerates code fences and leading prose)."""
    s = strip_think(text)
    m = _FENCE.search(s)
    if m:
        s = m.group(1).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    start = s.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(s)):
            if s[i] == "{":
                depth += 1
            elif s[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(s[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = s.find("{", start + 1)
    raise ValueError("no JSON object found in LLM reply")


def extract_code(text: str) -> str:
    s = strip_think(text)
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", s, flags=re.DOTALL | re.IGNORECASE)
    if blocks:
        return max(blocks, key=len).strip()
    return re.sub(r"^```(?:python)?\s*|\s*```$", "", s.strip(), flags=re.IGNORECASE | re.DOTALL).strip()


# Robust JSON parser (model adaptation): whole reply, outermost fence, balanced objects, trailing commas removed.
def _balanced_objects(s: str):
    i = s.find("{")
    while i != -1:
        depth, in_str, esc = 0, False, False
        for j in range(i, len(s)):
            ch = s[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    yield s[i:j + 1]
                    break
        i = s.find("{", i + 1)


def parse_json_robust(text: str):
    s = strip_think(text)
    cands = [s]
    m = re.match(r"^\s*```(?:json)?\s*(.*)```\s*$", s, flags=re.DOTALL | re.IGNORECASE)
    if m:
        cands.append(m.group(1).strip())
    for c in list(cands):
        cands.extend(_balanced_objects(c))
    for fix in (False, True):
        for c in cands:
            c2 = re.sub(r",\s*([}\]])", r"\1", c) if fix else c
            try:
                obj = json.loads(c2, strict=False)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj
    raise ValueError("no JSON object found in LLM reply")


def harmony_final(text: str) -> str:
    """gpt-oss: if raw harmony markers reach the content, keep only the last final-channel message."""
    if not text:
        return text
    s = text
    if "<|channel|>final<|message|>" in s:
        s = s.rsplit("<|channel|>final<|message|>", 1)[1]
        s = re.sub(r"<\|(end|return|call)\|>.*$", "", s, flags=re.DOTALL)
    return s.strip()
