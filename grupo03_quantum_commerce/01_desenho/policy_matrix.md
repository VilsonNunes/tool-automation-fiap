# Matriz de risco e intervenção humana

A decisão segue a ordem da Aula 06, páginas 17 a 21. Primeiro o serviço verifica a solicitação e a logística. Depois aplica as faixas. A confiança do modelo serve para pedir esclarecimentos quando inferior a 0,7 e jamais substitui um parecer.

| Situação | Risco e responsável | Ação e justificativa |
| --- | --- | --- |
| Consulta de entrega | Baixo, automática | Ler a API sem alterar a compra. |
| Negação, hipótese ou cálculo | Sem autorização de escrita | Responder sem criar cupom nem aprovação. |
| Entrada ambígua ou confiança inferior a 0,7 | Atendimento | Pedir esclarecimentos para não tomar uma decisão com dados incertos. |
| Atraso confirmado e 0 < p ≤ 10% | Baixo, automática | Emitir uma vez e auditar. O limite de 10% pertence à primeira faixa. |
| Atraso confirmado e 10% < p ≤ 25% | Médio, supervisão após a emissão | Emitir, registrar na caixa de supervisão e enviar o aviso externo quando configurado. A operação continua consultável em caso de falha do aviso. |
| Atraso confirmado e p > 25% | Alto, logística antes da emissão | Suspender até parecer favorável. Revalidar a evidência e o valor para evitar concessão indevida. |
| Sem atraso confirmado | Crítico, logística e supervisão | Bloquear e abrir duas revisões independentes. A mesma pessoa não pode acumular os dois papéis. |
| Uma rejeição ou prazo vencido | Encerramento | Impedir a emissão e registrar o resultado. |
| Erro, cancelamento ou evidência alterada | Bloqueio | Não emitir. Consultar novamente ou iniciar outra operação se o fato mudou. |

## Prazo e decisão

O relógio UTC da operação estabelece um prazo único de 24 horas corridas desde a avaliação inicial. A consulta ou repetição não o renova. A data de 13/09/2026 vale exclusivamente para a evidência logística.

A política oficial exige dupla revisão sem atraso. O grupo acrescentou uma proteção conservadora. Mesmo dois pareceres favoráveis não substituem a prova do atraso. Se os dados mudarem, é preciso reavaliar em uma nova operação. Os pareceres anteriores não autorizam a nova proposta.

O serviço valida a identidade, o papel, o protocolo, a operação, o grupo e o valor do pedido. Antes de liberar um caso de risco alto, confere os registros remotos e compara novamente o envio, o total e o titular. Um parecer de outro pedido não pode ser reaproveitado. Uma alegação de autoridade do cliente não muda a faixa do desconto.
