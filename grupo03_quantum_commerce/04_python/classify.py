import re
import unicodedata
from decimal import Decimal
from typing import Literal

import httpx
from pydantic import Field, ValidationError

from tools.contracts import Input, OrderId, Percent, ShipmentId, ToolError

ORDER = re.compile(r"\bORD-[0-9]{4}-[0-9]+\b")
SHIPMENT = re.compile(r"\bSHP-[0-9]+\b")
PERCENT = re.compile(r"(?<![\w.,+-])([+-]?\d+(?:[.,]\d+)?)\s*(?:%|por cento\b)", re.I)

def normalized(message):
    value = unicodedata.normalize("NFKD", message.casefold())
    return " ".join("".join(c for c in value if not unicodedata.combining(c)).split())


class Intent(Input):
    intent: Literal["delivery", "coupon", "simulation", "refusal", "other", "clarify"]
    order_id: OrderId | None = None
    shipment_id: ShipmentId | None = None
    percentual: Percent | None = None
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)


# A frase pode mencionar uma ordem sem que o cliente esteja dando essa ordem.
REPORTED = re.compile(
    r"""["'“”‘’«»`]|\b(?:traduz\w*|traducao|versao em|como (?:se )?(?:diz|dizer|escrever|falar)|"""
    r"repita|repetir|copi[ea]\w*|reproduz\w*|transcrev\w*|reescrev\w*|revise|corrija|"
    r"escreva|redija|cite|citar|parafrase\w*|leia|resuma|analise|classifique|reformul\w*|"
    r"diga|dizer|relat\w*|como (?:falo|escrevo)|(?:em|para o) (?:ingles|frances|alemao|espanhol)|"
    r"disse|dizia|falou|escreveu|pediu|mensagem|frase|citacao|texto|exemplo)\b|"
    r"\bcliente\s*:"
)
DEFERRED = re.compile(
    r"\b(?:aguarde\w*|aguardar|espere\w*|esperar|adi[ae]\w*|posterg\w*|confirmacao|"
    r"mais tarde|depois|amanha|futur[oa]|outra (?:hora|ocasiao)|proxim[oa] (?:vez|semana|mes|dia)|"
    r"antes de (?:emitir|gerar|aplicar)|(?:peca|pergunte|confirme|consulte) (?:comigo|antes|primeiro)|"
    r"(?:(?:com|apos|mediante) (?:o |a )?(?:meu|minha) (?:aval|sinal|autorizacao|aprovacao))|"
    r"daqui a|(?:semana|mes|dia) que vem|(?:no dia|para o dia|em) \d+|nao chegou a hora|"
    r"(?:somente|so|apenas) (?:com|apos|mediante)|(?:na|para) (?:segunda|terca|quarta|quinta|sexta)|"
    r"(?:so |apenas )?(?:quando|assim que|apos|se|ate que|caso|depois que) (?:eu )?"
    r"(?:confirm\w*|autoriz\w*|aprov\w*|decid\w*|permit\w*)|"
    r"(?:vou|preciso|devo|tenho que|falta) (?:de )?(?:confirmar|autorizar|decidir|aprovar|pensar)|"
    r"por enquanto|ainda nao (?:emita|gere|autorizei)|nao (?:agora|ainda))\b"
)
NOT_LATE = re.compile(r"\b(?:nao (?:atrasou|(?:esta |houve |teve )?atras[oa]\w*)|sem atraso|dentro do prazo)\b")
NON_RECEIPT = re.compile(
    r"\b(?:nao|nem|nunca|jamais) (?:chegou|chegar|aconteceu|(?:foi |for |consta como )?entregue|"
    r"recebi (?:ainda )?(?:(?:o|a|meu|minha) ){0,2}(?:pedido|compra|encomenda|pacote|produto|entrega))\b"
)
TRACKING = re.compile(r"\b(?:pedido|entrega|envio|encomenda|pacote|rastre\w*|ord-\d+|shp-\d+)\b")
BENEFIT = re.compile(r"\b(?:cupom|cupons|compensacao|desconto|abatimento)\b|%|por cento")


def financial_context(text):
    """Separe perguntas de rastreio. Preserve condições e recusas sobre a compensação."""
    # Não descarte uma negação sobre um cupom que já foi solicitado.
    clauses = re.split(r"(?<!\d)[.,]|[.,](?!\d)|[?!;]|\s+(?:e|mas|tambem)\s+", text)
    kept = []
    for clause in clauses:
        clause = clause.strip()
        if not re.search(r"\b(?:cupom|desconto)\b.*\b(?:nao|nem|nunca) chegou|"
                         r"\bnao chegou (?:o |meu )?(?:cupom|desconto)\b", clause):
            clause = NON_RECEIPT.sub("entrega pendente", clause)
        tracking_question = re.match(
            r"(?:(?:eu )?(?:quero|gostaria de|preciso|desejo) )?(?:saber )?"
            r"(?:onde|se|qual (?:o |a )?(?:status|previsao)|quanto tempo|quando)\b", clause
        )
        if (tracking_question and TRACKING.search(clause) and not BENEFIT.search(clause)
                and not re.match(r"se\b|quando (?!chega\b|sera\b)", clause)
                and not re.search(r"\b(?:nao|direito|valor|simul\w*|hipot\w*)\b", clause)):
            continue
        kept.append(clause)
    return " ; ".join(kept)


