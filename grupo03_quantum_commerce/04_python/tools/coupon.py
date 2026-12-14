import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, Field, ValidationError

from .contracts import CouponInput, OrderId, ToolError
from .delivery import get_delivery_status

ROLE_BY_SLOT = ("logistica", "supervisor")


class Order(BaseModel):
    id: OrderId
    customer_id: str = Field(pattern=r"^CUS-[0-9]+$")
    total: Decimal = Field(gt=0, allow_inf_nan=False, max_digits=14, decimal_places=2)
    currency: Literal["BRL"]
    status: str


class ApprovalRecord(BaseModel):
    approval_id: str = Field(pattern=r"^APR-[0-9]+$")
    status: Literal["pending", "approved", "rejected"]


def risk_for(delivery, percentual):
    if not delivery["atraso_confirmado"]:
        return "critico"
    if percentual <= 10:
        return "baixo"
    return "medio" if percentual <= 25 else "alto"


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


class CouponStore:
    def __init__(self, path, clock=lambda: datetime.now(UTC)):
        self.path = path
        self.clock = clock
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS operation (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY, operation_id TEXT NOT NULL,
                    at TEXT NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notification (
                    operation_id TEXT PRIMARY KEY, coupon_code TEXT NOT NULL,
                    order_id TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS interaction_attempt (
                    attempt_id TEXT PRIMARY KEY
                );
            """)

    @contextmanager
    def db(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def load(self, op_id, db=None):
        if db is None:
            with self.db() as connection:
                return self.load(op_id, connection)
        row = db.execute("SELECT payload FROM operation WHERE id = ?", (op_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, db, op, event, actor, detail=None):
        db.execute("INSERT INTO operation VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET "
                   "payload=excluded.payload", (op["id"], encode(op)))
        self.audit(db, op["id"], event, actor, {
            "requester": op["source"], "order_id": op["args"]["order_id"],
            "shipment_id": op["delivery"]["shipment_id"], "percentual": op["args"]["percentual"],
            "amount": op["amount"], "delivery": op["delivery"], "risco": op["risco"],
            "state": op["state"], "coupon_code": op.get("coupon_code"),
            "reviewers": [{k:a.get(k) for k in ("id", "actor", "role","decision")} for a in op["approvals"]],
            **{k:v for k,v in (detail or {}).items() if k!="comment"}})

    def audit(self, db, op_id, event, actor, detail=None):
        db.execute("INSERT INTO audit(operation_id, at, actor, event, detail) VALUES (?, ?, ?, ?, ?)",
                   (op_id, self.clock().isoformat(), actor, event, encode(detail or {})))

    def notifications(self):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT * FROM notification ORDER BY created_at DESC LIMIT 100"
            )]


class CouponTool:
    def __init__(self, api, store, ttl_seconds=86400):
        self.api = api
        self.store = store
        self.ttl = timedelta(seconds=ttl_seconds)

    def order(self, order_id):
        try:
            order = Order.model_validate(self.api.request("GET", f"orders/{order_id}"))
        except ValidationError as exc:
            raise ToolError("upstream_unavailable", "Dados do pedido inválidos.") from exc
        if order.id != order_id:
            raise ToolError("upstream_unavailable", "A API retornou outro pedido.")
        if not order.status.strip() or order.status in {"cancelled", "refunded"}:
            raise ToolError("invalid_input", "O pedido foi cancelado.")
        return order

    def create_discount_coupon(self, args, operation_id, source, *, expected=None):
        try:
            inp = CouponInput.model_validate(args)
            args = inp.model_dump(mode="json")
            args["percentual"] = format(inp.percentual.normalize(), "f")
            op_id = str(UUID(str(operation_id)))
        except (ValidationError, ValueError):
            return ToolError("invalid_input", "Confira pedido, motivo e percentual.").result()
        try:
            with self.store.db(write=True) as db:
                op = self.store.load(op_id, db)
                if op and (op["args"] != args or op["source"] != source):
                    raise ToolError("idempotency_conflict", "A chave já identifica outra solicitação.")
                if op is None:
                    delivery = get_delivery_status(self.api, {"order_id": inp.order_id})
                    if not delivery["ok"]:
                        return delivery
                    if expected is not None and any(delivery.get(k) != v for k,v in expected.items() if k in delivery):
                        raise ToolError("evidence_changed", "A entrega mudou desde a consulta. Confira os dados.")
                    order = self.order(inp.order_id)
                    if delivery.get("status") == "cancelled":
                        raise ToolError("invalid_input", "Entrega cancelada não admite compensação.")
                    risk = risk_for(delivery, inp.percentual)
                    amount = (order.total * inp.percentual / 100).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    now = self.store.clock()
                    op = {"id": op_id, "args": args, "delivery": delivery,
                          "customer_id": order.customer_id, "order_total": str(order.total),
                          "amount": str(amount), "risco": risk, "source": source,
                          "expires_at": (now + self.ttl).isoformat(), "approvals": [],
                          "state": "planned", "policy_version": "v1"}
                    self.store.save(db, op, "policy_evaluated", source,
                                    {"risco": risk, "order_id": inp.order_id,
                                     "shipment_id": delivery["shipment_id"],
                                     "atraso_dias": delivery["atraso_dias"],
                                     "atraso_confirmado": delivery["atraso_confirmado"],
                                     "percentual": args["percentual"], "amount": str(amount),
                                     "policy_version": "v1"})
                    if risk in {"baixo", "medio"}:
                        self.emit(db, op, source)
            if op["state"] == "planned":
                op = self.open_approvals(op_id)
            return self.result(op)
        except ToolError as exc:
            return exc.result()

    def open_approvals(self, op_id):
        with self.store.db(write=True) as db:
            op = self.store.load(op_id, db)
            if op["state"] != "planned":
                return op
            if self.expire(db, op):
                return op
            count = 2 if op["risco"] == "critico" else 1
            for slot in range(count):
                role = ROLE_BY_SLOT[slot]
                if any(a["role"] == role for a in op["approvals"]):
                    continue
                args = op["args"]
                key = uuid5(UUID(op_id), f"{self.api.group}/{args['order_id']}/{args['percentual']}/approval/{role}")
                reason = self.approval_reason(op)
                remote = self.api.request("POST", "approvals", body={
                    "type": "goodwill", "reference_id": args["order_id"],
                    "reason": reason, "amount": float(op["amount"]),
                    "requested_by": "coupon-tool",
                }, key=key, replay_safe=True)
                approval = self.remote_record(remote)
                self.check_remote_binding(op, {"id":approval.approval_id}, remote, approval)
                if any(a["id"]==approval.approval_id for a in op["approvals"]):
                    raise ToolError("approval_conflict","Protocolo duplicado entre os revisores.")
                if approval.status != "pending":
                    raise ToolError("approval_conflict", "A revisão remota não está pendente.")
                op["approvals"].append({"id": approval.approval_id, "role": role})
                self.store.save(db, op, "approval_opened", op["source"],
                                {"approval_id": approval.approval_id, "role": role})
            op["state"] = "pending"
            self.store.save(db, op, "approval_pending", op["source"])
            return op

    def expire(self, db, op):
        if op["state"] in {"planned", "pending"} and (
            self.store.clock() >= datetime.fromisoformat(op["expires_at"])
        ):
            op["state"] = "expired"
            self.store.save(db, op, "approval_expired", "system")
            return True
        return False

    @staticmethod
    def remote_record(remote):
        try:
            return ApprovalRecord.model_validate(remote)
        except ValidationError as exc:
            raise ToolError("upstream_unavailable", "A API retornou uma aprovação inválida.") from exc

    def decide(self, op_id, decision, actor, role):
        # A identidade é resolvida pelo servidor. O payload só contém a decisão.
        with self.store.db(write=True) as db:
            op = self.store.load(op_id, db)
            if not op:
                raise ToolError("not_found", "Operação não encontrada.")
            review = next((a for a in op["approvals"] if a["id"] == decision.approval_id), None)
            if not review or review["role"] != role:
                raise ToolError("forbidden", "Revisor sem permissão para esta etapa.")
            if self.expire(db, op) or op["state"] != "pending":
                return self.result(op)
            if any(a.get("actor") == actor for a in op["approvals"] if a is not review):
                raise ToolError("forbidden", "A revisão exige duas identidades distintas.")
            if review.get("actor"):
                if (review["actor"], review["decision"]) != (actor, decision.decision):
                    raise ToolError("approval_conflict", "A decisão já foi registrada.")
            else:
                review.update(actor=actor, decision=decision.decision, comment=decision.comment)
                self.store.save(db, op, "decision_recorded", actor, {
                    "approval_id": review["id"], "decision": decision.decision,
                    "comment": decision.comment,
                })
        with self.store.db(write=True) as db:
            op = self.store.load(op_id, db)
            if self.expire(db, op) or op["state"] != "pending":
                return self.result(op)
            review = next(a for a in op["approvals"] if a["id"] == decision.approval_id)
            if not review.get("synced"):
                self.sync_decision(op, review)
                review["synced"] = True
                self.store.save(db, op, "decision_synced", actor, {"approval_id": review["id"]})
            if review["decision"] == "rejected":
                op["state"] = "rejected"
                self.store.save(db, op, "approval_rejected", actor)
            return self.result(op)

    def sync_decision(self, op, review):
        endpoint = f"approvals/{review['id']}"
        marker = f"{op['id']} {review['actor']} | {review['comment']}"
        remote = self.api.request("GET", endpoint)
        status = self.remote_record(remote)
        self.check_remote_binding(op, review, remote, status)
        if status.status == "pending" and not review.get("synced"):
            if self.store.clock() >= datetime.fromisoformat(op["expires_at"]):
                raise ToolError("approval_expired", "O prazo da revisão expirou.")
            key = uuid5(UUID(op["id"]), f"decision/{review['id']}")
            try:
                remote = self.api.request("POST", endpoint + "/decision", key=key, body={
                    "decision": review["decision"], "comment": marker,
                })
            except ToolError as exc:
                if not exc.retryable and exc.code != "upstream_conflict":
                    raise
                remote = self.api.request("GET", endpoint)
                if self.remote_record(remote).status == "pending":
                    raise exc
            status = self.remote_record(remote)
        self.check_remote_binding(op, review, remote, status)
        if status.status != review["decision"] or remote.get("comment") != marker:
            raise ToolError("approval_conflict", "A decisão remota não corresponde à decisão local.")

    @staticmethod
    def approval_reason(op):
        return (f"Cupom {op['args']['percentual']}% | risco={op['risco']} | "
                f"atraso_dias={op['delivery']['atraso_dias']} | {op['id']}")

    def check_remote_binding(self, op, review, remote, status):
        try:
            amount = Decimal(str(remote.get("amount")))
        except InvalidOperation:
            amount = None
        if (status.approval_id != review["id"] or remote.get("lab_group") != self.api.group
                or remote.get("reference_id") != op["args"]["order_id"]
                or remote.get("type") != "goodwill"
                or remote.get("reason") != self.approval_reason(op)
                or amount != Decimal(op["amount"])):
            raise ToolError("approval_conflict", "A revisão remota pertence a outra operação.")

    @staticmethod
    def ready(op):
        return bool(op["approvals"]) and all(
            a.get("synced") and a.get("decision") == "approved" for a in op["approvals"]
        )

    def finalize(self, op_id, *, actor="system"):
        with self.store.db(write=True) as db:
            op = self.store.load(op_id, db)
            if not op:
                raise ToolError("not_found", "Operação não encontrada.")
            if self.expire(db, op) or op["state"] != "pending" or not self.ready(op):
                return self.result(op)
            for review in op["approvals"]:
                self.sync_decision(op, review)
            delivery = get_delivery_status(self.api, {"order_id": op["args"]["order_id"]})
            if not delivery["ok"]:
                return delivery
            if not delivery["atraso_confirmado"]:
                op["state"] = "blocked"
                self.store.save(db, op, "delay_not_confirmed", actor)
            else:
                order = self.order(op["args"]["order_id"])
                if (delivery != op["delivery"]
                        or order.total != Decimal(op["order_total"])
                        or order.customer_id != op["customer_id"]):
                    op["state"] = "changed"
                    self.store.save(db, op, "evidence_changed", actor)
                elif not self.expire(db, op):
                    self.emit(db, op, actor)
            return self.result(op)

    def emit(self, db, op, actor):
        op["state"] = "issued"
        op["coupon_code"] = "QC-" + uuid4().hex.upper()
        self.store.save(db, op, "coupon_issued", actor, {
            "order_id": op["args"]["order_id"], "risco": op["risco"],
            "coupon_code": op["coupon_code"],
        })
        if op["risco"] == "medio":
            db.execute("INSERT INTO notification VALUES (?, ?, ?, ?)",
                       (op["id"], op["coupon_code"], op["args"]["order_id"],
                        self.store.clock().isoformat()))
            self.store.audit(db, op["id"], "notification_queued", actor)

    def status(self, op_id):
        with self.store.db(write=True) as db:
            op = self.store.load(op_id, db)
            if not op:
                return ToolError("not_found", "Operação não encontrada.").result()
            self.expire(db, op)
            return self.result(op)

    @staticmethod
    def result(op):
        state = op["state"]
        pending = state in {"planned", "pending"}
        ids = [a["id"] for a in op["approvals"]]
        response = {"ok": True, "operation_id": op["id"], "risco": op["risco"],
                    "state": state, "coupon_code": op.get("coupon_code"),
                    "order_id": op["args"]["order_id"], "shipment_id": op["delivery"]["shipment_id"],
                    "amount": op["amount"], "percentual": float(op["args"]["percentual"]),
                    "percentual_aplicado": (float(op["args"]["percentual"])
                                            if state == "issued" else None),
                    "requer_aprovacao": pending, "approval_id": ids[0] if ids else None,
                    "approval_ids": ids}
        if pending:
            response.update(action="create_discount_coupon", args=op["args"],
                            delivery=op["delivery"], amount=op["amount"],
                            expires_at=op["expires_at"],
                            approvals=[{"id": a["id"], "role": a["role"],
                                        "decided": a.get("synced", False)}
                                       for a in op["approvals"]])
        failures = {
            "expired": ("approval_expired", "A revisão expirou sem emissão de cupom."),
            "rejected": ("approval_rejected", "A revisão foi rejeitada."),
            "blocked": ("delay_not_confirmed", "A entrega continua sem atraso confirmado."),
            "changed": ("evidence_changed", "Os dados do pedido mudaram. Abra uma nova solicitação."),
        }
        if pending:
            response.update(error_code="approval_pending", retryable=False,
                            message="Em análise pela logística. Nenhum cupom emitido.")
        if pending and op["risco"] == "critico":
            response.update(ToolError("delay_not_confirmed", "Cupom bloqueado e caso em revisão.").result())
        elif state in failures:
            response.update(ToolError(*failures[state]).result())
        return response
