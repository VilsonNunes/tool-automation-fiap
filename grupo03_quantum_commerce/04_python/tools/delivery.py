from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ValidationError

from .contracts import DeliveryInput, OrderId, ShipmentId, ToolError

DATASET_DATE = date(2026, 9, 13)


class Event(BaseModel):
    timestamp: datetime
    status: str
    location: str


class Shipment(BaseModel):
    order_id: OrderId
    shipment_id: ShipmentId
    status: Literal["delivered", "in_transit", "shipped", "cancelled", "delayed",
                    "awaiting_pickup", "lost"]
    estimated_delivery: date
    events: list[Event]


def get_delivery_status(api, args):
    try:
        inp = DeliveryInput.model_validate(args)
    except ValidationError:
        return ToolError("invalid_input", "Informe um ID de pedido ou de envio válido.").result()
    endpoint = (f"shipments/{inp.shipment_id}" if inp.shipment_id
                else f"orders/{inp.order_id}/shipment")
    try:
        shipment = Shipment.model_validate(api.request("GET", endpoint))
        if ((inp.order_id and shipment.order_id != inp.order_id)
                or (inp.shipment_id and shipment.shipment_id != inp.shipment_id)):
            raise ToolError("invalid_input", "Os identificadores não correspondem ao mesmo envio.")
        if not shipment.events or not shipment.events[-1].location.strip():
            raise ToolError("upstream_unavailable","Histórico de rastreio incompleto.")
        end = DATASET_DATE
        if shipment.status == "delivered":
            delivered = [event.timestamp.date() for event in shipment.events
                         if event.status == "delivered"]
            if not delivered:
                raise ToolError("upstream_unavailable", "A API não informou a data de entrega.")
            end = max(delivered)
        days = max(0, (end - shipment.estimated_delivery).days)
        confirmed = shipment.status != "cancelled" and (
            days >= 1 or shipment.status in {"delayed", "lost"}
        )
        return {"ok": True, "shipment_id": shipment.shipment_id, "order_id": shipment.order_id,
                "status": shipment.status, "previsao_entrega": shipment.estimated_delivery.isoformat(),
                "localizacao_atual": shipment.events[-1].location if shipment.events else None,
                "atraso_dias": days, "atraso_confirmado": confirmed}
    except ValidationError:
        return ToolError("upstream_unavailable", "A API forneceu dados de envio inválidos.").result()
    except ToolError as exc:
        return exc.result()
