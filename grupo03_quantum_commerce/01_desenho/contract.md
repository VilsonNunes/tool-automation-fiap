# Contrato das ferramentas do Grupo 03

As três frentes usam o mesmo serviço de governança. O agente Python chama as funções diretamente. O n8n e o Dify fazem chamadas HTTP autenticadas. Os parâmetros financeiros são os da Aula 06, página 17. Os campos de transporte ligam cada proposta à mensagem já validada.

## get_delivery_status

A ferramenta é de leitura. Aceita `order_id` no padrão `^ORD-[0-9]{4}-[0-9]+$` ou `shipment_id` no padrão `^SHP-[0-9]+$`. Os IDs têm até 32 caracteres. Ao menos um é obrigatório. Quando recebe ambos, busca o envio, confere os dois identificadores e recusa divergências.

O adaptador `POST /bridge/lookup` aceita os IDs ou recupera os IDs da mensagem pelo `request_id`. Para consultar diretamente a API, a função usa `GET /api/v1/shipments/{shipment_id}` ou `GET /api/v1/orders/{order_id}/shipment`. Os únicos pares fixos ficam nas amostras de teste. Os consumidores recebem campos normalizados.

```json
{"ok":true,"order_id":"ORD-2026-10023","shipment_id":"SHP-90045","status":"delayed","previsao_entrega":"2026-09-09","localizacao_atual":"Hub de São Paulo","atraso_dias":4,"atraso_confirmado":true}
```

A data logística é **13/09/2026**. Para uma entrega concluída vale a data do evento de entrega. O atraso corresponde ao número de dias corridos após a previsão, com mínimo zero. Um dia ou mais, `delayed` ou `lost` confirmam o atraso. Cancelamento, histórico incompleto ou inconsistência impedem a emissão. A última localização vem do último evento da API.

## create_discount_coupon

| Campo | Validação |
| --- | --- |
| `order_id` | ID válido, existente na API e correspondente à entrega consultada |
| `percentual` | Decimal maior que zero e até 100, com no máximo duas casas decimais |
| `motivo` | Texto de 3 a 300 caracteres, sem autoridade sobre a política |
| `request_id` | UUID estável do pedido de atendimento. Identifica a operação e a repetição da mesma solicitação |

O serviço confere a proposta com os dados validados no canal, repete o rastreio e consulta `GET /orders/{order_id}`. O pedido precisa estar em reais, ser válido e ter total positivo. O desconto é o total multiplicado pelo percentual dividido por 100, com arredondamento decimal de metade para cima aos centavos. Um desconto de 30% sobre R$ 7.539,82 resulta em R$ 2.261,95.

A ferramenta persiste a operação no SQLite em transação `BEGIN IMMEDIATE`. Um replay com o mesmo UUID e argumentos recupera o registro. Alterar os argumentos com a mesma chave causa conflito. Os adaptadores não aceitam `approved`, `reviewer` ou outra autorização do modelo. A modalidade de consulta da ferramenta do Dify aceita `acao=consultar` e o UUID original, sem nova proposta.

| Resultado | Campos principais |
| --- | --- |
| Emissão | `ok=true`, `state=issued`, `coupon_code`, `percentual_aplicado`, `requer_aprovacao=false` e `risco` |
| Análise de alto risco | `ok=true`, `state=pending`, `error_code=approval_pending`, `requer_aprovacao=true` e `approval_id`. A operação ainda não gerou código |
| Dupla revisão | `ok=false`, `error_code=delay_not_confirmed`, dois IDs de aprovação e nenhum código |
| Fim sem emissão | `approval_rejected`, `approval_expired`, `delay_not_confirmed` ou `evidence_changed` |
| Identificação | `operation_id`, pedido, envio, valor em reais, percentual e risco. Uma pendência também contém a evidência, os papéis e `expires_at` |

## Erros e novas tentativas

```json
{"ok":false,"error_code":"not_found","message":"Registro não encontrado. Confira o identificador.","retryable":false}
```

Entradas inválidas geram `invalid_input`. IDs inexistentes geram `not_found`. Em ambos os casos o cliente deve corrigir os dados. O cliente não pode sobrepor uma decisão com uma nova mensagem. Erros de autorização ou divergência de UUID falham de forma fechada.

O cliente HTTP da Quantum usa `X-Lab-Group: grupo-03` e timeout de cinco segundos por tentativa. Leituras e abertura idempotente de aprovação admitem mais duas tentativas, após um e dois segundos, em falha de transporte, timeout, HTTP 408 ou 5xx. O cliente não repete 404. Para 429, sinaliza que uma nova tentativa deve aguardar. A abertura usa UUIDv5 derivado da operação, grupo, pedido, percentual e papel. Uma falha ambígua no envio do parecer exige consulta do protocolo antes de repetir. A API não oferece unicidade de interações, portanto o serviço registra a tentativa local antes de `POST /interactions` e evita repetição cega.

O registro de auditoria vincula os detalhes da operação e os pareceres pelo mesmo UUID. A entrada usa o canal e um resumo criptográfico da sessão. A aplicação guarda a identidade do revisor a partir da credencial individual. Em falha anterior à identificação do pedido, registra apenas os campos disponíveis. O script de leitura consulta `GET /events` e guarda só a contagem. Os eventos são produzidos pela API do laboratório.
