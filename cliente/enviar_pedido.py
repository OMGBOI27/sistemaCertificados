#!/usr/bin/env python3
"""Cliente de teste: envia a lista de participantes e acompanha o pedido.

Chamada remota com (R3):
  - prazo de espera (timeout) de 10 s por tentativa;
  - no máximo 4 tentativas, com espera de 0,5 / 1 / 2 s entre elas;
  - a MESMA Idempotency-Key em todas as tentativas, gerada uma vez por pedido.

Exemplos:
  python enviar_pedido.py --url http://SEU-ALB --aguardar
  python enviar_pedido.py --url http://SEU-ALB --repetir        # prova da idempotência
  python enviar_pedido.py --url http://SEU-ALB --chave minha-chave-1
"""
import argparse
import json
import sys
import time
import uuid
from datetime import datetime

import requests

TENTATIVAS = 4
PRAZO_S = 10


def agora():
    return datetime.now().strftime("%H:%M:%S")


def enviar(url, corpo, chave):
    for tentativa in range(TENTATIVAS):
        try:
            r = requests.post(url + "/pedidos", json=corpo, timeout=PRAZO_S,
                              headers={"Idempotency-Key": chave})
            if r.status_code < 500:  # 2xx e 4xx: resposta definitiva
                return r
            print("[%s] tentativa %d: HTTP %d" % (agora(), tentativa + 1, r.status_code))
        except requests.RequestException as e:
            print("[%s] tentativa %d falhou: %s" % (agora(), tentativa + 1, e.__class__.__name__))
        if tentativa < TENTATIVAS - 1:
            time.sleep(0.5 * 2 ** tentativa)
    raise SystemExit("serviço indisponível depois de %d tentativas" % TENTATIVAS)


def aguardar(url, pedido_id, inicio):
    ultimo = None
    while True:
        try:
            r = requests.get("%s/pedidos/%s" % (url, pedido_id), timeout=PRAZO_S)
            r.raise_for_status()
            p = r.json()
        except requests.RequestException as e:
            print("[%s] consulta falhou (%s); tentando de novo" % (agora(), e.__class__.__name__))
            time.sleep(2)
            continue
        linha = "%s %d/%d lotes" % (p["status"], p["lotes_concluidos"], p["total_lotes"])
        if linha != ultimo:
            print("[%s] %s" % (agora(), linha))
            ultimo = linha
        if p["status"] == "concluido":
            print("[%s] concluído em %.1f s" % (agora(), time.time() - inicio))
            return p
        time.sleep(2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True, help="endereço do balanceador, ex.: http://xxx.elb.amazonaws.com")
    ap.add_argument("--arquivo", default="../dados/participantes.json")
    ap.add_argument("--chave", default=None, help="Idempotency-Key (padrão: uma nova por execução)")
    ap.add_argument("--repetir", action="store_true", help="envia de novo com a mesma chave")
    ap.add_argument("--aguardar", action="store_true", help="acompanha até concluir")
    a = ap.parse_args()
    url = a.url.rstrip("/")

    with open(a.arquivo, encoding="utf-8") as f:
        corpo = json.load(f)
    chave = a.chave or str(uuid.uuid4())

    inicio = time.time()
    print("[%s] enviando %d participantes (Idempotency-Key=%s)"
          % (agora(), len(corpo["participantes"]), chave))
    r = enviar(url, corpo, chave)
    print("[%s] HTTP %d, atendido por %s (%s)\n%s" % (
        agora(), r.status_code, r.headers.get("X-Instancia"), r.headers.get("X-Zona"),
        json.dumps(r.json(), indent=2, ensure_ascii=False)))
    if r.status_code >= 400:
        sys.exit(1)
    pedido_id = r.json()["id"]

    if a.repetir:
        print("\n[%s] repetindo o envio com a mesma chave..." % agora())
        r2 = enviar(url, corpo, chave)
        j = r2.json()
        print("[%s] HTTP %d, repetido=%s, mesmo número de acompanhamento: %s"
              % (agora(), r2.status_code, j.get("repetido"), j.get("id") == pedido_id))

    print("\nacompanhar: GET %s/pedidos/%s" % (url, pedido_id))
    print("quem processa: GET %s/pedidos/%s/lotes" % (url, pedido_id))
    if a.aguardar:
        aguardar(url, pedido_id, inicio)


if __name__ == "__main__":
    main()
