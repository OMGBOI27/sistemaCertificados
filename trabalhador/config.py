"""Configuração do serviço de trabalho (variáveis de ambiente em /etc/sdp.env)."""
import os

REGION = os.environ.get("AWS_REGION", "us-east-1")
FILA_PEDIDOS_URL = os.environ.get("FILA_PEDIDOS_URL", "")
FILA_CONCLUSOES_URL = os.environ.get("FILA_CONCLUSOES_URL", "")
BUCKET = os.environ.get("BUCKET_CERTIFICADOS", "")

# Parâmetros do SSM (a chave não fica no código nem no repositório).
SSM_CHAVE_VALIDACAO = os.environ.get("SSM_CHAVE_VALIDACAO", "/sdp-cert/chave-validacao")
SSM_URL_BASE = os.environ.get("SSM_URL_BASE", "/sdp-cert/url-base")
# Só para testes locais.
CHAVE_VALIDACAO = os.environ.get("CHAVE_VALIDACAO", "")
URL_BASE = os.environ.get("URL_BASE", "")

# Processos em paralelo para gerar os PDFs de um lote (R2).
PROCESSOS = int(os.environ.get("PROCESSOS", "2"))
# Simula um modelo de certificado pesado (imagens, fontes, assinatura digital).
# Serve para a demonstração: com 300 ms, 1.000 certificados levam ~150 s numa
# instância com 2 processos e ~75 s com duas instâncias. 0 = sem atraso.
ATRASO_MS = int(os.environ.get("ATRASO_MS", "0"))
