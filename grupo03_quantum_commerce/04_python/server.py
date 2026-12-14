import argparse
import json
import os
import secrets
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from agent import Agent
import sqlite3
from uuid import uuid4
from bridge import Bridge
from classify import Gateway
from graph import customer_message, register_interaction
from lab import Lab
from tools.contracts import ChatInput, CouponInput, DecisionInput, ToolError
from tools.delivery import get_delivery_status
from tools.http import QuantumAPI

BASE = "https://tool-automation-fiap-production.up.railway.app"
MAX_BODY = 16384


class Application:
    def __init__(self, agent, connector_token, reviewers, *, interactions=False,
                 fast=None,local=False,poll=90,notify_url=None,dify_token=None):
        self.bridge=Bridge(agent,fast=fast,local=local,poll=poll,notify_url=notify_url,interactions=interactions)
        self.dify_token=dify_token
        self.agent = agent
        self.connector_token = connector_token
        self.reviewers = reviewers
        self.interactions = interactions

    def review_actor(self, token):
        for expected, actor_role in self.reviewers.items():
            if expected and token.isascii() and secrets.compare_digest(token, expected):
                return actor_role
        raise ToolError("forbidden", "Credencial de revisor ausente ou inválida.")

    def route(self, method, path, headers, body):
        try:
            code,result=self._handle(method,path,headers,body)
        except (sqlite3.Error, OSError):
            return 503, ToolError("storage_unavailable","Persistência indisponível. Consulte o protocolo antes de repetir.", True).result()
        except (KeyError,TypeError):
            code,result=400,ToolError("invalid_input","Campos inválidos.").result()
        if isinstance(result,dict) and result.get("error_code"):
            try:
                raw=path.split("/")
                who="connector" if secrets.compare_digest(headers.get("X-Connector-Token",""),self.connector_token) else "unknown"
                if raw[-1]=="decision" or path=="/review/inbox":
                    try:who=self.review_actor(headers.get("X-Reviewer-Token",""))[0]
                    except ToolError:who="unauthenticated"
                key=result.get("operation_id") or result.get("request_id") or (raw[2] if raw[-1]=="decision" else None)
                if not key and isinstance(body,dict):
                    key=body.get("request_id") or body.get("operation_id")
                try:key=str(UUID(str(key)))
                except ValueError:key=str(uuid4())
                self.bridge.audit(key,who,"request_outcome",{"error_code":result["error_code"],"http":code})
            except (sqlite3.Error,TypeError):
                pass
        return code,result

    def _handle(self, method, path, headers, body):
        try:
            path = path.rstrip("/")
            if method == "GET" and path == "/health":
                return 200, {"ok": True, "service": "Quantum Commerce Grupo 03"}
            if not isinstance(body,dict):
                raise ValueError()
            if method=="POST" and path=="/review/inbox":
                return 200,self.bridge.inbox(*self.review_actor(headers.get("X-Reviewer-Token","")))
            parts = path.split("/")
            operation = len(parts) in (3, 4) and parts[1] == "operations"
            if operation and len(parts) == 4 and parts[3] == "decision" and method == "POST":
                actor, role = self.review_actor(headers.get("X-Reviewer-Token", ""))
                op_id = str(UUID(parts[2]))
                result=self.agent.decide(op_id, DecisionInput.model_validate(body), actor, role)
                if result.get("operation_id"):
                    return 200,self.bridge.status(op_id)
                return 200,result
            token = headers.get("X-Connector-Token", "")
            if self.dify_token and token.isascii() and secrets.compare_digest(token,self.dify_token):
                if method!="POST" or path not in {"/bridge/coupon","/bridge/lookup","/bridge/dify-status"}:
                    raise ToolError("forbidden","A ferramenta não pode solicitar esta ação.")
                if path=="/bridge/dify-status":
                    key=str(UUID(body["operation_id"]))
                    if self.bridge.fetch(key)[0]!="dify-agent":
                        raise ToolError("forbidden","Canal incorreto.")
                    return 200,self.bridge.status(key)
                return 200,self.bridge.route(path,body)
            if (not self.connector_token or not token.isascii()
                    or not secrets.compare_digest(token, self.connector_token)):
                raise ToolError("forbidden", "Credencial da integração ausente ou inválida.")
            if method=="POST" and path=="/bridge/dify-status":
                key=str(UUID(body["operation_id"]))
                if self.bridge.fetch(key)[0]!="dify-agent":
                    raise ToolError("forbidden","Canal incorreto.")
                return 200,self.bridge.status(key)
            if method=="POST" and path.startswith("/bridge/"):
                return 200,self.bridge.route(path,body)
            if method == "GET" and path == "/operations/notifications":
                return 200, {"ok": True, "items": self.agent.store.notifications()}
            if operation and len(parts) == 3 and method == "GET":
                return 200, self.agent.status(str(UUID(parts[2])))
            if method == "POST" and path == "/chat":
                chat = ChatInput.model_validate(body)
                return 200, self.agent.chat(chat)
            if method == "POST" and path == "/tools/get_delivery_status":
                return 200, get_delivery_status(self.agent.tool.api, body)
            if method == "POST" and path == "/tools/create_discount_coupon":
                args = CouponInput.model_validate(body)
                op_id = str(UUID(headers.get("Idempotency-Key", "")))
                with self.agent.lock:
                    result = self.agent.tool.create_discount_coupon(args.model_dump(mode="json"),
                                                                     op_id, "dify-agent")
                op = self.agent.store.load(op_id)
                if self.interactions and op and result.get("operation_id"):
                    register_interaction(self.agent.tool, {
                        "request_id": op_id, "source": "dify-agent", "channel": "chat",
                        "message": (f"Solicitação de cupom para {args.order_id} "
                                    f"de {args.percentual}%."), "thread_id": op_id,
                    }, result, op["delivery"])
                return 200, {**result, "message": customer_message(result)}
            return 404, ToolError("not_found", "Rota não encontrada.").result()
        except (ValidationError, ValueError):
            return 400, ToolError("invalid_input", "Entrada inválida. Confira os campos da solicitação.").result()
        except ToolError as exc:
            status = {"forbidden": 403, "not_found": 404, "idempotency_conflict": 409}.get(exc.code, 200)
            return status, exc.result()


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def run_request(self):
            try:
                if self.command=="GET" and self.path=="/review":
                    page=Path(__file__).with_name("review.html").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type","text/html; charset=utf-8")
                    self.send_header("Content-Security-Policy","default-src 'self'; frame-ancestors 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
                    self.send_header("Cache-Control","no-store")
                    self.send_header("Content-Length",str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)
                    return
                self.connection.settimeout(5)
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= MAX_BODY:
                    self.send_json(413, ToolError("invalid_input", "Corpo da solicitação excede o limite.").result())
                    return
                raw = self.rfile.read(length)
                body = json.loads(raw) if raw else {}
                code, result = app.route(self.command, self.path.partition("?")[0], self.headers, body)
            except (ValueError, UnicodeError):
                code, result = 400, ToolError("invalid_input", "Corpo JSON inválido.").result()
            except Exception:
                code, result = 500, ToolError("service_unavailable", "Serviço local indisponível.", True).result()
            with suppress(BrokenPipeError, ConnectionResetError):
                self.send_json(code, result)

        def send_json(self, code, value):
            content = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        do_GET = run_request
        do_POST = run_request

        def log_message(self, *_):
            pass

    return Handler


def main():
    cli = argparse.ArgumentParser(description="Quantum Commerce Grupo 03")
    cli.add_argument("--live", action="store_true", help="Usa a API oficial. Pode gravar registros de laboratório.")
    cli.add_argument("--port", type=int, default=8786)
    cli.add_argument("--data-dir", type=Path)
    args = cli.parse_args()
    token = os.environ.get("QC_CONNECTOR_TOKEN")
    logistics = os.environ.get("QC_LOGISTICS_TOKEN")
    supervisor = os.environ.get("QC_SUPERVISOR_TOKEN")
    dify_token=os.getenv("QC_DIFY_TOOL_TOKEN")
    tokens = (token, logistics, supervisor)
    if dify_token and (dify_token in tokens or len(dify_token)<20 or not dify_token.isascii()):
        cli.error("Use uma credencial separada para as ferramentas Dify.")
    if any(not k or len(k) < 20 or not k.isascii() for k in tokens) or len(set(tokens)) != 3:
        cli.error("Configure três tokens distintos de pelo menos 20 caracteres ASCII.")
    lab = None if args.live else Lab()
    api = QuantumAPI(os.getenv("QC_BASE_URL", BASE), os.getenv("QC_LAB_GROUP", "grupo-03"),
                     transport=lab.transport() if lab else None)
    gateway_url = os.getenv("QC_GATEWAY_BASE")
    gateway_key = os.getenv("QC_GATEWAY_KEY")
    if bool(gateway_url) != bool(gateway_key):
        cli.error("Configure juntos QC_GATEWAY_BASE e QC_GATEWAY_KEY.")
    model = Gateway(gateway_url, gateway_key, os.getenv("QC_MODEL", "fiap-standard")) if gateway_url else None
    data = args.data_dir or Path("data") / ("live" if args.live else "demo")
    agent = Agent(api, data, model=model, interactions=True)
    n8n_model = os.getenv("QC_N8N_MODEL", "fiap-fast")
    if n8n_model not in {"fiap-fast", "fiap-standard"}:
        cli.error("QC_N8N_MODEL deve ser fiap-fast ou fiap-standard.")
    fast = Gateway(gateway_url, gateway_key, n8n_model) if gateway_url else None
    if gateway_url and not gateway_url.startswith("https://"):
        cli.error("O gateway de classificação exige HTTPS.")
    notify=os.getenv("QC_NOTIFY_URL")
    if notify and not notify.startswith("https://"):
        cli.error("Use HTTPS para o destino de notificação.")
    identities=(os.getenv("QC_LOGISTICS_ID","operador-logistica").strip(),
                os.getenv("QC_SUPERVISOR_ID","supervisor-operacoes").strip())
    if not all(identities) or identities[0].casefold()==identities[1].casefold():
        cli.error("A revisão exige duas identidades individuais distintas.")
    app = Application(agent, token, {
        logistics: (identities[0], "logistica"),
        supervisor: (identities[1], "supervisor"),
    }, interactions=True,fast=fast,local=not args.live,dify_token=dify_token,notify_url=notify)
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(app)) as server:
            print(f"Quantum Commerce em http://127.0.0.1:{args.port} | modo {'API oficial' if args.live else 'simulado'}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        agent.close()


if __name__ == "__main__":
    main()
