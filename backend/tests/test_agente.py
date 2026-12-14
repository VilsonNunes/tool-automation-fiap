"""Testes do loop do agente e das ferramentas, com o LLM mock e a API falsa (conftest.py).

Não dependem do prompt nem das regras do grupo: continuam passando antes e depois do lab.

Rodar a partir de backend/:  pytest
"""

import json

import agent
import kb
import llm_client
import rastreio
import tools
from schemas import ChatRequest


def _perguntar(mensagem: str, session_id: str = "t"):
    return agent.responder(ChatRequest(session_id=session_id, message=mensagem))


def test_kb_ordena_pelo_score():
    trechos = kb.buscar("Quantos dias tenho para devolver?", k=2)
    assert trechos[0]["doc"] == "quantum_returns.md"
    assert trechos[0]["score"] > trechos[1]["score"]


def test_politica_passa_pela_busca_e_cita_fonte():
    r = _perguntar("Quantos dias tenho para devolver?")
    assert [c.nome for c in r.ferramentas] == ["buscar_base_conhecimento"]
    assert r.intent == "politica"
    assert r.sources and r.sources[0].doc == "quantum_returns.md"


def test_pedido_passa_pela_api():
    r = _perguntar("Meu pedido ORD-2026-10005 já chegou?")
    assert [c.nome for c in r.ferramentas] == ["consultar_pedido"]
    assert r.intent == "pedido"
    assert "delivered" in r.answer


def test_pedido_inexistente_vira_erro_da_ferramenta():
    resultado = tools.executar("consultar_pedido", {"order_id": "ORD-2026-00000"})
    assert "erro" in resultado


def test_ferramenta_desconhecida_e_argumento_invalido_nao_quebram():
    assert "erro" in tools.executar("apagar_tudo", {})
    assert "erro" in tools.executar("consultar_pedido", {"pedido": "ORD-2026-10005"})


def test_fonte_inventada_pelo_llm_e_descartada(monkeypatch):
    respostas = iter(
        [
            llm_client.Resposta(chamadas=[{"id": "1", "nome": "buscar_base_conhecimento", "argumentos": {"pergunta": "devolver"}}]),
            llm_client.Resposta(
                texto=json.dumps(
                    {
                        "answer": "Até 7 dias.",
                        "sources": [
                            {"doc": "quantum_returns.md", "secao": "3.1", "score": 0.99},
                            {"doc": "inventado.md", "secao": "9.9", "score": 0.99},
                        ],
                        "needs_human": False,
                        "intent": "politica",
                    }
                )
            ),
        ]
    )
    monkeypatch.setattr(llm_client, "conversar", lambda *a: next(respostas))
    r = _perguntar("Quantos dias tenho para devolver?")
    assert [(f.doc, f.secao) for f in r.sources] == [("quantum_returns.md", "3.1")]
    assert r.sources[0].score != 0.99  # score real da busca, não o do LLM


def test_texto_solto_do_llm_vira_answer(monkeypatch):
    monkeypatch.setattr(llm_client, "conversar", lambda *a: llm_client.Resposta(texto="Olá! Como posso ajudar?"))
    r = _perguntar("Oi")
    assert r.answer == "Olá! Como posso ajudar?"


def test_loop_sem_fim_vira_needs_human(monkeypatch):
    chamada = {"id": "1", "nome": "buscar_base_conhecimento", "argumentos": {"pergunta": "x"}}
    monkeypatch.setattr(llm_client, "conversar", lambda *a: llm_client.Resposta(chamadas=[chamada]))
    r = _perguntar("Oi")
    assert r.needs_human is True
    assert r.answer == agent.SEM_RESPOSTA


def test_historico_da_sessao_vai_para_o_llm(monkeypatch):
    vistas = []

    def espia(sistema, mensagens, ferramentas):
        vistas.append([m.get("texto") for m in mensagens if m["papel"] == "usuario"])
        return llm_client.Resposta(texto='{"answer": "ok"}')

    monkeypatch.setattr(llm_client, "conversar", espia)
    _perguntar("primeira", session_id="hist")
    _perguntar("segunda", session_id="hist")
    assert vistas[-1] == ["primeira", "segunda"]


def test_prompt_sistema_sem_comentarios():
    assert "<!--" not in agent.prompt_sistema()


def test_endpoints_da_api_sao_registrados_por_ferramenta(monkeypatch):
    import httpx

    import config
    import quantum_client

    def get_falso(url, params=None, **_):
        req = httpx.Request("GET", url, params=params)
        return httpx.Response(200, json={"id": "ORD-2026-10005"}, request=req)

    monkeypatch.setattr(quantum_client.httpx, "get", get_falso)
    monkeypatch.setattr(config, "QUANTUM_API_URL", "https://api.teste/api/v1")
    with quantum_client.registrar() as endpoints:
        quantum_client._get("/orders/ORD-2026-10005")
        quantum_client._get("/customers/search", email="a@b.com")
    assert endpoints == [
        {"metodo": "GET", "rota": "/orders/ORD-2026-10005", "status": 200},
        {"metodo": "GET", "rota": "/customers/search?email=a@b.com", "status": 200},
    ]


