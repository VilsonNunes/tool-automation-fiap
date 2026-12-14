"""Cenários de logística e de aprovação do projeto integrador, sem rede."""
import sqlite3
from datetime import datetime, timezone
from unittest.mock import Mock

import httpx
import pytest

import config
import quantum_client as api
import revisao


def resposta(status):
    return httpx.Response(status, json={"detail": "Shipment not found"} if status == 404 else {"ok": status == 200},
                          request=httpx.Request("GET", config.QUANTUM_API_URL + "/shipments/SHP-00000"))


@pytest.mark.parametrize("falha", ["timeout", 500, 503])
def test_limite_de_tentativas(monkeypatch, falha):
    get = Mock(side_effect=[httpx.ReadTimeout("timeout") if falha=="timeout" else resposta(falha) for _ in range(3)])
    esperar = Mock()
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(api.time, "sleep", esperar)
    with pytest.raises(httpx.HTTPError):
        api._get("/shipments/SHP-00000")
    assert get.call_count == 3
    assert [c.args[0] for c in esperar.call_args_list] == [1, 2]
    assert all(c.kwargs["timeout"] == 5 for c in get.call_args_list)
    assert not config.CUPONS_PATH.exists()


def test_404_so_consulta_uma_vez(monkeypatch):
    get = Mock(return_value=resposta(404))
    monkeypatch.setattr(httpx, "get", get)
    with pytest.raises(api.NaoEncontrado):
        api._get("/shipments/SHP-00000")
    assert get.call_count == 1


def test_consulta_se_recupera(monkeypatch):
    get = Mock(side_effect=[resposta(503), resposta(200)])
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(api.time, "sleep", Mock())
    assert api._get("/shipments/SHP-90045")["ok"]
    assert get.call_count == 2


def test_prazo_unico_sem_renovar():
    pedido = {"id": "ORD-2026-10001", "total": 7899.8, "currency": "BRL"}
    envio = {"shipment_id": "SHP-87421"}
    antes = datetime.now(timezone.utc)
    primeira = revisao.registrar(pedido, envio, 10, True)
    prazo = datetime.fromisoformat(primeira["expires_at"])
    assert 86399 <= (prazo - antes).total_seconds() <= 86401
    assert len(set(primeira["approval_ids"])) == 2
    assert revisao.registrar(pedido, envio, 10, True) == primeira
    with sqlite3.connect(config.CUPONS_PATH.parent / "revisoes.sqlite3") as db:
        db.execute("UPDATE revisoes SET expira_em='2000-01-01'")
    assert revisao.registrar(pedido, envio, 10, True)["error_code"] == "approval_expired"
    assert not config.CUPONS_PATH.exists()
