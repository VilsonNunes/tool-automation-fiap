"""Testes do contrato da API entre o front e o backend.

Rodar a partir de backend/:  pytest
"""

from fastapi.testclient import TestClient

import agent
from main import app

client = TestClient(app)

INTENTS = {"pedido", "politica", "cupom", "ambos", "recusa", "outros", "desconhecida"}


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_chat_campos_e_tipos():
    resp = client.post("/api/chat", json={"session_id": "teste", "message": "Olá"})
    assert resp.status_code == 200
    dados = resp.json()

    assert set(dados) == {"answer", "sources", "needs_human", "intent", "ferramentas", "etapas"}
    assert isinstance(dados["answer"], str) and dados["answer"]
    assert isinstance(dados["sources"], list)
    assert isinstance(dados["needs_human"], bool)
    assert dados["intent"] in INTENTS

    for fonte in dados["sources"]:
        assert set(fonte) == {"doc", "secao", "score"}
        assert isinstance(fonte["doc"], str)
        assert isinstance(fonte["secao"], str)
        assert isinstance(fonte["score"], (int, float))

    for chamada in dados["ferramentas"]:
        assert set(chamada) == {"nome", "argumentos", "ok", "endpoints", "regras", "erro", "ms"}
        for endpoint in chamada["endpoints"]:
            assert set(endpoint) == {"metodo", "rota", "status"}


def test_mensagem_vazia_e_rejeitada():
    resp = client.post("/api/chat", json={"session_id": "teste", "message": ""})
    assert resp.status_code == 422


def test_mensagem_acima_de_2000_caracteres_e_rejeitada():
    resp = client.post("/api/chat", json={"session_id": "teste", "message": "a" * 2001})
    assert resp.status_code == 422


def test_falha_no_agente_vira_needs_human(monkeypatch):
    def quebra(req):
        raise NotImplementedError("falha simulada")

    monkeypatch.setattr(agent, "responder", quebra)
    resp = client.post("/api/chat", json={"session_id": "teste", "message": "Olá"})
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["needs_human"] is True
    assert dados["sources"] == []
    assert dados["etapas"][0]["tipo"] == "erro"
    assert "falha simulada" in dados["etapas"][0]["detalhe"]
