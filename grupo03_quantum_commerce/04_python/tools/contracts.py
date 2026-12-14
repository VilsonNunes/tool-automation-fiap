from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

OrderId = Annotated[str, StringConstraints(pattern=r"^ORD-[0-9]{4}-[0-9]+$", max_length=32)]
ShipmentId = Annotated[str, StringConstraints(pattern=r"^SHP-[0-9]+$", max_length=32)]
Percent = Annotated[Decimal, Field(gt=0, le=100, max_digits=5, decimal_places=2)]
Channel = Literal["chat", "email", "whatsapp", "phone", "web"]
Source = Literal["n8n-workflow", "dify-agent", "ai-agent"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DeliveryInput(Input):
    order_id: OrderId | None = None
    shipment_id: ShipmentId | None = None

    @model_validator(mode="after")
    def require_identifier(self):
        if not (self.order_id or self.shipment_id):
            raise ValueError("Informe order_id ou shipment_id.")
        return self


class CouponInput(Input):
    order_id: OrderId
    percentual: Percent
    motivo: str = Field(min_length=3, max_length=300)


class ChatInput(Input):
    request_id: UUID
    thread_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    message: str = Field(min_length=1, max_length=1000)
    channel: Channel = "chat"
    source: Source = "ai-agent"


class DecisionInput(Input):
    approval_id: str = Field(pattern=r"^APR-[0-9]+$")
    decision: Literal["approved", "rejected"]
    comment: str = Field(min_length=3, max_length=300)


class ToolError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable

    def result(self):
        return {"ok": False, "error_code": self.code, "message": self.message,
                "retryable": self.retryable}
