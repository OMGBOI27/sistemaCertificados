#!/usr/bin/env bash
# shellcheck disable=SC2034
# Nomes e funções compartilhados pelos scripts de infraestrutura. Não executar direto.
export AWS_DEFAULT_REGION=us-east-1   # Learner Lab: tudo em us-east-1
export AWS_PAGER=""

# shellcheck disable=SC1091
[ -f "$RAIZ/infra/config.env" ] && . "$RAIZ/infra/config.env"
EQUIPE=${EQUIPE:-equipe07}
TIPO_INSTANCIA=${TIPO_INSTANCIA:-t3.micro}
LOTE_TAMANHO=${LOTE_TAMANHO:-50}
PROCESSOS=${PROCESSOS:-2}
ATRASO_MS=${ATRASO_MS:-300}
VISIBILITY_TIMEOUT=${VISIBILITY_TIMEOUT:-60}
CRIAR_REPLICA=${CRIAR_REPLICA:-0}

P="sdp-cert-${EQUIPE}"
CONTA=$(aws sts get-caller-identity --query Account --output text)
BUCKET="${P}-${CONTA}"
FILA_PEDIDOS="${P}-pedidos"
FILA_CONCLUSOES="${P}-conclusoes"
DB_ID="${P}-db"
DB_REPLICA_ID="${P}-db-replica"
DB_SUBNETS="${P}-subnets"
SSM_DB="/${P}/db-password"
SSM_CHAVE="/${P}/chave-validacao"
SSM_URL="/${P}/url-base"
ALB_NOME="${P}-alb"
TG_NOME="${P}-tg"
INSTANCIAS="entrada-a entrada-b trabalho-a trabalho-b"

log() { echo "[$(date +%H:%M:%S)] $*" >&2; }
tem_valor() { [ -n "${1:-}" ] && [ "${1:-}" != "None" ]; }

rds_status() {
  aws rds describe-db-instances --db-instance-identifier "$1" \
    --query 'DBInstances[0].DBInstanceStatus' --output text 2>/dev/null || echo ausente
}

ids_instancias() {  # ids das instâncias do projeto que ainda existem
  aws ec2 describe-instances \
    --filters "Name=tag:Projeto,Values=$P" \
              "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[].Instances[].InstanceId' --output text
}

alb_arn() {
  aws elbv2 describe-load-balancers --names "$ALB_NOME" \
    --query 'LoadBalancers[0].LoadBalancerArn' --output text 2>/dev/null || true
}

tg_arn() {
  aws elbv2 describe-target-groups --names "$TG_NOME" \
    --query 'TargetGroups[0].TargetGroupArn' --output text 2>/dev/null || true
}
