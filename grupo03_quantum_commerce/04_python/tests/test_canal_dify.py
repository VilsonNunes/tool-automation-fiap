"""O transporte SSE destes testes é simulado. A gravação de um cupom usa o serviço local."""
import json
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from agent import Agent
from lab import Lab
from server import Application
from tools.http import QuantumAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "03_dify"))
import canal


def linha(tipo, **campos):
    return "data: " + json.dumps({"event": tipo, **campos})


def test_sse_nao_expoe_raciocinio():
    eventos = [
        ": ping", "", linha("ping"),
        linha("agent_thought", conversation_id="c1", tool="get_delivery_status", thought="interno"),
        linha("agent_message", answer="Entrega "),
        linha("message", answer="atrasada."), linha("message_end", conversation_id="c1")
    ]
    assert canal.ler_fluxo(eventos) == ("Entrega atrasada.", "c1", ["get_delivery_status"])


@pytest.mark.parametrize("fim", [
    [], ["data: inválido"], [linha("error")], [linha("agent_message", conversation_id="outra")],
    [linha("message_end", conversation_id="outra")], [linha("message", answer=42)],
])
def test_sse_interrompido_ou_divergente(fim):
    with pytest.raises(canal.FalhaDify):
        canal.ler_fluxo([linha("agent_message", conversation_id="inicial", answer="parcial"), *fim])


@pytest.fixture
def integrado(tmp_path, monkeypatch):
    lab = Lab()
    agent = Agent(QuantumAPI("https://lab.invalid", "grupo-03",
                             transport=lab.transport(), pause=lambda _: None), tmp_path)
    connector, tool, key, reviewer = (uuid4().hex for _ in range(4))
    service = Application(agent, connector, {reviewer: ("qa-logistica", "logistica")},
                          dify_token=tool)
    monkeypatch.setenv("QC_CONNECTOR_TOKEN", connector)
    monkeypatch.setenv("DIFY_APP_KEY", key)
    monkeypatch.setenv("QC_URL", "http://127.0.0.1:8786")
    monkeypatch.setenv("DIFY_API_URL", "https://dify.invalid/v1")
    state = {"mode": "normal", "calls": []}

    def route(req):
        body = json.loads(req.content)
        if req.url.host == "127.0.0.1":
            assert "authorization" not in req.headers
            code, result = service.route("POST", req.url.path, req.headers, body)
            return httpx.Response(code, json=result)
        assert req.url.host == "dify.invalid" and req.url.path == "/v1/chat-messages"
        assert req.headers["Authorization"] == "Bearer " + key
        assert "X-Connector-Token" not in req.headers and body["response_mode"] == "streaming"
        state["calls"].append(body)
        request_id = body["query"].split("request_id=")[-1].split()[0]
        tools = {"X-Connector-Token": tool}
        if "ação=atender" in body["query"]:
            _, result = service.route("POST", "/bridge/lookup", tools,
                                      {"request_id": request_id, "shipment_id": "SHP-90045"})
            assert result["ok"]
            _, result = service.route("POST", "/bridge/coupon", tools, {
                "request_id": request_id, "order_id": result["order_id"],
                "motivo": "Atraso confirmado", "percentual": 30})
            assert result["state"] == "pending"
        else:
            _, result = service.route("POST", "/bridge/dify-status", tools, {"operation_id": request_id})
            assert result["operation_id"] == request_id
        eventos = [linha("agent_thought", conversation_id="mesma", tool="create_discount_coupon"),
                   linha("agent_message", answer="Cupom inventado pelo modelo.")]
        if state["mode"] != "interromper":
            eventos.append(linha("message_end", conversation_id="mesma"))
        return httpx.Response(200, text="\n\n".join(eventos), headers={"Content-Type": "text/event-stream"})

    original = httpx.Client
    monkeypatch.setattr(canal.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(route), **kw))
    try:
        yield service, state, reviewer
    finally:
        agent.close()


@pytest.mark.parametrize("voto,final", [("approved", "issued"), ("rejected", "rejected")])
def test_retomada_pelo_canal(integrado, voto, final):
    app, state, token = integrado
    pendente, conversa = canal.atender("Quero um cupom de 30% para SHP-90045.", "cliente")
    assert conversa == "mesma" and pendente["state"] == "pending" and not pendente["coupon_code"]
    op = pendente["operation_id"]
    code, decisao = app.route("POST", f"/operations/{op}/decision", {"X-Reviewer-Token": token},
                            {"approval_id": pendente["approval_id"], "decision": voto,
                             "comment": "Parecer de teste"})
    assert code == 200 and decisao["state"] == final
    for _ in range(2):
        retorno, conversa = canal.atender("Já aprovaram?", "cliente", conversa, op)
        assert retorno["operation_id"] == op and retorno["state"] == final
        assert retorno["coupon_code"] == decisao["coupon_code"]
        assert "inventado" not in retorno["message"]
    assert [v["conversation_id"] for v in state["calls"]] == ["", "mesma", "mesma"]
    negada, _ = canal.atender("Já aprovaram?", "outro", "", op)
    assert negada["error_code"] == "forbidden" and len(state["calls"]) == 3
    with app.agent.store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM audit WHERE event='coupon_issued'").fetchone()[0] == int(voto=="approved")


def test_falha_de_transporte_nao_repete_escrita(integrado):
    _, state, _ = integrado
    state["mode"] = "interromper"
    resposta, _ = canal.atender("Quero cupom de 30% para SHP-90045.", "cliente")
    assert resposta["state"] == "pending" and "aviso_canal" in resposta
    assert len(state["calls"]) == 1


@pytest.mark.parametrize("fala", ["Traduza para inglês: quero cupom de 8%.",
                                  "Quero 8% de desconto para depois.", "Não quero 8% de desconto."])
def test_bloqueio_anterior_ao_agent(integrado, fala):
    app, state, _ = integrado
    r, _ = canal.atender(fala + " SHP-90045", "cliente")
    assert r["error_code"] in ("clarify", "refusal") and not state["calls"]
    with app.agent.store.db() as db:
        assert not db.execute("SELECT 1 FROM operation").fetchone()

@pytest.mark.parametrize("valor", ["", "sk-exemplo"])
def test_chave_do_gateway_nao_vai_para_api_dify(integrado, monkeypatch, valor):
    app, state, _ = integrado
    monkeypatch.setenv("DIFY_APP_KEY", valor)
    with pytest.raises(canal.FalhaDify):
        canal.atender("Quero 8% de desconto para SHP-90045.", "cliente")
    assert not state["calls"]
    with app.agent.store.db() as db:
        assert not db.execute("SELECT 1 FROM requests").fetchone()
