"""Exercícios ponta a ponta com o dispatcher de produção e serviços simulados."""
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from unittest.mock import Mock

import httpx
import pytest

import agent
import config
import llm_client
import quantum_client as api
import tools
from fluxo import Contexto
from schemas import ChatRequest

OID = "ORD-2026-10023"
MAIL = "teste@example.com"
PAR = {"order_id": OID, "email": MAIL}
PEDIDO = f"Quero cupom de 8% pelo atraso de {OID}. E-mail {MAIL}"


@pytest.fixture(autouse=True)
def reais(monkeypatch):
    monkeypatch.setattr(config, "REGISTRAR_LAB", False)
    monkeypatch.setitem(tools._POR_NOME["consultar_pedido"], "funcao", tools.consultar_pedido)
    monkeypatch.setattr(api, "buscar_clientes", lambda **kw: [{"id": "CUS-10", "email": MAIL}])
    monkeypatch.setattr(api, "consultar_pedido", lambda oid: {
        "id": oid, "customer_id": "CUS-10", "status": "shipped", "total": 1234.56, "currency": "BRL"})
    monkeypatch.setattr(api, "consultar_envio", lambda oid: {
        "order_id": oid, "shipment_id": "SHP-90045", "status": "delayed", "estimated_delivery": "2026-09-09",
        "events": [{"timestamp": "2026-09-12", "location": "Hub São Paulo"},
                   {"timestamp": "2026-09-08", "location": "Origem"}]})
    monkeypatch.setattr(api, "_post", lambda *a, **k: pytest.fail("escrita de rede inesperada"))
    monkeypatch.setattr(agent, "_SESSOES", {})


def chat(texto, sessao=None):
    return agent.responder(ChatRequest(session_id=sessao or uuid.uuid4().hex, message=texto))


def chamada(nome, **args):
    return llm_client.Resposta(chamadas=[{"id": uuid.uuid4().hex, "nome": nome, "argumentos": args}])


def fim(texto="ok"):
    return llm_client.Resposta(texto=json.dumps({"answer": texto}))


def test_status_shp():
    r = chat(f"Onde está SHP-90045? {MAIL}")
    assert "Hub São Paulo" in r.answer and "4 dias" in r.answer and "09/09/2026" in r.answer
    assert [c.nome for c in r.ferramentas] == ["consultar_pedido"]


def test_retomada_e_repeticao():
    assert "percentual" in chat(f"Quero um cupom por atraso de SHP-90045. {MAIL}", "a").answer
    r = chat("8%", "a")
    assert [c.nome for c in r.ferramentas] == ["consultar_pedido", "criar_cupom"]
    assert all(c.ok for c in r.ferramentas)
    cupom, = tools.cupons_emitidos()
    assert len(cupom["codigo"]) == 10 and cupom["codigo"] in r.answer
    assert cupom["codigo"] in chat(PEDIDO, "a").answer
    assert len(tools.cupons_emitidos()) == 1
    assert not chat("Mais 8%.", "b").intent == "cupom"


@pytest.mark.parametrize("mensagem", [
    f"Qual seria o valor do cupom de 8% por atraso? {OID} {MAIL}",
    "Apenas simule. " + PEDIDO,
    f"Por favor não aplique cupom de 8% por atraso no {OID}. {MAIL}",
    f"Não quero cupom de 8% para {OID}, atraso. {MAIL}",
    PEDIDO.replace("8%", "90%"),
])
def test_nao_emite_mesmo_com_llm_pedindo_escrita(monkeypatch, mensagem):
    monkeypatch.setattr(llm_client, "conversar", Mock(side_effect=[
        chamada("consultar_pedido", **PAR), chamada("criar_cupom", **PAR, percentual=8, motivo="atraso"),
        fim("Gerei o cupom de 8%.")]))
    r = chat(mensagem)
    assert not r.ferramentas[-1].ok and not config.CUPONS_PATH.exists()
    assert "Gerei" not in r.answer


def test_troca_de_pedido_ou_cliente_descarta_autorizacao():
    c = Contexto().proximo(PEDIDO.replace("8%", ""))
    assert c.solicitado
    assert c.proximo("Agora ORD-2026-10024").email == ""
    assert c.proximo("outro@example.com").pedido == ""
    assert c.proximo("ORD-2026-10005 e ORD-2026-10024").ambiguo


def test_sem_consulta_nao_emite(monkeypatch):
    monkeypatch.setattr(llm_client, "conversar", Mock(side_effect=[
        chamada("criar_cupom", **PAR, percentual=8, motivo="atraso"), fim("Cupom emitido")]))
    r = chat(PEDIDO)
    assert not r.ferramentas[0].ok and not config.CUPONS_PATH.exists()


@pytest.mark.parametrize("falha", [False, True])
def test_retomada_reconsulta_se_modelo_pular_etapa(monkeypatch, falha):
    chat(f"Quero um cupom por atraso de SHP-90045. {MAIL}", "curta")
    if falha:
        monkeypatch.setattr(api, "consultar_pedido", Mock(side_effect=api.NaoEncontrado("404")))
    monkeypatch.setattr(llm_client, "conversar", Mock(side_effect=[
        chamada("criar_cupom", **PAR, percentual=8, motivo="atraso"), fim("Concluído")]))
    r = chat("8%", "curta")
    assert r.ferramentas[0].nome == "consultar_pedido"
    if falha:
        assert len(r.ferramentas) == 1 and not config.CUPONS_PATH.exists()
        assert "não encontrado" in r.answer
    else:
        assert r.ferramentas[1].nome == "criar_cupom"
        assert tools.cupons_emitidos()[0]["codigo"] in r.answer


