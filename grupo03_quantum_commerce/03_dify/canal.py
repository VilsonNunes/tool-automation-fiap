"""Cliente de teste para o app Agent publicado. Configure os endereços e credenciais no ambiente."""
import json
import os
import re
from uuid import UUID, uuid4
import httpx


class FalhaDify(Exception):
    """O fluxo não permite concluir se o Agent terminou a resposta."""


def ler_fluxo(linhas, conversa=""):
    """Lê SSE do Agent. Nunca grava raciocínios, argumentos ou cabeçalhos."""
    partes, ferramentas = [], []
    cid = conversa
    recebeu_id = False
    for linha in linhas:
        if not linha.startswith("data:"):
            continue
        try:
            evento = json.loads(linha[5:].strip())
        except ValueError:
            raise FalhaDify("Resposta inválida do Dify.") from None
        if not isinstance(evento, dict):
            raise FalhaDify("Evento inválido.")
        tipo = evento.get("event")
        if tipo == "error":
            raise FalhaDify("O Dify interrompeu a resposta.")
        atual = evento.get("conversation_id")
        if atual:
            if not isinstance(atual, str) or (cid and cid != atual):
                raise FalhaDify("Conversa divergente.")
            cid, recebeu_id = atual, True
        if tipo == "agent_thought":
            nome = evento.get("tool")
            if nome in ("get_delivery_status", "create_discount_coupon") and (
                    not ferramentas or ferramentas[-1] != nome):
                ferramentas.append(nome)
        elif tipo in ("agent_message", "message", "message_replace"):
            texto = evento.get("answer", "")
            if not isinstance(texto, str):
                raise FalhaDify("Trecho de resposta inválido.")
            if tipo == "message_replace":
                partes.clear()
            partes.append(texto)
        elif tipo == "message_end":
            resposta = "".join(partes).strip()
            if not recebeu_id or not resposta:
                raise FalhaDify("Resposta incompleta.")
            return resposta, cid, ferramentas
    raise FalhaDify("Conexão finalizada antes do evento message_end.")


def enviar(client, api, texto, usuario, conversa):
    with client.stream("POST", api + "/chat-messages",
                       headers={"Authorization": "Bearer " + os.environ["DIFY_APP_KEY"],
                                "Accept": "text/event-stream"},
                       json={"inputs": {}, "query": texto, "user": usuario,
                             "conversation_id": conversa, "response_mode": "streaming"},
                       timeout=httpx.Timeout(90, connect=5)) as resposta:
        resposta.raise_for_status()
        return ler_fluxo(resposta.iter_lines(), conversa)


def atender(texto, usuario, conversa="", operacao="", *, request_id=None):
    faltam = [nome for nome in ("QC_URL", "QC_CONNECTOR_TOKEN", "DIFY_APP_KEY")
              if not os.environ.get(nome, "").strip()]
    if faltam:
        raise FalhaDify("Configure " + ", ".join(faltam) + " antes de iniciar o canal.")
    if os.environ["DIFY_APP_KEY"].startswith("sk-"):
        raise FalhaDify("Use a credencial do aplicativo Dify. A chave do modelo fica no provedor.")
    base = os.environ["QC_URL"].rstrip("/")
    api = os.environ.get("DIFY_API_URL", "https://api.dify.ai/v1").rstrip("/")
    for url in (base, api):
        destino = httpx.URL(url)
        if destino.userinfo or destino.query or destino.fragment or not destino.host or not (
            destino.scheme == "https" or (destino.scheme == "http" and destino.host == "127.0.0.1")
        ):
            raise ValueError("Use HTTPS ou loopback no laboratório.")
    key = str(UUID(request_id)) if request_id else str(uuid4())
    ref = str(UUID(operacao)) if operacao else key
    headers = {"X-Connector-Token": os.environ["QC_CONNECTOR_TOKEN"], "X-Lab-Group": "grupo-03"}

    def registrar(**dados):
        r = client.post(base + "/bridge/dify", headers=headers,
                        json={"request_id": key, "thread_id": usuario, **dados})
        if r.status_code not in (400, 403, 404, 409):
            r.raise_for_status()
        v = r.json()
        if not isinstance(v, dict) or not isinstance(v.get("ok"), bool):
            raise FalhaDify("Retorno inválido do serviço.")
        if r.is_error and v["ok"]:
            raise FalhaDify("Erro HTTP no serviço.")
        return v

    with httpx.Client(trust_env=False, timeout=20, follow_redirects=False) as client:
        registro = registrar(operation_id=ref) if operacao else registrar(message=texto)
        if registro.get("error_code") and not registro.get("operation_id"):
            return registro, conversa
        if operacao and registro.get("operation_id") != ref:
            raise FalhaDify("Protocolo divergente na consulta.")
        if not operacao and (not registro["ok"] or registro.get("request_id") != key):
            raise FalhaDify("Entrada não confirmada pelo serviço.")
        financeiro = bool(operacao or registro.get("intent") == "coupon")
        acao = "consultar" if operacao else "atender"
        query = f"{texto}\n[Canal Grupo 03 | request_id={ref} | ação={acao}]"
        try:
            resposta, cid, ferramentas = enviar(client, api, query, usuario, conversa)
        except (httpx.HTTPError, FalhaDify):
            # O Agent pode ter concluído a escrita antes da perda da conexão.
            # Nunca repita a criação por falha de transporte.
            if not financeiro:
                return {"ok": False, "error_code": "dify_unavailable",
                        "message": "O Dify não concluiu a resposta."}, conversa
            cid, ferramentas = conversa, None
        if financeiro:
            estado = registrar(operation_id=ref)
            if estado.get("operation_id") != ref:
                return {"ok": False, "error_code": "unconfirmed", "request_id": ref,
                        "message": "Sem operação confirmada. Consulte o protocolo antes de repetir."}, cid
            if estado.get("coupon_code") and (not estado["ok"] or estado.get("state") != "issued"
                                               or estado.get("requer_aprovacao")):
                raise FalhaDify("Emissão inconsistente.")
            if ferramentas is None:
                estado["aviso_canal"] = "Fluxo Dify interrompido. Resultado consultado no serviço."
            else:
                estado["ferramentas_observadas"] = ferramentas
            return estado, cid
        return {"message": resposta, "ferramentas_observadas": ferramentas}, cid


if __name__=="__main__":
    user="sessao-"+uuid4().hex
    conv=op=""
    print("Digite uma mensagem. Use /status para conferir a última operação e /sair para encerrar.")
    while True:
        text=input("> ").strip()
        if text=="/sair":break
        if text=="/status" and not op:
            print("Nenhum protocolo nesta sessão.")
            continue
        status=text=="/status" or bool(op and "%" not in text and re.search(
            r"aprovaram|rejeitaram|situação|protocolo|decisão|parecer|resultado|já saiu|foi aprovado",text,re.I))
        try:
            r,conv=atender("Qual foi a decisão sobre a minha solicitação?" if text=="/status" else text,user,conv,op if status else "")
        except FalhaDify as erro:
            print(str(erro))
            continue
        except (httpx.HTTPError, ValueError):
            print("Falha na consulta. Confira a conexão e o protocolo antes de repetir.")
            continue
        op = r["request_id"] if r.get("error_code") == "unconfirmed" else r.get("operation_id", op)
        if r.get("aviso_canal"): print(r["aviso_canal"])
        if r.get("ferramentas_observadas"): print("Ferramentas observadas", *r["ferramentas_observadas"])
        print(r.get("message"), r.get("operation_id") or r.get("request_id", ""))
