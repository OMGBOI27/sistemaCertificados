#!/usr/bin/env bash
# Cria ou atualiza TODOS os recursos da solução na AWS (requisito R6).
# Pode ser executado várias vezes: o que já existe é reaproveitado, o que está
# parado é religado e o que falta é criado. Rodar no início de cada sessão do Learner Lab.
#
#   ./infra/implantar.sh                 # cria/religa tudo
#   REINICIAR=1 ./infra/implantar.sh     # também reinicia as instâncias (pega código novo)
set -euo pipefail
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$RAIZ" || exit 1
# shellcheck disable=SC1091
. infra/comum.sh

log "Conta $CONTA | região $AWS_DEFAULT_REGION | prefixo $P"

# ------------------------------------------------------------------ 1. rede
VPC=$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)
sub_da_zona() {
  aws ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC" "Name=availability-zone,Values=$1" \
    "Name=default-for-az,Values=true" --query 'Subnets[0].SubnetId' --output text
}
SUB_A=${SUBNET_A:-$(sub_da_zona us-east-1a)}
SUB_B=${SUBNET_B:-$(sub_da_zona us-east-1b)}
tem_valor "$SUB_A" && tem_valor "$SUB_B" || { echo "Não achei sub-redes padrão em us-east-1a e us-east-1b"; exit 1; }
TODAS_SUBREDES=$(aws ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC" --query 'Subnets[].SubnetId' --output text)
log "VPC $VPC | sub-rede da zona a: $SUB_A | zona b: $SUB_B"

# ------------------------------------------------------------------ 2. grupos de segurança (R8)
MEU_IP=${MEU_IP:-$(curl -s https://checkip.amazonaws.com | tr -d '[:space:]')}
[ -n "$MEU_IP" ] || { echo "Defina MEU_IP em infra/config.env (IP da equipe para o SSH)"; exit 1; }
log "SSH (porta 22) liberado só para $MEU_IP/32"

garantir_sg() {  # nome descrição
  local id
  id=$(aws ec2 describe-security-groups --filters "Name=group-name,Values=$1" "Name=vpc-id,Values=$VPC" \
        --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || true)
  if ! tem_valor "$id"; then
    id=$(aws ec2 create-security-group --group-name "$1" --description "$2" --vpc-id "$VPC" \
          --query GroupId --output text)
  fi
  echo "$id"
}
regra() {  # repete sem erro se a regra já existe
  aws ec2 authorize-security-group-ingress "$@" >/dev/null 2>&1 || true
}
SG_ALB=$(garantir_sg "$P-sg-alb" "Balanceador - HTTP publico")
SG_ENTRADA=$(garantir_sg "$P-sg-entrada" "Servico de entrada")
SG_TRABALHO=$(garantir_sg "$P-sg-trabalho" "Servico de trabalho")
SG_RDS=$(garantir_sg "$P-sg-rds" "Banco RDS")
regra --group-id "$SG_ALB"      --protocol tcp --port 80   --cidr 0.0.0.0/0
regra --group-id "$SG_ENTRADA"  --protocol tcp --port 8080 --source-group "$SG_ALB"
regra --group-id "$SG_ENTRADA"  --protocol tcp --port 22   --cidr "$MEU_IP/32"
regra --group-id "$SG_TRABALHO" --protocol tcp --port 22   --cidr "$MEU_IP/32"
regra --group-id "$SG_RDS"      --protocol tcp --port 3306 --source-group "$SG_ENTRADA"   # só o serviço de entrada

# ------------------------------------------------------------------ 3. S3, SQS, SSM
if ! aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  aws s3api create-bucket --bucket "$BUCKET" >/dev/null     # us-east-1: sem LocationConstraint
  aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  log "bucket $BUCKET criado"
fi

garantir_fila() {  # nome visibilidade
  local url
  url=$(aws sqs get-queue-url --queue-name "$1" --query QueueUrl --output text 2>/dev/null || true)
  if ! tem_valor "$url"; then
    url=$(aws sqs create-queue --queue-name "$1" --query QueueUrl --output text)
  fi
  aws sqs set-queue-attributes --queue-url "$url" \
    --attributes "VisibilityTimeout=$2,ReceiveMessageWaitTimeSeconds=20,MessageRetentionPeriod=345600"
  echo "$url"
}
# Fila de pedidos: tempo de invisibilidade MAIOR que o tempo de processar um lote.
FILA_PEDIDOS_URL=$(garantir_fila "$FILA_PEDIDOS" "$VISIBILITY_TIMEOUT")
FILA_CONCLUSOES_URL=$(garantir_fila "$FILA_CONCLUSOES" 30)

garantir_segredo() {  # nome — gera um valor aleatório na primeira vez; nunca vai para o repositório
  if ! aws ssm get-parameter --name "$1" >/dev/null 2>&1; then
    aws ssm put-parameter --name "$1" --type SecureString --value "$(openssl rand -hex 16)" >/dev/null
    log "segredo $1 criado no SSM"
  fi
}
garantir_segredo "$SSM_DB"
garantir_segredo "$SSM_CHAVE"

# ------------------------------------------------------------------ 4. código no S3
TMP=$(mktemp -d)
tar czf "$TMP/app.tar.gz" --exclude='__pycache__' --exclude='*.pyc' entrada trabalhador
aws s3 cp "$TMP/app.tar.gz" "s3://$BUCKET/codigo/app.tar.gz" --only-show-errors
log "código enviado para s3://$BUCKET/codigo/app.tar.gz"

# ------------------------------------------------------------------ 5. RDS MySQL Multi-AZ (R4)
ST=$(rds_status "$DB_ID")
case "$ST" in
  ausente)
    if ! aws rds describe-db-subnet-groups --db-subnet-group-name "$DB_SUBNETS" >/dev/null 2>&1; then
      # shellcheck disable=SC2086
      aws rds create-db-subnet-group --db-subnet-group-name "$DB_SUBNETS" \
        --db-subnet-group-description "$P" --subnet-ids $TODAS_SUBREDES >/dev/null
    fi
    DB_PASS=$(aws ssm get-parameter --name "$SSM_DB" --with-decryption --query Parameter.Value --output text)
    aws rds create-db-instance --db-instance-identifier "$DB_ID" \
      --db-instance-class db.t3.micro --engine mysql --allocated-storage 20 --storage-type gp2 \
      --db-name certificados --master-username admin --master-user-password "$DB_PASS" \
      --multi-az --no-publicly-accessible --backup-retention-period 1 --no-deletion-protection \
      --vpc-security-group-ids "$SG_RDS" --db-subnet-group-name "$DB_SUBNETS" \
      --tags "Key=Projeto,Value=$P" >/dev/null
    log "RDS $DB_ID em criação (Multi-AZ, 10 a 15 min)"
    ;;
  stopped) aws rds start-db-instance --db-instance-identifier "$DB_ID" >/dev/null; log "RDS religado" ;;
  *) log "RDS já existe ($ST)" ;;
