"""Testes do serviço de entrada que não precisam da AWS nem do banco.
Rodar: python3 tests/test_entrada.py"""
import os
import sys
import unittest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "entrada"))
import lotes  # noqa: E402
from app import app, normalizar, validar_corpo  # noqa: E402


def corpo(n=3):
    return {"evento": "Evento", "data": "2026-12-10", "local": "Belém",
            "participantes": [{"id": "P%04d" % i, "nome": "Pessoa %d" % i} for i in range(1, n + 1)]}


class TestLotes(unittest.TestCase):
    def test_divisao(self):
        self.assertEqual([len(b) for b in lotes.em_blocos(range(1000), 50)], [50] * 20)
        self.assertEqual([len(b) for b in lotes.em_blocos(range(101), 50)], [50, 50, 1])
        self.assertEqual(lotes.em_blocos([], 50), [])


class TestValidacao(unittest.TestCase):
    def test_corpo_valido(self):
        self.assertIsNone(validar_corpo(corpo()))

    def test_invalidos(self):
        c = corpo(); c["participantes"] = []
        self.assertIsNotNone(validar_corpo(c))
        c = corpo(); c["participantes"][1]["id"] = "P0001"          # id repetido
        self.assertIsNotNone(validar_corpo(c))
        c = corpo(); c["participantes"][0]["id"] = "../etc"         # id vai para a chave do S3
        self.assertIsNotNone(validar_corpo(c))
        c = corpo(); del c["evento"]
        self.assertIsNotNone(validar_corpo(c))
        self.assertIsNotNone(validar_corpo([]))

    def test_normalizar_mantem_so_o_necessario(self):
        c = corpo(1); c["participantes"][0]["email"] = "a@b.c"
        _, partes = normalizar(c)
        self.assertNotIn("email", partes[0])
        self.assertEqual(partes[0]["carga_horaria"], 20)


class TestHttp(unittest.TestCase):
    def setUp(self):
        self.c = app.test_client()

    def test_saude_nao_depende_do_banco(self):
        r = self.c.get("/saude")
        self.assertEqual(r.status_code, 200)
        self.assertIn("X-Instancia", r.headers)

    def test_pedido_sem_chave_de_idempotencia(self):
        r = self.c.post("/pedidos", json=corpo())
        self.assertEqual(r.status_code, 400)

    def test_pedido_invalido(self):
        r = self.c.post("/pedidos", json={"evento": "x"}, headers={"Idempotency-Key": "k"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
