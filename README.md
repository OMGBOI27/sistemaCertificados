# Certificados de um evento — sistema distribuído na AWS (Tema H)

Recebe a lista de participantes de um evento e gera **um certificado em PDF para cada um**,
em paralelo, com código de validação único e QR code. Projeto de Sistemas Distribuídos e
Paralelos (CESUPA, 2026.2) para o AWS Academy Learner Lab (`us-east-1`).

## Arquitetura

Padrão **serviço de entrada, fila e trabalhadores**. O usuário recebe o número do pedido em
menos de um segundo; a geração dos PDFs acontece depois, em segundo plano.

```
                         ┌──────────────── zona us-east-1a ────────────────┐   ┌──────── zona us-east-1b ────────┐
 usuário ─HTTP─► ALB ──► │ entrada-a  (API + consumidor)                    │   │ entrada-b  (API + consumidor)   │
 (/saude a cada 10 s)    └──────┬─────────────────────────────▲────────────┘   └──────┬──────────────────▲───────┘
                                │ SQL (primário)              │ SQS "conclusões"      │                  │
                                ▼                             │                       ▼                  │
                       ┌─────────────────┐                    │              RDS MySQL Multi-AZ (primário em uma zona,
                       │ RDS (pedidos,   │◄───────────────────┘              standby na outra; réplica de leitura opcional)
                       │ lotes, índice)  │
                       └─────────────────┘
   entrada ──SQS "pedidos" (1 mensagem = 1 lote de 50 participantes)──►  trabalho-a (zona a)  │  trabalho-b (zona b)
                                                                          └─ gera PDFs em paralelo (2 processos) ─► S3
```

| Serviço | O que faz | Dados que possui | Como é chamado | Cópias |
|---|---|---|---|---|
| **Entrada** (`entrada/`) | Recebe o pedido, divide em lotes, enfileira, responde consultas, valida certificados. Um processo separado (`consumidor.py`) recebe os avisos do trabalho e atualiza o banco | RDS: `pedidos`, `lotes`, `certificados` (índice) | REST pelo ALB | 2 (zonas a e b) |
| **Trabalho** (`trabalhador/`) | Retira lotes da fila e gera os PDFs em paralelo | S3: PDFs e um manifesto por lote | Fila SQS | 2 (zonas a e b) |

Cada serviço escreve só nos próprios dados. O trabalho não toca no banco: avisa o início e o fim
de cada lote por uma segunda fila (`conclusões`), e a entrada atualiza o RDS.

**Alternativas descartadas** (para a seção 8 do documento): chamada REST direta da entrada ao
trabalhador (a falha do trabalhador perderia o pedido); guardar os PDFs no disco da EC2 (se perde
com a instância e a outra cópia não enxerga).

## Onde cada requisito está

| Req. | O que pede | Onde |
|---|---|---|
| R1 | Serviços separados, cada um dono dos seus dados | `entrada/` e `trabalhador/` em instâncias diferentes; ver tabela acima |
| R2 | Processamento paralelo | `trabalhador/worker.py` (`ProcessPoolExecutor`, `PROCESSOS`) e várias mensagens ao mesmo tempo (2 instâncias) |
| R3 | Prazo, tentativas com espera crescente, idempotência | `cliente/enviar_pedido.py` (10 s, 4 tentativas, 0,5/1/2 s, mesma `Idempotency-Key`); `entrada/aws.py`, `trabalhador/aws.py` e `entrada/db.py` (prazos e novas tentativas); `entrada/app.py` (`UNIQUE` na chave) |
| R4 | Dados gerenciados e replicados, consistência declarada | RDS Multi-AZ, S3, SQS (`infra/implantar.sh`); tabela de consistência abaixo |
| R5 | Duas zonas, balanceador com verificação de saúde, falha sem perda nem duplicação | `infra/implantar.sh` (ALB, `/saude`, 2 zonas); `trabalhador/worker.py` (regras 1 a 3) |
| R6 | Implantação automatizada | `infra/implantar.sh` (cria/atualiza/religa), `pausar.sh`, `remover.sh` |
| R7 | Custo mensal | seção **Custo** abaixo |
| R8 | Segurança | senha do banco e chave de validação só no SSM, geradas na implantação; acesso por `LabRole`; SSH só do IP da equipe; RDS só aceita o grupo de segurança da entrada |

