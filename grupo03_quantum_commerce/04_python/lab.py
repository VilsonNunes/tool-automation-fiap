import json
import re

import httpx

ORD_LATE = "ORD-2026-10023"
ORD_ON_TIME = "ORD-2026-10001"


class Lab:
    """Simulador isolado com objetos no formato da coleção Quantum Commerce."""

    def __init__(self):
        self.approvals = {}
        self.keys = {}
        self.interactions = []
        self.calls = []
        self.fail = None
        self.late = True
        self.total = 7539.82

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, request):
        path = request.url.path.removeprefix("/api/v1/")
        method = request.method
        data = json.loads(request.content) if request.content else {}
        group = request.headers["X-Lab-Group"]
        key = request.headers.get("Idempotency-Key")
        self.calls.append((method, path, key, dict(request.extensions.get("timeout", {}))))
        if path.startswith("shipments/") or path.endswith("/shipment"):
            if self.fail == "timeout":
                raise httpx.ReadTimeout("lab", request=request)
            if self.fail == "500":
                return httpx.Response(500, json={"detail": "Lab"})
            entry = {
                f"orders/{ORD_LATE}/shipment": ("SHP-90045", ORD_LATE),
                f"orders/{ORD_ON_TIME}/shipment": ("SHP-87421", ORD_ON_TIME),
                "shipments/SHP-90045": ("SHP-90045", ORD_LATE),
                "shipments/SHP-87421": ("SHP-87421", ORD_ON_TIME),
            }.get(path)
            if entry:
                sid, oid = entry
                late = oid == ORD_LATE and self.late
                status = "delayed" if late else "in_transit"
                return httpx.Response(200, json={
                    "order_id": oid, "shipment_id": sid, "status": status,
                    "estimated_delivery": "2026-09-09" if late else "2026-09-14",
                    "events": [{"timestamp": "2026-09-13T04:30:00Z",
                                "status": status, "location": "Hub de São Paulo"}],
                })
        if path in {f"orders/{ORD_LATE}", f"orders/{ORD_ON_TIME}"}:
            oid = path.split("/")[-1]
            return httpx.Response(200, json={
                "id": oid, "customer_id": "CUS-1007" if oid == ORD_LATE else "CUS-1001",
                "total": self.total if oid == ORD_LATE else 7899.80, "currency": "BRL",
                "status": "delayed" if oid == ORD_LATE and self.late else "in_transit",
            })
        if method == "POST" and path == "approvals":
            if key in self.keys:
                return httpx.Response(200, json=self.approvals[self.keys[key]])
            apr = f"APR-{10001 + len(self.approvals)}"
            self.keys[key] = apr
            self.approvals[apr] = {**data, "approval_id": apr, "status": "pending", "lab_group": group}
            return httpx.Response(201, json=self.approvals[apr])
        match = re.fullmatch(r"approvals/(APR-[0-9]+)(/decision)?", path)
        if match:
            record = self.approvals.get(match[1])
            if record and record["lab_group"] == group:
                if match[2]:
                    if record["status"] != "pending":
                        return httpx.Response(409, json={"detail": "Approval already decided"})
                    record.update(status=data["decision"], comment=data.get("comment", ""))
                return httpx.Response(200, json=record)
        if method == "POST" and path == "interactions":
            self.interactions.append(data)
            return httpx.Response(201, json={"interaction_id": f"INT-{10001 + len(self.interactions)}"})
        return httpx.Response(404, json={"detail": "Lab record not found"})
