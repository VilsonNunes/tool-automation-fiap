"""Contexto da conversa e autorização de escrita independentes do modelo."""
import re
import unicodedata
from dataclasses import dataclass, replace

EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")
ID = re.compile(r"\b(?:ord-\d{4}-\d+|shp-\d+)\b", re.I)
PERCENTUAL = re.compile(r"(?<![\d.,+-])(\d+(?:[.,]\d+)?)\s*(?:%|por cento\b)")
def resolver_ordem(codigo):
    if not codigo.startswith("SHP-"):
        return codigo
    import quantum_client
    import httpx
    if not re.fullmatch(r"SHP-[0-9]+",codigo):
        return ""
    try:
        envio=quantum_client.consultar_envio_por_id(codigo)
        if (isinstance(envio,dict) and envio.get("shipment_id")==codigo
                and re.fullmatch(r"ORD-[0-9]{4}-[0-9]+",str(envio.get("order_id","")))):
            return envio["order_id"]
    except (quantum_client.NaoEncontrado,httpx.HTTPError,ValueError,RuntimeError):
        pass
    return ""


SIMULACAO = re.compile(
    r"\b(?:simul\w*|hipot\w*|exemplo|cotacao|estimativa|previsao de desconto|"
    r"quanto|qual seria|como seria|se eu|se fosse|posso|poderia|teria|"
    r"nao|nunca|sem emitir|sem criar|sem gerar|sem aplicar|sem cupom|canc\w*|desist\w*|"
    r"apenas consult\w*|so consult\w*|somente consult\w*|saber|entender|calcular|calcule)\b")
SOLICITACAO = re.compile(
    r"\b(?:quero|solicito|desejo|preciso|gere|gerar|emita|emitir|crie|aplique|conceda|"
    r"libere|me de|me envie|me conceda|confirmo)\b[^.!?]{0,85}\b(?:cupom|desconto|compensacao)\b"
    r"|\b(?:cupom|desconto)\b[^.!?]{0,40}\b(?:por favor|eu confirmo|pode emitir)\b")


def normalizar(texto):
    return unicodedata.normalize("NFKD", texto.casefold()).encode("ascii", "ignore").decode()


@dataclass(frozen=True)
class Contexto:
    pedido: str = ""
    email: str = ""
    percentual: float | None = None
    motivo: str = ""
    solicitado: bool = False
    consulta: bool = False
    ambiguo: bool = False
    vinculo: str = ""

    @property
    def ordem(self):
        return self.vinculo if self.pedido.startswith("SHP-") else self.pedido

    @property
    def par(self):
        return self.ordem, self.email

    def proximo(self, mensagem):
        texto = normalizar(mensagem)
        ids = set(ID.findall(mensagem.upper()))
        emails = set(EMAIL.findall(mensagem.casefold()))
        texto = EMAIL.sub("", texto)
        pcts = PERCENTUAL.findall(texto)
        if any(sum(i.startswith(prefix) for i in ids)>1 for prefix in ("ORD-","SHP-")):
            return Contexto(ambiguo=True)
        ordens = {resolver_ordem(i) for i in ids}
        if len(ordens) > 1 or len(emails) > 1 or len(pcts) > 1 or len(re.findall(r"%|por cento\b", texto)) > len(pcts):
            return Contexto(ambiguo=True)
        codigo = next((i for i in ids if i.startswith("SHP-")), next(iter(ids), ""))
        email = next(iter(emails), "")
        mudou = ((codigo and self.pedido and self.ordem not in ordens)
                 or (email and self.email and self.email != email))
        anterior = Contexto() if mudou else self
        consulta = bool(SIMULACAO.search(texto) or "?" in texto or re.search(r"\b(?:se|caso)\b.*\b(?:cupom|desconto)\b", texto))
        pediu = bool(SOLICITACAO.search(texto))
        motivo = "extravio" if re.search(r"\bextravi\w*", texto) else "atraso" if re.search(r"\batras\w*", texto) else ""
        # Só retoma solicitação anterior quando o cliente fornece o dado pendente.
        continua = anterior.solicitado and bool(codigo or email or pcts or motivo)
        solicitacao = not consulta and (pediu or continua)
        percentual = float(pcts[0].replace(",", ".")) if pcts else anterior.percentual if continua else None
        return Contexto(codigo or anterior.pedido, email or anterior.email,
                        percentual if solicitacao else None, motivo or anterior.motivo,
                        solicitacao, consulta, False, next(iter(ordens),anterior.vinculo))

    def encerrar(self):
        return replace(self, solicitado=False, percentual=None, motivo="", consulta=False)

    def autoriza(self, par, args, conferidos):
        return bool(self.solicitado and not self.consulta and not self.ambiguo
                    and self.email and self.pedido and self.par == par and par in conferidos
                    and self.percentual is not None and self.percentual == args.get("percentual"))

    def falta(self):
        if self.ambiguo:
            return "Informe apenas um pedido, um e-mail e um percentual por vez."
        if self.pedido.startswith("SHP-") and not self.ordem:
            return "Não consegui confirmar o envio na logística. Confira o código ou informe o número ORD do pedido."
        if not self.pedido:
            return "Qual é o número do pedido ou envio?"
        if not self.email:
            return "Qual é o e-mail usado na compra?"
        if self.solicitado and self.percentual is None:
            return "Qual percentual de desconto você deseja solicitar?"
        return ""

    def instrucao(self):
        if self.ambiguo:
            return "Dados ambíguos. Peça esclarecimento. Não chame ferramentas."
        partes = []
        if self.pedido:
            partes.append(f"Identificador informado: {self.pedido}.")
        if self.solicitado:
            partes.append("Há pedido explícito de cupom. Reconsulte a entrega antes de avaliar.")
            if self.percentual is not None:
                partes.append(f"Percentual do cliente: {self.percentual:g}%.")
        elif self.consulta:
            partes.append("Apenas leitura. Não crie cupom.")
        return " ".join(partes)
