#!/usr/bin/env bash
# Remove TODOS os recursos do projeto (exigido depois da apresentação).
#   ./infra/remover.sh        pede confirmação
#   ./infra/remover.sh -y     sem perguntar
set -uo pipefail
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RAIZ" || exit 1
# shellcheck disable=SC1091
. infra/comum.sh

if [ "${1:-}" != "-y" ]; then
  read -r -p "Apagar TUDO de $P (instâncias, RDS, filas, bucket, balanceador)? [digite $P] " R
  [ "$R" = "$P" ] || { echo "cancelado"; exit 1; }
fi

ALB=$(alb_arn)
if tem_valor "$ALB"; then
  for L in $(aws elbv2 describe-listeners --load-balancer-arn "$ALB" --query 'Listeners[].ListenerArn' --output text); do
    aws elbv2 delete-listener --listener-arn "$L"
  done
  aws elbv2 delete-load-balancer --load-balancer-arn "$ALB"
  aws elbv2 wait load-balancers-deleted --load-balancer-arns "$ALB"
  log "balanceador removido"
fi
TG=$(tg_arn); tem_valor "$TG" && aws elbv2 delete-target-group --target-group-arn "$TG"

IDS=$(ids_instancias)
if [ -n "$IDS" ]; then
  # shellcheck disable=SC2086
  aws ec2 terminate-instances --instance-ids $IDS >/dev/null
  # shellcheck disable=SC2086
  aws ec2 wait instance-terminated --instance-ids $IDS
  log "instâncias encerradas"
fi

for DB in "$DB_REPLICA_ID" "$DB_ID"; do
  if [ "$(rds_status "$DB")" != "ausente" ]; then
    aws rds delete-db-instance --db-instance-identifier "$DB" --skip-final-snapshot --delete-automated-backups >/dev/null
    aws rds wait db-instance-deleted --db-instance-identifier "$DB"
    log "RDS $DB removido"
  fi
done
aws rds delete-db-subnet-group --db-subnet-group-name "$DB_SUBNETS" 2>/dev/null

for F in "$FILA_PEDIDOS" "$FILA_CONCLUSOES"; do
  URL=$(aws sqs get-queue-url --queue-name "$F" --query QueueUrl --output text 2>/dev/null)
  tem_valor "$URL" && aws sqs delete-queue --queue-url "$URL"
done
aws s3 rb "s3://$BUCKET" --force 2>/dev/null
for S in "$SSM_DB" "$SSM_CHAVE" "$SSM_URL"; do aws ssm delete-parameter --name "$S" 2>/dev/null; done

VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
for SG in rds entrada trabalho alb; do   # as interfaces de rede demoram a sumir: tenta de novo
  ID=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=$P-sg-$SG" "Name=vpc-id,Values=$VPC" \
        --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null)
  tem_valor "$ID" || continue
  for _ in $(seq 1 12); do
    aws ec2 delete-security-group --group-id "$ID" 2>/dev/null && break
    sleep 10
  done
done
log "remoção concluída"
