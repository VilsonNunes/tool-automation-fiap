"""Orquestração do Quantum Knowledge Agent com ferramentas. Pronto: não precisa mexer.

Loop do agente (a cada mensagem do cliente):

    1. monta a conversa: histórico da sessão + mensagem nova
    2. chama o LLM com o prompt de sistema (prompts/agente_v1.md) e as ferramentas (tools.FERRAMENTAS)
    3. se o LLM pediu ferramentas: executa cada uma (tools.executar), devolve o resultado e volta ao 2
    4. se o LLM respondeu texto: é a resposta final, um JSON no formato ChatResponse
    5. valida: só aceita fontes que vieram de buscar_base_conhecimento, com o score real da busca

O que é de vocês: o prompt (prompts/agente_v1.md) e as regras dentro de tools.py.
Enquanto faltar algum dos dois, o chat não atende: responder() devolve a lista do que falta.
"""

import ast
import json
import logging
import re
import time
from pathlib import Path

from pydantic import ValidationError

import config
import llm_client
import rastreio
import tools
from fluxo import Contexto
from conversa import Turno
from schemas import Chamada, ChatRequest, ChatResponse, Etapa, Fonte

logger = logging.getLogger("quantum.agent")

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "agente_v1.md"

# Resposta quando o LLM não chega a uma resposta final dentro de AGENTE_MAX_PASSOS rodadas.
SEM_RESPOSTA = "Não consegui concluir agora. Solicite ajuda a um atendente."

# Resposta enquanto o grupo não termina o prompt e as regras (ver pendencias()).
NAO_CONFIGURADO = "O agente ainda não está pronto para atender. Falta:"
SECOES_PROMPT = ("PAPEL", "FERRAMENTAS", "REGRAS", "FORMATO")

# Conversa de cada sessão, em memória (zera quando o backend reinicia ou em "Nova conversa").
_SESSOES: dict[str, list[dict]] = {}
_HISTORICO_MAX = 20  # mensagens guardadas por sessão

_COMENTARIO = re.compile(r"<!--.*?-->", re.DOTALL)
_CERCA = re.compile(r"^```(?:json)?\s*|\s*```$")


def prompt_sistema() -> str:
    """O prompt de sistema, sem os comentários <!-- --> (eles são instruções para vocês, não para o LLM)."""
    return _COMENTARIO.sub("", PROMPT_PATH.read_text(encoding="utf-8")).strip()


def pendencias_prompt(texto: str) -> list[str]:
    """Seções do prompt que estão faltando ou vazias (sem nada além de comentários)."""
    conteudo: dict[str, str] = {}
    atual = None
    for linha in _COMENTARIO.sub("", texto).splitlines():
        if linha.startswith("# "):
            atual = linha[2:].strip().upper()
            conteudo[atual] = ""
        elif atual is not None:
            conteudo[atual] += linha.strip()
    return [f"prompt: seção # {s} vazia" for s in SECOES_PROMPT if not conteudo.get(s)]


def pendencias_regras(fonte: str) -> list[str]:
    """Ferramentas de tools.REGRAS_OBRIGATORIAS que ainda têm raise NotImplementedError."""
    faltando = []
    for no in ast.walk(ast.parse(fonte)):
        if isinstance(no, ast.FunctionDef) and no.name in tools.REGRAS_OBRIGATORIAS:
            for filho in ast.walk(no):
                exc = filho.exc if isinstance(filho, ast.Raise) else None
                alvo = exc.func if isinstance(exc, ast.Call) else exc
                if isinstance(alvo, ast.Name) and alvo.id == "NotImplementedError":
                    faltando.append(f"regras: tools.{no.name}")
                    break
    return faltando


def pendencias() -> list[str]:
    """O que o grupo ainda precisa fazer antes de o chat atender. Lista vazia = pronto."""
    return pendencias_prompt(PROMPT_PATH.read_text(encoding="utf-8")) + pendencias_regras(
        Path(tools.__file__).read_text(encoding="utf-8")
    )


def _historico(session_id: str) -> list[dict]:
    """Histórico enxuto: começa sempre numa mensagem do cliente, para não cortar uma rodada de ferramenta."""
    historico = _SESSOES.get(session_id, [])[-_HISTORICO_MAX:]
    while historico and historico[0]["papel"] != "usuario":
        historico = historico[1:]
    return historico


def _interpretar(texto: str, intent_padrao: str) -> tuple[ChatResponse, bool]:
    """Lê o JSON final do LLM. Se o modelo respondeu texto solto, usa o texto como answer.

    Devolve (resposta, veio_em_json).
    """
    bruto = _CERCA.sub("", texto.strip())
    inicio, fim = bruto.find("{"), bruto.rfind("}")
    if inicio != -1 and fim > inicio:
        try:
            return ChatResponse.model_validate_json(bruto[inicio : fim + 1]), True
        except ValidationError:
            logger.warning("JSON final fora do contrato")
    return ChatResponse(answer=texto.strip() or SEM_RESPOSTA, intent=intent_padrao), False


