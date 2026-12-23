"""Tests for Gemini 4 Hydrogen via the official google-genai Interactions API (mocked, no live calls)."""
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from google import genai
from google.genai import _interactions_errors, types
from google.genai._gaos.errors.genaierror import GenAiError

from app import config
from app.main import app
from app.schemas import ArticleSummary, ExtractedCriteria
from app.services import extraction, gemini, pubmed


class _FakeInteractions:
    def __init__(self, handler=None):
        self.handler = handler
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.handler(**kwargs)


class _FakeModels:
    def __init__(self, model_info=None):
        self.model_info = model_info or SimpleNamespace(name="models/gemini-4-hydrogen")
        self.calls = []

    def get(self, *, model):
        self.calls.append({"get_model": model})
        if isinstance(self.model_info, Exception):
            raise self.model_info
        return self.model_info


class _FakeClient:
    def __init__(self, interactions=None, models=None):
        self.interactions = interactions or _FakeInteractions()
        self.models = models or _FakeModels()


def _make_interaction(text: str, status: str = "completed"):
    return SimpleNamespace(
        status=status,
        output_text=text,
        steps=[
            SimpleNamespace(type="thought", content=[]),
            SimpleNamespace(type="model_output", content=[SimpleNamespace(type="text", text=text)]),
        ],
    )


def _interactions_http_error(code: int, message: str) -> _interactions_errors.APIError:
    req = httpx.Request("POST", config.gemini_interactions_endpoint())
    body = {"error": {"message": message, "code": "error_code"}}
    resp = httpx.Response(status_code=code, json=body, request=req)
    return _interactions_errors.APIError.generate(code, body, None, resp)


def _genai_http_error(code: int, message: str) -> GenAiError:
    raw = httpx.Response(
        status_code=code,
        json={"error": {"code": code, "message": message}},
        request=httpx.Request("POST", config.gemini_interactions_endpoint()),
    )
    return GenAiError(message, raw_response=raw)


