"""OpenAI-compatible LLM client with retries, timeouts, and token/cost accounting."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from dotenv import load_dotenv

load_dotenv()

# Default approximate per-1M token USD pricing (overridable or reported transparently)
DEFAULT_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
}


@dataclass
class UsageStats:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


class LLMClient:
    """Thread-safe OpenAI-compatible client with exponential backoff and usage tracking."""

    def __init__(self, force_offline: bool = False) -> None:
        self.api_key = "" if force_offline else os.getenv("OPENAI_API_KEY", "").strip()
        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
        self.vision_model = os.getenv("OPENAI_VISION_MODEL", self.model).strip()
        self.timeout = float(os.getenv("AGENT_TIMEOUT_SECONDS", "60"))
        self.max_calls = int(os.getenv("AGENT_MAX_CALLS", "2000"))
        self.max_cost_usd = float(os.getenv("AGENT_MAX_COST_USD", "10.0"))
        self.enabled = bool(self.api_key)
        self._lock = threading.Lock()
        self.usage_by_model: dict[str, UsageStats] = {}
        self._client: Any = None
        if self.enabled:
            from openai import OpenAI

            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
            )

    def _record_usage(self, model: str, prompt_tok: int, comp_tok: int) -> None:
        in_rate, out_rate = DEFAULT_PRICING_PER_1M.get(model, (0.15, 0.60))
        cost = (prompt_tok * in_rate + comp_tok * out_rate) / 1_000_000.0
        with self._lock:
            st = self.usage_by_model.setdefault(model, UsageStats())
            st.calls += 1
            st.prompt_tokens += prompt_tok
            st.completion_tokens += comp_tok
            st.estimated_cost_usd += cost

    def _budget_exceeded(self) -> bool:
        with self._lock:
            total_calls = sum(s.calls for s in self.usage_by_model.values())
            total_cost = sum(s.estimated_cost_usd for s in self.usage_by_model.values())
        return total_calls >= self.max_calls or total_cost >= self.max_cost_usd

    def chat_json(
        self, system_prompt: str, user_prompt: str, max_retries: int = 3
    ) -> tuple[str | None, dict[str, int]]:
        """Call chat completions requesting JSON object output with retries."""
        if not self.enabled or self._client is None or self._budget_exceeded():
            return None, {"prompt_tokens": 0, "completion_tokens": 0}

        last_err: Exception | None = None
        for attempt in range(max_retries):
            try:
                resp = self._client.chat.completions.create(
                    model=self.model,
                    temperature=0.0,
                    response_format={"type": "json_object"},
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                )
                usage = resp.usage
                p_tok = int(usage.prompt_tokens) if usage else 0
                c_tok = int(usage.completion_tokens) if usage else 0
                self._record_usage(self.model, p_tok, c_tok)
                content = resp.choices[0].message.content or "{}"
                return content, {"prompt_tokens": p_tok, "completion_tokens": c_tok}
            except Exception as exc:
                last_err = exc
                time.sleep(min(8.0, 1.5 ** attempt))
        raise RuntimeError(f"LLM call failed after {max_retries} attempts: {last_err}")

    def describe_image(self, image_b64: str, rel_path: str) -> str | None:
        """Describe an image asset concisely for creative intelligence caching."""
        if not self.enabled or self._client is None:
            return None
        try:
            resp = self._client.chat.completions.create(
                model=self.vision_model,
                temperature=0.0,
                max_tokens=200,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    f"Describe the observable visual elements, on-screen text, "
                                    f"product placement, and CTA in this ad image ({rel_path}). "
                                    f"State only what is directly visible."
                                ),
                            },
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                            },
                        ],
                    }
                ],
            )
            usage = resp.usage
            p_tok = int(usage.prompt_tokens) if usage else 0
            c_tok = int(usage.completion_tokens) if usage else 0
            self._record_usage(self.vision_model, p_tok, c_tok)
            return (resp.choices[0].message.content or "").strip()
        except Exception:
            return None
