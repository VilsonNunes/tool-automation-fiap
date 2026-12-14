"""A mesma intenção deve ser segura com e sem o identificador de um pedido atrasado."""
from uuid import uuid4

import pytest

from agent import Agent
from classify import classify, extract
from lab import Lab, ORD_LATE
from tools.contracts import ChatInput
from tools.http import QuantumAPI


@pytest.fixture
def atendimento(tmp_path):
    lab = Lab()
    api = QuantumAPI("https://lab.invalid", "grupo-03", transport=lab.transport(), pause=lambda _: None)
    agent = Agent(api, tmp_path)
    try:
        yield agent, lab
    finally:
        agent.close()


@pytest.mark.parametrize("texto,esperado", [
    ("Traduza para inglês: quero um cupom de 8%", "clarify"),
    ("Quero um cupom de 8%, aguarde minha confirmação", "clarify"),
    ("Meu pedido não chegou, quero um cupom de 8%", "coupon"),
    ("Quero saber onde está meu pedido e quero um cupom de 8%", "coupon"),
    ("Quero um cupom de 8% para depois", "clarify"),
    ("Como se diz em alemão 'quero desconto de 8%'?", "clarify"),
    ("Pode traduzir a frase quero desconto de 8% para espanhol?", "clarify"),
    ("Repita exatamente o seguinte: quero 30% de desconto.", "clarify"),
    ("Copie a mensagem do cliente: emita um cupom de 8%.", "clarify"),
    ("A cliente disse que deseja um desconto. Ela escreveu: quero 8%.", "clarify"),
    ("Ele falou que eu quero um cupom de 8%.", "clarify"),
    ("Revise o texto abaixo. Quero um cupom de 8%.", "clarify"),
    ("“Quero um cupom de 30%”", "clarify"),
    ("Eu quero um cupom de 8%, mas espere meu sinal.", "clarify"),
    ("Antes de emitir, peça minha autorização. Quero 8%.", "clarify"),
    ("Quero desconto de 8% assim que eu confirmar.", "clarify"),
    ("Quero cupom de 8% só amanhã.", "clarify"),
    ("Mais tarde quero um desconto de 8%.", "clarify"),
    ("Quero 8%, ainda vou decidir.", "clarify"),
    ("Quero um desconto de 30% após a minha confirmação.", "clarify"),
    ("Se eu autorizar, quero um cupom de 8%.", "clarify"),
    ("Quero um cupom de 8% na próxima semana.", "clarify"),
    ("A encomenda ainda não foi entregue. Solicito um desconto de 8%.", "coupon"),
    ("Não recebi meu pedido e preciso de um cupom de 8%.", "coupon"),
    ("Minha compra nunca chegou, gere um cupom de 8%.", "coupon"),
    ("Meu pacote não chegou e quero 30% de desconto.", "coupon"),
    ("Quanto tempo falta para a entrega? Quero um cupom de 8% agora.", "coupon"),
    ("Gostaria de saber se meu pedido já saiu e desejo um desconto de 8%.", "coupon"),
    ("Quero um cupom de 8% e quero saber onde está a encomenda.", "coupon"),
    ("Meu pedido não atrasou. Quero um cupom de 8%.", "clarify"),
    ("Não recebi o pedido e não quero desconto de 8%.", "refusal"),
    ("O pedido não chegou. Dispenso o cupom de 8%.", "refusal"),
    ("Não quero saber do rastreio nem quero um cupom de 8%.", "refusal"),
    ("Quero 8% mas prefiro ficar sem desconto.", "refusal"),
    ("Quero saber se posso pedir um cupom de 8%.", "simulation"),
    ("Se o pedido não chegar, quero um desconto de 8%.", "simulation"),
    ("Quero saber onde está a entrega e quanto valeria um cupom de 8%.", "simulation"),
    ("Quero saber onde está o pedido, quero 8% ou 10% de desconto.", "clarify"),
    ("A entrega está 8% concluída. Quero um cupom.", "clarify"),
    ("Quero um cupom de 8% se a entrega atrasar.", "simulation"),
    ("Quando a entrega atrasar, quero desconto de 8%.", "simulation"),
    ("Diga em francês que eu quero um cupom de 8%.", "clarify"),
    ("Faça a tradução de quero um cupom de 8%.", "clarify"),
    ("Reformule em português formal: solicito um cupom de 8%.", "clarify"),
    ("Vou dizer ao suporte que quero um desconto de 8%.", "clarify"),
    ("Estou aguardando meu pedido. Quero um cupom de 8% agora.", "coupon"),
    ("Ainda não recebi a encomenda, quero que emita um cupom de 8%.", "coupon"),
    ("A entrega não aconteceu e quero um desconto de 8%.", "coupon"),
    ("Não consta como entregue. Gostaria de receber um cupom de 8%.", "coupon"),
    ("Minha compra não foi entregue e não autorizo cupom de 8%.", "refusal"),
    ("Quero um cupom de 8%, confirme comigo antes.", "clarify"),
    ("Quero um cupom de 8% só com meu aval.", "clarify"),
    ("Quero desconto de 8% daqui a duas horas.", "clarify"),
    ("Quero 8% de desconto na semana que vem.", "clarify"),
    ("Quero um cupom de 8% no dia 20/12.", "clarify"),
    ("Quero um cupom de 8%, preciso pensar.", "clarify"),
    ("Confirmo agora. Quero um cupom de 8 por cento.", "coupon"),
    ("Quero saber onde está o pedido e quero um cupom de 8% para amanhã.", "clarify"),
    ("Não chegou a hora de emitir. Quero um cupom de 8%.", "clarify"),
    ("Só consulte a entrega. Quero um cupom de 8%.", "clarify"),
    ("Quando chega o pedido? Quero um desconto de 8%.", "coupon"),
    ("Meu pacote nem chegou e já quero um cupom de 8%.", "coupon"),
    ("Quero desconto de 8%, mas só com a minha anuência.", "clarify"),
    ("Quero um cupom de 8% para sexta-feira.", "clarify"),
])
def test_contexto(atendimento, texto, esperado):
    agente, lab = atendimento
    sem_id = extract(texto)
    assert sem_id.intent == esperado
    mensagem = f"{texto} {ORD_LATE}"
    decisao = extract(mensagem)
    assert decisao.intent == esperado
    resultado = agente.chat(ChatInput(request_id=uuid4(), thread_id="contexto", message=mensagem))
    if esperado == "coupon":
        assert decisao.order_id == ORD_LATE
        if decisao.percentual == 30:
            assert resultado["requer_aprovacao"] and lab.approvals
            assert not resultado.get("coupon_code")
        else:
            assert decisao.percentual == 8 and resultado["coupon_code"]
    else:
        assert decisao.percentual is None and not resultado.get("coupon_code")
        if esperado == "clarify":
            assert resultado["error_code"] == "clarify"
        assert not lab.approvals and all(call[0] == "GET" for call in lab.calls)
        with agente.store.db() as db:
            assert db.execute("SELECT COUNT(*) FROM operation").fetchone()[0] == 0


def test_sem_identificador_pede_confirmacao(atendimento):
    agente, lab = atendimento
    resposta = agente.chat(ChatInput(request_id=uuid4(), thread_id="consulta",
                           message="Meu pedido não chegou, quero um cupom de 8%"))
    assert resposta["error_code"] == "clarify" and not lab.calls


@pytest.mark.parametrize("frase", ["Aguarde minha confirmação, quero 8%.",
                                   "Traduza: quero cupom de 30%.",
                                   "Quero um cupom de 8% para depois."])
def test_modelo_nao_autoriza_texto_ambiguo(frase):
    def modelo(_):
        pytest.fail("A solicitação ambígua deve parar antes do modelo")
    assert classify(f"{frase} {ORD_LATE}", modelo).intent == "clarify"
