"""Configuração do backend, lida do arquivo .env.

Copie .env.example para .env e ajuste os valores. Nunca versione o .env.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _ler(nome: str, padrao: str = "") -> str:
    return os.getenv(nome, padrao).strip()


# Front autorizado no CORS. Aceita mais de uma origem separada por vírgula.
FRONT_URL = _ler("FRONT_URL", "http://localhost:5173")
FRONT_ORIGENS = [origem.strip() for origem in FRONT_URL.split(",") if origem.strip()]

# APIs da Quantum Commerce (sem autenticação; o X-Lab-Group identifica o grupo)
QUANTUM_API_URL = _ler(
    "QUANTUM_API_URL", "https://tool-automation-fiap-production.up.railway.app/api/v1"
).rstrip("/")
QUANTUM_LAB_GROUP = _ler("QUANTUM_LAB_GROUP", "grupo-03")
REGISTRAR_LAB = _ler("QC_REGISTRAR_LAB") == "1" and _ler("QC_DEMO") != "1"

# LLM
LLM_PROVIDER = _ler("LLM_PROVIDER", "mock").lower()  # mock | openai | anthropic | gemini
LLM_API_KEY = _ler("LLM_API_KEY")
LLM_MODEL = _ler("LLM_MODEL")
LLM_BASE_URL = _ler("LLM_BASE_URL").rstrip("/")  # gateway compatível (ex.: FIAP AI Gateway)
# Só para modelos de raciocínio com LLM_PROVIDER=openai: minimal, low, medium ou high.
LLM_REASONING_EFFORT = _ler("LLM_REASONING_EFFORT").lower()

# Agente: quantas rodadas de ferramenta o LLM pode fazer antes de desistir
AGENTE_MAX_PASSOS = int(_ler("AGENTE_MAX_PASSOS", "5"))

# Base de conhecimento: score mínimo (0 a 1) para um trecho valer como evidência
KB_SCORE_MINIMO = float(_ler("KB_SCORE_MINIMO", "0.22"))

# Cupons emitidos pelo agente (a API da Quantum não tem coleção de cupons)
CUPONS_PATH = BASE_DIR / "data" / "cupons.json"
if _ler("QC_DEMO") == "1":
    from tempfile import TemporaryDirectory
    _demo = TemporaryDirectory(prefix="qc03-demo-")
    CUPONS_PATH = Path(_demo.name) / "cupons.json"

if LLM_PROVIDER not in {"mock", "openai", "anthropic", "gemini"}:
    raise ValueError(
        f"LLM_PROVIDER inválido: {LLM_PROVIDER!r}. Use 'mock', 'openai', 'anthropic' ou 'gemini'."
    )
