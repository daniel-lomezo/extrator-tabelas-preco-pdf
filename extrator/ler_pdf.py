"""Leitura do PDF: texto, palavras com posição e imagem de cada página."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium

# Preço em formato brasileiro: 1.234,56 ou 1.234 (milhar sem centavos, ex.: "R$ 2.350").
RE_PRECO = re.compile(r"^(?:R\$)?(\d{1,3}(?:\.\d{3})*,\d{2}|\d{1,3}(?:\.\d{3})+)$")
RE_CODIGO = re.compile(r"^[A-Z]{2,4}-\d{1,4}$")
MIN_CARACTERES_TEXTO = 50  # abaixo disso a página é tratada como escaneada


def preco_para_centavos(texto: str) -> int | None:
    """'12.950,00' -> 1295000; '2.350' -> 235000; outro texto -> None."""
    # Pontuação de fim de frase ("R$ 7.940,00.") não faz parte do número.
    m = RE_PRECO.match(texto.strip().rstrip(".;:,)"))
    if not m:
        return None
    valor = m.group(1)
    if "," in valor:
        inteiro, cent = valor.split(",")
    else:
        inteiro, cent = valor, "00"
    return int(inteiro.replace(".", "")) * 100 + int(cent)


@dataclass
class Palavra:
    texto: str
    x0: float
    x1: float
    top: float
    centavos: int | None = None  # preenchido se a palavra for um preço
    eh_codigo: bool = False


@dataclass
class Pagina:
    numero: int
    texto: str
    palavras: list[Palavra]
    png: bytes
    tem_texto: bool = field(init=False)

    def __post_init__(self) -> None:
        self.tem_texto = len(self.texto.strip()) >= MIN_CARACTERES_TEXTO

    @property
    def precos(self) -> list[Palavra]:
        return [p for p in self.palavras if p.centavos is not None]


@dataclass
class DocumentoPDF:
    caminho: Path
    hash: str
    paginas: list[Pagina]


def hash_arquivo(caminho: Path) -> str:
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


MAX_PIXELS = 25_000_000  # teto por página renderizada (~25 MP)


def escala_segura(pagina_pdfium, dpi: int) -> float:
    """Escala de renderização limitada ao teto de pixels, para uma página enorme não estourar a memória."""
    largura, altura = pagina_pdfium.get_size()  # em pontos (1/72 pol.)
    escala = dpi / 72
    area = max(largura * altura, 1.0) * escala * escala
    if area > MAX_PIXELS:
        escala *= (MAX_PIXELS / area) ** 0.5
    return escala


def ler_pdf(caminho: str | Path, dpi: int = 150) -> DocumentoPDF:
    caminho = Path(caminho)
    paginas: list[Pagina] = []
    imagens = pdfium.PdfDocument(str(caminho))
    with pdfplumber.open(caminho) as pdf:
        for i, pg in enumerate(pdf.pages):
            texto = pg.extract_text() or ""
            palavras = []
            for w in pg.extract_words(keep_blank_chars=False, use_text_flow=False):
                t = w["text"]
                palavras.append(
                    Palavra(
                        texto=t,
                        x0=w["x0"],
                        x1=w["x1"],
                        top=w["top"],
                        centavos=preco_para_centavos(t),
                        eh_codigo=bool(RE_CODIGO.match(t)),
                    )
                )
            img = imagens[i].render(scale=escala_segura(imagens[i], dpi)).to_pil()
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            paginas.append(Pagina(numero=i + 1, texto=texto, palavras=palavras, png=buf.getvalue()))
    imagens.close()
    return DocumentoPDF(caminho=caminho, hash=hash_arquivo(caminho), paginas=paginas)
