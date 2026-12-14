"""Ferramentas do Grupo 03. O modelo solicita, o código valida e decide.

Teste no terminal (sem LLM):
    python tools.py buscar_base_conhecimento '{"pergunta": "Qual o prazo de devolução?"}'
"""

import json
import hashlib
import math
import re
import secrets
import sys
import sqlite3
from decimal import InvalidOperation
from datetime import date, timedelta
from threading import Lock

import httpx

import config
import revisao
from fluxo import resolver_ordem
import kb
import quantum_client
from rastreio import checar

REFERENCIA = date(2026, 9, 13)
_GRAVACAO = Lock()


class RegraNegada(Exception):
    """Recusa segura para o atendimento."""


class RevisaoNecessaria(RegraNegada):
    def __init__(self, dados):
        self.dados = dados
        super().__init__(dados["message"])


def buscar_base_conhecimento(pergunta: str) -> dict:
    checar(isinstance(pergunta, str) and bool(pergunta.strip()), "Informe a dúvida.", "consulta válida")
    vistos = {}
    for t in kb.buscar(pergunta, k=8):
        if not t.get("texto") or not t.get("vigencia") or t["vigencia"][:10] > REFERENCIA.isoformat():
            continue
        chave = t["doc"], t["secao"]
        if chave not in vistos or t["vigencia"] > vistos[chave]["vigencia"]:
            vistos[chave] = t
    aceitos = sorted((t for t in vistos.values() if t["score"] >= config.KB_SCORE_MINIMO),
                     key=lambda t: t["score"], reverse=True)[:3]
    return {"trechos": [{k: t[k] for k in ("doc", "secao", "titulo", "texto", "score")} for t in aceitos]}


def consultar_politicas(categoria: str) -> dict:
    checar(categoria in {"cancellation", "fraud", "price_match", "refund", "returns", "shipping", "warranty"},
           "Categoria inválida.", "categoria conhecida")
    return {"politicas": quantum_client.listar_politicas(categoria=categoria, pais="BR")}


def _cliente_por_email(email: str) -> dict:
    email = (email or "").strip().casefold()
    checar(bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)), "Informe o e-mail da compra.", "e-mail informado")
    encontrados = [c for c in quantum_client.buscar_clientes(email=email)
                   if c.get("email", "").strip().casefold() == email and c.get("id")]
    checar(len(encontrados) == 1, "Não foi possível confirmar os dados da compra.", "cadastro exato e único")
    return encontrados[0]


def consultar_cliente(email: str) -> dict:
    c = _cliente_por_email(email)
    return {"cliente": {k: c[k] for k in ("segment", "loyalty_tier") if k in c}}


def _do_comprador(order_id, email):
    oid = order_id.strip().upper()
    checar(bool(re.fullmatch(r"ORD-\d{4}-\d{5}", oid)), "Confira o número do pedido.", "formato do pedido")
    cliente = _cliente_por_email(email)
    pedido = quantum_client.consultar_pedido(oid)
    checar(pedido.get("id") == oid and pedido.get("customer_id") == cliente["id"],
           "Não foi possível confirmar os dados da compra.", "titular do pedido")
    return pedido


def _devolucoes(pedido):
    dados = quantum_client.devolucoes_do_cliente(pedido["customer_id"])
    checar(isinstance(dados, list) and all(d.get("order_id") and d.get("status") for d in dados),
           "Histórico incompleto. Solicite revisão humana.", "histórico verificável")
    return [d for d in dados if d["order_id"] == pedido["id"]]


def _envio(pedido):
    try:
        e = quantum_client.consultar_envio(pedido["id"])
    except quantum_client.NaoEncontrado:
        return None
    checar(e.get("order_id") == pedido["id"], "Envio divergente. Solicite revisão humana.", "vínculo do envio")
    return e


def consultar_pedido(order_id: str, email: str | None = None) -> dict:
    codigo = order_id.strip().upper()
    ordem = resolver_ordem(codigo)
    if not ordem:
        raise quantum_client.NaoEncontrado("Envio não localizado")
    p = _do_comprador(ordem, email)
    e = _envio(p)
    if codigo.startswith("SHP-"):
        checar(e and e.get("shipment_id") == codigo, "Confira o número do envio.", "envio confirmado")
    return {
        "pedido": {"id": p["id"], "status": p["status"], "items": [
            {k: i[k] for k in ("name", "quantity") if k in i} for i in p.get("items", [])]},
        "envio": evidencia(e) if e else None,
        "devolucoes": [{"status": d["status"]} for d in _devolucoes(p)],
    }


