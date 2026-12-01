"""22 parçası: sohbette ölçüm analizi, ilaç kaynağı filtresi ve düşünce süreci toggle'ı."""

import json
import uuid

from services import rag


def test_metric_query_detection():
    from routes.chat import _is_metric_query

    assert _is_metric_query("Tansiyon verilerimi analiz et")
    assert _is_metric_query("son ölçümlerimin trendi nasıl?")
    assert not _is_metric_query("Hemoglobin nedir?")


def test_drug_sources_only_when_drug_is_named():
    from routes.chat import _filter_sources

    sources = [
        {"source": "prospektus:majezik-100-mg-15-film-tablet", "score": 0.4, "content": "a"},
        {"source": "prospektus:majezik-100-mg-15-film-tablet", "score": 0.39, "content": "b"},
        {"source": "prospektus:majezik-100-mg-15-film-tablet", "score": 0.38, "content": "c"},
        {"source": "notlarim", "score": 0.3, "content": "d"},
    ]
    blood_pressure = _filter_sources(sources, "Tansiyon verilerimi analiz et")
    assert [item["source"] for item in blood_pressure] == ["notlarim"]

    named = _filter_sources(sources, "Majezik kullanımı nedir?")
    drug_chunks = [item for item in named if item["source"].startswith("prospektus:")]
    assert len(drug_chunks) == 2  # kaynak başına en fazla 2 parça
    assert any(item["source"] == "notlarim" for item in named)


def test_thinking_is_hidden_by_default_and_parsed_when_enabled(monkeypatch):
    from routes.chat import _call_llm_parts

    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size):
            return json.dumps({"choices": [{"message": {
                "role": "assistant",
                "content": "<think>Adım adım düşündüm</think>Son değerler normal aralıkta görünüyor.",
            }}]}).encode()

    def fake_open(request, timeout):
        captured["payload"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr("routes.chat.urlopen", fake_open)
    base = {
        "provider": "custom", "model": "gemma-4", "api_key": "x",
        "base_url": "http://localhost/v1/chat/completions",
        "max_tokens": 256, "timeout": 180,
    }
    messages = [{"role": "user", "content": "Merhaba"}]

    answer, thinking = _call_llm_parts(messages, {**base, "thinking": False})
    assert answer == "Son değerler normal aralıkta görünüyor."
    assert thinking == ""
    assert captured["payload"]["chat_template_kwargs"]["enable_thinking"] is False

    answer, thinking = _call_llm_parts(messages, {**base, "thinking": True})
    assert answer == "Son değerler normal aralıkta görünüyor."
    assert thinking == "Adım adım düşündüm"
    assert "reasoning_effort" not in captured["payload"]
    assert "chat_template_kwargs" not in captured["payload"]


def test_user_profile_exposes_thinking_permission(client, patient_headers, cfg):
    old = cfg.get("llm_thinking")
    try:
        cfg.set("llm_thinking", "false")
        body = client.get("/api/user/me", headers=patient_headers).json()
        assert body["thinking_allowed"] is False
        cfg.set("llm_thinking", "true")
        body = client.get("/api/user/me", headers=patient_headers).json()
        assert body["thinking_allowed"] is True
    finally:
        cfg.set("llm_thinking", old or "false")


def test_blood_pressure_question_uses_metrics_not_drug_sources(
    client, patient_headers, patient, admin_headers, fake_llm, cfg
):
    drug_source = "prospektus:qa-tansiyon-" + uuid.uuid4().hex[:6]
    try:
        assert client.post("/admin/api/rag/ingest", headers=admin_headers, json={
            "source": drug_source,
            "text": "Tansiyon ve kan basıncı ile ilgili ilaç prospektüsü metni. " * 5,
        }).status_code == 200
        for value, name in ((128, "sistolik"), (82, "diyastolik")):
            created = client.post("/api/user/metrics", headers=patient_headers, json={
                "name": name, "value": value,
            })
            assert created.status_code == 201, created.text

        response = client.post("/api/chat", headers=patient_headers, json={
            "message": "Tansiyon verilerimi analiz et",
        })
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert all(not item["source"].startswith("prospektus:") for item in data["sources"])
        system = fake_llm["handler"].last["messages"][0]["content"]
        assert "KULLANICININ ÖLÇÜMLERİ" in system
        assert "128" in system and "82" in system
        assert data["thinking"] == ""
    finally:
        conn = cfg.connect_db()
        try:
            rag.delete_source(conn, drug_source, None)
            conn.commit()
        finally:
            conn.close()