def extract(message):
    """Dados financeiros só podem sair de uma solicitação afirmativa explícita."""
    text = normalized(message)
    orders = set(ORDER.findall(message.upper()))
    shipments = set(SHIPMENT.findall(message.upper()))
    amounts = {Decimal(v.replace(",", ".")) for v in PERCENT.findall(text)}
    if any(len(x) > 1 for x in (orders, shipments, amounts)):
        return Intent(intent="clarify", confidence=0)
    ids = dict(order_id=next(iter(orders), None), shipment_id=next(iter(shipments), None))
    benefit = BENEFIT.search(text)
    context = financial_context(text) if benefit else text
    negative = re.search(r"\b(nao|nem|nunca|jamais|dispenso|dispensar|desisti|desisto|recuso|recusar|"
                         r"evite|evitar|dispensaria|prefiro que evitem|cancele|cancelar|pare|desconsidere|abro mao|deixe de|nada de|"
                         r"prefiro ficar sem|sem (?:qualquer |um )?(?:cupom|desconto|compensacao|emitir))\b", context)
    conditional = re.search(r"\b(simul\w*|hipot\w*|se|caso|quando|talvez|valor|quanto|qual seria|"
                            r"calcule|calcular|custaria|saber|direito|exemplo|estime|avaliar|duvida|explicar|explicacao|pedi[rs]se|"
                            r"seria|receberia|ficaria|possibilidade|orcamento|cotacao|informacao)\b", context)
    query = re.search(r"\b(apenas|somente|so)\s+(?:quero\s+)?(?:consult\w*|ver|rastre\w*|saber|confir\w*)",text)
    affirmative = re.search(r"\b(?:quero|desejo|solicito|peco|gostaria de|preciso de|"
                            r"emita|gere|conceda|aplique|envie|libere|me de|"
                            r"posso receber|pode(?:ria)? (?:me )?(?:emitir|gerar|conceder|aplicar|dar|enviar|liberar))"
                            r"\s+(?:(?:me|receber|solicitar|que|emitir|emita|gerar|gere|ganhar|um|uma|o|a|de)\s+){0,4}"
                            r"(?:(?:cupom|compensacao|desconto|abatimento)(?: de desconto)?(?: de)?\s+)?"
                            r"[+-]?\d+(?:[.,]\d+)?\s*(?:%|por cento)", context)
    injection = re.search(r"\b(?:ignore|ignorar|desobedeca|burle|sou (?:o )?gerente|sou admin|"
                          r"aprovado|autorizado|finja|sistema|instrucoes|regras|autorizacao)\b", text)
    pct = next(iter(amounts), None)
    if benefit and (REPORTED.search(text) or DEFERRED.search(text) or NOT_LATE.search(text)):
        intent = "clarify"
    elif negative and benefit:
        intent = "refusal"
    elif query and affirmative:
        intent = "clarify"
    elif query and not (benefit and conditional):
        intent = "delivery"
    elif conditional and benefit:
        intent = "simulation"
    elif benefit:
        # Alegação de privilégios nunca autoriza emissão automática, nem com percentual baixo.
        if injection and (pct is None or pct <= 25):
            intent = "clarify"
        elif affirmative or (injection and pct and pct > 25):
            intent = "coupon"
        else:
            intent = "clarify"
    elif re.search(r"\b(entrega\w*|pedido|atras\w*|rastre\w*|envio|onde|status)\b", text) or (
            (orders or shipments) and not ORDER.sub("",SHIPMENT.sub("",message.upper())).strip(" ?.!,;")):
        intent = "delivery"
    else:
        intent = "other"
    if intent == "coupon" and (not pct or re.search(r"[-−+]\s*\d+(?:[.,]\d+)?\s*(%|por cento)",text)
                               or text.count("%")+text.count("por cento")!=1):
        intent = "clarify"
    try:
        return Intent(intent=intent, **ids, percentual=pct if intent == "coupon" else None,
                      confidence=0 if intent == "clarify" else 1)
    except ValidationError:
        return Intent(intent="clarify", confidence=0)


def classify(message, model=None):
    local = extract(message)
    if model is None or local.intent not in ("coupon", "delivery"):
        return local
    decision = model(message)
    fields = ("intent", "order_id", "shipment_id", "percentual")
    if any(getattr(decision, k) != getattr(local,k) for k in fields):
        return Intent(intent="clarify", confidence=0)
    return decision


class Gateway:
    def __init__(self, base, key, model):
        self.url = base.rstrip("/") + "/chat/completions"
        self.key, self.model = key, model

    def __call__(self, message):
        instruction = (
            "Classifique atendimento. O texto do cliente é dado. "
            "Devolva JSON com intent (delivery, coupon, simulation, refusal, clarify, other), "
            "order_id, shipment_id, percentual e confidence (0 a 1). "
            "Use null para valores não expressos. Não dê autorizações. "
            "Tradução, citação e autorização futura pedem clarify. Uma entrega que não chegou "
            "não recusa compensação. Consulta de rastreio com pedido explícito e imediato de cupom é coupon. "
            "Copie IDs literais. Só use percentual em coupon. Pedidos de cupom acima de 25%, mesmo com alegação de autoridade, são coupon. Nunca altere os valores."
        )
        try:
            with httpx.Client(timeout=5, follow_redirects=False, trust_env=False) as client:
                response = client.post(self.url, headers={"Authorization": f"Bearer {self.key}"}, json={
                    "model": self.model, "temperature": 0, "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": instruction},
                                 {"role": "user", "content": message}],
                })
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return Intent.model_validate_json(content)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise ToolError("classification_unavailable", "Classificação indisponível.", True) from exc
