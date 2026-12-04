"""Serviço de entrada (Flask).

Responsabilidades:
  - receber o pedido de certificados e devolver um número de acompanhamento;
  - dividir os participantes em lotes e colocá-los na fila SQS;
  - responder consultas (situação do pedido, validação de certificado).

Dados que este serviço possui (RDS): pedidos, lotes, certificados (índice).
Os PDFs ficam no S3 e quem os grava é o serviço de trabalho.
"""
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime

import pymysql
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, jsonify, redirect, request

import config
import db
import lotes as lotes_mod
from aws import s3, sqs
from meta import INSTANCIA, ZONA

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("entrada")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
app.json.ensure_ascii = False

ID_VALIDO = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


@app.after_request
def cabecalhos(resp):
    resp.headers["X-Instancia"] = INSTANCIA
    resp.headers["X-Zona"] = ZONA
    return resp


def limpar(obj):
    """Converte datetime em texto ISO para o JSON."""
    if isinstance(obj, dict):
        return {k: limpar(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [limpar(v) for v in obj]
    if isinstance(obj, datetime):
        return obj.isoformat(timespec="milliseconds") + "Z"
    return obj


def resposta(dados, status=200):
    return jsonify(limpar(dados)), status


# ---------------------------------------------------------------- saúde
@app.get("/saude")
def saude():
    """Usada pelo balanceador. Não consulta o banco de propósito: uma oscilação do
    banco não deve tirar as duas instâncias do grupo ao mesmo tempo."""
    return resposta({"status": "ok", "instancia": INSTANCIA, "zona": ZONA})


# ---------------------------------------------------------------- pedidos
def validar_corpo(dados):
    if not isinstance(dados, dict):
        return "o corpo deve ser um objeto JSON"
    if not str(dados.get("evento", "")).strip():
        return "campo 'evento' obrigatório"
    parts = dados.get("participantes")
    if not isinstance(parts, list) or not parts:
        return "campo 'participantes' deve ser uma lista não vazia"
    if len(parts) > config.MAX_PARTICIPANTES:
        return "no máximo %d participantes por pedido" % config.MAX_PARTICIPANTES
    vistos = set()
    for p in parts:
        if not isinstance(p, dict):
            return "cada participante deve ser um objeto"
        pid, nome = str(p.get("id", "")), str(p.get("nome", "")).strip()
        if not ID_VALIDO.match(pid):
            return "id de participante inválido: %r" % pid
        if not nome or len(nome) > 150:
            return "nome inválido para o participante %s" % pid
        if pid in vistos:
            return "id de participante repetido: %s" % pid
        vistos.add(pid)
    return None


def normalizar(dados):
    """Mantém só o que o trabalhador precisa e deixa a mensagem pequena."""
    evento = {"nome": str(dados["evento"])[:200],
              "data": str(dados.get("data", ""))[:20],
              "local": str(dados.get("local", ""))[:120]}
    parts = [{"id": str(p["id"]), "nome": str(p["nome"]).strip(),
              "tipo_participacao": str(p.get("tipo_participacao", "Participante"))[:30],
              "carga_horaria": int(p.get("carga_horaria", 20))}
             for p in dados["participantes"]]
    return evento, parts


def enfileirar_pendentes(pedido_id, evento, partes):
    """Envia à fila os lotes ainda 'pendente'. Pode ser chamada de novo sem dano:
    se a chamada anterior caiu entre gravar o pedido e enviar à fila, a repetição
    com a mesma chave termina o envio."""
    with db.transacao() as cur:
        cur.execute("SELECT numero FROM lotes WHERE pedido_id=%s AND status='pendente' "
                    "ORDER BY numero", (pedido_id,))
        pendentes = [r["numero"] for r in cur.fetchall() if r["numero"] <= len(partes)]
    for bloco in lotes_mod.em_blocos(pendentes, 10):  # send_message_batch aceita 10
        entradas = [{"Id": str(n),
                     "MessageBody": json.dumps({"pedido_id": pedido_id, "lote": n,
                                                "evento": evento,
                                                "participantes": partes[n - 1]},
                                               ensure_ascii=False)}
                    for n in bloco]
        r = sqs().send_message_batch(QueueUrl=config.FILA_PEDIDOS_URL, Entries=entradas)
        if r.get("Failed"):
            raise RuntimeError("falha ao enviar lotes à fila: %s" % r["Failed"])
        with db.transacao() as cur:
            cur.executemany("UPDATE lotes SET status='enfileirado' "
                            "WHERE pedido_id=%s AND numero=%s AND status='pendente'",
                            [(pedido_id, n) for n in bloco])
    return len(pendentes)


@app.post("/pedidos")
def criar_pedido():
    chave = request.headers.get("Idempotency-Key", "").strip()
    if not chave or len(chave) > 64:
        return resposta({"erro": "cabeçalho Idempotency-Key obrigatório (até 64 caracteres)"}, 400)
    dados = request.get_json(silent=True)
    erro = validar_corpo(dados)
    if erro:
        return resposta({"erro": erro}, 400)

    evento, partes_lista = normalizar(dados)
    blocos = lotes_mod.em_blocos(partes_lista, config.LOTE_TAMANHO)
    hash_corpo = hashlib.sha256(json.dumps([evento, partes_lista], sort_keys=True,
                                           ensure_ascii=False).encode()).hexdigest()
    pedido_id = str(uuid.uuid4())
    criado = True
    try:
        with db.transacao() as cur:
            cur.execute("INSERT INTO pedidos (id, chave_idempotencia, hash_corpo, evento, "
                        "total_participantes, total_lotes) VALUES (%s,%s,%s,%s,%s,%s)",
                        (pedido_id, chave, hash_corpo, evento["nome"],
                         len(partes_lista), len(blocos)))
            cur.executemany("INSERT INTO lotes (pedido_id, numero) VALUES (%s,%s)",
                            [(pedido_id, n) for n in range(1, len(blocos) + 1)])
    except pymysql.err.IntegrityError:
        # A restrição UNIQUE da chave garante: duas chamadas simultâneas com a
        # mesma chave nunca criam dois pedidos.
        criado = False

    if not criado:
        with db.transacao() as cur:
            cur.execute("SELECT id, hash_corpo FROM pedidos WHERE chave_idempotencia=%s", (chave,))
            existente = cur.fetchone()
        if existente["hash_corpo"] != hash_corpo:
            return resposta({"erro": "Idempotency-Key já usada com outro conteúdo"}, 409)
        pedido_id = existente["id"]
        log.info("pedido repetido chave=%s -> %s", chave, pedido_id)

    enfileirar_pendentes(pedido_id, evento, blocos)

    with db.transacao() as cur:  # situação logo após o envio: lida do primário
        cur.execute("SELECT id, status, total_participantes, total_lotes, lotes_concluidos "
                    "FROM pedidos WHERE id=%s", (pedido_id,))
        pedido = cur.fetchone()
    pedido["repetido"] = not criado
    if criado:
        log.info("pedido criado %s (%d participantes, %d lotes)", pedido_id,
                 len(partes_lista), len(blocos))
    return resposta(pedido, 201 if criado else 200)


@app.get("/pedidos/<pedido_id>")
def ver_pedido(pedido_id):
    # Situação do pedido: precisa da versão mais recente -> primário.
    with db.transacao() as cur:
        cur.execute("SELECT id, evento, status, total_participantes, total_lotes, "
                    "lotes_concluidos, criado_em, concluido_em FROM pedidos WHERE id=%s",
                    (pedido_id,))
        p = cur.fetchone()
    if not p:
        return resposta({"erro": "pedido não encontrado"}, 404)
    p["lido_de"] = "primario"
    return resposta(p)


@app.get("/pedidos/<pedido_id>/lotes")
def ver_lotes(pedido_id):
    with db.transacao() as cur:
        cur.execute("SELECT numero, status, processado_por, iniciado_em, concluido_em "
                    "FROM lotes WHERE pedido_id=%s ORDER BY numero", (pedido_id,))
        itens = cur.fetchall()
    if not itens:
        return resposta({"erro": "pedido não encontrado"}, 404)
    por_instancia = {}
    for it in itens:
        if it["processado_por"]:
            ch = "%s [%s]" % (it["processado_por"], it["status"])
            por_instancia[ch] = por_instancia.get(ch, 0) + 1
    return resposta({"pedido_id": pedido_id, "por_instancia": por_instancia, "lotes": itens})


# ---------------------------------------------------------------- certificados
_cache = {}
_cache_trava = threading.Lock()


def lista_publica(pedido_id, limite):
    """Lista pública de certificados emitidos: pode vir desatualizada.

    Com réplica de leitura configurada, lê da réplica (atraso de replicação).
    Sem réplica, lê do primário mas guarda o resultado em memória por
    LISTA_PUBLICA_TTL_S segundos. Nos dois casos a declaração é a mesma: o
    painel pode estar até ~10 s atrasado.
    """
    usa_replica = bool(config.DB_REPLICA_HOST)
    chave = (pedido_id, limite)
    agora = time.time()
    if not usa_replica:
        with _cache_trava:
            item = _cache.get(chave)
            if item and agora - item[0] < config.LISTA_PUBLICA_TTL_S:
                return item[1], "primario (cache de %ds)" % config.LISTA_PUBLICA_TTL_S
    sql = ("SELECT codigo_validacao, pedido_id, participante_id, nome, emitido_em "
           "FROM certificados")
    args = []
    if pedido_id:
        sql += " WHERE pedido_id=%s"
        args.append(pedido_id)
    sql += " ORDER BY emitido_em DESC LIMIT %s"
    args.append(limite)
    with db.transacao(replica=True) as cur:
        cur.execute(sql, args)
        itens = cur.fetchall()
    if not usa_replica:
        with _cache_trava:
            _cache[chave] = (agora, itens)
    return itens, ("replica" if usa_replica else "primario (cache de %ds)"
                   % config.LISTA_PUBLICA_TTL_S)


@app.get("/certificados")
def listar_certificados():
    try:
        limite = max(1, min(int(request.args.get("limite", 50)), 200))
    except ValueError:
        limite = 50
    itens, origem = lista_publica(request.args.get("pedido_id"), limite)
    return resposta({"lido_de": origem,
                     "pode_estar_desatualizado_ate_s": config.LISTA_PUBLICA_TTL_S,
                     "total_na_resposta": len(itens), "certificados": itens})


def _buscar_certificado(codigo):
    # Código de validação precisa da versão mais recente -> primário.
    with db.transacao() as cur:
        cur.execute("SELECT codigo_validacao, pedido_id, participante_id, nome, s3_key, "
                    "emitido_em FROM certificados WHERE codigo_validacao=%s", (codigo,))
        return cur.fetchone()


@app.get("/certificados/<codigo>")
def validar_certificado(codigo):
    c = _buscar_certificado(codigo.upper())
    if not c:
        return resposta({"valido": False, "erro": "código não encontrado"}, 404)
    c.pop("s3_key")
    c["valido"] = True
    c["lido_de"] = "primario"
    return resposta(c)


@app.get("/certificados/<codigo>/pdf")
def baixar_certificado(codigo):
    c = _buscar_certificado(codigo.upper())
    if not c:
        return resposta({"erro": "código não encontrado"}, 404)
    url = s3().generate_presigned_url(
        "get_object", Params={"Bucket": config.BUCKET, "Key": c["s3_key"]}, ExpiresIn=300)
    return redirect(url, code=302)


# ---------------------------------------------------------------- erros
@app.errorhandler(pymysql.MySQLError)
@app.errorhandler(BotoCoreError)
@app.errorhandler(ClientError)
@app.errorhandler(RuntimeError)
def indisponivel(e):
    log.exception("dependência indisponível: %s", e)
    resp, status = resposta({"erro": "serviço temporariamente indisponível, tente de novo"}, 503)
    resp.headers["Retry-After"] = "2"
    return resp, status


def iniciar():
    if config.DB_HOST:
        db.inicializar_schema()


if config.DB_HOST:
    try:
        iniciar()
    except Exception:  # o systemd reinicia; o balanceador só envia tráfego quando /saude responde
        log.exception("não foi possível inicializar o esquema agora")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