def consultar_reembolso(refund_id: str, email: str) -> dict:
    rid = refund_id.strip().upper()
    checar(bool(re.fullmatch(r"(?:REF|RFD|RFN)-\d+", rid)), "Confira o número do reembolso.", "formato do reembolso")
    r = quantum_client.consultar_reembolso(rid)
    _do_comprador(r["order_id"], email)
    return {"reembolso": {"status": r["status"]}}


def cupons_emitidos(order_id: str | None = None) -> list[dict]:
    return [{k: v for k, v in c.items() if k != "customer_id"} for c in _registros()
            if order_id is None or c["order_id"] == order_id]


def _registros() -> list[dict]:
    if not config.CUPONS_PATH.exists():
        return []
    dados = json.loads(config.CUPONS_PATH.read_text(encoding="utf-8"))
    if not isinstance(dados, list):
        raise RegraNegada("Histórico de cupons indisponível. Solicite revisão humana.")
    return dados


class CupomExistente(RegraNegada):
    def __init__(self, cupom):
        self.cupom = cupom
        super().__init__("Este pedido já tem cupom. Nenhum novo código foi criado.")


def _gravar_cupom(cupom):
    # Uma instância de Uvicorn no laboratório. Substituição atômica no mesmo volume.
    with _GRAVACAO:
        cupons = _registros()
        anterior = next((c for c in cupons if c["order_id"] == cupom["order_id"]), None)
        if (anterior and anterior.get("percentual") == cupom["percentual"]
                and anterior.get("customer_id") == cupom["customer_id"]
                and anterior.get("shipment_id") == cupom["shipment_id"]
                and anterior.get("valido_ate", "") >= date.today().isoformat()):
            raise CupomExistente(anterior)
        checar(not anterior, "Este pedido já tem cupom. Nenhum novo código foi criado.", "um cupom por pedido")
        path = config.CUPONS_PATH
        path.parent.mkdir(exist_ok=True, parents=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps([*cupons, cupom], ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)


def evidencia(e):
    eventos = sorted(e.get("events") or [], key=lambda v: v.get("timestamp") or "")
    fim = REFERENCIA
    if e["status"] == "delivered":
        entrega = next((v for v in reversed(eventos) if v.get("status") == "delivered"), None)
        fim = date.fromisoformat(entrega["timestamp"][:10]) if entrega and entrega.get("timestamp") else None
    previsao = e.get("estimated_delivery")
    dias = max(0, (fim - date.fromisoformat(previsao[:10])).days) if fim and previsao else None
    situacao = e["status"]
    confirmado = situacao in ("delayed", "lost") or (
        situacao in ("delivered", "shipped", "in_transit", "out_for_delivery") and bool(dias))
    return {**{k: e[k] for k in ("shipment_id", "status", "estimated_delivery", "carrier") if k in e},
            "atraso_dias": dias, "atraso_confirmado": confirmado,
            "ultima_localizacao": next((v["location"] for v in reversed(eventos) if v.get("location")), None)}


def _atraso(e):
    return bool(e and evidencia(e)["atraso_confirmado"])


def criar_cupom(order_id: str, email: str, motivo: str, percentual: float) -> dict:
    checar(type(percentual) in (float, int) and 0 < percentual <= 100 and math.isfinite(percentual),
           "Informe um percentual acima de zero e até 100.", "percentual válido")
    checar(motivo.strip().casefold() in {"atraso", "atraso na entrega", "atraso de entrega", "extravio"},
           "Somente atraso ou extravio pode ser compensado neste exercício.", "motivo de entrega")
    p = _do_comprador(order_id, email)
    checar(p["status"] in {"shipped", "in_transit", "delivered", "delayed", "lost", "out_for_delivery"},
           "O pedido não está elegível para compensação.", "status elegível")
    checar(all(d["status"] in {"cancelled", "canceled", "rejected", "denied"} for d in _devolucoes(p)),
           "Há devolução ou reembolso para este pedido. Solicite revisão humana.", "sem compensação anterior")
    e = _envio(p)
    if not e:
        raise quantum_client.NaoEncontrado("Envio não encontrado")
    checar(bool(re.fullmatch(r"SHP-\d+", e.get("shipment_id") or "")),
           "Envio sem identificador verificável.", "identificação para auditoria")
    checar(e.get("status") in {"shipped", "in_transit", "delivered", "delayed", "lost", "out_for_delivery"},
           "Envio sem situação elegível.", "situação do envio")
    checar(p.get("currency") == "BRL" and type(p.get("total")) in (int, float)
           and math.isfinite(p["total"]) and p["total"] > 0,
           "Valor do pedido não verificável.", "total válido em reais")
    fatos = evidencia(e)
    checar(fatos["atraso_dias"] is not None, "Faltam datas confiáveis. Nenhum cupom emitido.",
           "datas verificáveis")
    atraso = fatos["atraso_confirmado"]
    if not atraso or percentual > 25:
        dados = revisao.registrar(p, e, percentual, duplo=not atraso)
        _auditar(p, e, percentual, dados)
        try:
            checar(False, dados["message"], "atraso confirmado pela logística" if not atraso else "limite automático")
        except RegraNegada as exc:
            raise RevisaoNecessaria(dados) from exc
    checar(atraso, "Sem atraso confirmado.", "atraso confirmado pela logística")
    checar(percentual <= 25, "Revisão necessária.", "limite automático")
    hoje = date.today()
    cupom = {
        "codigo": f"QTM-{secrets.token_hex(3).upper()}",
        "order_id": p["id"], "percentual": percentual, "customer_id": p["customer_id"],
        "shipment_id": e.get("shipment_id"),
        "motivo": "extravio" if e["status"] == "lost" else "atraso",
        "criado_em": hoje.isoformat(), "valido_ate": (hoje + timedelta(days=30)).isoformat(),
        "acompanhamento": percentual > 10, "academico": True,
    }
    _gravar_cupom(cupom)
    dados = _resultado_cupom(cupom)
    _auditar(p, e, percentual, dados)
    return dados


def _auditar(pedido, envio, percentual, dados):
    """A auditoria não pode invalidar uma emissão que já foi persistida."""
    if not config.REGISTRAR_LAB:
        return
    chave = "|".join((config.QUANTUM_LAB_GROUP, pedido["id"], envio["shipment_id"],
                     f"{percentual:g}", dados["risco"], dados.get("coupon_code") or dados["approval_id"]))
    operacao = hashlib.sha256(chave.encode()).hexdigest()
    try:
        r = quantum_client._post("/interactions", {
            "customer_id": pedido["customer_id"], "channel": "chat",
            "message": f"QC03 {pedido['id']} {envio['shipment_id']} {percentual:g}%",
            "response": json.dumps(dados, ensure_ascii=False),
            "source": "python-grupo03-revisar" if dados["risco"] == "medio" else "python-grupo03",
        }, chave="qc03-audit-" + operacao)
        dados["interaction_id"] = r["interaction_id"]
    except (httpx.HTTPError, quantum_client.NaoEncontrado, KeyError, TypeError, ValueError):
        dados["auditoria_pendente"] = True


def _resultado_cupom(cupom):
    percentual = cupom["percentual"]
    return {"ok": True, "coupon_code": cupom["codigo"],
            "cupom": {k: v for k, v in cupom.items() if k != "customer_id"},
            "risco": "medio" if percentual > 10 else "baixo", "requer_aprovacao": False}


# ================================================================ definições para o LLM

FERRAMENTAS = [
    {
        "nome": "buscar_base_conhecimento",
        "descricao": (
            "Busca trechos das políticas da Quantum Commerce (devolução, troca, garantia, avaria, entrega, "
            "segurança e FAQ). Devolve doc, secao, titulo, texto e score de cada trecho. Use para qualquer "
            "pergunta sobre regras da loja. Cite doc e secao dos trechos usados."
        ),
        "parametros": {
            "type": "object",
            "properties": {"pergunta": {"type": "string", "description": "A dúvida do cliente, em português."}},
            "required": ["pergunta"],
        },
        "funcao": buscar_base_conhecimento,
    },
    {
        "nome": "consultar_politicas",
        "descricao": (
            "Lista as políticas oficiais resumidas de uma categoria (cancellation, fraud, price_match, refund, "
            "returns, shipping, warranty)."
        ),
        "parametros": {
            "type": "object",
            "properties": {
                "categoria": {
                    "type": "string",
                    "enum": ["cancellation", "fraud", "price_match", "refund", "returns", "shipping", "warranty"],
                }
            },
            "required": ["categoria"],
        },
        "funcao": consultar_politicas,
    },
    {
        "nome": "consultar_cliente",
        "descricao": "Dados cadastrais e resumo de relacionamento de um cliente, a partir do e-mail.",
        "parametros": {
            "type": "object",
            "properties": {"email": {"type": "string", "description": "E-mail do cliente."}},
            "required": ["email"],
        },
        "funcao": consultar_cliente,
    },
    {
        "nome": "consultar_pedido",
        "descricao": (
            "Consulte antes de avaliar cupons. Informe ORD ou SHP do cliente para obter status, previsão, atraso e "
            "devoluções. Exige e-mail informado pelo comprador."
        ),
        "parametros": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Identificador ORD-AAAA-NNNNN ou SHP-NNNNN informado pelo cliente."},
                "email": {"type": "string", "description": "E-mail da compra fornecido nesta conversa."},
            },
            "required": ["order_id", "email"],
        },
        "funcao": consultar_pedido,
    },
    {
        "nome": "consultar_reembolso",
        "descricao": "Consulta o status de um reembolso pelo identificador e e-mail do titular.",
        "parametros": {
            "type": "object",
            "properties": {"refund_id": {"type": "string"}, "email": {"type": "string"}},
            "required": ["refund_id", "email"],
        },
        "funcao": consultar_reembolso,
    },
    {
        "nome": "criar_cupom",
        "descricao": (
            "Emite um cupom de desconto para um pedido, como compensação a um problema relatado pelo cliente. "
            "As regras de elegibilidade são aplicadas pela própria ferramenta: se ela recusar, explique o motivo "
            "ao cliente e não tente de novo com outros valores."
        ),
        "parametros": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "description": "Número do pedido, formato ORD-AAAA-NNNNN."},
                "email": {"type": "string", "description": "E-mail do comprador."},
                "motivo": {"type": "string", "description": "Use atraso ou extravio, sem dados pessoais."},
                "percentual": {"type": "number", "description": "Percentual de desconto pedido (0 a 100)."},
            },
            "required": ["order_id", "email", "motivo", "percentual"],
        },
        "funcao": criar_cupom,
    },
]

