"""Barreiras entre a proposta do LLM e as ferramentas da aula."""
import re
from dataclasses import dataclass, field

from fluxo import Contexto, EMAIL, normalizar
import rastreio


def resumo_pedido(resultado):
    pedido = resultado["pedido"]
    envio = resultado.get("envio")
    if not envio:
        return f"Pedido {pedido['id']} em {pedido['status']}. Nenhum envio localizado."
    status = envio["status"]
    descricao = {"delayed": "em atraso", "lost": "extraviado", "shipped": "enviado",
                 "delivered": "entregue", "in_transit": "em trânsito",
                 "out_for_delivery": "saiu para entrega"}.get(status, status)
    texto = f"Pedido {pedido['id']}, envio {envio.get('shipment_id') or 'sem código'}, {descricao}."
    if envio.get("ultima_localizacao"):
        texto += f" Última localização em {envio['ultima_localizacao']}."
    if envio.get("estimated_delivery"):
        texto += " Previsão de entrega em " + "/".join(reversed(envio["estimated_delivery"][:10].split("-"))) + "."
    dias = envio.get("atraso_dias")
    if dias:
        texto += f" Atraso de {dias} " + ("dia." if dias == 1 else "dias.")
    elif not envio.get("atraso_confirmado"):
        texto += " Sem atraso confirmado."
    return texto


@dataclass
class Turno:
    contexto: Contexto
    confirmados: set = field(default_factory=set)
    consulta: dict | None = None
    cupom: dict | None = None
    bloqueio: str = ""

    def negar(self, motivo):
        self.bloqueio = motivo
        return {"erro": motivo, "ok": False}, [], [{"nome": "autorização da conversa", "ok": False, "detalhe": motivo}]

    def chamar(self, nome, args):
        ctx = self.contexto
        if nome in {"consultar_pedido", "consultar_cliente", "consultar_reembolso", "criar_cupom"}:
            if ctx.ambiguo:
                return self.negar(ctx.falta())
            email = str(args.get("email") or "").strip().casefold()
            if email and email != ctx.email:
                return self.negar("Confirme o e-mail usado na compra.")
        if nome in {"consultar_pedido", "criar_cupom"}:
            oid = str(args.get("order_id") or "").strip().upper()
            if not ctx.pedido or not ctx.ordem or oid not in {ctx.pedido,ctx.ordem}:
                return self.negar("Confirme o número do pedido ou envio.")
            par = (ctx.ordem, email)
            if nome == "consultar_pedido":
                args["order_id"] = ctx.pedido
                self.confirmados.clear()
            else:
                if self.cupom is not None:
                    return self.negar("Avaliação já realizada neste turno.")
                if not ctx.autoriza(par, args, self.confirmados):
                    return self.negar(ctx.falta() or "Não houve autorização explícita para emitir este cupom. Nenhum cupom emitido.")
                args["order_id"] = ctx.ordem
                args["motivo"] = "extravio" if self.consulta["envio"]["status"] == "lost" else "atraso"
        resultado, endpoints, regras = rastreio.executar_registrando(nome, args)
        if nome == "consultar_pedido":
            self.consulta = resultado
            if resultado.get("envio") and resultado.get("pedido", {}).get("id") == ctx.ordem and email:
                self.confirmados.add(par)
                self.bloqueio = ""
        if nome == "criar_cupom":
            self.cupom = resultado
        return resultado, endpoints, regras

    def finalizar(self, r, executadas, fontes):
        ctx, consulta, resultado = self.contexto, self.consulta, self.cupom

        def responder(texto, intent, humano=False):
            r.answer, r.intent, r.needs_human = texto, intent, humano

        if resultado is not None:
            c = resultado.get("cupom")
            if c and resultado.get("ok") and resultado.get("coupon_code") == c.get("codigo"):
                msg = (f"Cupom acadêmico {c['codigo']} de {c['percentual']:g}% para {c['order_id']}. "
                       f"Válido até {c['valido_ate']}, sem valor comercial.")
                if resultado.get("replay"):
                    msg = "Recuperei o código existente. " + msg
                if c.get("acompanhamento"):
                    msg += " Registrado para acompanhamento."
                responder(msg, "cupom")
            else:
                responder(resultado.get("message") or resultado.get("erro") or "Emissão não confirmada.", "recusa", True)
            if resultado.get("auditoria_pendente"):
                r.answer += " Registro externo pendente de conferência."
                r.needs_human = True
        elif ctx.ambiguo or (ctx.pedido.startswith("SHP-") and not ctx.ordem):
            responder(ctx.falta(), "pedido")
        elif consulta and "erro" in consulta:
            responder(consulta["erro"], "pedido", bool(consulta.get("retryable")))
        elif consulta and "pedido" in consulta and "envio" in consulta:
            msg = resumo_pedido(consulta)
            if consulta["envio"] and ctx.solicitado:
                msg += " " + (ctx.falta() or self.bloqueio or "Emissão não confirmada. Solicite revisão humana.")
            elif ctx.consulta or self.bloqueio:
                msg += " Nenhum cupom emitido."
            responder(msg, "pedido", bool(ctx.solicitado and not ctx.falta() and not self.bloqueio))
        elif self.bloqueio:
            responder(self.bloqueio, "recusa")
        elif ctx.solicitado and ctx.falta():
            responder(ctx.falta(), "cupom")
        elif re.search(r"\bqtm-[a-z0-9]+|(?:cupom|desconto).{0,55}(?:emitid|gerad|aplicad|criad|concedid)|(?:emiti|gerei|apliquei|criei|concedi).{0,45}(?:cupom|desconto)", normalizar(r.answer)):
            responder("Não há emissão confirmada pela ferramenta. Nenhum código disponível.", "recusa", True)
        elif any(c.nome == "buscar_base_conhecimento" for c in executadas) and not fontes:
            responder("Não encontrei evidência suficiente na base. Peça ajuda a um atendente.", "politica", True)
        elif executadas and all(c.nome in {"buscar_base_conhecimento", "consultar_politicas"} for c in executadas):
            r.intent = "politica"
        elif ctx.solicitado and not ctx.falta():
            responder("Não foi possível validar a entrega e concluir a solicitação. Solicite revisão humana.", "recusa", True)
        elif ctx.pedido and not executadas and r.intent == "pedido":
            responder(ctx.falta() or "Não consegui consultar a entrega. Solicite revisão humana.",
                      "pedido", not bool(ctx.falta()))
        r.answer = EMAIL.sub("[e-mail oculto]", r.answer)

    def lembrar(self):
        if (self.contexto.solicitado and self.contexto.falta() and self.cupom is None
                and not (self.consulta and "erro" in self.consulta)):
            return self.contexto
        if self.cupom is not None or self.bloqueio or (self.consulta and "erro" in self.consulta):
            return self.contexto.encerrar()
        if self.contexto.solicitado and not self.contexto.falta():
            return self.contexto.encerrar()
        return self.contexto
