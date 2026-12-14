"""Protocolos locais ou do laboratório. Nenhuma decisão é tomada pelo agente."""
import hashlib
import json
import sqlite3
import re
from decimal import Decimal, ROUND_HALF_UP
from contextlib import closing
from datetime import datetime, timedelta, timezone

import config
import quantum_client as api


def _remoto(pedido, envio, percentual, duplo, operacao):
    total = Decimal(str(pedido["total"]))
    if not total.is_finite() or total <= 0 or pedido.get("currency") != "BRL":
        raise ValueError("Valor não verificável")
    valor = (total * Decimal(str(percentual)) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    linhas = []
    for papel in (["Logística", "Supervisão"] if duplo else ["Logística"]):
        motivo = f"{papel} | {envio['shipment_id']} | {percentual:g}% | prazo 24 h | {operacao}"
        resposta = api._post("/approvals", {"type": "goodwill", "reference_id": pedido["id"],
                             "amount": float(valor), "requested_by": "python-grupo03", "reason": motivo},
                             chave=f"qc03-{operacao}-{len(linhas)}")
        codigo = resposta.get("approval_id", "")
        if not re.fullmatch(r"APR-\d+", codigo) or any(l[0] == codigo for l in linhas):
            raise ValueError("Protocolo inválido")
        item = api._get(f"/approvals/{codigo}")
        if not (item.get("approval_id") == codigo and item.get("type") == "goodwill"
                and item.get("reference_id") == pedido["id"] and item.get("lab_group") == config.QUANTUM_LAB_GROUP
                and item.get("reason") == motivo and Decimal(str(item["amount"])) == valor):
            raise ValueError("Protocolo divergente")
        criado = datetime.fromisoformat(item["created_at"])
        if criado.tzinfo is None:
            criado = criado.replace(tzinfo=timezone.utc)
        limite = criado + timedelta(hours=24)
        estado = {"pending": "pendente", "approved": "aprovada", "rejected": "rejeitada"}[item["status"]]
        if limite <= datetime.now(timezone.utc) and estado != "rejeitada":
            estado = "expirada"
        linhas.append((codigo, estado, limite.isoformat()))
    return linhas


def registrar(pedido, envio, percentual, duplo):
    """Um protocolo por operação e papel. Repetir não renova o prazo."""
    agora = datetime.now(timezone.utc)
    chave = json.dumps([config.QUANTUM_LAB_GROUP, pedido["id"], envio.get("shipment_id"),
                        float(percentual), pedido.get("total"), duplo], ensure_ascii=True)
    operacao = hashlib.sha256(chave.encode()).hexdigest()
    if config.REGISTRAR_LAB:
        return _resultado(_remoto(pedido, envio, percentual, duplo, operacao), duplo, "Protocolo do laboratório")
    pasta = config.CUPONS_PATH.parent
    pasta.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(pasta / "revisoes.sqlite3", timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS revisoes (
            operacao TEXT, papel TEXT, protocolo TEXT UNIQUE, pedido TEXT, envio TEXT,
            percentual REAL, estado TEXT, expira_em TEXT, PRIMARY KEY (operacao, papel))""")
        for papel in (["LOG", "SUP"] if duplo else ["LOG"]):
            db.execute("""INSERT OR IGNORE INTO revisoes VALUES (?,?,?,?,?,?,?,?)""",
                       (operacao, papel, f"LOCAL-{papel}-{operacao[:12].upper()}", pedido["id"],
                        envio.get("shipment_id"), percentual, "pendente", (agora + timedelta(hours=24)).isoformat()))
        db.execute("UPDATE revisoes SET estado='expirada' WHERE operacao=? AND estado='pendente' AND expira_em<=?",
                   (operacao, agora.isoformat()))
        linhas = db.execute("SELECT protocolo,estado,expira_em FROM revisoes WHERE operacao=? ORDER BY papel",
                            (operacao,)).fetchall()
    return _resultado(linhas, duplo, "Registro local")


def _resultado(linhas, duplo, origem):
    if len(linhas) != (2 if duplo else 1):
        raise ValueError("Protocolo incompleto")
    estados = {row[1] for row in linhas}
    if "rejeitada" in estados:
        erro, motivo = "approval_rejected", "Solicitação rejeitada."
    elif "expirada" in estados:
        erro, motivo = "approval_expired", "A revisão expirou após 24 horas."
    elif duplo:
        erro, motivo = "delay_not_confirmed", "Sem atraso confirmado. É necessária dupla revisão humana."
    elif "aprovada" in estados:
        erro, motivo = "approval_reviewed", "Parecer registrado. A retomada depende da equipe responsável."
    else:
        erro, motivo = "approval_pending", "Acima de 25% é necessária aprovação humana."
    ids = [row[0] for row in linhas]
    return {"ok": False, "requer_aprovacao": True, "approval_ids": ids, "approval_id": ids[0],
            "error_code": erro, "expires_at": min(row[2] for row in linhas), "coupon_code": None,
            "risco": "critico" if duplo else "alto", "retryable": False,
            "message": f"{motivo} Nenhum cupom emitido. {origem} {' e '.join(ids)}."}
