"""Geração do PDF do certificado e do código de validação."""
import base64
import hashlib
import hmac
import io

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

AZUL = HexColor("#1f2a5c")
CINZA = HexColor("#555555")


def codigo_validacao(chave, pedido_id, participante_id):
    """Código determinístico: o mesmo participante do mesmo pedido sempre recebe o
    mesmo código. Se a mensagem for processada duas vezes, não nasce um código novo
    (e a restrição UNIQUE do banco impede duplicidade). Sem a chave não dá para forjar."""
    mac = hmac.new(chave.encode(), ("%s:%s" % (pedido_id, participante_id)).encode(),
                   hashlib.sha256).digest()
    texto = base64.b32encode(mac).decode()[:10]
    return texto[:5] + "-" + texto[5:]


def _ajustar_nome(nome, largura_max, tamanho=34, minimo=16):
    """Reduz a fonte até o nome caber; se ainda não couber, quebra em duas linhas."""
    fonte = "Helvetica-Bold"
    t = tamanho
    while t > minimo and stringWidth(nome, fonte, t) > largura_max:
        t -= 1
    if stringWidth(nome, fonte, t) <= largura_max:
        return [nome], t
    palavras = nome.split()
    meio = len(palavras) // 2 or 1
    linhas = [" ".join(palavras[:meio]), " ".join(palavras[meio:])]
    t = tamanho - 8
    while t > minimo and max(stringWidth(l, fonte, t) for l in linhas) > largura_max:
        t -= 1
    return linhas, t


def _data_br(texto):
    partes = (texto or "").split("-")
    return "/".join(reversed(partes)) if len(partes) == 3 else (texto or "")


def gerar_pdf(nome, evento, tipo, carga, codigo, url_validacao):
    """Devolve os bytes de um PDF A4 paisagem. invariant=1 deixa a saída determinística."""
    buf = io.BytesIO()
    larg, alt = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(larg, alt), invariant=1)
    c.setTitle("Certificado - %s" % nome)

    c.setStrokeColor(AZUL)
    c.setLineWidth(4)
    c.rect(28, 28, larg - 56, alt - 56)
    c.setLineWidth(1)
    c.rect(38, 38, larg - 76, alt - 76)

    c.setFillColor(AZUL)
    c.setFont("Helvetica-Bold", 44)
    c.drawCentredString(larg / 2, alt - 115, "CERTIFICADO")
    c.setFillColor(CINZA)
    c.setFont("Helvetica", 16)
    c.drawCentredString(larg / 2, alt - 160, "Certificamos que")

    linhas, t = _ajustar_nome(nome, larg - 160)
    c.setFillColor(AZUL)
    c.setFont("Helvetica-Bold", t)
    y = alt - 215
    for linha in linhas:
        c.drawCentredString(larg / 2, y, linha)
        y -= t + 6

    texto = ("participou do evento \"%s\", realizado em %s (%s), na condição de %s, "
             "com carga horária de %s horas."
             % (evento.get("nome", ""), _data_br(evento.get("data")), evento.get("local", ""),
                str(tipo).lower(), carga))
    c.setFillColor(CINZA)
    c.setFont("Helvetica", 15)
    y -= 22
    for linha in simpleSplit(texto, "Helvetica", 15, larg - 200):
        c.drawCentredString(larg / 2, y, linha)
        y -= 22

    c.setFont("Helvetica", 11)
    c.drawString(60, 70, "Código de validação: %s" % codigo)
    c.drawString(60, 54, "Valide em: %s" % url_validacao)

    widget = qr.QrCodeWidget(url_validacao)
    x0, y0, x1, y1 = widget.getBounds()
    lado = 80
    d = Drawing(lado, lado, transform=[lado / (x1 - x0), 0, 0, lado / (y1 - y0), 0, 0])
    d.add(widget)
    renderPDF.draw(d, c, larg - 60 - lado, 52)

    c.showPage()
    c.save()
    return buf.getvalue()
