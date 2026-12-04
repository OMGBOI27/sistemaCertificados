# Rascunho das tabelas do documento de arquitetura

Base para as seções 3 a 6 do PDF (máx. 8 páginas). Confira cada linha com o que a equipe
realmente implantou e reescreva o texto com as suas palavras: o documento é da equipe.
Preencha as medições (marcadas com ___) depois de rodar os testes.

## Seção 3 — Serviços

| Serviço | O que faz | Dados que possui | Como é chamado | Cópias / zonas |
|---|---|---|---|---|
| Entrada | Recebe o pedido, divide em lotes, enfileira, consulta e valida | RDS: pedidos, lotes, índice de certificados | REST pelo ALB | 2: us-east-1a e us-east-1b |
| Trabalho | Gera os PDFs de um lote em paralelo | S3: PDFs e manifestos | Fila SQS | 2: us-east-1a e us-east-1b |

## Seção 4 — Comunicação

| Chamada | Prazo | Tentativas | Espera entre elas | Efeito duplicado evitado por |
|---|---|---|---|---|
| Cliente → Entrada (`POST /pedidos`) | 10 s | 4 | 0,5 / 1 / 2 s | `Idempotency-Key` + `UNIQUE` em `pedidos.chave_idempotencia`; mesma chave com corpo diferente dá 409 |
| Entrada → SQS (enviar lotes) | 5 s leitura, 3 s conexão | 4 (botocore, modo standard) | exponencial com jitter | lote só marcado `enfileirado` depois do envio; repetição reenvia só os `pendente`; o trabalhador é idempotente |
| Entrada → RDS | 3 s conexão, 10 s consulta | 3 (conexão) | 0,5 / 1 s | transações; inserção do certificado com `ON DUPLICATE KEY` |
| Trabalho → S3 / SQS | 3 s conexão, 10 s leitura | 4 (botocore) | exponencial com jitter | chaves S3 determinísticas; manifesto do lote (`ja_concluido`); código de validação determinístico (HMAC) |
| Trabalho → fila de conclusões | 10 s | 4 | exponencial com jitter | consumidor idempotente (`status<>'concluido'`, recontagem) |

## Seção 5 — Dados e consistência

Ver a tabela do `README.md` (seção "Dados e consistência"). Acrescente a coluna "quem lê" conforme os endpoints.

## Seção 6 — Falhas

| O que falha | O que o usuário percebe | O que a arquitetura faz |
|---|---|---|
| Instância de **trabalho** com lote em andamento | Nada; o pedido demora um pouco mais | O lote não foi apagado da fila; volta após o tempo de invisibilidade (60 s) e a outra instância o refaz; nada é duplicado (manifesto + código determinístico + `UNIQUE`) |
| Instância de **entrada** | Uma requisição em andamento pode falhar | O ALB tira a instância do grupo após 2 verificações seguidas sem resposta em `/saude` (~20 s); o cliente repete com a mesma chave e a outra instância atende |
| Zona inteira (a) | Breve interrupção | Entrada e trabalho continuam na zona b; o RDS Multi-AZ promove o standby (alguns minutos) |
| Mensagem entregue duas vezes | Nada | `ja_concluido` no trabalhador; consumidor idempotente |
| Falha entre gravar o pedido e enviar à fila | Erro 503 e nova tentativa | A repetição com a mesma chave enfileira os lotes que ficaram `pendente` |

Tempo de recuperação medido no teste: ___ (falha às ___, conclusão às ___).
Tempo da carga mínima: ___ s com 1 instância de trabalho, ___ s com 2.
