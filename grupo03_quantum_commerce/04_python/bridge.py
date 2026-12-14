"""Fronteira autenticada de n8n e Dify. O modelo nunca recebe as credenciais de revisão."""
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
import os
from uuid import UUID, NAMESPACE_URL, uuid5

import httpx
from pydantic import Field, ValidationError
from classify import classify
from graph import customer_message, register_interaction
from tools.contracts import CouponInput, DeliveryInput, Input, Percent, ToolError
from tools.coupon import risk_for, encode
from tools.delivery import get_delivery_status


class Request(DeliveryInput):
    percentual: Percent
    motivo: str = Field(default="Atraso na entrega", min_length=3,max_length=300)


class Message(Input):
    message: str = Field(min_length=1,max_length=1000)


def problem(code="invalid_input", msg="Confira os campos da solicitação.", retry=False):
    raise ToolError(code,msg,retry)


def operation_id(value):
    try:
        return str(UUID(str(value)))
    except (TypeError,ValueError):
        problem(msg="Informe o UUID da operação.")


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


class Bridge:
    def __init__(self,agent,*,fast=None,local=False,poll=90,notify_url=None,interactions=True):
        self.agent=agent
        self.store=agent.store
        self.fast=fast
        self.local=local
        self.poll=poll
        self.notify_url=notify_url
        self.interactions=interactions
        with self.store.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, origin TEXT NOT NULL,
                owner TEXT NOT NULL, attributes TEXT NOT NULL, created TEXT NOT NULL,
                evidence TEXT);
            CREATE TABLE IF NOT EXISTS receipt(
                id TEXT PRIMARY KEY, received TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS dispatch(
                id TEXT PRIMARY KEY, delivered TEXT NOT NULL);
            """)

    def audit(self,key,who,event,detail):
        with self.store.db(write=True) as db:
            self.store.audit(db,key,event,who,detail)

    def fetch(self,key):
        with self.store.db() as db:
            row=db.execute("SELECT origin,owner,attributes,created,evidence FROM requests WHERE id=?",(key,)).fetchone()
        if not row:
            problem("not_found","Solicitação não encontrada. Inicie pelo canal de atendimento.")
        return row[0],row[1],json.loads(row[2]),datetime.fromisoformat(row[3]),json.loads(row[4] or "null")

    def start(self,body,source):
        if not isinstance(body,dict):
            problem()
        data=dict(body)
        thread=data.pop("thread_id","atendimento")
        if not isinstance(thread,str) or not 1<=len(thread)<=128:
            problem()
        owner=digest([source,thread])
        key=data.pop("request_id",None)
        if "message" in data:
            msg=Message.model_validate(data).message
        elif source=="n8n-workflow":
            req=Request.model_validate(data)
            msg="Quero um cupom de "+str(req.percentual)+"% para "+" ".join(
                x for x in (req.order_id,req.shipment_id) if x)
        else:
            problem()
        # Se o cliente legado não fornece UUID, a mesma solicitação estruturada é uma repetição.
        fp=digest([owner,data])
        key=operation_id(key if key is not None else uuid5(NAMESPACE_URL,"grupo-03/"+fp))
        try:
            model=self.fast if source=="n8n-workflow" and "message" in data else None
            if source=="n8n-workflow" and "message" in data and not model and not self.local:
                problem("classification_unavailable","Configure fiap-fast para a entrada em texto.",True)
            # Somente o servidor configura o modelo. Registre se houve inferência de fato.
            used = "estruturado" if "message" not in data else "regras"

            def infer(message):
                nonlocal used
                used = getattr(model, "model", "teste")
                return model(message)

            decision=classify(msg, infer if model else None)
            attrs=decision.model_dump(mode="json")
            attrs["motivo"]=data.get("motivo","Compensação pelo atraso da entrega")
            attrs["classifier"] = used
            attrs["request_id"]=key
            attrs["owner"]=owner
            if decision.intent=="other":
                problem("out_of_scope","Posso consultar entregas e ajudar com atrasos.")
            if decision.intent in {"simulation","refusal"}:
                problem(decision.intent,"Não solicitei cupom. Posso consultar a entrega.")
            if (decision.confidence<0.7 or decision.intent=="clarify" or
                not (decision.order_id or decision.shipment_id) or
                (decision.intent=="coupon" and decision.percentual is None)):
                problem("clarify","Confirme o envio ou pedido, a intenção e o percentual desejado.")
            with self.store.db(write=True) as db:
                db.execute("INSERT OR IGNORE INTO requests VALUES(?,?,?,?,?,?,NULL)",
                           (key,fp,source,owner,encode(attrs),self.store.clock().isoformat()))
                stored=db.execute("SELECT fingerprint,attributes FROM requests WHERE id=?",(key,)).fetchone()
                if stored[0]!=fp:
                    problem("idempotency_conflict","O UUID pertence a outra mensagem.")
                attrs=json.loads(stored[1])
                self.store.audit(db,key,"classified",source,attrs)
            return {"ok":True,**attrs}
        except ToolError as exc:
            self.audit(key,source,"input_blocked",{"owner":owner,"error_code":exc.code,
                **(attrs if "attrs" in locals() else {})})
            return {**exc.result(),"request_id":key}

    def lookup(self,body):
        data=dict(body)
        request=data.pop("request_id",None)
        if not request:
            result=get_delivery_status(self.agent.tool.api,data)
            from uuid import uuid4
            self.audit(str(uuid4()),"dify-agent","delivery_checked",result)
            return result
        key=operation_id(request)
        source,owner,attrs,created,evidence=self.fetch(key)
        ids={k:attrs[k] for k in ("order_id","shipment_id") if attrs[k]}
        if data:
            given=DeliveryInput.model_validate(data).model_dump(exclude_none=True)
            if any(k in ids and ids[k]!=v for k,v in given.items()):
                problem(msg="Pedido ou envio divergente da mensagem.")
            ids.update(given)
        result=get_delivery_status(self.agent.tool.api,ids)
        with self.store.db(write=True) as db:
            if result["ok"]:
                db.execute("UPDATE requests SET evidence=COALESCE(evidence,?) WHERE id=?",(encode(result),key))
            self.store.audit(db,key,"delivery_checked",source,{"owner":owner,**ids,**result})
        if result["ok"] and attrs["intent"]=="delivery" and self.interactions:
            self.interaction(key,source,result,result)
        return {**result,"request_id":key,"intent":attrs["intent"],"percentual":attrs["percentual"],
                "message":customer_message(result)}

    def interaction(self,key,source,result,evidence):
        register_interaction(self.agent.tool,{"request_id":key,"source":source,"channel":"chat",
            "thread_id":key,"message":"Atendimento de entrega"},result,evidence)

    def commit(self,body,source):
        args=dict(body)
        key=operation_id(args.pop("request_id",None))
        original,owner,attrs,created,delivery=self.fetch(key)
        if original!=source or attrs["intent"]!="coupon" or attrs["confidence"]<0.7 or not delivery:
            problem("forbidden","É necessário um pedido afirmativo e uma consulta anterior.")
        expected_route=args.pop("risk",None)
        checked=CouponInput.model_validate(args)
        if (checked.order_id!=delivery["order_id"] or checked.percentual!=Decimal(attrs["percentual"])
                or (expected_route and expected_route!=risk_for(delivery,checked.percentual))):
            problem("idempotency_conflict","A proposta difere da mensagem ou da evidência.")
        if not self.store.load(key) and self.store.clock()>=created+timedelta(minutes=15):
            problem("request_expired","Reconfirme os dados antes de solicitar a compensação.")
        # Motivo e dados da operação são os guardados na entrada. O LLM não os substitui.
        args["motivo"]=attrs["motivo"]
        result=self.agent.tool.create_discount_coupon(args,key,source,expected=delivery)
        if result.get("operation_id"):
            return self.status(key)
        return result

    def status(self,key):
        key=operation_id(key)
        result=self.agent.status(key)
        op=self.store.load(key)
        if op and self.interactions:
            self.interaction(key,op["source"],result,op["delivery"])
        if result.get("requer_aprovacao"):
            result.update(poll_seconds=self.poll,review_form="/review")
        if result.get("risco")=="medio" and result.get("coupon_code"):
            result["notification"]=self.send(key)
        return result

    def send(self,key):
        # A caixa de entrada autenticada é a notificação principal, na mesma transação do cupom.
        if not self.notify_url:
            return "inbox"
        with self.store.db(write=True) as db:
            if db.execute("SELECT 1 FROM dispatch WHERE id=?",(key,)).fetchone():
                return "delivered"
            op=self.store.load(key,db)
            if not op or op["risco"]!="medio" or op["state"]!="issued":
                problem()
            try:
                with httpx.Client(timeout=5,trust_env=False) as client:
                    client.post(self.notify_url,headers={"Idempotency-Key":key},json={
                        "text":f"Supervisão | {op['args']['order_id']} | {op['args']['percentual']}% | R$ {op['amount']} | {key}"
                    }).raise_for_status()
            except httpx.HTTPError:
                self.store.audit(db,key,"notification_failed","system",{"fallback":"inbox"})
                return "retry_pending"
            db.execute("INSERT INTO dispatch VALUES(?,?)",(key,self.store.clock().isoformat()))
            self.store.audit(db,key,"notification_delivered","system")
            return "delivered"

    def inbox(self,actor,role):
        items=[]
        with self.store.db(write=True) as db:
            for key,payload in db.execute("SELECT id,payload FROM operation ORDER BY rowid DESC"):
                op=json.loads(payload)
                self.agent.tool.expire(db,op)
                review=next((a for a in op["approvals"] if a["role"]==role and not a.get("synced")),None)
                if op["state"]=="pending" and review:
                    items.append({"operation_id":key,"approval_id":review["id"],"risk":op["risco"],
                     "order_id":op["args"]["order_id"],"percentual":op["args"]["percentual"],
                     "amount":op["amount"],"delivery":op["delivery"],"expires_at":op["expires_at"]})
                if op["state"]=="issued" and op["risco"]=="medio" and role=="supervisor":
                    items.append({"operation_id":key,"notice":"Cupom emitido. Acompanhar o atendimento.",
                                  "amount":op["amount"],"percentual":op["args"]["percentual"],
                                  "order_id":op["args"]["order_id"]})
                    if db.execute("INSERT OR IGNORE INTO receipt VALUES(?,?)",(key,self.store.clock().isoformat())).rowcount:
                        self.store.audit(db,key,"supervisor_received",actor)
        return {"ok":True,"role":role,"items":items}

    def dify(self,body):
        # Chamado pela aplicação cliente autenticada antes de enviar a mensagem ao Agent.
        # A consulta de uma operação anterior está vinculada à sessão original.
        raw=dict(body)
        if not raw.get("thread_id") or not raw.get("request_id"):
            problem()
        if "operation_id" in raw:
            key=operation_id(raw["operation_id"])
            origin,owner,*_=self.fetch(key)
            if origin!="dify-agent" or digest([origin,raw["thread_id"]])!=owner:
                problem("forbidden","Operação de outra conversa.")
            if not self.store.load(key):
                return ToolError("not_found","A ferramenta não registrou operação.").result()
            return self.status(key)
        return self.start(raw,"dify-agent")

    def route(self,path,body):
        if path=="/bridge/classify":
            if body.get("model") not in ("fiap-fast", "server"):
                problem()
            return self.start(body["request"],"n8n-workflow")
        if path=="/bridge/dify":
            return self.dify(body)
        if path=="/bridge/lookup":
            return self.lookup(body)
        if path in ("/bridge/n8n","/bridge/coupon"):
            return self.commit(body,"n8n-workflow" if path.endswith("n8n") else "dify-agent")
        if path=="/bridge/status":
            return self.status(body.get("operation_id"))
        if path=="/bridge/notice":
            key=operation_id(body.get("operation_id"))
            return self.status(key)
        if path=="/bridge/finish":
            key=operation_id(body.get("operation_id"))
            result=self.status(key)
            self.audit(key,"n8n-workflow","wait_resumed",{"state":result.get("state"),"error_code":result.get("error_code")})
            return result
        problem("not_found","Rota desconhecida.")
