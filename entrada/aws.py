"""Clientes boto3 com prazo de espera e novas tentativas (R3).

- connect_timeout/read_timeout: prazo de espera de cada chamada.
- retries standard, max_attempts=4: até 3 novas tentativas, com espera crescente
  (backoff exponencial com jitter) feitas pelo próprio botocore.
"""
from functools import lru_cache

import boto3
from botocore.config import Config

import config

_RETRIES = {"max_attempts": 4, "mode": "standard"}
_CFG = Config(region_name=config.REGION, connect_timeout=3, read_timeout=5, retries=_RETRIES)
# Long polling do SQS espera até 20 s: o prazo de leitura precisa ser maior que isso.
_CFG_POLLING = Config(region_name=config.REGION, connect_timeout=3, read_timeout=30, retries=_RETRIES)
_CFG_S3 = Config(region_name=config.REGION, signature_version="s3v4", connect_timeout=3,
                 read_timeout=5, retries=_RETRIES)


@lru_cache(maxsize=None)
def sqs():
    return boto3.client("sqs", config=_CFG)


@lru_cache(maxsize=None)
def sqs_polling():
    return boto3.client("sqs", config=_CFG_POLLING)


@lru_cache(maxsize=None)
def s3():
    return boto3.client("s3", config=_CFG_S3)


@lru_cache(maxsize=None)
def ssm():
    return boto3.client("ssm", config=_CFG)
