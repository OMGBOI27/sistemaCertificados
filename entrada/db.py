"""Acesso ao RDS MySQL: conexão com prazo de espera, novas tentativas e transação."""
import contextlib
import logging
import os
import threading
import time

import pymysql
from pymysql.cursors import DictCursor

import config
from aws import ssm

log = logging.getLogger("db")
_senha = None
_trava = threading.Lock()


def senha():
    global _senha
    if _senha is None:
        with _trava:
            if _senha is None:
                if config.DB_PASSWORD:
                    _senha = config.DB_PASSWORD
                else:
                    r = ssm().get_parameter(Name=config.SSM_DB_PASSWORD, WithDecryption=True)
                    _senha = r["Parameter"]["Value"]
    return _senha


def conectar(replica=False):
    """Abre conexão. replica=True usa a réplica de leitura, se existir.

    Prazo de 3 s para conectar e 10 s por consulta; 3 tentativas com espera de
    0,5 s e 1 s entre elas.
    """
    host = config.DB_REPLICA_HOST if (replica and config.DB_REPLICA_HOST) else config.DB_HOST
    ultimo = None
    for tentativa in range(3):
        try:
            return pymysql.connect(
                host=host, user=config.DB_USER, password=senha(), database=config.DB_NAME,
                port=int(os.environ.get("DB_PORT", "3306")),
                connect_timeout=3, read_timeout=10, write_timeout=10,
                cursorclass=DictCursor, charset="utf8mb4", autocommit=False)
        except pymysql.err.OperationalError as e:
            ultimo = e
            log.warning("falha ao conectar em %s (tentativa %d): %s", host, tentativa + 1, e)
            if tentativa < 2:
                time.sleep(0.5 * 2 ** tentativa)
    raise ultimo


@contextlib.contextmanager
def transacao(replica=False):
    con = conectar(replica)
    try:
        with con.cursor() as cur:
            yield cur
        con.commit()
    except Exception:
        try:
            con.rollback()
        except Exception:
            pass
        raise
    finally:
        con.close()


def inicializar_schema():
    """Cria as tabelas, se necessário. A trava evita corrida entre as duas instâncias."""
    caminho = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(caminho, encoding="utf-8") as f:
        comandos = [c.strip() for c in f.read().split(";") if c.strip()]
    con = conectar()
    try:
        with con.cursor() as cur:
            cur.execute("SELECT GET_LOCK('sdp_schema', 30) AS ok")
            for comando in comandos:
                cur.execute(comando)
            cur.execute("SELECT RELEASE_LOCK('sdp_schema')")
        con.commit()
    finally:
        con.close()
