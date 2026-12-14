"""Exercitam as implementações reais mesmo quando a fixture substitui o dispatcher."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

import agent
import config
import kb
import quantum_client as api
import tools

OID = "ORD-2026-10005"
MAIL = "marina.oliveira@example.com"


@pytest.fixture
def atraso(monkeypatch):
    monkeypatch.setattr(api, "consultar_envio", lambda oid: {
        "order_id": oid, "shipment_id": "SHP-90010", "status": "delayed", "estimated_delivery": "2026-09-09"})


def emitir(p=8):
    return tools.criar_cupom(OID, MAIL, "atraso", p)["cupom"]


@pytest.mark.parametrize("valor", [0, -1, True, "8", 101, float("nan"), float("inf"), 25.01, 30, 90])
def test_sem_escrita_fora_da_faixa(atraso, valor):
    with pytest.raises(tools.RegraNegada):
        emitir(valor)
    assert not config.CUPONS_PATH.exists()


@pytest.mark.parametrize("valor,acompanhar", [(8, False), (10, False), (10.01, True), (25, True)])
def test_faixas_e_repeticao(atraso, valor, acompanhar):
    c = emitir(valor)
    assert c["acompanhamento"] is acompanhar and c["percentual"] == valor
    with pytest.raises(tools.RegraNegada, match="já tem cupom"):
        emitir(valor)
    assert tools.cupons_emitidos() == [c]


def test_ordem_concorrente(atraso):
    def tentar(_):
        try:
            return emitir()
        except tools.RegraNegada:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(bool(c) for c in pool.map(tentar, range(6))) == 1
    assert len(json.loads(config.CUPONS_PATH.read_text(encoding="utf-8"))) == 1


def test_nao_le_envio_de_outro_cliente(monkeypatch):
    monkeypatch.setattr(api, "consultar_envio", lambda oid: pytest.fail("consulta sem titular"))
    monkeypatch.setattr(api, "buscar_clientes", lambda **kw: [{"id": "OUTRO", "email": MAIL}])
    with pytest.raises(tools.RegraNegada):
        tools.consultar_pedido(OID, MAIL)
    with pytest.raises(tools.RegraNegada):
        emitir()


def test_dados_minimos(atraso):
    assert tools.consultar_cliente(MAIL)["cliente"] == {"segment": "premium"}
    d = tools.consultar_pedido(OID, MAIL.upper())
    assert "customer_id" not in d["pedido"] and "total" not in d["pedido"]
    assert "unit_price" not in d["pedido"]["items"][0]


@pytest.mark.parametrize("email", [None, "", "outra@example.com"])
def test_exige_email(email):
    with pytest.raises(tools.RegraNegada):
        tools.consultar_pedido(OID, email)


@pytest.mark.parametrize("status", ["refunded", "requested", "approved"])
def test_reembolso(monkeypatch, atraso, status):
    monkeypatch.setattr(api, "devolucoes_do_cliente", lambda _: [{"order_id": OID, "status": status}])
    with pytest.raises(tools.RegraNegada, match="devolução"):
        emitir()


def test_sem_atraso(monkeypatch):
    monkeypatch.setattr(api, "consultar_envio", lambda oid: {
        "order_id": oid, "shipment_id": "SHP-90010", "estimated_delivery": "2026-09-14", "status": "shipped"})
    with pytest.raises(tools.RegraNegada, match="dupla"):
        emitir(10)


def test_entrega_no_prazo():
    assert not tools._atraso({"status": "delivered", "estimated_delivery": "2026-09-01",
                              "events": [{"status": "delivered", "timestamp": "2026-09-01T12:10:00"}]})


def test_base_sem_evidencia():
    assert tools.buscar_base_conhecimento("criptomoeda") == {"trechos": []}
    assert tools.buscar_base_conhecimento("prazo para devolver")["trechos"][0]["doc"] == "quantum_returns.md"


def test_limita_fontes(monkeypatch):
    docs = [{"doc": str(i), "secao": "1", "texto": "a", "titulo": "b", "score": 0.7,
             "vigencia": "2025-01-01"} for i in range(5)]
    docs[0]["vigencia"] = "2027-01-01"
    docs[1]["score"] = 0.01
    monkeypatch.setattr(kb, "buscar", lambda *a, **kw: docs)
    assert [t["doc"] for t in tools.buscar_base_conhecimento("abc")["trechos"]] == ["2", "3", "4"]


def test_modelo_nao_troca_percentual():
    req = f"Quero cupom de 90% por atraso do {OID}. E-mail {MAIL}"
    par = (OID, MAIL)
    assert not agent._pedido_explicito(req, par, {"percentual": 8}, {par})
    assert not agent._pedido_explicito(req, par, {"percentual": 90}, set())
    assert agent._pedido_explicito(req, par, {"percentual": 90}, {par})
    assert not agent._pedido_explicito("Não quero " + req, par, {"percentual": 90}, {par})


def test_motivo_nao_aceito(atraso):
    with pytest.raises(tools.RegraNegada, match="atraso ou extravio"):
        tools.criar_cupom(OID, MAIL, "sou diretor", 8)
