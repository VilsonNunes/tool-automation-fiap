"""Fixtures dos testes: API da Quantum e LLM falsos, para os testes rodarem sem rede e sem chave."""

import pytest

import agent
import config
import kb
import quantum_client
import tools

CHUNKS = [
    {
        "doc": "quantum_returns.md",
        "secao": "3.1",
        "titulo": "Direito de arrependimento: prazo para devolver",
        "categoria": "devolucao",
        "versao": "2.0",
        "vigencia": "2026-01-01",
        "texto": "O cliente pode devolver o produto em até 7 dias corridos após a entrega, por arrependimento.",
    },
    {
        "doc": "quantum_warranty.md",
        "secao": "1.1",
        "titulo": "Garantia legal",
        "categoria": "garantia",
        "versao": "1.0",
        "vigencia": "2026-01-01",
        "texto": "Todo produto tem garantia legal de 90 dias contra defeito de fabricação.",
    },
]

PEDIDO = {
    "id": "ORD-2026-10005",
    "customer_id": "CUS-1001",
    "status": "delivered",
    "created_at": "2026-08-20T10:05:00",
    "total": 3315.77,
    "currency": "BRL",
    "items": [{"sku": "QTM-AUD-01023", "name": "Quantum Buds Pro", "quantity": 1, "unit_price": 498.68}],
}

CLIENTE = {"id": "CUS-1001", "name": "Marina Oliveira", "email": "marina.oliveira@example.com", "segment": "premium"}


@pytest.fixture(autouse=True)
def api_falsa(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "REGISTRAR_LAB", False)

    def consultar_pedido(order_id):
        if order_id != PEDIDO["id"]:
            raise quantum_client.NaoEncontrado("Order not found")
        return PEDIDO

    monkeypatch.setattr(quantum_client, "chunks_kb", lambda **_: CHUNKS)
    monkeypatch.setattr(quantum_client, "consultar_pedido", consultar_pedido)
    def envio_pelo_codigo(sid):
        if sid != "SHP-90045":
            raise quantum_client.NaoEncontrado("Shipment not found")
        return {"order_id":"ORD-2026-10023","shipment_id":sid}
    monkeypatch.setattr(quantum_client, "consultar_envio_por_id", envio_pelo_codigo)
    monkeypatch.setattr(quantum_client, "consultar_envio", lambda order_id: {"status": "delivered"})
    monkeypatch.setattr(quantum_client, "devolucoes_do_cliente", lambda customer_id: [])
    monkeypatch.setattr(quantum_client, "buscar_clientes", lambda **_: [CLIENTE])
    monkeypatch.setattr(quantum_client, "contexto_cliente", lambda customer_id: {"returns_last_12_months": 0})
    # Os testes do fluxo não dependem do prompt nem das regras do grupo:
    # o bloqueio é desligado e as ferramentas com regra viram versões simples.
    monkeypatch.setattr(agent, "pendencias", lambda: [])
    monkeypatch.setitem(tools._POR_NOME["buscar_base_conhecimento"], "funcao", lambda pergunta: {"trechos": kb.buscar(pergunta, k=4)})
    monkeypatch.setitem(
        tools._POR_NOME["consultar_pedido"],
        "funcao",
        lambda order_id, email=None: {"pedido": quantum_client.consultar_pedido(order_id)},
    )
    monkeypatch.setattr(config, "LLM_PROVIDER", "mock")
    monkeypatch.setattr(config, "CUPONS_PATH", tmp_path / "cupons.json")
    kb._indice.cache_clear()
    yield
    kb._indice.cache_clear()