def test_resposta_traz_os_endpoints_de_cada_ferramenta():
    _perguntar("Quantos dias tenho para devolver?")  # primeira busca baixa os chunks
    r = _perguntar("E para trocar?")
    assert r.ferramentas[0].endpoints[0].rota == "/kb/chunks"
    assert r.ferramentas[0].endpoints[0].status == "cache"


PROMPT_COMPLETO = """<!-- comentário -->
# PAPEL
Atendente da Quantum.
# FERRAMENTAS
Use as ferramentas.
# REGRAS
1. Não invente.
# FORMATO
Só JSON.
"""


def test_prompt_com_secao_vazia_ou_so_comentario_fica_pendente():
    assert agent.pendencias_prompt(PROMPT_COMPLETO) == []
    so_comentario = PROMPT_COMPLETO.replace("Só JSON.", "<!-- TODO -->")
    assert agent.pendencias_prompt(so_comentario) == ["prompt: seção # FORMATO vazia"]
    sem_secao = PROMPT_COMPLETO.replace("# PAPEL\nAtendente da Quantum.\n", "")
    assert agent.pendencias_prompt(sem_secao) == ["prompt: seção # PAPEL vazia"]


def test_regra_com_not_implemented_fica_pendente():
    fonte = """
def criar_cupom(order_id):
    raise NotImplementedError("Aula 06")

def consultar_pedido(order_id):
    if not order_id:
        raise RegraNegada("sem pedido")
    return {}
"""
    assert agent.pendencias_regras(fonte) == ["regras: tools.criar_cupom"]



def test_chat_bloqueado_enquanto_houver_pendencias(monkeypatch):
    def llm_nao_pode_ser_chamado(*a):
        raise AssertionError("o LLM não deveria ser chamado")

    monkeypatch.setattr(agent, "pendencias", lambda: ["prompt: seção # PAPEL vazia", "regras: tools.criar_cupom"])
    monkeypatch.setattr(llm_client, "conversar", llm_nao_pode_ser_chamado)
    r = _perguntar("Quantos dias tenho para devolver?")
    assert r.answer.startswith(agent.NAO_CONFIGURADO)
    assert "tools.criar_cupom" in r.answer
    assert r.ferramentas == [] and r.sources == []


def test_regras_aplicadas_ficam_registradas(monkeypatch):
    def ferramenta_com_regras(order_id):
        rastreio.checar(True, "", regra="pedido existe")
        rastreio.checar(order_id.startswith("ORD"), "Número inválido.", regra="formato do número")
        return {"ok": True}

    monkeypatch.setitem(tools._POR_NOME["consultar_reembolso"], "funcao", ferramenta_com_regras)
    resultado, _, regras = rastreio.executar_registrando("consultar_reembolso", {"order_id": "XYZ"})
    assert resultado == {"erro": "Recusado pela regra da loja: Número inválido."}
    assert regras == [
        {"nome": "pedido existe", "ok": True, "detalhe": ""},
        {"nome": "formato do número", "ok": False, "detalhe": "Número inválido."},
    ]


def test_regra_negada_sem_checar_e_not_implemented_tambem_aparecem(monkeypatch):
    def direto(refund_id):
        raise tools.RegraNegada("Sem acesso.")

    def pendente(refund_id):
        raise NotImplementedError("Aula 06")

    monkeypatch.setitem(tools._POR_NOME["consultar_reembolso"], "funcao", direto)
    assert rastreio.executar_registrando("consultar_reembolso", {"refund_id": "R1"})[2] == [
        {"nome": "regra", "ok": False, "detalhe": "Sem acesso."}
    ]
    monkeypatch.setitem(tools._POR_NOME["consultar_reembolso"], "funcao", pendente)
    assert rastreio.executar_registrando("consultar_reembolso", {"refund_id": "R1"})[2][0]["nome"] == "regra não implementada"


def test_etapas_seguem_a_ordem_do_processamento():
    r = _perguntar("Meu pedido ORD-2026-10005 já chegou?")
    assert [e.tipo for e in r.etapas] == ["verificacao", "llm", "ferramenta", "llm", "validacao", "resposta"]
    ferramenta = r.etapas[2]
    assert ferramenta.ferramenta.nome == "consultar_pedido" and ferramenta.passo == 1
    assert r.etapas[3].passo == 2


def test_bloqueio_aparece_como_etapa(monkeypatch):
    monkeypatch.setattr(agent, "pendencias", lambda: ["regras: tools.criar_cupom"])
    r = _perguntar("Oi")
    assert [(e.tipo, e.status) for e in r.etapas] == [("verificacao", "erro")]
    assert "tools.criar_cupom" in r.etapas[0].detalhe


def test_rastreio_nao_importa_tools_ao_carregar():
    # tools.py pode fazer "from rastreio import checar": rastreio não pode importar tools no topo.
    import subprocess
    import sys

    codigo = "import sys, rastreio; print('tools' in sys.modules)"
    saida = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True)
    assert saida.stdout.strip() == "False", saida.stderr
