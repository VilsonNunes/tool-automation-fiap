from typing import TypedDict
from uuid import UUID, uuid5

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from classify import classify
from tools.contracts import ToolError
from tools.delivery import get_delivery_status


class AgentState(TypedDict, total=False):
    input: dict
    intent: dict
    delivery: dict
    result: dict


def customer_message(result):
    if result.get("coupon_code"):
        return f"Cupom acadêmico de {result['percentual_aplicado']:g}% emitido: {result['coupon_code']}."
    if result.get("error_code") == "delay_not_confirmed" and result.get("requer_aprovacao"):
        return "Sem atraso confirmado. O cupom está bloqueado e exige duas revisões independentes."
    if result.get("requer_aprovacao"):
        return f"Aguardando a logística no protocolo {result.get('approval_id') or 'em abertura'}. Nenhum cupom emitido."
    if result.get("ok") and result.get("intent") in {"refusal","simulation"}:
        return "Nenhum cupom foi solicitado. Posso consultar a entrega ou esclarecer a política."
    if "status" in result:
        return (f"Entrega: {result['status']}. Local: {result.get('localizacao_atual') or 'indisponível'}. Previsão: {result['previsao_entrega']}. "
                f"Atraso calculado: {result['atraso_dias']} dia(s).")
    return result.get("message", "Atendimento concluído.")


def register_interaction(tool, chat, result, delivery):
    order_id = delivery.get("order_id") or result.get("args", {}).get("order_id")
    if not order_id:
        return
    op_id = chat["request_id"]
    response = customer_message(result)
    kind = result.get("state", result.get("error_code", "delivery"))
    key = str(uuid5(UUID(op_id), f"interaction/{kind}"))
    try:
        op = tool.store.load(op_id)
        customer_id = op["customer_id"] if op else tool.order(order_id).customer_id
        with tool.store.db(write=True) as db:
            inserted = db.execute("INSERT OR IGNORE INTO interaction_attempt VALUES (?)", (key,))
            if inserted.rowcount == 0:
                return
            tool.store.audit(db, op_id, "interaction_attempt", chat["source"], {"state": kind})
        record = tool.api.request("POST", "interactions", key=key, body={
            "customer_id": customer_id, "channel": chat["channel"],
            "message": f"Atendimento {op_id} de {order_id}", "response": response, "source": chat["source"],
        })
        event = "interaction_registered"
        info = {"interaction_id": record.get("interaction_id")} if isinstance(record, dict) else {}
    except ToolError as exc:
        event = "interaction_failed"
        info = {"error_code": exc.code, "state": kind}
    with tool.store.db(write=True) as db:
        tool.store.audit(db, op_id, event, chat["source"], info)


def build_graph(tool, checkpointer, model=None, interactions=False):
    def classify_node(state):
        try:
            decision = classify(state["input"]["message"], model)
        except ToolError as exc:
            return {"result": exc.result()}
        if decision.intent in {"refusal","simulation"} and not (decision.order_id or decision.shipment_id):
            return {"result": {"ok": True, "intent": decision.intent, "message": "Nenhum cupom solicitado."}}
        if decision.intent == "other":
            return {"result": ToolError("out_of_scope", "Posso ajudar com entregas e compensações.").result()}
        if (decision.intent == "clarify" or decision.confidence < 0.7
                or not (decision.order_id or decision.shipment_id)
                or (decision.intent == "coupon" and decision.percentual is None)):
            return {"result": ToolError("clarify", "Confirme o pedido ou envio e, para cupom, o percentual.").result()}
        return {"intent": decision.model_dump(mode="json")}

    def delivery_node(state):
        ids = {key: state["intent"][key] for key in ("order_id", "shipment_id")}
        result = get_delivery_status(tool.api, ids)
        if not result["ok"] or state["intent"]["intent"] != "coupon":
            result["intent"] = state["intent"]["intent"]
            return {"result": result, "delivery": result}
        return {"delivery": result}

    def coupon_node(state):
        chat = state["input"]
        result = tool.create_discount_coupon({
            "order_id": state["delivery"]["order_id"],
            "percentual": state["intent"]["percentual"],
            "motivo": "Compensação solicitada no atendimento de entrega.",
        }, chat["request_id"], chat["source"], expected=state["delivery"])
        return {"result": result}

    def pending_node(state):
        if interactions:
            register_interaction(tool, state["input"], state["result"], state["delivery"])
        return {}

    def approval_node(state):
        result = state["result"]
        interrupt(result)
        # A retomada só consulta o registro confiável. O valor do resume não autoriza a emissão.
        try:
            return {"result": tool.finalize(result["operation_id"])}
        except ToolError as exc:
            return {"result": {**exc.result(), "operation_id": result["operation_id"],
                               "requer_aprovacao": True}}

    def respond(state):
        result = state["result"]
        chat = state["input"]
        with tool.store.db(write=True) as db:
            tool.store.audit(db, chat["request_id"], "agent_response", chat["source"], {
                "outcome": result.get("state", result.get("error_code", "delivery")),
                "thread_id": chat["thread_id"],
            })
        if (interactions and not result.get("requer_aprovacao")
                and result.get("intent") not in ("refusal","simulation")):
            register_interaction(tool, chat, result, state.get("delivery", {}))
        return {"result": {**result, "message": customer_message(result)}}

    g = StateGraph(AgentState)
    for name, node in (
        ("classify", classify_node), ("consult_delivery", delivery_node),
        ("run_coupon_tool", coupon_node), ("record_pending", pending_node),
        ("approval", approval_node), ("respond", respond),
    ):
        g.add_node(name, node)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", lambda s: "respond" if "result" in s else "consult_delivery",
                            ["respond", "consult_delivery"])
    g.add_conditional_edges("consult_delivery", lambda s: "respond" if "result" in s else "run_coupon_tool",
                            ["respond", "run_coupon_tool"])
    g.add_conditional_edges("run_coupon_tool",
                            lambda s: "record_pending" if s["result"].get("requer_aprovacao") else "respond",
                            ["record_pending", "respond"])
    g.add_edge("record_pending", "approval")
    g.add_edge("approval", "respond")
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer)
