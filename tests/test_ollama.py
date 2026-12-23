import json
from io import BytesIO

import pytest

from backend.config import Settings
from backend.domain.extraction_io import ExtractionOutput
from backend.infrastructure.llm import LLMError, make_llm


@pytest.mark.parametrize("valid", [True, False])
@pytest.mark.parametrize(
    ("model_name", "purpose", "reasoning"),
    [
        ("gpt-oss:20b", "extract.G1", "low"),
        ("qwen3.5:9b", "extract.G1", False),
        ("qwen3.5:9b", "judge.CR-07.1", None),
        ("gemma4:e4b", "extract.G1", None),
        ("gemma4:e4b", "risk_summary", False),
        ("qwen3.5:9b", "risk_summary", False),
    ],
)
def test_ollama_structured_extraction(monkeypatch, valid, model_name, purpose, reasoning):
    class Transport:
        def open(self, request, timeout):
            assert request.full_url == "http://127.0.0.1:11435/api/chat"
            data = json.loads(request.data)
            assert data["model"] == model_name
            assert data["format"] == ExtractionOutput.model_json_schema()
            assert not data["stream"]
            assert data.get("think") == reasoning
            assert ("think" in data) == (reasoning is not None)
            assert data["options"]["num_ctx"] == 24576
            terms = {"terms": [{"key": "loan_amount", "status": "found", "value_text": "INR 80 lakh"}]}
            content = json.dumps(terms) if valid else "unstructured response"
            return BytesIO(json.dumps({"message": {"content": content}}).encode())

    monkeypatch.setattr("urllib.request.build_opener", lambda *_: Transport())
    settings = Settings(
        DEAL_PROVIDER="ollama",
        OLLAMA_BASE_URL="http://127.0.0.1:11435",
        OLLAMA_MODEL=model_name,
        _env_file=None,
    )
    model = make_llm(settings)
    if valid:
        assert (
            model.invoke("Loan principal INR 80 lakh", ExtractionOutput, purpose=purpose).terms[0].value_text
            == "INR 80 lakh"
        )
    else:
        with pytest.raises(LLMError, match="response schema"):
            model.invoke("Loan principal INR 80 lakh", ExtractionOutput, purpose=purpose)


def test_budget_rejected_before_request():
    llm = make_llm(Settings(DEAL_PROVIDER="ollama", OLLAMA_NUM_CTX=2048, _env_file=None))
    with pytest.raises(LLMError, match="context budget"):
        llm.invoke("a" * 8000, ExtractionOutput, purpose="extract.G4")


def test_ollama_backoff_and_timing(monkeypatch):
    from urllib.error import URLError

    calls = []
    sleeps = []

    class Transport:
        def open(self, request, timeout):
            calls.append(request)
            if len(calls) in (1, 3):
                raise URLError(ConnectionRefusedError())
            if isinstance(request, str):
                return BytesIO(b"{}")
            body = {
                "message": {"content": '{"terms":[]}'},
                "eval_duration": 2_000_000_000,
                "eval_count": 14,
            }
            return BytesIO(json.dumps(body).encode())

    monkeypatch.setattr("urllib.request.build_opener", lambda *_: Transport())
    monkeypatch.setattr("time.sleep", sleeps.append)
    llm = make_llm(Settings(DEAL_PROVIDER="ollama", _env_file=None))
    llm.health_check()
    llm.invoke("test", ExtractionOutput, purpose="extract.G1")
    assert sleeps == [0.5, 0.5]
    assert llm.timings[0]["tokens_per_second"] == 7


def test_timeout_is_not_retried(monkeypatch):
    calls = []

    class Transport:
        def open(self, request, timeout):
            calls.append(request)
            raise TimeoutError()

    monkeypatch.setattr("urllib.request.build_opener", lambda *_: Transport())
    llm = make_llm(Settings(DEAL_PROVIDER="ollama", _env_file=None))
    with pytest.raises(LLMError, match="timed out"):
        llm.invoke("test", ExtractionOutput, purpose="extract.G1")
    assert len(calls) == 1
