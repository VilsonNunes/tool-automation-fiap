from time import sleep
from uuid import uuid4

import httpx

from .contracts import ToolError


class QuantumAPI:
    def __init__(self, base: str, group: str, *, transport=None, pause=sleep):
        self.client = httpx.Client(
            base_url=base.rstrip("/") + "/api/v1/",
            headers={"X-Lab-Group": group},
            timeout=5.0, follow_redirects=False, transport=transport, trust_env=False,
        )
        self.group = group
        self.pause = pause

    def request(self, method, endpoint, *, body=None, key=None, replay_safe=False):
        waits = (1, 2) if method == "GET" or replay_safe else ()
        headers = {"X-Request-ID": str(uuid4())}
        if key:
            headers["Idempotency-Key"] = str(key)
        for attempt in range(len(waits) + 1):
            try:
                response = self.client.request(method, endpoint, json=body, headers=headers)
            except httpx.TimeoutException:
                error = ToolError("timeout", "A API de logística não respondeu a tempo.", True)
            except httpx.TransportError:
                error = ToolError("upstream_unavailable", "API de logística indisponível.", True)
            else:
                if response.is_success:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise ToolError("upstream_unavailable", "Resposta da API inválida.") from exc
                if response.status_code == 404:
                    raise ToolError("not_found", "Registro não encontrado. Confira o identificador.")
                if response.status_code == 409:
                    raise ToolError("upstream_conflict", "O registro remoto já foi alterado.")
                if response.status_code == 429:
                    # A API de laboratório exige Retry-After maior que o backoff do exercício.
                    raise ToolError("upstream_unavailable", "Limite de chamadas da API.", True)
                transient = response.status_code >= 500 or response.status_code == 408
                error = ToolError("upstream_unavailable", "Falha na API de logística.", transient)
            if not error.retryable or attempt == len(waits):
                raise error
            self.pause(waits[attempt])