esac

# ------------------------------------------------------------------ 6. balanceador de carga (R5)
TG=$(tg_arn)
if ! tem_valor "$TG"; then
  TG=$(aws elbv2 create-target-group --name "$TG_NOME" --protocol HTTP --port 8080 --vpc-id "$VPC" \
        --target-type instance --health-check-protocol HTTP --health-check-path /saude \
        --health-check-interval-seconds 10 --health-check-timeout-seconds 5 \
        --healthy-threshold-count 2 --unhealthy-threshold-count 2 --matcher HttpCode=200 \
        --query 'TargetGroups[0].TargetGroupArn' --output text)
fi
aws elbv2 modify-target-group-attributes --target-group-arn "$TG" \
  --attributes Key=deregistration_delay.timeout_seconds,Value=30 >/dev/null

ALB=$(alb_arn)
if ! tem_valor "$ALB"; then
  ALB=$(aws elbv2 create-load-balancer --name "$ALB_NOME" --type application --scheme internet-facing \
         --subnets "$SUB_A" "$SUB_B" --security-groups "$SG_ALB" \
         --tags "Key=Projeto,Value=$P" --query 'LoadBalancers[0].LoadBalancerArn' --output text)
  log "balanceador criado"
fi
aws elbv2 wait load-balancer-available --load-balancer-arns "$ALB"
ALB_DNS=$(aws elbv2 describe-load-balancers --load-balancer-arns "$ALB" --query 'LoadBalancers[0].DNSName' --output text)
LISTENER=$(aws elbv2 describe-listeners --load-balancer-arn "$ALB" --query 'Listeners[0].ListenerArn' --output text 2>/dev/null || true)
if ! tem_valor "$LISTENER"; then
  aws elbv2 create-listener --load-balancer-arn "$ALB" --protocol HTTP --port 80 \
    --default-actions "Type=forward,TargetGroupArn=$TG" >/dev/null
fi
# O serviço de trabalho usa esta URL no QR code dos certificados.
aws ssm put-parameter --name "$SSM_URL" --type String --overwrite --value "http://$ALB_DNS" >/dev/null

# ------------------------------------------------------------------ 7. instâncias EC2 em duas zonas
AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 \
       --query Parameter.Value --output text)

gerar_userdata() {  # serviço, arquivo de saída, host do banco, host da réplica
  sed -e "s|@@SERVICO@@|$1|g" -e "s|@@REGION@@|$AWS_DEFAULT_REGION|g" \
      -e "s|@@FILA_PEDIDOS_URL@@|$FILA_PEDIDOS_URL|g" -e "s|@@FILA_CONCLUSOES_URL@@|$FILA_CONCLUSOES_URL|g" \
      -e "s|@@BUCKET@@|$BUCKET|g" -e "s|@@DB_HOST@@|$3|g" -e "s|@@DB_REPLICA_HOST@@|$4|g" \
      -e "s|@@SSM_DB@@|$SSM_DB|g" -e "s|@@SSM_CHAVE@@|$SSM_CHAVE|g" -e "s|@@SSM_URL@@|$SSM_URL|g" \
      -e "s|@@LOTE_TAMANHO@@|$LOTE_TAMANHO|g" -e "s|@@PROCESSOS@@|$PROCESSOS|g" \
      -e "s|@@ATRASO_MS@@|$ATRASO_MS|g" infra/userdata.sh.tpl > "$2"
}

