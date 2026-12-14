# Instalação e demonstração

## 1. Ambiente de trabalho

Extraia o ZIP e abra a raiz da entrega no PowerShell. Na branch, essa pasta se chama `grupo03_quantum_commerce`. Os exemplos usam Python 3.12. Instale as dependências da demonstração uma vez.

```powershell
python -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r .\04_python\requirements-dev.txt
Push-Location .\04_python
& $python -m pytest -q -p no:cacheprovider
& $python perguntar.py "Quero cupom de 30% para o SHP-90045."
& $python demo.py
Pop-Location
```

Cada execução de `perguntar.py` usa dados de teste temporários. Em `demo.py` o último parecer é automático e fictício. Para consultar apenas entregas e eventos do laboratório público, use `& $python .\04_python\testes_leitura.py`. A API registra as leituras. Esse teste inclui um endpoint deliberadamente lento.

## 2. Serviço compartilhado e revisores

O servidor inicia em 127.0.0.1, porta 8786. Use uma pasta de dados persistente fora da entrega. O comando abaixo cria segredos aleatórios na memória do processo para uma demonstração local. Em operação integrada, injete valores estáveis e separados pelo gerenciador de segredos. Não adicione credenciais aos arquivos exportados.

```powershell
foreach ($nome in 'QC_CONNECTOR_TOKEN','QC_DIFY_TOOL_TOKEN','QC_LOGISTICS_TOKEN','QC_SUPERVISOR_TOKEN','QC_CLIENT_TOKEN') {
    $valor = & $python -c "import secrets; print(secrets.token_urlsafe(32))"
    Set-Item -Path "Env:$nome" -Value $valor
}
$env:QC_LOGISTICS_ID = 'revisor-logistica-01'
$env:QC_SUPERVISOR_ID = 'revisor-supervisao-02'
$env:QC_URL = 'http://127.0.0.1:8786'
& $python .\04_python\server.py --data-dir "$env:LOCALAPPDATA\QuantumGrupo03\demo"
```

Use a mesma configuração do serviço no cliente e no executor. Um segundo terminal não herda variáveis criadas no primeiro. Configure os valores correspondentes por canal seguro. Para teste automatizado, os roteiros das seções 3 e 4 criam os próprios serviços e dispensam cópia de segredos.

| Parâmetro | Uso |
| --- | --- |
| `QC_CONNECTOR_TOKEN` | Credencial interna de orquestração do n8n e do cliente confiável do Dify |
| `QC_CLIENT_TOKEN` | Cabeçalho de entrada do webhook n8n. Configure o valor na credencial do n8n |
| `QC_DIFY_TOOL_TOKEN` | Credencial restrita da ferramenta de consulta, da solicitação validada e do status Dify |
| `QC_LOGISTICS_TOKEN` e `QC_SUPERVISOR_TOKEN` | Uma credencial por pessoa. Entregar separadamente a cada revisor |
| `QC_LOGISTICS_ID` e `QC_SUPERVISOR_ID` | Identificadores individuais distintos. O corpo do parecer não define quem aprovou |
| `QC_NOTIFY_URL` | Webhook HTTPS compatível com JSON `{"text":"..."}`. O destino de supervisão recebe o aviso de risco médio |
| `QC_GATEWAY_BASE` e `QC_GATEWAY_KEY` | URL HTTPS da FIAP terminada em `/v1` e chave autorizada. O n8n usa `QC_N8N_MODEL` com padrão `fiap-fast`. O grafo pode usar `QC_MODEL` |
| `QC_BASE_URL` e `QC_LAB_GROUP` | Origem da API sem `/api/v1` e grupo. Os padrões são a API oficial e `grupo-03` |
| `QC_URL`, `DIFY_API_URL` e `DIFY_APP_KEY` | Serviço do grupo, API da aplicação Dify terminada em `/v1` e chave privada do app. Só o cliente confiável precisa da chave do app |

Sem `--live`, o servidor usa a base local de dois pedidos. Sem gateway, esse modo classifica por regras. Para a execução integrada, configure o gateway e inicie `server.py --live` com outro diretório de dados. O canal de texto do n8n recusa a classificação integrada sem gateway. A modalidade integrada pode gravar interações e aprovações de laboratório. Nenhum cupom possui valor comercial.