def _validar_fontes(resposta: ChatResponse, trechos_vistos: dict[tuple[str, str], float]) -> list[str]:
    """Descarta fontes que a busca não devolveu e troca o score pelo valor real da busca.

    Devolve as fontes descartadas ("doc · secao").
    """
    fontes, descartadas = [], []
    for f in resposta.sources:
        chave = (f.doc, f.secao)
        if chave in trechos_vistos and chave not in {(x.doc, x.secao) for x in fontes}:
            fontes.append(Fonte(doc=f.doc, secao=f.secao, score=trechos_vistos[chave]))
        else:
            logger.warning("Fonte citada pelo LLM e não devolvida pela busca: %s · %s", f.doc, f.secao)
            descartadas.append(f"{f.doc} · {f.secao}")
    resposta.sources = fontes
    return descartadas


def _ms(inicio: float) -> int:
    return round((time.perf_counter() - inicio) * 1000)


def _intent_pelas_ferramentas(chamadas: list[Chamada]) -> str:
    nomes = {c.nome for c in chamadas}
    if "criar_cupom" in nomes:
        return "cupom"
    consultou_pedido = "consultar_pedido" in nomes
    consultou_kb = bool(nomes & {"buscar_base_conhecimento", "consultar_politicas"})
    if consultou_pedido and consultou_kb:
        return "ambos"
    if consultou_pedido:
        return "pedido"
    if consultou_kb:
        return "politica"
    return "outros"


