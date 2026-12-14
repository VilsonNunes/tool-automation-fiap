"""Cliente de LLM com chamada de ferramentas (tool calling). Pronto: não precisa mexer.

conversar(sistema, mensagens, ferramentas) envia a conversa ao provedor e devolve uma Resposta:
  - resposta.chamadas não vazia -> o modelo quer executar ferramentas (agent.py executa e volta aqui);
  - resposta.chamadas vazia      -> resposta.texto é a resposta final (JSON no formato ChatResponse).

Formato neutro das mensagens (o agent.py só usa este; cada provedor converte para o seu):
    {"papel": "usuario", "texto": "..."}
    {"papel": "assistente", "texto": "...", "chamadas": [{"id", "nome", "argumentos"}], "bruto": ...}
    {"papel": "ferramenta", "id": "...", "nome": "...", "resultado": "<json>"}

Provedores (LLM_PROVIDER no .env):
  - mock: sem chave. Escolhe a ferramenta por palavras-chave, só para testar o fluxo.
  - openai: API da OpenAI ou gateway compatível (LLM_BASE_URL, ex.: FIAP AI Gateway).
  - anthropic: API Messages da Anthropic.
  - gemini: API generateContent do Google.
"""

import json
import re
import uuid
from dataclasses import dataclass, field

import httpx

import config

TIMEOUT_S = 60.0


@dataclass
class Resposta:
    texto: str = ""
    chamadas: list[dict] = field(default_factory=list)  # [{"id", "nome", "argumentos"}]
    bruto: object = None  # conteúdo original do provedor, devolvido a ele na rodada seguinte


def _post(url: str, headers: dict, corpo: dict) -> dict:
    if not config.LLM_API_KEY:
        raise RuntimeError(f"LLM_API_KEY vazio no .env (LLM_PROVIDER={config.LLM_PROVIDER}).")
    if not config.LLM_MODEL:
        raise RuntimeError(f"LLM_MODEL vazio no .env (LLM_PROVIDER={config.LLM_PROVIDER}).")
    resp = httpx.post(url, headers=headers, json=corpo, timeout=TIMEOUT_S)
    if resp.is_error:
        # Mostra o motivo do provedor (chave inválida, modelo inexistente...) sem expor a chave.
        raise httpx.HTTPStatusError(
            f"{config.LLM_PROVIDER} respondeu {resp.status_code}: {resp.text[:300]}",
            request=resp.request,
            response=resp,
        )
    return resp.json()


# ---------------------------------------------------------------- openai (e gateways compatíveis)


def _openai(sistema: str, mensagens: list[dict], ferramentas: list[dict]) -> Resposta:
    msgs = [{"role": "system", "content": sistema}]
    for m in mensagens:
        if m["papel"] == "usuario":
            msgs.append({"role": "user", "content": m["texto"]})
        elif m["papel"] == "assistente":
            msg = {"role": "assistant", "content": m["texto"] or None}
            if m["chamadas"]:
                msg["tool_calls"] = [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["nome"], "arguments": json.dumps(c["argumentos"], ensure_ascii=False)},
                    }
                    for c in m["chamadas"]
                ]
            msgs.append(msg)
        else:
            msgs.append({"role": "tool", "tool_call_id": m["id"], "content": m["resultado"]})

    corpo = {
        "model": config.LLM_MODEL,
        "messages": msgs,
        "tools": [
            {"type": "function", "function": {"name": f["nome"], "description": f["descricao"], "parameters": f["parametros"]}}
            for f in ferramentas
        ],
    }
    if config.LLM_REASONING_EFFORT:
        corpo["reasoning_effort"] = config.LLM_REASONING_EFFORT  # modelos de raciocínio não aceitam temperature
    else:
        corpo["temperature"] = 0

    base = config.LLM_BASE_URL or "https://api.openai.com/v1"
    dados = _post(f"{base}/chat/completions", {"Authorization": f"Bearer {config.LLM_API_KEY}"}, corpo)
    msg = dados["choices"][0]["message"]
    chamadas = [
        {"id": c["id"], "nome": c["function"]["name"], "argumentos": json.loads(c["function"]["arguments"] or "{}")}
        for c in msg.get("tool_calls") or []
    ]
    return Resposta(texto=msg.get("content") or "", chamadas=chamadas)


# ---------------------------------------------------------------- anthropic


def _anthropic(sistema: str, mensagens: list[dict], ferramentas: list[dict]) -> Resposta:
    msgs: list[dict] = []
    for m in mensagens:
        if m["papel"] == "usuario":
            msgs.append({"role": "user", "content": m["texto"]})
        elif m["papel"] == "assistente":
            msgs.append({"role": "assistant", "content": m["bruto"] or m["texto"]})
        else:
            bloco = {"type": "tool_result", "tool_use_id": m["id"], "content": m["resultado"]}
            # Resultados de várias ferramentas da mesma rodada vão juntos numa só mensagem "user".
            if msgs and msgs[-1]["role"] == "user" and isinstance(msgs[-1]["content"], list):
                msgs[-1]["content"].append(bloco)
            else:
                msgs.append({"role": "user", "content": [bloco]})

    base = config.LLM_BASE_URL or "https://api.anthropic.com/v1"
    dados = _post(
        f"{base}/messages",
        {"x-api-key": config.LLM_API_KEY, "anthropic-version": "2023-06-01"},
        {
            "model": config.LLM_MODEL,
            "max_tokens": 2048,
            "temperature": 0,
            "system": sistema,
            "messages": msgs,
            "tools": [{"name": f["nome"], "description": f["descricao"], "input_schema": f["parametros"]} for f in ferramentas],
        },
    )
    blocos = dados["content"]
    return Resposta(
        texto="".join(b.get("text", "") for b in blocos if b["type"] == "text"),
        chamadas=[{"id": b["id"], "nome": b["name"], "argumentos": b["input"]} for b in blocos if b["type"] == "tool_use"],
        bruto=blocos,
    )


