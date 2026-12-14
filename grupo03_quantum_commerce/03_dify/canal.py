"""Cliente de teste para o app Agent publicado. Configure os endereços e credenciais no ambiente."""
import os
import re
from uuid import uuid4
import httpx


def atender(texto, usuario, conversa="", operacao=""):
    base=os.environ["QC_URL"].rstrip("/")
    api=os.environ.get("DIFY_API_URL","https://api.dify.ai/v1").rstrip("/")
    if not (api.startswith("https://") or api.startswith("http://127.0.0.1:")):
        raise ValueError("Configure a API Dify via HTTPS.")
    if not (base.startswith("https://") or base.startswith("http://127.0.0.1:")):
        raise ValueError("Configure o serviço via HTTPS.")
    key=str(uuid4())
    headers={"X-Connector-Token":os.environ["QC_CONNECTOR_TOKEN"],"X-Lab-Group":"grupo-03"}
    data={"request_id":key,"thread_id":usuario,"message":texto}
    if operacao:
        data["operation_id"]=operacao
    with httpx.Client(trust_env=False,timeout=20) as client:
        registro=client.post(base+"/bridge/dify",headers=headers,json=data).json()
        if registro.get("error_code") and not registro.get("operation_id"):
            return registro,conversa
        ref=operacao or key
        query=texto+f"\n[Canal Grupo 03 | request_id={ref} | ação={'consultar' if operacao else 'atender'}]"
        resposta=client.post(api+"/chat-messages",headers={"Authorization":"Bearer "+os.environ["DIFY_APP_KEY"]},
           json={"inputs":{},"query":query,"user":usuario,"conversation_id":conversa,"response_mode":"blocking"},timeout=90)
        resposta.raise_for_status()
        r=resposta.json()
        # A informação financeira exibida pelo canal sempre vem da operação persistida.
        if operacao or registro.get("intent")=="coupon":
            state=client.post(base+"/bridge/dify",headers=headers,json={
                "operation_id":ref,"request_id":key,"thread_id":usuario}).json()
            if state.get("error_code")=="not_found":
                return {"ok":False,"message":"A ferramenta não registrou operação. Verifique o trace."},r["conversation_id"]
            return state,r["conversation_id"]
        return {"message":r["answer"]},r["conversation_id"]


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
        r,conv=atender("Qual foi a decisão sobre a minha solicitação?" if text=="/status" else text,user,conv,op if status else "")
        op=r.get("operation_id",op)
        print(r.get("message"),r.get("operation_id",""))
