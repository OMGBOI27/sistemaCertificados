#!/bin/bash
# User data: roda uma vez, na primeira inicialização da instância.
# Os marcadores @@...@@ são trocados por infra/implantar.sh antes de lançar a instância.
set -euxo pipefail
exec > >(tee -a /var/log/sdp-userdata.log) 2>&1

dnf install -y python3-pip tar gzip

mkdir -p /opt/sdp

# Configuração (sem segredos: a senha do banco e a chave de validação ficam no SSM
# e são lidas pelo papel da instância, LabRole).
cat > /etc/sdp.env <<'ENV'
AWS_REGION=@@REGION@@
AWS_DEFAULT_REGION=@@REGION@@
FILA_PEDIDOS_URL=@@FILA_PEDIDOS_URL@@
FILA_CONCLUSOES_URL=@@FILA_CONCLUSOES_URL@@
BUCKET_CERTIFICADOS=@@BUCKET@@
DB_HOST=@@DB_HOST@@
DB_REPLICA_HOST=@@DB_REPLICA_HOST@@
DB_NAME=certificados
DB_USER=admin
SSM_DB_PASSWORD=@@SSM_DB@@
SSM_CHAVE_VALIDACAO=@@SSM_CHAVE@@
SSM_URL_BASE=@@SSM_URL@@
LOTE_TAMANHO=@@LOTE_TAMANHO@@
PROCESSOS=@@PROCESSOS@@
ATRASO_MS=@@ATRASO_MS@@
ENV

# Baixa o código do S3. Roda de novo a cada partida do serviço: religar a
# instância (ou reiniciá-la) já pega a versão mais recente enviada por implantar.sh.
cat > /opt/sdp/atualizar.sh <<'ATU'
#!/bin/bash
set -e
aws s3 cp s3://@@BUCKET@@/codigo/app.tar.gz /tmp/app.tar.gz --only-show-errors
tar xzf /tmp/app.tar.gz -C /opt/sdp
ATU
chmod +x /opt/sdp/atualizar.sh
/opt/sdp/atualizar.sh

python3 -m venv /opt/sdp/venv
/opt/sdp/venv/bin/pip install --quiet -r /opt/sdp/@@SERVICO@@/requirements.txt

if [ "@@SERVICO@@" = "entrada" ]; then
cat > /etc/systemd/system/sdp-entrada.service <<'UNIT'
[Unit]
Description=Servico de entrada (API de pedidos)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/sdp.env
WorkingDirectory=/opt/sdp/entrada
ExecStartPre=/opt/sdp/atualizar.sh
ExecStart=/opt/sdp/venv/bin/python -m gunicorn -b 0.0.0.0:8080 --workers 2 --threads 4 --timeout 30 app:app
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/sdp-consumidor.service <<'UNIT'
[Unit]
Description=Consumidor da fila de conclusoes
After=sdp-entrada.service

[Service]
EnvironmentFile=/etc/sdp.env
WorkingDirectory=/opt/sdp/entrada
ExecStart=/opt/sdp/venv/bin/python consumidor.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now sdp-entrada.service sdp-consumidor.service
else
cat > /etc/systemd/system/sdp-trabalhador.service <<'UNIT'
[Unit]
Description=Servico de trabalho (gera certificados)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/sdp.env
WorkingDirectory=/opt/sdp/trabalhador
ExecStartPre=/opt/sdp/atualizar.sh
ExecStart=/opt/sdp/venv/bin/python worker.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now sdp-trabalhador.service
fi