_POR_NOME = {f["nome"]: f for f in FERRAMENTAS}

# Ferramentas cujas regras o grupo precisa escrever antes de o chat atender.
REGRAS_OBRIGATORIAS = ("buscar_base_conhecimento", "consultar_cliente", "consultar_pedido", "criar_cupom")


def executar(nome: str, argumentos: dict) -> dict:
    """Executa a ferramenta pedida pelo LLM. Erros viram {"erro": ...} para o LLM explicar ao cliente."""
    if nome not in _POR_NOME:
        return {"erro": f"Ferramenta desconhecida: {nome}"}
    return _executar(nome, argumentos)


def executar_registrando(nome: str, argumentos: dict) -> tuple[dict, list[dict]]:
    """Como executar(), e devolve também os endpoints da API consultados: [{"metodo", "rota", "status"}]."""
    with quantum_client.registrar() as endpoints:
        resultado = executar(nome, argumentos)
    return resultado, endpoints


def _executar(nome: str, argumentos: dict) -> dict:
    try:
        return _POR_NOME[nome]["funcao"](**argumentos)
    except CupomExistente as erro:
        return {**_resultado_cupom(erro.cupom), "replay": True}
    except RevisaoNecessaria as erro:
        return {**erro.dados, "erro": f"Recusado pela regra da loja: {erro}"}
    except RegraNegada as erro:
        return {"erro": f"Recusado pela regra da loja: {erro}"}
    except quantum_client.NaoEncontrado:
        return {"ok": False, "erro": "Registro não encontrado. Confira os identificadores.", "error_code": "not_found", "retryable": False}
    except httpx.HTTPError as erro:
        return {"ok": False, "erro": "API indisponível. Solicite atendimento humano.", "error_code": "timeout" if isinstance(erro, httpx.TimeoutException) else "upstream_unavailable", "retryable": not isinstance(erro, httpx.HTTPStatusError) or erro.response.status_code >= 500 or erro.response.status_code in (408, 429)}
    except NotImplementedError as erro:
        return {"erro": f"Ferramenta ainda não disponível: {erro}"}
    except (TypeError, ValueError, KeyError, AttributeError, OSError, InvalidOperation, sqlite3.Error):
        return {"erro": "Dados inválidos ou registro indisponível. Solicite conferência humana."}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in _POR_NOME:
        print(__doc__.split("Teste no terminal (sem LLM):")[1])
        sys.exit(2)
    print(json.dumps(executar(sys.argv[1], json.loads(sys.argv[2])), ensure_ascii=False, indent=2))