garantir_instancia() {  # sufixo (ex.: entrada-a), sub-rede, grupo de segurança, serviço, host do banco, host da réplica
  local nome="$P-$1" id estado
  id=$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$nome" \
        "Name=instance-state-name,Values=pending,running,stopping,stopped" \
        --query 'Reservations[].Instances[].InstanceId' --output text)
  if [ -z "$id" ]; then
    gerar_userdata "$4" "$TMP/ud-$1.sh" "$5" "$6"
    id=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$TIPO_INSTANCIA" \
          --subnet-id "$2" --security-group-ids "$3" --iam-instance-profile Name=LabInstanceProfile \
          --user-data "file://$TMP/ud-$1.sh" \
          --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$nome},{Key=Projeto,Value=$P}]" \
          --query 'Instances[0].InstanceId' --output text)
    log "instância $nome criada: $id"
  else
    estado=$(aws ec2 describe-instances --instance-ids "$id" --query 'Reservations[0].Instances[0].State.Name' --output text)
    if [ "$estado" = "stopped" ]; then
      aws ec2 start-instances --instance-ids "$id" >/dev/null
      log "instância $nome religada: $id"
    else
      log "instância $nome já existe ($estado): $id"
    fi
  fi
  echo "$id"
}

# Serviço de trabalho não usa o banco: pode subir enquanto o RDS ainda está sendo criado.
T_A=$(garantir_instancia trabalho-a "$SUB_A" "$SG_TRABALHO" trabalho "" "")
T_B=$(garantir_instancia trabalho-b "$SUB_B" "$SG_TRABALHO" trabalho "" "")

log "aguardando o RDS ficar disponível..."
aws rds wait db-instance-available --db-instance-identifier "$DB_ID"
DB_HOST=$(aws rds describe-db-instances --db-instance-identifier "$DB_ID" --query 'DBInstances[0].Endpoint.Address' --output text)

DB_REPLICA_HOST=""
if [ "$CRIAR_REPLICA" = "1" ]; then
  if [ "$(rds_status "$DB_REPLICA_ID")" = "ausente" ]; then
    aws rds create-db-instance-read-replica --db-instance-identifier "$DB_REPLICA_ID" \
      --source-db-instance-identifier "$DB_ID" --db-instance-class db.t3.micro --no-multi-az \
      --vpc-security-group-ids "$SG_RDS" --no-publicly-accessible >/dev/null
  fi
  aws rds wait db-instance-available --db-instance-identifier "$DB_REPLICA_ID"
  DB_REPLICA_HOST=$(aws rds describe-db-instances --db-instance-identifier "$DB_REPLICA_ID" \
                     --query 'DBInstances[0].Endpoint.Address' --output text)
fi

E_A=$(garantir_instancia entrada-a "$SUB_A" "$SG_ENTRADA" entrada "$DB_HOST" "$DB_REPLICA_HOST")
E_B=$(garantir_instancia entrada-b "$SUB_B" "$SG_ENTRADA" entrada "$DB_HOST" "$DB_REPLICA_HOST")

aws ec2 wait instance-running --instance-ids "$T_A" "$T_B" "$E_A" "$E_B"
if [ "${REINICIAR:-0}" = "1" ]; then
  aws ec2 reboot-instances --instance-ids "$T_A" "$T_B" "$E_A" "$E_B"
  log "instâncias reiniciadas para carregar o código novo"
fi

# ------------------------------------------------------------------ 8. balanceador recebe as instâncias de entrada
aws elbv2 register-targets --target-group-arn "$TG" --targets "Id=$E_A" "Id=$E_B"
log "aguardando as duas instâncias de entrada ficarem saudáveis (instalação leva ~3 min)..."
for _ in $(seq 1 60); do
  SAUDAVEIS=$(aws elbv2 describe-target-health --target-group-arn "$TG" \
    --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])" --output text)
  [ "$SAUDAVEIS" = "2" ] && break
  sleep 15
done

ZA=$(aws ec2 describe-instances --instance-ids "$E_A" --query 'Reservations[0].Instances[0].Placement.AvailabilityZone' --output text)
ZB=$(aws ec2 describe-instances --instance-ids "$E_B" --query 'Reservations[0].Instances[0].Placement.AvailabilityZone' --output text)
cat << FIM

============================ PRONTO ($(date +%H:%M:%S)) ============================
 URL do sistema : http://$ALB_DNS
 Entrada        : $E_A ($ZA)  |  $E_B ($ZB)
 Trabalho       : $T_A  |  $T_B
 Saudáveis no balanceador: ${SAUDAVEIS:-0}/2
 Teste          : cd cliente && python3 enviar_pedido.py --url http://$ALB_DNS --repetir --aguardar
 Ao terminar    : ./infra/pausar.sh (intervalos)  ou  ./infra/remover.sh (fim do projeto)
=====================================================================
FIM
rm -rf "$TMP"
