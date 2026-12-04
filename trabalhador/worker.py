"""Serviço de trabalho: retira lotes da fila SQS e gera os certificados em PDF.

Regras que garantem "sem perda e sem duplicação" (R5):
  1. A mensagem só é apagada depois de gravar o resultado (PDFs + manifesto no S3)
     e de avisar a conclusão. Se a instância cair antes, a mensagem volta à fila.
  2. O tempo de invisibilidade da fila (VisibilityTimeout) é maior que o tempo de
     processar um lote. Enquanto o lote está em andamento, o outro trabalhador não o vê.
  3. Se a mensagem for entregue duas vezes, o manifesto do lote no S3 mostra que o
     trabalho já foi feito (ja_concluido) e nada é gerado de novo.
"""
import json
import logging
import multiprocessing as mp
import signal
import time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timezone

import certificado
import config
from aws import s3, sqs, sqs_polling, ssm
from meta import INSTANCIA, ZONA

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("trabalhador")
_parar = False


def _sinal(*_):
    global _parar
    _parar = True


def _parametro(nome):
    return ssm().get_parameter(Name=nome, WithDecryption=True)["Parameter"]["Value"]


def chave_manifesto(pedido_id, lote):
    return "certificados/%s/lote-%04d.json" % (pedido_id, lote)


def ler_manifesto(pedido_id, lote):
    """ja_concluido: devolve o manifesto do lote, ou None se o lote ainda não foi feito."""
    try:
        obj = s3().get_object(Bucket=config.BUCKET, Key=chave_manifesto(pedido_id, lote))
        return json.loads(obj["Body"].read())
    except s3().exceptions.NoSuchKey:
        return None


def gerar_um(args):
    """Roda num processo filho: um certificado = um PDF no S3."""
    pedido_id, evento, p, chave, url_base, atraso_ms = args
    codigo = certificado.codigo_validacao(chave, pedido_id, p["id"])
    pdf = certificado.gerar_pdf(p["nome"], evento, p.get("tipo_participacao", "Participante"),
                                p.get("carga_horaria", 20), codigo,
                                "%s/certificados/%s" % (url_base, codigo))
    if atraso_ms:
        time.sleep(atraso_ms / 1000.0)
    key = "certificados/%s/%s.pdf" % (pedido_id, p["id"])
    s3().put_object(Bucket=config.BUCKET, Key=key, Body=pdf, ContentType="application/pdf")
    return {"participante_id": p["id"], "nome": p["nome"], "codigo": codigo, "s3_key": key}


def avisar(tipo, pedido_id, lote, extra=None):
    msg = {"tipo": tipo, "pedido_id": pedido_id, "lote": lote,
           "instancia": INSTANCIA, "zona": ZONA}
    msg.update(extra or {})
    sqs().send_message(QueueUrl=config.FILA_CONCLUSOES_URL,
                       MessageBody=json.dumps(msg, ensure_ascii=False))


def processar_lote(pool, ctx, corpo):
    pedido_id, lote = corpo["pedido_id"], corpo["lote"]
    manifesto = ler_manifesto(pedido_id, lote)
    if manifesto is not None:
        log.info("%s (%s): lote %s/%s já concluído, só reenviando o aviso",
                 INSTANCIA, ZONA, pedido_id, lote)
    else:
        log.info("%s (%s) processa pedido %s lote %s (%d certificados)",
                 INSTANCIA, ZONA, pedido_id, lote, len(corpo["participantes"]))
        avisar("inicio", pedido_id, lote)
        inicio = time.time()
        tarefas = [(pedido_id, corpo["evento"], p, ctx["chave"], ctx["url_base"], config.ATRASO_MS)
                   for p in corpo["participantes"]]
        certificados = list(pool.map(gerar_um, tarefas))
        manifesto = {"pedido_id": pedido_id, "lote": lote, "certificados": certificados,
                     "instancia": INSTANCIA, "zona": ZONA,
                     "concluido_em": datetime.now(timezone.utc).isoformat()}
        s3().put_object(Bucket=config.BUCKET, Key=chave_manifesto(pedido_id, lote),
                        Body=json.dumps(manifesto, ensure_ascii=False).encode(),
                        ContentType="application/json")
        log.info("%s lote %s/%s pronto em %.1f s", INSTANCIA, pedido_id, lote, time.time() - inicio)
    avisar("conclusao", pedido_id, lote, {"certificados": manifesto["certificados"]})


def novo_pool():
    return ProcessPoolExecutor(max_workers=config.PROCESSOS, mp_context=mp.get_context("spawn"))


def main():
    signal.signal(signal.SIGTERM, _sinal)
    ctx = {"chave": config.CHAVE_VALIDACAO or _parametro(config.SSM_CHAVE_VALIDACAO),
           "url_base": (config.URL_BASE or _parametro(config.SSM_URL_BASE)).rstrip("/")}
    pool = novo_pool()
    log.info("trabalhador %s (%s) iniciado: %d processos, atraso %d ms",
             INSTANCIA, ZONA, config.PROCESSOS, config.ATRASO_MS)
    while not _parar:
        try:
            r = sqs_polling().receive_message(QueueUrl=config.FILA_PEDIDOS_URL,
                                              MaxNumberOfMessages=1, WaitTimeSeconds=20)
        except Exception:
            log.exception("erro ao ler a fila")
            time.sleep(2)
            continue
        for m in r.get("Messages", []):
            try:
                processar_lote(pool, ctx, json.loads(m["Body"]))
                # Regra 1: só apaga depois de gravar o resultado e avisar.
                sqs().delete_message(QueueUrl=config.FILA_PEDIDOS_URL,
                                     ReceiptHandle=m["ReceiptHandle"])
            except BrokenProcessPool:
                log.exception("pool quebrado; recriando. A mensagem volta à fila.")
                pool = novo_pool()
            except Exception:
                log.exception("erro ao processar a mensagem; ela volta à fila")


if __name__ == "__main__":
    main()
