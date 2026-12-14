"""Integração HTTP em loopback. As credenciais são efêmeras e os pareceres são automáticos."""
from http.server import ThreadingHTTPServer
from secrets import token_urlsafe
from threading import Thread
from uuid import uuid4

import httpx
import pytest

from agent import Agent
from lab import Lab
from server import Application, handler_for
from tools.http import QuantumAPI


@pytest.fixture
def canal(tmp_path):
    api = QuantumAPI("https://lab.invalid", "grupo-03", transport=Lab().transport(), pause=lambda _: None)
    agente = Agent(api, tmp_path)
    conector, logistica, supervisao = (token_urlsafe(32) for _ in range(3))
    app = Application(agente, conector, {
        logistica: ("qa-logistica", "logistica"),
        supervisao: ("qa-supervisao", "supervisor"),
    })
    with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(app)) as servidor:
        thread = Thread(target=servidor.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{servidor.server_port}", trust_env=False) as cliente:
                assert cliente.get("/review").status_code == 200

                def enviar(rota, dados, token=None):
                    headers = ({"X-Reviewer-Token": token} if token is not None
                               else {"X-Connector-Token": conector})
                    return cliente.post(rota, headers=headers, json=dados)
                yield enviar, agente.store, logistica, supervisao
        finally:
            servidor.shutdown()
            thread.join()
            agente.close()


@pytest.mark.parametrize("parecer,final", [("approved", "blocked"), ("rejected", "rejected")])
def test_revisores_distintos_sem_atraso(canal, parecer, final):
    enviar, store, logistica, supervisao = canal
    op = str(uuid4())
    pedido = enviar("/chat", {"request_id": op, "thread_id": "dupla",
                              "message": "Quero cupom de 10% para ORD-2026-10001."}).json()
    assert pedido["state"] == "pending" and pedido["risco"] == "critico"
    assert enviar("/review/inbox", {}, "").status_code == 403
    etapa1, etapa2 = [enviar("/review/inbox", {}, token).json()["items"][0]
                      for token in (logistica, supervisao)]
    assert etapa1["operation_id"] == etapa2["operation_id"] == op
    assert etapa1["approval_id"] != etapa2["approval_id"]

    def votar(etapa, token, voto):
        return enviar(f"/operations/{op}/decision", {
            "approval_id": etapa["approval_id"], "decision": voto, "comment": "Parecer automatizado."
        }, token)

    assert votar(etapa1, logistica, "approved").json()["state"] == "pending"
    assert votar(etapa2, logistica, "approved").status_code == 403
    resposta = votar(etapa2, supervisao, parecer).json()
    assert resposta["state"] == final and not resposta.get("coupon_code")
    with store.db() as db:
        atores = db.execute("SELECT actor FROM audit WHERE operation_id=? AND event='decision_recorded'"
                            " ORDER BY rowid", (op,)).fetchall()
        assert [row[0] for row in atores] == ["qa-logistica", "qa-supervisao"]
        assert not db.execute("SELECT 1 FROM audit WHERE operation_id=? AND event='coupon_issued'", (op,)).fetchone()
