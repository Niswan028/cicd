"""Tests for explicit runtime modes (offline Ollama vs hosted Groq), offline Groq hard-block,
fallback labels, secret safety, hosted RBAC/filesystem blocks, and isolated visitor sessions."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import agent, config as app_config
from backend.main import app


def test_offline_mode_hard_blocks_groq_even_with_key_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_config, "RUNTIME_MODE", "offline")
    monkeypatch.setattr(app_config, "GROQ_API_KEY", "gsk_SHOULD_NEVER_BE_CALLED")

    called = {"groq": False}

    def _boom(*args, **kwargs):
        called["groq"] = True
        raise AssertionError("Groq HTTP endpoint must NEVER be called in offline mode!")

    monkeypatch.setattr(agent.httpx, "post", _boom)
    proposal, err = agent._propose_tool_with_groq("Was payment after call?", [])
    assert proposal is None
    assert err == "groq-blocked-offline-mode"
    assert called["groq"] is False


def test_hosted_groq_success_and_error_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_config, "RUNTIME_MODE", "hosted")
    monkeypatch.setattr(app_config, "GROQ_API_KEY", "gsk_FAKE_TEST_SECRET_VALUE")
    monkeypatch.setattr(app_config, "GROQ_MODEL", "openai/gpt-oss-20b")

    # 1. Valid Groq allowlisted JSON response
    class _OkResp:
        status_code = 200
        def json(self):
            return {"choices": [{"message": {"content": '{"action":"get_findings_and_conflicts","args":{},"why":"timing check"}'}}]}

    def _success(*args, **kwargs):
        payload = kwargs["json"]
        assert payload["model"] == "openai/gpt-oss-20b"
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["reasoning_format"] == "hidden"
        assert payload["reasoning_effort"] == "low"
        assert payload["max_completion_tokens"] == 512
        return _OkResp()

    monkeypatch.setattr(agent.httpx, "post", _success)
    prop, err = agent._propose_tool_with_groq("Was payment after call?", [])
    assert err is None and prop is not None and prop.action == "get_findings_and_conflicts"

    # 2. HTTP 429 rate-limited -> clean fallback reason, secret NEVER leaked
    class _RateResp:
        status_code = 429
    monkeypatch.setattr(agent.httpx, "post", lambda *a, **kw: _RateResp())
    prop, err = agent._propose_tool_with_groq("Was payment after call?", [])
    assert prop is None and err == "groq-rate-limited"

    # 3. Timeout -> clean fallback reason
    def _timeout(*a, **kw):
        raise httpx.TimeoutException("timed out")
    monkeypatch.setattr(agent.httpx, "post", _timeout)
    prop, err = agent._propose_tool_with_groq("Was payment after call?", [])
    assert prop is None and err == "groq-timeout"

    # 4. Missing key -> clean fallback reason
    monkeypatch.setattr(app_config, "GROQ_API_KEY", "")
    prop, err = agent._propose_tool_with_groq("Was payment after call?", [])
    assert prop is None and err == "groq-key-missing"


def test_hosted_health_hides_key_and_blocks_admin_and_local_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_config, "RUNTIME_MODE", "hosted")
    monkeypatch.setattr(app_config, "GROQ_API_KEY", "gsk_TOP_SECRET_DO_NOT_EXPOSE")
    monkeypatch.setattr(app_config, "DEMO_MODE", True)

    with TestClient(app) as client:
        h = client.get("/api/health").json()
        assert h["runtime_mode"] == "hosted"
        assert h["chat_provider"] == "groq"
        assert h["groq_configured"] is True
        assert "gsk_TOP_SECRET" not in str(h)

        # Start two isolated anonymous hosted demo sessions
        s1 = client.post("/api/hosted/session").json()
        s2 = client.post("/api/hosted/session").json()
        h1 = {"Authorization": f"Bearer {s1['access_token']}"}
        h2 = {"Authorization": f"Bearer {s2['access_token']}"}

        # Admin endpoints blocked (403) in hosted mode
        assert client.get("/api/admin/audit-log", headers=h1).status_code == 403

        # Each visitor sees ONLY their own 2 clean synthetic cases (no REAL-TEST-999, no filesystem paths!)
        c1 = client.get("/api/cases", headers=h1).json()
        c2 = client.get("/api/cases", headers=h2).json()
        assert len(c1) == 2 and len(c2) == 2
        assert all("REAL-TEST" not in x["crime_number"] for x in c1)
        assert all("evidence_folder" not in x and "output_folder" not in x for x in c1)

        a1 = next(x for x in c1 if x["display_ref"] == "SYN-2026-001")
        a2 = next(x for x in c2 if x["display_ref"] == "SYN-2026-001")
        assert a1["id"] != a2["id"]

        # Local server folder browsing blocked (403) in hosted mode
        assert client.post(f"/api/cases/{a1['id']}/assign-folder", json={"evidence_folder": "C:\\Windows"}, headers=h1).status_code == 403

        # Cross-session access strictly blocked (403)!
        assert client.get(f"/api/cases/{a2['id']}", headers=h1).status_code == 403
        assert client.get(f"/api/cases/{a2['id']}/files", headers=h1).status_code == 403
        assert client.post(f"/api/cases/{a2['id']}/demo/reset", headers=h1).status_code == 403

        # Mutate session 1 (import 10:01 variant + chat) -> session 2 stays untouched baseline!
        client.post(f"/api/cases/{a1['id']}/demo/import-bank-variant", json={"preset": "CONFLICT"}, headers=h1)
        client.post(f"/api/cases/{a1['id']}/chat", json={"message": "Was the payment after the call?", "use_llm": False}, headers=h1)
        f1 = client.get(f"/api/cases/{a1['id']}/findings", headers=h1).json()["findings"][0]
        f2 = client.get(f"/api/cases/{a2['id']}/findings", headers=h2).json()["findings"][0]
        assert f1["status_meta"]["status_label"] == "Order disputed"
        assert f2["status_meta"]["status_label"] == "Payment recorded after call"
        assert len(client.get(f"/api/cases/{a2['id']}/chat", headers=h2).json()["messages"]) == 0
