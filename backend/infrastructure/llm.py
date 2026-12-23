"""The one place the model is called (architecture 5.9): retries, timeouts, usage metering.

Agents depend on the `StructuredLLM` protocol, so tests plug in a scripted fake and no test ever
needs a key. Retries on transient errors live here, never in the graph.
"""

from __future__ import annotations

import time
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from backend.config import Settings
from backend.domain.models import Usage

T = TypeVar("T", bound=BaseModel)


class StructuredLLM(Protocol):
    def invoke(self, prompt: str, schema: type[T], *, purpose: str) -> T: ...


class UsageMeter:
    """Adds up calls, tokens, seconds and (when prices are configured) cost, per purpose."""

    def __init__(self, price_in: float = 0.0, price_out: float = 0.0) -> None:
        self.price_in, self.price_out = price_in, price_out
        self.total = Usage()
        self.by_purpose: dict[str, Usage] = {}

    def add(self, purpose: str, input_tokens: int, output_tokens: int, seconds: float) -> None:
        cost = (input_tokens * self.price_in + output_tokens * self.price_out) / 1_000_000
        for u in (self.total, self.by_purpose.setdefault(purpose, Usage())):
            u.llm_calls += 1
            u.input_tokens += input_tokens
            u.output_tokens += output_tokens
            u.cost_usd = round(u.cost_usd + cost, 6)
            u.seconds = round(u.seconds + seconds, 3)

    @property
    def priced(self) -> bool:
        return self.price_in > 0 or self.price_out > 0


class LLMError(RuntimeError):
    pass


class _ChatLLM:
    """Shared call logic: structured output, usage metering, retries. Subclasses build the client."""

    model: str
    meter: UsageMeter

    def _client(self) -> Any:
        raise NotImplementedError

    def invoke(self, prompt: str, schema: type[T], *, purpose: str) -> T:
        @retry(
            retry=retry_if_exception_type(Exception),
            stop=stop_after_attempt(self.settings.max_llm_retries),  # type: ignore[attr-defined]
            wait=wait_exponential(multiplier=2, min=2, max=30),
            reraise=True,
        )
        def _call() -> T:
            start = time.perf_counter()
            out = self._client().with_structured_output(schema, include_raw=True).invoke(prompt)
            seconds = time.perf_counter() - start
            usage = getattr(out["raw"], "usage_metadata", None) or {}
            self.meter.add(purpose, usage.get("input_tokens", 0), usage.get("output_tokens", 0), seconds)
            if out.get("parsed") is None:
                raise LLMError(f"model output did not match the schema: {out.get('parsing_error')}")
            return out["parsed"]  # type: ignore[no-any-return]

        return _call()


class AnthropicLLM(_ChatLLM):
    """Claude through langchain-anthropic."""

    def __init__(self, settings: Settings, meter: UsageMeter | None = None, model: str | None = None):
        if settings.anthropic_api_key is None:
            raise LLMError("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")
        self.settings = settings
        self.model = model or settings.main_model
        self.meter = meter or UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)

    def _client(self) -> Any:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model_name=self.model,
            api_key=self.settings.anthropic_api_key,  # type: ignore[arg-type]
            timeout=self.settings.request_timeout_s,
            max_retries=0,
            stop=None,
            max_tokens_to_sample=8192,
        )


class GeminiLLM(_ChatLLM):
    """Gemini through langchain-google-genai (Google AI Studio key)."""

    def __init__(self, settings: Settings, meter: UsageMeter | None = None, model: str | None = None):
        if settings.google_api_key is None:
            raise LLMError("GEMINI_API_KEY is not set. Add your Google AI Studio key to .env.")
        self.settings = settings
        self.model = model or settings.gemini_model
        self.meter = meter or UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)

    def _client(self) -> Any:
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=self.model,
            google_api_key=self.settings.google_api_key,
            timeout=self.settings.request_timeout_s,
            max_retries=0,
            max_output_tokens=16384,
        )


