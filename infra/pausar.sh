#!/usr/bin/env bash
# Fora dos períodos de trabalho: para as instâncias e o RDS e remove o balanceador
# (os itens que mais consomem o crédito do Learner Lab). implantar.sh religa tudo.
set -euo pipefail
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RAIZ" || exit 1
# shellcheck disable=SC1091
. infra/comum.sh

IDS=$(ids_instancias)
if [ -n "$IDS" ]; then
  # shellcheck disable=SC2086
  aws ec2 stop-instances --instance-ids $IDS >/dev/null
  log "instâncias paradas"
fi

ALB=$(alb_arn)
if tem_valor "$ALB"; then
  aws elbv2 delete-load-balancer --load-balancer-arn "$ALB"
  log "balanceador removido (será recriado por implantar.sh)"
fi

if [ "$(rds_status "$DB_REPLICA_ID")" != "ausente" ]; then
  # Um RDS com réplica não pode ser parado: a réplica é removida antes.
  aws rds delete-db-instance --db-instance-identifier "$DB_REPLICA_ID" --skip-final-snapshot >/dev/null
  aws rds wait db-instance-deleted --db-instance-identifier "$DB_REPLICA_ID"
  log "réplica removida"
fi
if [ "$(rds_status "$DB_ID")" = "available" ]; then
  aws rds stop-db-instance --db-instance-identifier "$DB_ID" >/dev/null
  log "RDS parando (o AWS religa sozinho depois de 7 dias)"
fi