**Canal de revisão.** Abra [o formulário local](http://127.0.0.1:8786/review). Cada revisor entra com sua credencial e vê as operações do seu papel. Confira valor, percentual, envio, evidência e prazo. Informe a justificativa e escolha aprovar ou rejeitar. A supervisão também recebe avisos na fila autenticada. Para instalar o formulário fora da máquina, use um proxy HTTPS com controle de acesso. Nunca exponha a porta do serviço sem proteção.

## 3. n8n

O modelo do n8n é escolhido no servidor. O padrão é `fiap-fast`. Para reproduzir a verificação com o modelo disponível, injete a chave autorizada em `QC_GATEWAY_KEY` pelo gerenciador de segredos e configure as variáveis abaixo antes de iniciar o servidor. A alternativa é manual e não troca credenciais ao receber HTTP 401.

```powershell
$env:QC_GATEWAY_BASE = 'https://fiap-ai-gateway-production.up.railway.app/v1'
$env:QC_N8N_MODEL = 'fiap-standard'
```

Depois de instalar o n8n como descrito abaixo, use `$env:QC_TEST_GATEWAY = '1'` antes de rodar `testar_webhooks.py` para acrescentar três chamadas ao webhook. Apenas duas consultam o modelo. Depois, use `Remove-Item Env:QC_TEST_GATEWAY` para voltar ao teste local. Confira `integracao_fiap` no resultado. Um teste remoto com `confirmado=false` requer investigação. Em produção de laboratório, reinicie o servidor após a alteração e confira o campo `classifier` no evento `classified`.


### Repetir a integração local

O teste usa uma instalação real e independente do n8n, com instância, banco e credenciais temporários. Encerre uma demonstração que já ocupe as portas 8786, 17903 ou 17904. Use Node.js 24 e a versão do n8n verificada pelo grupo.

```powershell
npm install --prefix .\runtime-n8n n8n@2.50.8
$env:QC_NODE = (Get-Command node).Source
$env:QC_N8N_CLI = (Resolve-Path .\runtime-n8n\node_modules\n8n\bin\n8n).Path
& $python .\02_n8n\testar_webhooks.py .\novo_resultado_n8n.json
```

O roteiro importa o JSON, ativa o workflow localmente e faz chamadas HTTP. A única alteração de configuração da cópia de teste é salvar execuções bem-sucedidas para contar resultados. A instância registra respostas temporariamente e encerra no final. O teste usa um receptor HTTP local, uma API de laboratório simulada e duas identidades de teste. A espera consulta o serviço a cada dois segundos e o relógio de teste avança 24 horas no cenário de expiração.

### Importar para uso interativo

1. Importe [o workflow](02_n8n/grupo03_workflow.json). Crie duas credenciais de tipo Header Auth. Associe `Grupo 03 - Entrada` com `X-QC-Client` aos quatro webhooks e `Grupo 03 - Governanca` com `X-Connector-Token` às chamadas de serviço que pedem credencial. O nó de parecer encaminha exclusivamente a credencial individual do revisor.
2. Se o n8n estiver fora da máquina, substitua a origem `http://127.0.0.1:8786` em todos os nós HTTP, inclusive na expressão da decisão, pelo endereço HTTPS autorizado do serviço. Aplique as alterações em uma cópia. Use credenciais privadas do ambiente.
3. Publique o fluxo apenas no ambiente de laboratório escolhido. Use a URL de produção mostrada em cada nó. A execução pelo gatilho manual preserva os sete casos simulados da versão anterior.
4. No exemplo local abaixo, ajuste a porta para a da sua instância de uso interativo. Repita a mesma chamada com o mesmo UUID para testar uma repetição. Para um novo caso, gere outro UUID.

```powershell
$base = 'http://127.0.0.1:5678/webhook'
$h = @{'X-QC-Client'=$env:QC_CLIENT_TOKEN}
$id = [guid]::NewGuid().ToString()
$dados = @{message='Quero cupom de 30% para SHP-90045.';request_id=$id;thread_id='conversa-03'} | ConvertTo-Json
$r = Invoke-RestMethod -Method Post -Uri "$base/coupon-request" -Headers $h -ContentType 'application/json' -Body $dados
$r
```

A rota alternativa `grupo03-cupom` aceita também `{"order_id":"ORD-2026-10023","percentual":8,"motivo":"Atraso na entrega"}`. A entrada estruturada pressupõe solicitação afirmativa do sistema autenticado. O canal de texto aceita `message`. Não misture os dois formatos. Use `request_id` ou `Idempotency-Key`. Se o cliente legado omitir ambos, o serviço calcula uma chave pelo conteúdo e pela sessão.

A decisão pode vir do formulário da seção 2 ou de `POST /webhook/grupo03-parecer`. Neste último, informe também `X-Reviewer-Token` e os campos `operation_id`, `approval_id`, `decision` com `approved` ou `rejected` e `comment`. Não inclua credenciais na URL. O papel é decidido no servidor. Para consultar o resultado use o comando abaixo.

```powershell
Invoke-RestMethod -Method Post -Uri "$base/grupo03-status" -Headers $h -ContentType 'application/json' -Body (@{operation_id=$r.operation_id} | ConvertTo-Json)
```

O n8n responde com o protocolo antes de entrar em Wait. Em uso normal, verifica a decisão no serviço a cada 90 segundos. A ferramenta revalida o pedido, conclui a operação e grava a interação. A retomada do n8n consulta o estado persistido e registra o encerramento. Uma resposta de rede incerta requer consulta pelo UUID antes de repetir. Use a mesma chave ao repetir.

## 4. Dify

**Aplicativo privado instalado.** As [instruções publicadas](03_dify/instrucoes_app_instalado.txt) são compatíveis com as ferramentas anteriores. O site público continua desligado. Dentro do espaço autenticado, abra o aplicativo de entregas do Grupo 03. Use o número de pedido para rastrear. O histórico não atualiza decisões sozinho.

**Versão integrada do ZIP.** A DSL abaixo requer as ferramentas do pacote e o serviço compartilhado. Não ligue o cliente de integração ao app anterior para realizar operações financeiras. `DIFY_APP_KEY` é a chave da API do aplicativo publicado. O cliente bloqueia credenciais de modelo com o prefixo `sk-` antes de iniciar a requisição. Ao importar a base, mantenha cada título e sua regra no mesmo trecho. Faça uma busca por “prazo de entrega padrão para capitais” e confira se `POL-SHIP-001` traz o texto com até dois dias úteis.


### Repetir a integração da ferramenta sem Dify Cloud

```powershell
npm install --prefix .\runtime-dify yaml@2
$env:NODE_PATH = (Resolve-Path .\runtime-dify\node_modules).Path
$env:QC_NODE = (Get-Command node).Source
& $env:QC_NODE .\03_dify\testes\verificar.cjs
& $python .\03_dify\testes\integracao.py .\novo_resultado_dify.json
```

O primeiro comando de teste verifica o app e as referências entre nós. O segundo usa as frases em português, o serviço de mensagem, a consulta, os nós JavaScript extraídos da DSL, HTTP local e persistência. O executor de testes percorre as arestas do YAML. A seleção de ferramentas pelo modelo e o mecanismo de memória da plataforma exigem o app real.

### Configurar e testar o Agent

1. Configure uma origem do serviço acessível ao executor Dify. No Cloud, o endereço local aponta para o próprio executor e precisa ser trocado. Exponha somente as rotas de ferramenta necessárias por HTTPS. Mantenha as rotas de administração e os segredos de revisores fora do app.
2. Na [especificação OpenAPI](03_dify/get_delivery_status.openapi.json), ajuste `servers[0].url`. Importe como ferramenta personalizada. Configure o cabeçalho de autenticação `X-Connector-Token` com a credencial restrita. O serviço envia `X-Lab-Group: grupo-03` ao laboratório.
3. Importe [o workflow de cupom](03_dify/create_discount_coupon.yml). Defina `QC_URL` sem barra final e `QC_DIFY_TOOL_TOKEN` como segredo no ambiente do workflow. Publique como ferramenta `create_discount_coupon`, com `acao` igual a `solicitar` ou `consultar`. O segundo modo aceita só o UUID além da ação.
4. Importe o texto de [políticas](03_dify/knowledge/) na base de conhecimento. Importe [o Agent](03_dify/grupo03_agente.yml) em uma cópia de teste. Vincule novamente as duas ferramentas e a base, pois os IDs do workspace podem mudar. Use o provedor OpenAI compatível com a FIAP, modelo `fiap-standard`, chamada de funções e cinco iterações. Verifique se o provedor de reclassificação da base está disponível no workspace.
5. Depois de configurar a API do app, inicie `& $python .\03_dify\canal.py` no sistema confiável. O cliente usa `response_mode=streaming` com `message_end` conforme a [documentação do Dify](https://docs.dify.ai/en/api-reference/guides/streaming). Ele registra a mensagem original antes de expor o UUID ao agente e reutiliza o `conversation_id` devolvido pelo Dify. O histórico do usuário permanece na conversa. Uma chamada avulsa pela prévia, sem o registro da entrada, pode consultar entregas, mas não deve gerar compensação.
6. Envie a pergunta de 30% do README. Em Logs, confira `get_delivery_status` antes de `create_discount_coupon`. Anote o UUID e o valor. Um revisor autorizado deve deliberar no formulário. Na mesma conversa pergunte “Já aprovaram minha solicitação?” ou use `/status`. Confira o UUID e o código retornado. Repita a consulta para confirmar que o código não muda. O cliente confere o estado diretamente com o serviço antes de exibir a resposta financeira.
7. Use uma operação nova para a recusa e outra para a expiração. Repita os demais cenários. Guarde o trace e a execução do n8n com os dados de acesso ocultos. Não use o relógio acelerado fora do teste isolado.

Para validar o modelo no n8n, ligue o gateway e compare a classificação auditada com a frase original. Para um valor inferior a 0,7, o ramo de esclarecimento não pode abrir aprovação. Para validar uma notificação externa, configure um webhook de teste autorizado e confira o UUID no destino. O envio de mensagens para canais reais não faz parte da rotina automática de validação.
