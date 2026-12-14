"""Base de conhecimento das políticas da Quantum Commerce. Pronto: não precisa mexer.

Os 42 trechos vêm de GET /api/v1/kb/chunks (um por seção "## " de cada documento) e ficam em
memória depois da primeira busca. A busca é lexical (TF-IDF com cosseno), sem dependências
pesadas: o foco desta aula são as ferramentas do agente, não os embeddings.

CLI:
    python kb.py "Quantos dias tenho para devolver?"
"""

import math
import re
import sys
import unicodedata
from collections import Counter
from functools import lru_cache

import config
import quantum_client

_PALAVRA = re.compile(r"[a-z0-9]+")

_STOPWORDS = set(
    """a ao aos as com da das de do dos e é em na nas no nos o os ou para pela pelo por que se
    sem um uma uns umas meu minha meus minhas seu sua seus suas eu voce voces ele ela isso esse
    essa este esta qual quais como quando onde mais menos ja nao sim foi ser ter tem tenho pra""".split()
)


def _termos(texto: str) -> list[str]:
    """Minúsculas, sem acento, sem stopwords e com um radical simples (5 letras)."""
    texto = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return [p[:5] for p in _PALAVRA.findall(texto) if p not in _STOPWORDS and len(p) > 1]


@lru_cache(maxsize=1)
def _indice() -> tuple[list[dict], list[dict[str, float]], dict[str, float]]:
    trechos = quantum_client.chunks_kb()
    docs = [Counter(_termos(f"{t['titulo']} {t['texto']}")) for t in trechos]
    df = Counter(termo for d in docs for termo in d)
    idf = {termo: math.log(1 + len(docs) / n) for termo, n in df.items()}
    vetores = []
    for d in docs:
        v = {termo: (1 + math.log(tf)) * idf[termo] for termo, tf in d.items()}
        norma = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vetores.append({termo: x / norma for termo, x in v.items()})
    return trechos, vetores, idf


def buscar(pergunta: str, k: int = 3) -> list[dict]:
    """Os k trechos mais parecidos com a pergunta, do maior para o menor score (0 a 1).

    Cada item: {"doc", "secao", "titulo", "categoria", "versao", "vigencia", "texto", "score"}.
    """
    if _indice.cache_info().currsize:
        # Os trechos já foram baixados de /kb/chunks numa busca anterior e estão em memória.
        quantum_client.anotar("GET", "/kb/chunks", "cache")
    trechos, vetores, idf = _indice()
    q = {t: (1 + math.log(tf)) * idf[t] for t, tf in Counter(_termos(pergunta)).items() if t in idf}
    norma = math.sqrt(sum(x * x for x in q.values())) or 1.0
    scores = [sum(v.get(t, 0.0) * x / norma for t, x in q.items()) for v in vetores]
    ordem = sorted(range(len(trechos)), key=lambda i: -scores[i])[:k]
    campos = ("doc", "secao", "titulo", "categoria", "versao", "vigencia", "texto")
    return [{**{c: trechos[i][c] for c in campos}, "score": round(scores[i], 4)} for i in ordem]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print('Uso: python kb.py "Quantos dias tenho para devolver?"')
        sys.exit(2)
    for pos, t in enumerate(buscar(sys.argv[1], k=5), start=1):
        marca = "ok " if t["score"] >= config.KB_SCORE_MINIMO else "   "
        print(f"{pos}. {marca}{t['score']:.3f}  {t['doc']} · {t['secao']} · {t['titulo']}")
    print(f"\n(KB_SCORE_MINIMO atual: {config.KB_SCORE_MINIMO:.2f})")