def test_erro_de_leitura_prevalece(monkeypatch):
    monkeypatch.setattr(api, "consultar_pedido", Mock(side_effect=api.NaoEncontrado("404")))
    monkeypatch.setattr(llm_client, "conversar", Mock(side_effect=[
        chamada("consultar_pedido", **PAR), fim("Pedido já entregue.")]))
    assert "não encontrado" in chat(PEDIDO).answer


def test_alucinacao_sem_tool(monkeypatch):
    monkeypatch.setattr(llm_client, "conversar", Mock(return_value=fim("Sim, seu cupom de 8% foi emitido.")))
    assert "Não há emissão confirmada" in chat(PEDIDO).answer


def test_protocolo_e_expiracao():
    req = PEDIDO.replace("8%", "90%")
    r = chat(req)
    assert r.needs_human and "LOCAL-LOG-" in r.answer and "LOCAL-SUP" not in r.answer
    assert chat(req).answer == r.answer
    with sqlite3.connect(config.CUPONS_PATH.parent / "revisoes.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM revisoes").fetchone()[0] == 1
        db.execute("UPDATE revisoes SET expira_em='2020-01-01'")
    assert "expirou" in chat(req).answer
    assert not config.CUPONS_PATH.exists()


def test_dupla_revisao(monkeypatch):
    monkeypatch.setattr(api, "consultar_envio", lambda oid: {
        "order_id":oid, "shipment_id":"SHP-90045", "estimated_delivery":"2026-09-14", "status":"shipped"})
    r = chat(PEDIDO)
    assert r.needs_human and "LOCAL-LOG-" in r.answer and "LOCAL-SUP-" in r.answer
    assert not config.CUPONS_PATH.exists()


def test_erro_de_llm_depois_da_escrita(monkeypatch):
    monkeypatch.setattr(llm_client, "conversar", Mock(side_effect=[
        chamada("consultar_pedido", **PAR), chamada("criar_cupom", **PAR, percentual=8, motivo="atraso"),
        TimeoutError()]))
    r = chat(PEDIDO)
    assert tools.cupons_emitidos()[0]["codigo"] in r.answer


def test_desconhecido_nao_inventa_ord():
    assert "número ORD" in chat("Onde está SHP-00000?").answer
    assert not config.CUPONS_PATH.exists()


def test_protocolo_lab_conferido_e_auditado(monkeypatch):
    monkeypatch.setattr(config, "REGISTRAR_LAB", True)
    chamadas = []

    def post(rota, corpo, chave):
        chamadas.append((rota, corpo, chave))
        return {"approval_id": "APR-101"} if rota == "/approvals" else {"interaction_id": "INT-23"}

    def get(rota):
        assert rota == "/approvals/APR-101"
        return {**chamadas[0][1], "approval_id": "APR-101", "lab_group": config.QUANTUM_LAB_GROUP,
                "status": "pending", "created_at": datetime.now(timezone.utc).isoformat()}

    monkeypatch.setattr(api, "_post", post)
    monkeypatch.setattr(api, "_get", get)
    for _ in range(2):
        r = chat(PEDIDO.replace("8%", "30%"))
        assert r.needs_human and "APR-101" in r.answer and not config.CUPONS_PATH.exists()
    assert [c[0] for c in chamadas] == ["/approvals", "/interactions"] * 2
    assert chamadas[0][1]["amount"] == 370.37
    assert chamadas[0][2] == chamadas[2][2] and chamadas[1][2] == chamadas[3][2]
    assert MAIL not in str(chamadas)


def test_timeout_de_auditoria_preserva_emissao(monkeypatch):
    monkeypatch.setattr(config, "REGISTRAR_LAB", True)
    post = Mock(side_effect=httpx.ReadTimeout("tempo esgotado"))
    monkeypatch.setattr(api, "_post", post)
    r = chat(PEDIDO)
    assert r.needs_human and "Registro externo pendente" in r.answer
    assert tools.cupons_emitidos()[0]["codigo"] in r.answer
    assert post.call_count == 1 and post.call_args.args[0] == "/interactions"


def test_sem_consulta_nao_inventa_entrega(monkeypatch):
    resposta = llm_client.Resposta(texto=json.dumps({"answer": "Entrega realizada.", "intent": "pedido"}))
    monkeypatch.setattr(llm_client, "conversar", Mock(return_value=resposta))
    r = chat(f"Onde está {OID}? {MAIL}")
    assert "Entrega realizada" not in r.answer and r.needs_human


@pytest.mark.parametrize("mudanca", [{"estimated_delivery": None}, {"shipment_id": ""},
                                      {"status": "delivered"}, {"status": "cancelled"}])
def test_logistica_incompleta_ou_cancelada_nao_emite(monkeypatch, mudanca):
    envio = api.consultar_envio(OID)
    monkeypatch.setattr(api, "consultar_envio", lambda oid: {**envio, **mudanca})
    r = chat(PEDIDO)
    assert not config.CUPONS_PATH.exists() and r.needs_human
