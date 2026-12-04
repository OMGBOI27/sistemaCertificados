"""Consumidor da fila de conclusões (roda nas instâncias de entrada).

O serviço de trabalho avisa, por uma segunda fila, quando começa e quando termina
cada lote. Este processo atualiza o banco do serviço de entrada. Assim cada serviço
escreve só nos próprios dados: o trabalhador grava no S3 e o banco é da entrada.

As atualizações são idempotentes: a mesma mensagem entregue duas vezes não muda o
resultado.
"""
import json
import logging
import signal
import time

import config
import db
from aws import sqs_polling

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("consumidor")
_parar = False


def _sinal(*_):
    global _parar
    _parar = True


def aplicar_inicio(msg):
    with db.transacao() as cur:
        cur.execute("UPDATE lotes SET status='processando', processado_por=%s, "
                    "iniciado_em=NOW(3) WHERE pedido_id=%s AND numero=%s "
                    "AND status IN ('pendente','enfileirado','processando')",
                    ("%s (%s)" % (msg["instancia"], msg["zona"]), msg["pedido_id"], msg["lote"]))
        cur.execute("UPDATE pedidos SET status='processando' WHERE id=%s AND status='recebido'",
                    (msg["pedido_id"],))


def aplicar_conclusao(msg):
    pedido_id = msg["pedido_id"]
    linhas = [(c["codigo"], pedido_id, c["participante_id"], c["nome"], c["s3_key"])
              for c in msg["certificados"]]
    with db.transacao() as cur:
        cur.executemany(
            "INSERT INTO certificados (codigo_validacao, pedido_id, participante_id, nome, s3_key) "
            "VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE codigo_validacao=codigo_validacao",
            linhas)
        cur.execute("UPDATE lotes SET status='concluido', concluido_em=NOW(3), processado_por=%s "
                    "WHERE pedido_id=%s AND numero=%s AND status<>'concluido'",
                    ("%s (%s)" % (msg["instancia"], msg["zona"]), pedido_id, msg["lote"]))
        cur.execute("UPDATE pedidos SET lotes_concluidos=(SELECT COUNT(*) FROM lotes "
                    "WHERE pedido_id=%s AND status='concluido') WHERE id=%s", (pedido_id, pedido_id))
        cur.execute("UPDATE pedidos SET status='concluido', concluido_em=NOW(3) "
                    "WHERE id=%s AND lotes_concluidos>=total_lotes AND status<>'concluido'",
                    (pedido_id,))


def tratar(msg):
    if msg.get("tipo") == "inicio":
        aplicar_inicio(msg)
    elif msg.get("tipo") == "conclusao":
        aplicar_conclusao(msg)
    else:
        log.warning("mensagem desconhecida ignorada: %s", str(msg)[:200])


def main():
    signal.signal(signal.SIGTERM, _sinal)
    db.inicializar_schema()
    log.info("consumidor de conclusões iniciado")
    while not _parar:
        try:
            r = sqs_polling().receive_message(QueueUrl=config.FILA_CONCLUSOES_URL,
                                              MaxNumberOfMessages=10, WaitTimeSeconds=20)
        except Exception:
            log.exception("erro ao ler a fila de conclusões")
            time.sleep(2)
            continue
        for m in r.get("Messages", []):
            try:
                tratar(json.loads(m["Body"]))
                # Apaga só depois de gravar no banco.
                sqs_polling().delete_message(QueueUrl=config.FILA_CONCLUSOES_URL,
                                             ReceiptHandle=m["ReceiptHandle"])
            except Exception:
                # Sem apagar: a mensagem volta à fila depois do tempo de invisibilidade.
                log.exception("erro ao aplicar mensagem; ela será reentregue")


if __name__ == "__main__":
    main()
