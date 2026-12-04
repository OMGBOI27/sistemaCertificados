"""Configuração do serviço de entrada.

Tudo vem de variáveis de ambiente (arquivo /etc/sdp.env, escrito pelo user data).
Nenhuma credencial fica no código: a senha do banco é lida do SSM Parameter Store
com o papel da instância (LabRole).
"""
import os

REGION = os.environ.get("AWS_REGION", "us-east-1")

FILA_PEDIDOS_URL = os.environ.get("FILA_PEDIDOS_URL", "")
FILA_CONCLUSOES_URL = os.environ.get("FILA_CONCLUSOES_URL", "")
BUCKET = os.environ.get("BUCKET_CERTIFICADOS", "")

DB_HOST = os.environ.get("DB_HOST", "")
DB_REPLICA_HOST = os.environ.get("DB_REPLICA_HOST", "")  # vazio = sem réplica de leitura
DB_NAME = os.environ.get("DB_NAME", "certificados")
DB_USER = os.environ.get("DB_USER", "admin")
SSM_DB_PASSWORD = os.environ.get("SSM_DB_PASSWORD", "/sdp-cert/db-password")
# Só para testes locais; em produção a senha vem do SSM.
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")

LOTE_TAMANHO = int(os.environ.get("LOTE_TAMANHO", "50"))
MAX_PARTICIPANTES = int(os.environ.get("MAX_PARTICIPANTES", "5000"))

# Quanto tempo a lista pública pode ficar desatualizada (R4).
LISTA_PUBLICA_TTL_S = int(os.environ.get("LISTA_PUBLICA_TTL_S", "10"))