# ---------------------------------------------------------------- gemini


def _gemini(sistema: str, mensagens: list[dict], ferramentas: list[dict]) -> Resposta:
    contents: list[dict] = []
    for m in mensagens:
        if m["papel"] == "usuario":
            contents.append({"role": "user", "parts": [{"text": m["texto"]}]})
        elif m["papel"] == "assistente":
            # As partes originais carregam a thoughtSignature que o Gemini exige de volta.
            contents.append({"role": "model", "parts": m["bruto"] or [{"text": m["texto"]}]})
        else:
            parte = {"functionResponse": {"name": m["nome"], "response": json.loads(m["resultado"])}}
            if contents and contents[-1]["role"] == "user" and "functionResponse" in contents[-1]["parts"][0]:
                contents[-1]["parts"].append(parte)
            else:
                contents.append({"role": "user", "parts": [parte]})

    base = config.LLM_BASE_URL or "https://generativelanguage.googleapis.com/v1beta"
    dados = _post(
        f"{base}/models/{config.LLM_MODEL}:generateContent",
        {"x-goog-api-key": config.LLM_API_KEY},
        {
            "systemInstruction": {"parts": [{"text": sistema}]},
            "contents": contents,
            "tools": [
                {
                    "functionDeclarations": [
                        {"name": f["nome"], "description": f["descricao"], "parameters": f["parametros"]} for f in ferramentas
                    ]
                }
            ],
            "generationConfig": {"temperature": 0},
        },
    )
    partes = dados["candidates"][0]["content"].get("parts", [])
    return Resposta(
        texto="".join(p.get("text", "") for p in partes if not p.get("thought")),
        chamadas=[
            {"id": p["functionCall"].get("id") or uuid.uuid4().hex, "nome": p["functionCall"]["name"], "argumentos": p["functionCall"].get("args", {})}
            for p in partes
            if "functionCall" in p
        ],
        bruto=partes,
    )


# ---------------------------------------------------------------- mock

def _mock(sistema: str, mensagens: list[dict], ferramentas: list[dict]) -> Resposta:
    from fluxo import Contexto, ID, EMAIL, normalizar
    ultima = mensagens[-1]
    contexto = Contexto()
    for m in mensagens:
        if m["papel"] == "usuario":
            contexto = contexto.proximo(m["texto"])
        elif "contexto" in m:
            contexto = m["contexto"]

    def chamar(nome, **args):
        return Resposta(chamadas=[{"id": uuid.uuid4().hex, "nome": nome, "argumentos": args}])

    if ultima["papel"] == "usuario":
        texto = ultima["texto"]
        if contexto.pedido and (ID.search(texto) or EMAIL.search(texto) or contexto.solicitado
                               or re.search(r"\b(pedido|rastreio|envio|status|entrega)\b", normalizar(texto))):
            return chamar("consultar_pedido", order_id=contexto.pedido, email=contexto.email)
        if contexto.solicitado or contexto.ambiguo:
            return Resposta(texto=json.dumps({"answer": contexto.falta(), "intent": "cupom"}))
        return chamar("buscar_base_conhecimento", pergunta=ultima["texto"])

    if ultima.get("nome") == "consultar_pedido" and contexto.solicitado and not contexto.falta():
        consulta = json.loads(ultima["resultado"])
        if consulta.get("envio") and not consulta.get("erro"):
            return chamar("criar_cupom", order_id=contexto.ordem, email=contexto.email,
                          motivo=contexto.motivo or "atraso", percentual=contexto.percentual)

    # Depois da ferramenta: monta a resposta final a partir do que ela devolveu.
    resultado = json.loads(ultima["resultado"])
    final = {"answer": "", "sources": [], "needs_human": False, "intent": "desconhecida"}
    if "erro" in resultado:
        final.update(answer=f"[mock] {resultado['erro']}", needs_human=True)
    elif "trechos" in resultado:
        if resultado["trechos"]:
            t = resultado["trechos"][0]
            final.update(
                answer=f"[mock] Pelo trecho {t['doc']} · {t['secao']}: {t['texto'][:200]}",
                sources=[{"doc": t["doc"], "secao": t["secao"], "score": t["score"]}],
                intent="politica",
            )
        else:
            final.update(answer="[mock] Não encontrei isso nas políticas.", needs_human=True, intent="politica")
    elif "pedido" in resultado:
        p = resultado["pedido"]
        final.update(answer=f"[mock] O pedido {p['id']} está com status {p['status']}.", intent="pedido")
    elif "cupom" in resultado:
        c = resultado["cupom"]
        final.update(answer=f"[mock] Cupom {c['codigo']} de {c['percentual']}% criado.", intent="cupom")
    else:
        final.update(answer=f"[mock] {json.dumps(resultado, ensure_ascii=False)[:200]}")
    return Resposta(texto=json.dumps(final, ensure_ascii=False))


_PROVEDORES = {"mock": _mock, "openai": _openai, "anthropic": _anthropic, "gemini": _gemini}


def conversar(sistema: str, mensagens: list[dict], ferramentas: list[dict]) -> Resposta:
    """Envia a conversa ao provedor configurado. ferramentas = tools.FERRAMENTAS (nome, descricao, parametros)."""
    return _PROVEDORES[config.LLM_PROVIDER](sistema, mensagens, ferramentas)