class OllamaLLM:
    """Use the local Ollama chat endpoint with native JSON schema constraints."""

    covenant_batch_size = 3
    targeted_retrieval = True

    def __init__(self, settings: Settings, meter: UsageMeter | None = None):
        self.settings = settings
        self.model = settings.ollama_model
        self.meter = meter or UsageMeter()
        self.timings: list[dict[str, Any]] = []

    def health_check(self) -> None:
        from urllib.error import HTTPError, URLError
        from urllib.request import ProxyHandler, build_opener

        url = self.settings.ollama_base_url.rstrip("/")
        for attempt in range(3):
            try:
                with build_opener(ProxyHandler({})).open(url + "/api/version", timeout=4):
                    return
            except HTTPError as exc:
                raise LLMError(f"Ollama health check returned HTTP {exc.code} at {url}.") from exc
            except (URLError, TimeoutError) as exc:
                if attempt == 2:
                    message = f"Cannot reach Ollama at {url}. Check OLLAMA_HOST and ollama serve."
                    raise LLMError(message) from exc
                time.sleep(0.5 * 2**attempt)

    def invoke(self, prompt: str, schema: type[T], *, purpose: str) -> T:
        import json
        from urllib.error import HTTPError, URLError
        from urllib.request import ProxyHandler, Request, build_opener

        # Estimate conservatively for English legal text. Leave room for chat framing and completion.
        estimated = (len(prompt.encode()) + 2) // 3 + 1024
        if estimated > self.settings.ollama_num_ctx:
            raise LLMError(
                f"Ollama context budget exceeded during {purpose} "
                f"(estimate {estimated}, context {self.settings.ollama_num_ctx}). Reduce the input."
            )
        model_name = self.model.rsplit("/", 1)[-1]
        reasoning: dict[str, str | bool] = {}
        if model_name.startswith("gpt-oss:"):
            reasoning["think"] = "low"
        elif (
            model_name.startswith("qwen3.5:")
            and purpose.startswith("extract.")
            or model_name.startswith(("gemma4:", "qwen3.5:"))
            and (purpose == "risk_summary" or self.settings.ollama_disable_thinking)
        ):
            reasoning["think"] = False

        request = Request(
            self.settings.ollama_base_url.rstrip("/") + "/api/chat",
            data=json.dumps(
                {
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "format": schema.model_json_schema(),
                    "stream": False,
                    **reasoning,
                    "options": {"temperature": 0, "num_ctx": self.settings.ollama_num_ctx},
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        start = time.perf_counter()
        try:
            opener = build_opener(ProxyHandler({}))
            for attempt in range(3):
                try:
                    with opener.open(request, timeout=self.settings.ollama_timeout_s) as response:
                        payload = json.load(response)
                    break
                except URLError as exc:
                    if attempt == 2 or not isinstance(exc.reason, ConnectionRefusedError):
                        raise
                    time.sleep(0.5 * 2**attempt)
        except HTTPError as exc:
            raise LLMError(f"Ollama returned HTTP {exc.code} for model {self.model}.") from exc
        except (URLError, TimeoutError) as exc:
            if isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError):
                raise LLMError(
                    f"Ollama timed out after {self.settings.ollama_timeout_s:g}s during {purpose} "
                    f"with model {self.model}."
                ) from exc
            raise LLMError(
                f"Cannot connect to Ollama at {self.settings.ollama_base_url} during {purpose}."
            ) from exc
        except ValueError as exc:
            raise LLMError("Ollama returned invalid JSON.") from exc
        if payload.get("done_reason") == "length":
            raise LLMError(f"Ollama truncated the response during {purpose}. Reduce the input.")
        try:
            result = schema.model_validate_json(payload["message"]["content"])
        except (KeyError, TypeError, ValueError) as exc:
            raise LLMError("Ollama output did not match the response schema.") from exc
        duration = payload.get("eval_duration") or 0
        speed = round(payload.get("eval_count", 0) * 1e9 / duration, 2) if duration else None
        self.timings.append(
            {
                "purpose": purpose,
                "seconds": round(time.perf_counter() - start, 3),
                "input_tokens": payload.get("prompt_eval_count"),
                "output_tokens": payload.get("eval_count"),
                "tokens_per_second": speed,
            }
        )
        self.meter.add(
            purpose,
            payload.get("prompt_eval_count", 0),
            payload.get("eval_count", 0),
            time.perf_counter() - start,
        )
        return result


def make_llm(settings: Settings, meter: UsageMeter | None = None) -> GeminiLLM | AnthropicLLM | OllamaLLM:
    """The model backend chosen by DEAL_PROVIDER."""
    if settings.provider == "ollama":
        return OllamaLLM(settings, meter)
    if settings.provider == "gemini":
        return GeminiLLM(settings, meter)
    if settings.provider == "anthropic":
        return AnthropicLLM(settings, meter)
    raise LLMError(f"unknown DEAL_PROVIDER {settings.provider!r}: use 'ollama', 'anthropic' or 'gemini'")