def test_default_config_targets_gemini_3_5_flash_lite_interactions(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_API_VERSION", raising=False)
    monkeypatch.delenv("GEMINI_API_BASE", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_SECONDS", raising=False)
    assert config.gemini_model() == "gemini-3.5-flash-lite"
    assert config.gemini_api_version() == "v1beta"
    assert config.gemini_interactions_endpoint() == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert 30_000 <= config.gemini_timeout_ms() <= 60_000
    monkeypatch.setenv("GEMINI_API_BASE", "http://insecure.example")
    assert config.gemini_api_base() == "https://generativelanguage.googleapis.com"


def test_client_disables_hidden_sdk_retries(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    client = gemini._client("dummy-key")
    opts = client._api_client._http_options
    assert opts.api_version == "v1beta"
    assert opts.retry_options.attempts == 1
    assert opts.timeout == config.gemini_timeout_ms()


def test_sdk_wire_503_capped_at_two_total_http_calls(monkeypatch):
    """Prove SDK HttpRetryOptions(attempts=1) + outer max 2 attempts emits only 2 HTTP calls total on 503."""
    secret = "AIza-SECRET-WIRE-503"
    http_calls = []
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setattr(gemini.time, "sleep", lambda _s: None)

    def transport_handler(request: httpx.Request) -> httpx.Response:
        http_calls.append(str(request.url))
        return httpx.Response(
            503,
            json={"error": {
                "message": f"gemini-4-hydrogen high demand (key={secret})",
                "code": "service_unavailable",
            }},
        )

    def make_client(api_key: str) -> genai.Client:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version="v1beta",
                base_url="https://generativelanguage.googleapis.com",
                timeout=config.gemini_timeout_ms(),
                retry_options=types.HttpRetryOptions(attempts=1),
                httpx_client=httpx.Client(transport=httpx.MockTransport(transport_handler)),
            ),
        )

    monkeypatch.setattr(gemini, "_client", make_client)
    with pytest.raises(gemini.GeminiUnavailable) as excinfo:
        gemini.generate_json("hello")

    msg = str(excinfo.value)
    assert len(http_calls) == 2
    assert "503" in msg
    assert "high demand" in msg
    assert secret not in msg


def test_gemini_status_and_missing_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    info = gemini.verify_configuration()
    assert info["configured"] is False
    assert info["available"] is False
    assert info["api_interface"] == "interactions"
    assert info["model"] == "gemini-4-hydrogen"
    assert info["endpoint"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert info["model_verified"] is False

    with pytest.raises(gemini.GeminiUnavailable, match="GEMINI_API_KEY"):
        gemini.extract_criteria("Age 18 to 65 years")

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["gemini_configured"] is False
        assert health["gemini_api_interface"] == "interactions"
        assert health["gemini_sdk"] == "google-genai"

        status = client.get("/api/gemini/status?verify=true").json()
        assert status["available"] is False

        r_gem = client.post("/api/trials/SAMPLE-T2D-001/extract?method=gemini")
        assert r_gem.status_code == 503

        r_auto = client.post("/api/trials/SAMPLE-T2D-001/extract?method=auto")
        assert r_auto.status_code == 200
        body = r_auto.json()
        assert body["origin"] == "rules"
        assert "rule-based" in body["warning"].lower()


def test_unavailable_503_triggers_auto_fallback_and_explicit_gemini_failure(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setattr(gemini.time, "sleep", lambda _s: None)

    def fail_503(**kw):
        raise _interactions_http_error(503, "gemini-4-hydrogen is currently experiencing high demand")

    interactions = _FakeInteractions(handler=fail_503)
    monkeypatch.setattr(gemini, "_client", lambda api_key: _FakeClient(interactions=interactions))

    with TestClient(app) as client:
        # Explicit gemini-only fails cleanly with 503 and preserves diagnostic message
        r_gem = client.post("/api/trials/SAMPLE-T2D-001/extract?method=gemini")
        assert r_gem.status_code == 503
        assert "503" in r_gem.json()["detail"]
        assert "high demand" in r_gem.json()["detail"]

        # Auto falls back cleanly to local deterministic rule-based extraction
        r_auto = client.post("/api/trials/SAMPLE-T2D-001/extract?method=auto")
        assert r_auto.status_code == 200
        auto_body = r_auto.json()
        assert auto_body["origin"] == "rules"
        assert "503" in auto_body["warning"]
        assert "rule-based" in auto_body["warning"].lower()

        # Research summarize fails honestly with 503 when Gemini returns 503
        monkeypatch.setattr(pubmed, "fetch", lambda url, params: (
            json.dumps({"esearchresult": {"idlist": ["555555"]}}) if "esearch" in url else
            "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>555555</PMID>"
            "<Article><ArticleTitle>T</ArticleTitle><Abstract><AbstractText>Abstract text.</AbstractText></Abstract></Article>"
            "</MedlineCitation></PubmedArticle></PubmedArticleSet>"
        ))
        assert client.get("/api/research/search?q=fallback-503").status_code == 200
        r_sum = client.post("/api/research/555555/summarize")
        assert r_sum.status_code == 503
        assert "503" in r_sum.json()["detail"]


def test_verify_configuration_calls_models_get(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-secret-do-not-leak")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    models = _FakeModels()
    monkeypatch.setattr(gemini, "_client", lambda api_key: _FakeClient(models=models))
    info = gemini.verify_configuration()
    assert info["configured"] is True
    assert info["available"] is True
    assert info["model_verified"] is True
    assert info["resolved_model"] == "models/gemini-4-hydrogen"
    assert "sk-secret-do-not-leak" not in json.dumps(info)
    assert models.calls == [{"get_model": "gemini-4-hydrogen"}]


def test_interactions_wire_request_format(monkeypatch):
    """Verify the exact HTTP request emitted by google-genai client.interactions.create."""
    captured = {}
    summary_payload = {
        "summary": "A 24-week RCT reported a larger HbA1c drop with lifestyle support.",
        "key_findings": ["HbA1c decreased by 0.9% vs 0.3%."],
        "not_reported": ["Adverse event rates"],
    }

    def transport_handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["api_key_sent"] = request.headers.get("x-goog-api-key") == "wire-test-key"
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "id": "int-wire-1",
                "status": "completed",
                "steps": [
                    {"type": "thought", "content": []},
                    {"type": "model_output", "content": [{"type": "text", "text": json.dumps(summary_payload)}]},
                ],
            },
        )

    def make_client(api_key: str) -> genai.Client:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                api_version="v1beta",
                base_url="https://generativelanguage.googleapis.com",
                timeout=60000,
                retry_options=types.HttpRetryOptions(attempts=1),
                httpx_client=httpx.Client(transport=httpx.MockTransport(transport_handler)),
            ),
        )

    monkeypatch.setenv("GEMINI_API_KEY", "wire-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setattr(gemini, "_client", make_client)

    out = gemini.summarize("Lifestyle Trial", "An RCT of 240 adults with T2D.")
    assert out == summary_payload
    assert captured["method"] == "POST"
    assert captured["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert captured["api_key_sent"] is True
    assert captured["body"]["model"] == "gemini-4-hydrogen"
    assert captured["body"]["store"] is False
    assert captured["body"]["generation_config"]["temperature"] == 0.0
    assert captured["body"]["system_instruction"] == gemini.SUMMARY_SYSTEM
    assert captured["body"]["response_format"]["type"] == "text"
    assert captured["body"]["response_format"]["mime_type"] == "application/json"
    assert "summary" in captured["body"]["response_format"]["schema"]["properties"]


def test_criteria_extraction_uses_interactions_structured_output(monkeypatch):
    sample_text = (
        "Inclusion Criteria:\n"
        "* Age 18 to 65 years\n"
        "* HbA1c between 7% and 10%\n"
        "Exclusion Criteria:\n"
        "* Current insulin therapy\n"
    )
    payload = {
        "inclusion": [
            {"field": "age", "operator": "BETWEEN", "value": [18, 65], "unit": "years",
             "source_text": "Age 18 to 65 years"},
            {"field": "hba1c", "operator": "BETWEEN", "value": [7, 10], "unit": "%",
             "source_text": "HbA1c between 7% and 10%"},
        ],
        "exclusion": [
            {"field": "medication", "operator": "IN", "value": ["insulin"],
             "source_text": "Current insulin therapy"},
        ],
    }
    interactions = _FakeInteractions(handler=lambda **kw: _make_interaction(json.dumps(payload)))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setattr(gemini, "_client", lambda api_key: _FakeClient(interactions=interactions))

    raw = gemini.extract_criteria(sample_text)
    items = extraction.parse_ai_json(raw, sample_text)
    assert len(items) == 3
    assert all(i["status"] == "DRAFT" for i in items)

    call = interactions.calls[0]
    assert call["model"] == "gemini-4-hydrogen"
    assert call["store"] is False
    assert call["automatic_continuation"] is False
    assert call["system_instruction"] == gemini.CRITERIA_SYSTEM
    assert call["response_format"]["mime_type"] == "application/json"
    assert call["response_format"]["schema"] == ExtractedCriteria.model_json_schema()


def test_research_summarization_route_with_interactions(monkeypatch):
    title = "Effect of Structured Lifestyle Support on Glycemic Control in Adults"
    abstract = (
        "A randomized multicenter trial enrolled 240 adults with type 2 diabetes. "
        "At 24 weeks, mean HbA1c decreased by 0.9% in the intervention group versus 0.3% in controls."
    )
    summary_payload = {
        "summary": "A 24-week multicenter RCT (n=240) reported a larger mean HbA1c reduction with lifestyle support.",
        "key_findings": ["HbA1c decreased by 0.9% vs 0.3% at 24 weeks."],
        "not_reported": ["Long-term outcomes beyond 24 weeks", "Adverse event rates"],
    }
    interactions = _FakeInteractions(handler=lambda **kw: _make_interaction(json.dumps(summary_payload)))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", lambda api_key: _FakeClient(interactions=interactions))
    monkeypatch.setattr(pubmed, "fetch", lambda url, params: (
        json.dumps({"esearchresult": {"idlist": ["123456"]}}) if "esearch" in url else
        "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123456</PMID>"
        f"<Article><ArticleTitle>{title}</ArticleTitle><Abstract><AbstractText>{abstract}</AbstractText></Abstract></Article>"
        "</MedlineCitation></PubmedArticle></PubmedArticleSet>"
    ))
    with TestClient(app) as client:
        assert client.get("/api/research/search?q=lifestyle-t2d").status_code == 200
        resp = client.post("/api/research/123456/summarize")
        assert resp.status_code == 200
        assert resp.json()["summary"] == summary_payload["summary"]
    assert interactions.calls[0]["automatic_continuation"] is False
    assert interactions.calls[0]["response_format"]["schema"] == ArticleSummary.model_json_schema()


def test_incomplete_interaction_rejected(monkeypatch):
    interactions = _FakeInteractions(handler=lambda **kw: _make_interaction("{}", status="incomplete"))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", lambda api_key: _FakeClient(interactions=interactions))
    with pytest.raises(gemini.GeminiUnavailable, match="incomplete"):
        gemini.generate_json("hello")


@pytest.mark.parametrize("code,expected_fragment,expected_attempts", [
    (401, "authentication failed", 1),
    (403, "authentication failed", 1),
    (404, "not found", 1),
    (429, "rate limit", 2),
    (500, "500", 2),
    (502, "502", 2),
    (503, "503", 2),
    (504, "504", 2),
])
def test_interactions_errors_and_key_redaction(monkeypatch, code, expected_fragment, expected_attempts):
    secret = "AIza-SUPER-SECRET-KEY-999"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    sleeps = []
    monkeypatch.setattr(gemini.time, "sleep", lambda s: sleeps.append(s))

    for err_factory in (
        lambda: _interactions_http_error(code, f"upstream failure with {secret}"),
        lambda: _genai_http_error(code, f"upstream failure with {secret}"),
    ):
        sleeps.clear()
        interactions = _FakeInteractions(handler=lambda f=err_factory, **kw: (_ for _ in ()).throw(f()))
        monkeypatch.setattr(gemini, "_client", lambda api_key, i=interactions: _FakeClient(interactions=i))

        with pytest.raises(gemini.GeminiUnavailable) as excinfo:
            gemini.generate_json("hello")
        msg = str(excinfo.value)
        assert expected_fragment in msg.lower()
        assert secret not in msg
        assert len(interactions.calls) == expected_attempts
        assert len(sleeps) == max(0, expected_attempts - 1)


def test_timeout_and_connection_errors_bounded_retry(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    sleeps = []
    monkeypatch.setattr(gemini.time, "sleep", lambda s: sleeps.append(s))
    dummy_req = httpx.Request("POST", config.gemini_interactions_endpoint())

    for exc, pattern in (
        (_interactions_errors.APITimeoutError(dummy_req), "timed out"),
        (_interactions_errors.APIConnectionError(message="conn failed", request=dummy_req), "connection error"),
        (httpx.ReadTimeout("timed out"), "timed out"),
        (httpx.ConnectError("refused"), "connection error"),
    ):
        sleeps.clear()
        interactions = _FakeInteractions(handler=lambda e=exc, **kw: (_ for _ in ()).throw(e))
        monkeypatch.setattr(gemini, "_client", lambda api_key, i=interactions: _FakeClient(interactions=i))

        with pytest.raises(gemini.GeminiUnavailable, match=pattern):
            gemini.generate_json("hello")
        assert len(interactions.calls) == 2
        assert len(sleeps) == 1
