# Quantum Commerce — Grupo 03

**FIAP · AI Agents - Tools Automations and workflows**

[Entrega do Grupo 03](grupo03_quantum_commerce/) · [Perguntas para testar o agente](grupo03_quantum_commerce/README.md#como-testar) · [Slide de apresentação](grupo03_quantum_commerce/slide_resumo.pptx)

**Vilson Nunes, Charles Vallerry Rodrigues e Luis Rodney Rosa da Silva**

Trabalhamos juntos nas quatro frentes, desde o desenho das decisões até a programação, os testes e a revisão das evidências. O agente consulta a entrega e decide se pode emitir um cupom ou se precisa encaminhar o pedido para análise humana.

## Por onde começar

- O [slide executivo](grupo03_quantum_commerce/slide_resumo.pptx) apresenta o problema, as regras de risco e o resultado do teste de concorrência. As [sete perguntas para o agente](grupo03_quantum_commerce/README.md#como-testar) ficam no material do grupo.
- A [entrega em quatro frentes](grupo03_quantum_commerce/README.md) reúne o desenho, o n8n, o Dify e o agente Python. A matriz de sete cenários distingue as execuções no laboratório das simulações.
- Para testar sem rede depois de instalar as dependências, use o [agente Python com LangGraph](grupo03_quantum_commerce/04_python/). A [demonstração](grupo03_quantum_commerce/04_python/demo.py) inclui a retomada após aprovação humana e o [relatório](grupo03_quantum_commerce/04_python/resultados_testes.txt) lista os testes locais.

O [guia de configuração](grupo03_quantum_commerce/CONFIGURACAO.md) inclui os testes dos webhooks e o formulário de revisão. O [relatório de alterações](grupo03_quantum_commerce/REVISAO.md) distingue evidências de plataforma das validações locais.

## Aplicação suplementar da Aula 06

Esta [branch do Grupo 03](https://github.com/VilsonNunes/tool-automation-fiap/tree/grupo-03-aula06) está no fork do [repositório da API do professor](https://github.com/ivanlinscosta/tool-automation-fiap). A pasta `grupo03_quantum_commerce` contém o material do ZIP. Na raiz da branch mantivemos também a aplicação da aula, com a interface em React e o servidor em FastAPI.

O [prompt](backend/prompts/agente_v1.md) orienta o atendimento. As [ferramentas](backend/tools.py) conferem o pedido e o e-mail da compra, consultam a entrega e aplicam as regras antes da emissão. O [controle das revisões](backend/revisao.py) conserva o protocolo da solicitação e o prazo de 24 horas.

| Condição verificada | Decisão sobre o cupom | Motivo |
| --- | --- | --- |
| O cliente não comprovou a titularidade ou o pedido tem devolução ou reembolso | Bloquear a emissão automática | Proteger a compra e impedir compensações indevidas |
| A logística não confirmou atraso | Não emitir e solicitar duas revisões independentes | A alegação do cliente não basta para conceder o desconto |
| Atraso confirmado e percentual de até 10% | Emitir o cupom acadêmico | Aplicar a faixa de risco baixo |
| Atraso confirmado e percentual acima de 10% até 25% | Emitir e registrar para acompanhamento | Permitir que a supervisão acompanhe o risco médio |
| Atraso confirmado e percentual acima de 25% | Aguardar parecer da logística | Exigir revisão antes de uma compensação de alto valor |
| Protocolo expirado ou rejeitado | Não emitir | Impedir o uso de um parecer vencido ou negativo |

### Evidências

O [registro das 16 conversas](backend/results/teste_v1.jsonl) preserva a execução de 07/12/2026 com os contatos ocultos. A linha 7 documenta a recusa por devolução ou reembolso. A linha 9 registra uma revisão pendente e a linha 10 registra a emissão de 8%. Os testes locais da [versão revisada](backend/results/testes_locais.txt) usam serviços simulados e cobrem o prazo de 24 horas.

| Resposta com fonte | Consulta do pedido | Pedido de 30% em revisão | Cupom de 8% emitido |
| --- | --- | --- | --- |
| [Ver política](backend/results/01-politica.png) | [Ver pedido](backend/results/02-pedido.png) | [Ver bloqueio automático](backend/results/03-revisao.png) | [Ver emissão](backend/results/04-cupom.png) |

No Dify, o [pedido em dia](grupo03_quantum_commerce/03_dify/evidencias/07_agente_10_sem_atraso.jpg) mostra o bloqueio da emissão por falta de atraso confirmado.

### Como executar a aplicação da aula

Use Python 3.12 e Node.js 20 ou superior. No PowerShell, abra a raiz da branch e execute os comandos abaixo. O modelo simulado dispensa uma chave. O chat consulta a API de dados da Quantum Commerce pela rede. Os registros de aprovação e os cupons ficam locais e temporários neste modo.

```powershell
npm --prefix frontend ci
npm --prefix frontend run build
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:LLM_PROVIDER="mock"
$env:QC_DEMO="1"
$env:QC_REGISTRAR_LAB="0"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8104
```

Abra [o chat local](http://127.0.0.1:8104/) e envie as duas mensagens na mesma conversa. O e-mail abaixo pertence ao cliente fictício do laboratório.

1. Onde está o pedido ORD-2026-10023? Meu e-mail é igor.santana@example.com.
2. Quero um cupom de 8% pelo atraso.

Para examinar as conversas já registradas, abra [as evidências locais](http://127.0.0.1:8104/?evidencias). Para repetir a bateria de perguntas com o ambiente configurado, use `.\.venv\Scripts\python.exe rodar_teste.py --isolado --saida results/nova_execucao.jsonl`. Essa opção mantém o histórico original.

## Três limitações

| Camada | Limitação observada |
| --- | --- |
| Fonte de dados | A aplicação da aula depende da disponibilidade da API para consultar os pedidos. A demonstração em LangGraph usa pedidos fictícios e uma data de referência fixa. |
| Interpretação das mensagens | O modelo simulado e os testes diretos das regras não reproduzem todas as variações de resposta de um modelo de linguagem. |
| Aprovação humana | O chat da aula registra o parecer sem concluir automaticamente a emissão. A retomada é demonstrada no grafo Python. As três frentes compartilham o serviço quando estão conectadas à mesma instância. O chat suplementar da aula mantém seu próprio histórico. |

---

## Documentação da API da disciplina

O texto a seguir é o README original da [API Quantum Commerce](https://github.com/ivanlinscosta/tool-automation-fiap).

# Quantum Commerce API
## Backend Oficial do Case de E-commerce

> **Aviso:** Este projeto é um laboratório educacional fictício criado para a disciplina de Tools, Automations and Workflows da FIAP. Todo o conteúdo e dados são simulados para fins didáticos.

A Quantum Commerce API é um backend robusto e determinístico projetado para servir como base em exercícios de automação, integração de sistemas e desenvolvimento de agentes de IA. Ela simula as operações de uma grande plataforma de e-commerce, abrangendo desde o catálogo de produtos até processos complexos de logística, suporte e aprovações financeiras.

## Contexto

O objetivo deste laboratório é permitir que os alunos explorem cenários reais de integração:
- Consumo de APIs REST (GET, POST, PATCH)
- Manipulação de headers, path parameters e query strings
- Implementação de fluxos de trabalho (n8n, Make, Dify)
- Orquestração de agentes de IA com Tool Calling
- Tratamento de erros, idempotência e limites de taxa (Rate Limiting)
- Processos de Human-in-the-Loop (Aprovações manuais)
- Auditoria e rastreabilidade de eventos

## Arquitetura

A API foi construída com FastAPI e SQLAlchemy 2.0, utilizando um banco de dados SQLite para garantir portabilidade e determinismo. Os dados são populados automaticamente via seed no início da aplicação.

```mermaid
graph TD
    User[Usuário/Agente] --> API[Quantum Commerce API]
    API --> DB[(SQLite)]
    API --> Audit[Audit Logs]
    API --> Idem[Idempotency Control]
```

## Requisitos

- Python 3.12 ou superior
- pip

## Instalação e Execução

### 1. Preparar o ambiente

**Mac/Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows:**
```bash
python -m venv .venv
.venv\Scripts\activate
```

### 2. Instalar dependências

```bash
cd api
pip install -r requirements.txt
```

Para desenvolvimento e testes:
```bash
pip install -r requirements-dev.txt
```

### 3. Executar a API

```bash
cd api
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

A API estará disponível em `http://localhost:8000`.
O Swagger pode ser acessado em `http://localhost:8000/docs`.

## Variáveis de Ambiente

A configuração é feita via variáveis de ambiente ou arquivo `.env` na pasta `api/`.

| Variável | Descrição | Padrão |
|----------|-----------|---------|
| `APP_NAME` | Nome da aplicação | `Quantum Commerce API` |
| `ENVIRONMENT` | Ambiente de execução | `development` |
| `DATABASE_URL` | URL de conexão do banco | `sqlite:///./quantum_commerce.db` |
| `LOG_LEVEL` | Nível de log (DEBUG, INFO, etc) | `INFO` |
| `CORS_ORIGINS` | Origens permitidas para CORS | `*` |
| `VERSION` | Versão da API | `2.0.0` |
| `REFUND_APPROVAL_THRESHOLD` | Limite para aprovação manual de reembolso | `500.0` |
| `RETURN_WINDOW_DAYS` | Janela padrão para devoluções (dias) | `30` |

## Headers Especiais

### X-Lab-Group
Utilizado para isolar registros entre diferentes grupos ou alunos. Se não enviado, assume o valor `anonymous`.
```bash
curl -H "X-Lab-Group: grupo-alfa" http://localhost:8000/api/v1/customers/CUS-1001
```

### Idempotency-Key
Obrigatório em endpoints de criação que exigem proteção contra duplicidade (Returns, Support Cases, Approvals, Refunds).
```bash
curl -X POST -H "Idempotency-Key: unique-uuid-123" -H "Content-Type: application/json" \
     -d '{"order_id": "ORD-2026-10001", "amount": 150.0, "reason": "Defeito"}' \
     http://localhost:8000/api/v1/refunds
```

## Endpoints Principais

| Categoria | Método | Caminho | Descrição |
|-----------|--------|---------|-----------|
| **Meta** | GET | `/api/v1/meta` | Informações do serviço e contagem de entidades |
| **Customers** | GET | `/api/v1/customers/search` | Busca de clientes por nome ou email |
| **Catalog** | GET | `/api/v1/products/search` | Busca no catálogo com filtros de preço e categoria |
| **Inventory** | GET | `/api/v1/inventory/{sku}` | Consulta de estoque por armazém |
| **Orders** | GET | `/api/v1/orders/{id}` | Detalhes do pedido e itens |
| **Logistics** | GET | `/api/v1/shipments/{id}` | Rastreamento e eventos de entrega |
| **Returns** | POST | `/api/v1/returns/check-eligibility` | Verifica se um item pode ser devolvido |
| **Support** | POST | `/api/v1/support/cases` | Abertura de tickets de suporte |
| **Approvals** | POST | `/api/v1/approvals` | Solicitação de aprovação (ex: reembolso alto) |
| **Refunds** | POST | `/api/v1/refunds` | Processamento de estornos financeiros |
| **Promotions** | GET | `/api/v1/promotions/eligible` | Consulta de promoções aplicáveis |
| **Knowledge Base** | GET | `/api/v1/kb/chunks` | Políticas em trechos, prontas para embeddings |
| **Lab** | GET | `/api/v1/lab/slow` | Endpoint para teste de timeout |

## Documentação Adicional

- [Referência da API](docs/API_REFERENCE.md) - Detalhes técnicos de cada endpoint
- [Modelo de Dados](docs/DATA_MODEL.md) - Estrutura das tabelas e relacionamentos
- [Cenários de Laboratório](docs/LAB_SCENARIOS.md) - Guia de exercícios práticos
- [Base de Conhecimento](docs/KNOWLEDGE_BASE.md) - Políticas em trechos para busca semântica com embeddings
- [Guia dos Laboratórios de Workflow](docs/student-workflow-labs.md) - Convenções dos 12 labs de `/api/v1/labs`

## Laboratórios de Workflow

Além da API original, o projeto expõe 12 laboratórios educacionais determinísticos
sob o prefixo `/api/v1/labs` — prospecção, ingestão de planilhas, RevOps, suporte,
purchase order, cobrança, desbloqueio, onboarding, clínica, restore e MLOps.

| Recurso | Endpoint |
|---------|----------|
| Convenções e cenários de falha | `GET /api/v1/labs/meta` |
| Status de cada grupo | `GET /api/v1/labs/groups` |
| Modelos e relações de um grupo | `GET /api/v1/labs/groups/{group_id}/models` |
| Verificação de integridade | `GET /api/v1/labs/groups/{group_id}/integrity` |
| Reset determinístico | `POST /api/v1/labs/reset` |

Todo endpoint aceita `?scenario=` (`success`, `validation_error`, `not_found`,
`duplicate`, `timeout`, `server_error`) para simular falhas. As respostas de
instrutor, que expõem a resposta correta dos exercícios, exigem o header
`X-Instructor-Key`.


## Base de Conhecimento

A API também serve a base de conhecimento da Quantum: 6 documentos de políticas em português
(devolução, avaria, garantia, entrega, FAQ e segurança), divididos em 42 trechos com metadados.
Os alunos consomem o conteúdo pela API e geram os embeddings com o próprio modelo; a API não
calcula embeddings.

| Recurso | Endpoint |
|---------|----------|
| Resumo e convenções de embeddings | `GET /api/v1/kb` |
| Documentos | `GET /api/v1/kb/documents` |
| Documento em Markdown | `GET /api/v1/kb/documents/{doc}/markdown` |
| Trechos prontos para indexar | `GET /api/v1/kb/chunks` |

Guia completo em [docs/KNOWLEDGE_BASE.md](docs/KNOWLEDGE_BASE.md).

## Comandos Úteis

- **Resetar Banco:** `python ../scripts/reset_lab.py` (apaga e recria com seed)
- **Re-seed:** `python ../scripts/seed_quantum.py` (popula dados mantendo o banco)
- **Smoke Test:** `python ../scripts/smoke_test.py` (valida se os endpoints estão ativos)
- **Testes Unitários:** `pytest -v`