def responder(req: ChatRequest) -> ChatResponse:
    """Recebe a mensagem do cliente e devolve a resposta no contrato ChatResponse.

    Cada passo fica registrado em resposta.etapas, que o front mostra no painel Inspecionar.
    Qualquer exceção lançada aqui é capturada em main.py e vira needs_human = true.
    """
    etapas: list[Etapa] = []
    faltando = pendencias()
    if faltando:
        logger.warning("Chat bloqueado até o grupo terminar: %s", "; ".join(faltando))
        etapas.append(
            Etapa(tipo="verificacao", titulo="Prompt e regras incompletos", detalhe="\n".join(faltando), status="erro")
        )
        return ChatResponse(answer="\n".join([NAO_CONFIGURADO, *(f"- {f}" for f in faltando)]), etapas=etapas)
    etapas.append(Etapa(tipo="verificacao", titulo="Prompt e regras prontos", detalhe="O LLM pode ser chamado."))

    historico = _historico(req.session_id)
    anterior = historico[-1].get("contexto", Contexto()) if historico else Contexto()
    turno = Turno(anterior.proximo(req.message))
    sistema = prompt_sistema() + "\n\n" + turno.contexto.instrucao()
    conversa = historico + [{"papel": "usuario", "texto": req.message}]
    executadas: list[Chamada] = []
    trechos_vistos: dict[tuple[str, str], float] = {}

    def executar_etapa(nome, args, passo):
        inicio = time.perf_counter()
        resultado, endpoints, regras = turno.chamar(nome, args)
        ok = "erro" not in resultado
        logger.info("passo %d · %s -> %s", passo, nome, "ok" if ok else "erro")
        for endpoint in endpoints:
            endpoint["rota"] = endpoint["rota"].split("?")[0]
        visiveis = {k: v for k, v in args.items() if k in ("order_id", "percentual", "categoria", "refund_id")}
        chamada = Chamada(
            nome=nome, argumentos=visiveis, ok=ok, endpoints=endpoints, regras=regras,
            erro=resultado.get("erro", ""), ms=_ms(inicio),
        )
        executadas.append(chamada)
        etapas.append(
            Etapa(tipo="ferramenta", passo=passo, ms=chamada.ms, titulo=nome, status="ok" if ok else "erro",
                  detalhe=chamada.erro or _resumo(resultado), ferramenta=chamada)
        )
        for t in resultado.get("trechos", []):
            trechos_vistos[(t["doc"], t["secao"])] = t["score"]
        return resultado

    for passo in range(1, config.AGENTE_MAX_PASSOS + 1):
        inicio = time.perf_counter()
        try:
            r = llm_client.conversar(sistema, conversa, tools.FERRAMENTAS)
        except Exception:
            if turno.cupom is None:
                raise
            etapas.append(Etapa(tipo="erro", titulo="Modelo indisponível após a avaliação",
                                status="aviso", detalhe="Exibindo o resultado da ferramenta."))
            r = llm_client.Resposta(texto='{"answer":""}')
        ms_llm = _ms(inicio)
        conversa.append({"papel": "assistente", "texto": r.texto, "chamadas": r.chamadas, "bruto": r.bruto})

        if not r.chamadas:
            etapas.append(
                Etapa(tipo="llm", passo=passo, ms=ms_llm, titulo="LLM escreveu a resposta final",
                      detalhe=f"{len(conversa) - 1} mensagens de contexto")
            )
            resposta, em_json = _interpretar(r.texto, _intent_pelas_ferramentas(executadas))
            descartadas = _validar_fontes(resposta, trechos_vistos)
            turno.finalizar(resposta, executadas, trechos_vistos)
            intent_do_llm = resposta.intent != "desconhecida"
            if not intent_do_llm:
                resposta.intent = _intent_pelas_ferramentas(executadas)

            avisos = []
            if not em_json:
                avisos.append("a resposta não veio no JSON pedido; o texto virou answer")
            if descartadas:
                avisos.append("fontes descartadas (a busca não devolveu): " + ", ".join(descartadas))
            if not intent_do_llm:
                avisos.append(f"intent deduzido pelas ferramentas: {resposta.intent}")
            etapas.append(
                Etapa(
                    tipo="validacao",
                    titulo="Validação da resposta",
                    status="aviso" if avisos else "ok",
                    detalhe="\n".join(avisos)
                    or f"JSON no contrato; {len(resposta.sources)} fonte(s) conferida(s) com a busca.",
                )
            )
            etapas.append(
                Etapa(
                    tipo="resposta",
                    titulo="Resposta enviada ao cliente",
                    status="aviso" if resposta.needs_human else "ok",
                    detalhe=f"intent = {resposta.intent} · needs_human = {str(resposta.needs_human).lower()}"
                    f" · {len(resposta.sources)} fonte(s)",
                )
            )
            resposta.ferramentas = executadas
            resposta.etapas = etapas
            # A memória registra a resposta validada que o cliente realmente viu.
            conversa[-1]["texto"] = resposta.model_dump_json(exclude={"ferramentas", "etapas"})
            conversa[-1]["contexto"] = turno.lembrar()
            _SESSOES[req.session_id] = conversa[-_HISTORICO_MAX:]
            return resposta

        nomes = ", ".join(c["nome"] for c in r.chamadas)
        etapas.append(
            Etapa(tipo="llm", passo=passo, ms=ms_llm,
                  titulo=f"LLM pediu {len(r.chamadas)} ferramenta{'s' if len(r.chamadas) > 1 else ''}", detalhe=nomes)
        )
        for c in r.chamadas:
            ctx = turno.contexto
            # Ao completar o percentual, o modelo pode tentar usar a leitura do turno anterior.
            # Revalidar o mesmo titular e pedido antes de aceitar a proposta de escrita.
            if (c["nome"] == "criar_cupom" and turno.consulta is None
                    and anterior.solicitado and anterior.percentual is None
                    and ctx.solicitado and ctx.par == anterior.par and not ctx.falta()):
                executar_etapa("consultar_pedido", {"order_id": ctx.pedido, "email": ctx.email}, passo)
            if c["nome"] == "criar_cupom" and turno.consulta and "erro" in turno.consulta:
                resultado = turno.consulta
            else:
                resultado = executar_etapa(c["nome"], dict(c["argumentos"]), passo)
            conversa.append(
                {"papel": "ferramenta", "id": c["id"], "nome": c["nome"], "resultado": json.dumps(resultado, ensure_ascii=False, default=str)}
            )

    logger.warning("Agente passou de %d passos sem resposta final (session_id=%s)", config.AGENTE_MAX_PASSOS, req.session_id)
    etapas.append(
        Etapa(tipo="resposta", status="erro", titulo="Limite de passos atingido",
              detalhe=f"O LLM não chegou a uma resposta final em {config.AGENTE_MAX_PASSOS} rodadas (AGENTE_MAX_PASSOS).")
    )
    if turno.cupom is not None:
        resposta = ChatResponse(answer="", ferramentas=executadas, etapas=etapas)
        turno.finalizar(resposta, executadas, trechos_vistos)
        return resposta
    return ChatResponse(
        answer=SEM_RESPOSTA, needs_human=True, intent=_intent_pelas_ferramentas(executadas),
        ferramentas=executadas, etapas=etapas,
    )


def _pedido_explicito(texto, par, args, conferidos):
    """Compatibilidade com a validação unitária da regra de intenção."""
    return Contexto().proximo(texto).autoriza(par, args, conferidos)


def _resumo(resultado: dict) -> str:
    """Uma linha sobre o que a ferramenta devolveu ao LLM."""
    if "trechos" in resultado:
        ts = resultado["trechos"]
        return f"{len(ts)} trecho(s): " + ", ".join(f"{t['doc']} · {t['secao']} ({t['score']:.2f})" for t in ts) if ts else "nenhum trecho aceito"
    if "cupom" in resultado:
        c = resultado["cupom"]
        return f"cupom {c.get('codigo')} de {c.get('percentual')}% válido até {c.get('valido_ate')}"
    if isinstance(resultado.get("pedido"), dict):
        p = resultado["pedido"]
        return f"pedido {p.get('id')} · status {p.get('status')}"
    return "devolveu: " + ", ".join(resultado) if resultado else "devolveu vazio"
