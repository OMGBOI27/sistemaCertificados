"""Testes do serviço de trabalho que não precisam da AWS. Rodar: python3 tests/test_trabalhador.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "trabalhador"))
import certificado  # noqa: E402

EVENTO = {"nome": "Semana de Tecnologia", "data": "2026-12-10", "local": "CESUPA, Belém - PA"}


class TestCodigo(unittest.TestCase):
    def test_deterministico(self):
        a = certificado.codigo_validacao("segredo", "pedido-1", "P0001")
        b = certificado.codigo_validacao("segredo", "pedido-1", "P0001")
        self.assertEqual(a, b)  # mensagem processada duas vezes -> mesmo código

    def test_muda_com_participante_pedido_e_chave(self):
        base = certificado.codigo_validacao("segredo", "pedido-1", "P0001")
        self.assertNotEqual(base, certificado.codigo_validacao("segredo", "pedido-1", "P0002"))
        self.assertNotEqual(base, certificado.codigo_validacao("segredo", "pedido-2", "P0001"))
        self.assertNotEqual(base, certificado.codigo_validacao("outra", "pedido-1", "P0001"))

    def test_unicos_em_mil(self):
        codigos = {certificado.codigo_validacao("k", "p", "P%04d" % i) for i in range(1000)}
        self.assertEqual(len(codigos), 1000)

    def test_formato(self):
        self.assertRegex(certificado.codigo_validacao("k", "p", "x"), r"^[A-Z2-7]{5}-[A-Z2-7]{5}$")


class TestPdf(unittest.TestCase):
    def gerar(self, nome):
        return certificado.gerar_pdf(nome, EVENTO, "Participante", 20, "ABCDE-FGHIJ",
                                     "http://x/certificados/ABCDE-FGHIJ")

    def test_pdf_valido(self):
        self.assertTrue(self.gerar("Ana Souza").startswith(b"%PDF"))

    def test_nomes_dificeis(self):
        for nome in ["Zé Ão", "José D'Ávila Çelik",
                     "Maria Fernanda de Nazaré Vasconcelos Guimarães Albuquerque Sampaio Neto " * 2]:
            self.assertTrue(self.gerar(nome).startswith(b"%PDF"), nome)

    def test_saida_deterministica(self):
        self.assertEqual(self.gerar("Ana Souza"), self.gerar("Ana Souza"))


if __name__ == "__main__":
    unittest.main()
