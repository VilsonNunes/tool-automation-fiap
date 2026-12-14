import hashlib
import sqlite3
from threading import RLock
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from graph import build_graph, customer_message
from tools.contracts import ToolError
from tools.coupon import CouponStore, CouponTool


class Agent:
    def __init__(self, api, data_dir, *, clock=None, model=None, interactions=False, ttl=86400):
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.store = CouponStore(data_dir / "business.sqlite", **({"clock": clock} if clock else {}))
        self.tool = CouponTool(api, self.store, ttl)
        self.checkpoint = sqlite3.connect(data_dir / "checkpoint.sqlite", check_same_thread=False)
        self.graph = build_graph(self.tool, SqliteSaver(self.checkpoint), model, interactions)
        self.lock = RLock()

    @staticmethod
    def config(request_id):
        return {"configurable": {"thread_id": str(request_id)}, "recursion_limit": 20}

    def chat(self, chat):
        inp = chat.model_dump(mode="json")
        # Uma thread LangGraph por solicitação, correlacionada à conversa de origem.
        inp["thread_id"] = hashlib.sha256(inp["thread_id"].encode()).hexdigest()
        cfg = self.config(chat.request_id)
        with self.lock:
            snapshot = self.graph.get_state(cfg)
            if snapshot.values:
                if snapshot.values["input"] != inp:
                    return ToolError("idempotency_conflict", "A chave já identifica outra mensagem.").result()
                result = snapshot.values.get("result")
                if result:
                    if result.get("operation_id") and result.get("requer_aprovacao"):
                        return self.status(str(chat.request_id))
                    return result
                return self.reply(self.graph.invoke(None, cfg))
            return self.reply(self.graph.invoke({"input": inp}, cfg))

    def decide(self, op_id, decision, actor, role):
        with self.lock:
            self.tool.decide(op_id, decision, actor, role)
            return self.status(op_id)

    def status(self, op_id):
        with self.lock:
            result = self.tool.status(op_id)
            if "operation_id" not in result:
                return result
            op = self.store.load(op_id)
            if result["requer_aprovacao"] and not self.tool.ready(op):
                return {**result, "message": customer_message(result)}
            cfg = self.config(op_id)
            snapshot = self.graph.get_state(cfg)
            if snapshot.interrupts:
                return self.reply(self.graph.invoke(Command(resume={"check_record": True}), cfg))
            if snapshot.next:
                return self.reply(self.graph.invoke(None, cfg))
            if op["state"] == "pending" and self.tool.ready(op):
                try:
                    result = self.tool.finalize(op_id)
                except ToolError as exc:
                    return {**exc.result(), "operation_id": op_id, "requer_aprovacao": True}
            return {**result, "message": customer_message(result)}

    @staticmethod
    def reply(state):
        result = state["result"]
        if state.get("__interrupt__"):
            return {**result, "message": customer_message(result)}
        return result

    def close(self):
        self.checkpoint.close()
        self.tool.api.client.close()