## Dados e consistência

| Dado | Onde fica | Quem escreve | Cópia | Pode vir desatualizado? | Lido de |
|---|---|---|---|---|---|
| Situação do pedido logo após o envio | RDS `pedidos` | entrada | Multi-AZ (standby) | Não | Primário |
| Código de validação de cada certificado (único) | RDS `certificados` (`UNIQUE`) | entrada (a partir do aviso do trabalho) | Multi-AZ | Não | Primário |
| Lista pública de certificados emitidos | RDS `certificados` | entrada | Réplica de leitura, ou cache de 10 s | Sim, até 10 s | Réplica (ou primário + cache) |
| PDFs e manifestos dos lotes | S3 | trabalho | 3+ zonas, automático | Não | S3 |
| Lotes aguardando e avisos de conclusão | SQS | entrada / trabalho | várias zonas, automático | Não se aplica | Fila |

> O standby do Multi-AZ **não** atende leituras. Para a lista pública ler de uma réplica de verdade,
> use `CRIAR_REPLICA=1`; sem isso, a lista é lida do primário com cache de 10 s. A declaração ao
> usuário é a mesma nos dois casos.

## Como implantar

Pré-requisitos: sessão ativa no **AWS Academy Learner Lab**, AWS CLI com as credenciais da sessão
(o mais simples é o **AWS CloudShell** ou o terminal do Learner Lab), `bash`, `openssl`, `curl`, `python3`.
Os scripts são para Linux/macOS/WSL.

```bash
git clone <repositório> && cd sistema-certificados
cp infra/config.env.example infra/config.env      # ajuste EQUIPE e, se usar CloudShell, MEU_IP
./infra/implantar.sh                              # ~15 a 20 min na primeira vez (o RDS Multi-AZ demora)
```

Ao terminar, o script imprime a **URL do sistema** e as instâncias de cada zona.
Rode `implantar.sh` de novo no início de cada sessão: ele religa o que foi parado e recria o que falta.
Para publicar código novo: `REINICIAR=1 ./infra/implantar.sh`.

**Crie o RDS com antecedência** (10 a 15 min): suba tudo antes do horário da apresentação.

## Enviar um pedido de teste

```bash
cd cliente && pip install -r requirements.txt
python3 enviar_pedido.py --url http://SEU-ALB --repetir --aguardar
```

- `--repetir` reenvia com a **mesma chave**: a resposta é `200` com `repetido: true` e o mesmo número. (Demonstração de idempotência.)
- `--aguardar` acompanha até concluir e mostra o tempo total.
- `GET /pedidos/<id>` → situação; `GET /pedidos/<id>/lotes` → **qual instância está com cada lote**.
- `GET /certificados/<código>` → validação; `GET /certificados/<código>/pdf` → baixa o PDF.
- Dados de teste: `dados/participantes.json` (1.000 participantes fictícios, com nomes difíceis nas 3 primeiras linhas).

## Teste de falha (apresentação, 2,5 min)

O pedido de 1.000 certificados leva ~75 s com as duas instâncias de trabalho (bem mais que os 30 s exigidos).

1. `./infra/falha.sh listar` — mostra as duas instâncias e a zona de cada uma.
2. `python3 enviar_pedido.py --url http://SEU-ALB --aguardar` — anote o horário do envio.
3. `curl http://SEU-ALB/pedidos/<id>/lotes` — mostra qual instância está com cada lote (`processando`).
4. `./infra/falha.sh derrubar trabalho-a` (a que aparece processando) — anote o horário da falha. **Com o pedido em andamento**, nunca antes.
5. O lote que estava na instância derrubada volta à fila quando o tempo de invisibilidade (60 s) acaba; a outra instância o refaz. Mostre o pedido `concluido`, 20/20 lotes, sem duplicados:
   `curl "http://SEU-ALB/certificados?pedido_id=<id>&limite=200"` e `.../lotes` (tudo por `trabalho-b`).

| Registro | Valor |
|---|---|
| Horário do envio | |
| Horário da falha | |
| Horário da conclusão | |
| Tempo de recuperação (falha → conclusão) | |

Para voltar ao normal: `./infra/implantar.sh` (religa a instância parada).

## Medir o paralelismo (R2)

