"""API do Quantum Knowledge Agent.

Rodar:  uvicorn main:app --reload --port 8000
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import agent
import config
from schemas import ChatRequest, ChatResponse, Etapa

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("quantum")
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="Quantum Knowledge Agent", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.FRONT_ORIGENS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    try:
        return agent.responder(req)
    except Exception as erro:
        # A rota nunca quebra: qualquer falha do agente vira atendimento humano.
        logger.error("Falha ao responder (%s)", type(erro).__name__)
        return ChatResponse(
            answer="Tive um problema para responder. Solicite ajuda a um atendente.",
            needs_human=True,
            etapas=[
                Etapa(
                    tipo="erro",
                    status="erro",
                    titulo="Exceção no agente",
                    detalhe=str(erro) if isinstance(erro, NotImplementedError) else "Falha no atendimento. Tente novamente.",
                )
            ],
        )


# No pacote compilado, o mesmo servidor local entrega o chat e a API.
dist = config.BASE_DIR.parent / "frontend" / "dist"
if (dist / "index.html").is_file():
    app.mount("/", StaticFiles(directory=dist, html=True), name="chat")
