"""Rastreio do que acontece dentro de uma ferramenta, para o painel Inspecionar do front. Pronto.

executar_registrando(nome, argumentos) roda a ferramenta (tools.executar) e devolve também:
  - os endpoints da API da Quantum consultados: [{"metodo", "rota", "status"}]
  - as regras de negócio aplicadas:             [{"nome", "ok", "detalhe"}]

Recusas (raise RegraNegada) e regras ainda não implementadas (NotImplementedError) aparecem
sozinhas. Para o painel mostrar também as regras que PASSARAM, escreva as condições com checar():

    from rastreio import checar

    checar(pedido["customer_id"] == cliente["id"], "Este pedido não é seu.", regra="dono do pedido")
"""

from contextvars import ContextVar

import quantum_client

# tools.py importa este módulo (from rastreio import checar), então aqui tools só é importado
# dentro das funções, para não criar import circular.

_regras: ContextVar[list[dict] | None] = ContextVar("regras", default=None)

# Prefixos que tools.executar() põe na mensagem de erro devolvida ao LLM.
_RECUSA = "Recusado pela regra da loja: "
_PENDENTE = "Ferramenta ainda não disponível: "


def checar(condicao: bool, recusa: str, regra: str) -> None:
    """Aplica uma regra: se a condição for falsa, recusa com a mensagem `recusa` (tools.RegraNegada).

    A regra fica registrada, aprovada ou recusada, no processamento mostrado pelo front.
    """
    import tools

    lista = _regras.get()
    if lista is not None:
        lista.append({"nome": regra, "ok": bool(condicao), "detalhe": "" if condicao else recusa})
    if not condicao:
        raise tools.RegraNegada(recusa)


def executar_registrando(nome: str, argumentos: dict) -> tuple[dict, list[dict], list[dict]]:
    """tools.executar() com o registro dos endpoints consultados e das regras aplicadas."""
    import tools

    regras: list[dict] = []
    token = _regras.set(regras)
    try:
        with quantum_client.registrar() as endpoints:
            resultado = tools.executar(nome, argumentos)
    finally:
        _regras.reset(token)

    erro = resultado.get("erro", "")
    if erro.startswith(_RECUSA):
        motivo = erro.removeprefix(_RECUSA)
        # Recusa feita com raise RegraNegada(...) direto, sem checar(): registra mesmo assim.
        if not (regras and not regras[-1]["ok"] and regras[-1]["detalhe"] == motivo):
            regras.append({"nome": "regra", "ok": False, "detalhe": motivo})
    elif erro.startswith(_PENDENTE):
        regras.append({"nome": "regra não implementada", "ok": False, "detalhe": erro.removeprefix(_PENDENTE)})
    return resultado, endpoints, regras