O documento precisa do tempo da carga mínima com **uma** e com **duas** instâncias de trabalho.

1. Duas instâncias: `python3 enviar_pedido.py --url ... --aguardar` → anote "concluído em X s" (~75 s com `ATRASO_MS=300`).
2. Uma instância: `./infra/falha.sh derrubar trabalho-b`, aguarde parar, envie outro pedido (chave nova) → ~150 s.
3. Para variar o paralelismo dentro da instância, edite `PROCESSOS` em `/etc/sdp.env` (por SSH) e rode `sudo systemctl restart sdp-trabalhador`. Os valores de `infra/config.env` só valem para instâncias criadas depois.

> `ATRASO_MS` simula um modelo de certificado pesado (imagens, assinatura). Diga isso no documento; com `ATRASO_MS=0` o PDF é gerado em milissegundos.

## Custo (R7)

Monte a estimativa na [AWS Pricing Calculator](https://calculator.aws/) (região us-east-1, 730 h/mês), **recurso por recurso**, salve e cole o link no documento:

| Recurso | Configuração |
|---|---|
| EC2 | 4 × t3.micro (2 entrada + 2 trabalho), Linux, sob demanda |
| Application Load Balancer | 1 balanceador, 1 unidade de capacidade |
| RDS MySQL Multi-AZ | db.t3.micro, 20 GB gp2 |
| S3 | ~1 GB padrão (1.000 PDFs de ~4 KB por pedido; ajuste ao seu uso) |
| SQS | 2 filas padrão, até 1 milhão de requisições |
| SSM Parameter Store | parâmetros padrão (sem custo) |

Referência do material de apoio (mesma estrutura de 4 EC2 + ALB + RDS Multi-AZ): EC2 US$ 30,37 · ALB US$ 22,27 · RDS Multi-AZ US$ 29,42 · S3 US$ 1,15 · SQS US$ 0 → **US$ 83,21/mês**. Confirme os valores na calculadora na hora de fechar o documento.
**Item mais caro:** o RDS Multi-AZ (junto com as EC2). **Redução possível:** RDS sem Multi-AZ, com cópia de segurança diária (~US$ 15 a menos), aceitando alguns minutos de interrupção se a zona cair.
`CRIAR_REPLICA=1` acrescenta uma instância db.t3.micro.

## Fora dos períodos de trabalho e no fim

- `./infra/pausar.sh` — para as instâncias e o RDS e remove o balanceador. `implantar.sh` religa tudo.
- `./infra/remover.sh` — apaga **todos** os recursos. É obrigatório depois da apresentação.

## Testes locais (sem AWS)

```bash
pip install -r entrada/requirements.txt -r trabalhador/requirements.txt
bash tests/run.sh
```

## Problemas comuns

| Sintoma | O que verificar |
|---|---|
| Instâncias de entrada não ficam saudáveis | `ssh` na instância (IP do `MEU_IP`) e `sudo tail -50 /var/log/sdp-userdata.log`; `journalctl -u sdp-entrada -n 50` |
| `AccessDenied` ao ler o SSM | confira se o `LabInstanceProfile` está na instância; sessão do Learner Lab expirada |
| `Cannot connect to MySQL` | RDS ainda `creating`; o grupo de segurança do RDS só aceita o da entrada |
| Lote "reaparece" depois de uma falha | esperado: a mensagem volta após o `VISIBILITY_TIMEOUT` (60 s) |
| Falha ao criar o RDS Multi-AZ | tente de novo em instantes; verifique o crédito do Learner Lab |
| QR code aponta para endereço antigo | o ALB foi recriado; `REINICIAR=1 ./infra/implantar.sh` |

## Antes de entregar

- **Seção 9 do documento (uso de IA):** declare a ferramenta usada e em quais partes do código e dos scripts. As decisões de arquitetura e o texto do documento são da equipe.
- **Na arguição, cada integrante explica qualquer trecho do código.** Trecho que a equipe não consegue explicar não pontua. Leia `worker.py`, `app.py`, `consumidor.py` e `infra/implantar.sh` até saber justificar cada decisão.
- Nenhuma credencial no repositório (a única "senha" é gerada na implantação e fica no SSM).
- Demonstração **ao vivo**, começando pelo `implantar.sh`.
