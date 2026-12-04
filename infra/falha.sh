#!/usr/bin/env bash
# Auxiliar do teste de falha (R5).
#   ./infra/falha.sh listar               instâncias, zonas e estados
#   ./infra/falha.sh derrubar <id|nome>   para a instância na hora (--force) e imprime o horário
set -euo pipefail
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RAIZ" || exit 1
# shellcheck disable=SC1091
. infra/comum.sh

case "${1:-}" in
  listar)
    aws ec2 describe-instances --filters "Name=tag:Projeto,Values=$P" \
      "Name=instance-state-name,Values=pending,running,stopping,stopped" \
      --query 'Reservations[].Instances[].[Tags[?Key==`Name`]|[0].Value,InstanceId,Placement.AvailabilityZone,State.Name]' \
      --output table
    ;;
  derrubar)
    ALVO="${2:?informe o id (i-...) ou o nome da instância}"
    case "$ALVO" in
      i-*) ID="$ALVO" ;;
      *) ID=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$ALVO" \
              "Name=instance-state-name,Values=running" --query 'Reservations[0].Instances[0].InstanceId' --output text) ;;
    esac
    echo "[$(date +%H:%M:%S)] FALHA: parando $ID"
    aws ec2 stop-instances --instance-ids "$ID" --force >/dev/null
    echo "[$(date +%H:%M:%S)] comando enviado — anote este horário"
    ;;
  *) echo "uso: $0 listar | derrubar <id|nome>"; exit 1 ;;
esac
