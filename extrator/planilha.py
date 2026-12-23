"""Gera o .xlsx (para pessoas: 4 abas, cores, filtros) e o .csv (para sistemas)."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .esquema import CondicoesLidas, ItemFinal

FONTE = "Arial"
FMT_BRL = '"R$" #,##0.00'
FMT_DATA = "DD/MM/YYYY"
COR_CAB = PatternFill("solid", fgColor="1F4E78")
COR_REVISAR = PatternFill("solid", fgColor="FFF2CC")
COR_SEM_PRECO = PatternFill("solid", fgColor="E7E6E6")

# As três primeiras colunas são exatamente as pedidas no case.
COLUNAS = [
    ("produto", "produto", 26), ("variação", "variacao", 38), ("preço", "preco", 13),
    ("código", "codigo", 10), ("preço_cheio", "preco_cheio", 13), ("promo_até", "promo_ate", 12),
    ("descontinuado_em", "descontinuado_em", 16), ("preço_impresso", "preco_impresso", 14),
    ("fonte", "fonte", 14), ("página", "pagina", 8), ("status", "status", 11),
    ("motivo", "motivo", 60), ("alerta", "alerta", 50),
]
CAMPOS_PRECO = {"preco", "preco_cheio", "preco_impresso"}
CAMPOS_DATA = {"promo_ate", "descontinuado_em"}


def _data(iso: str | None):
    if not iso:
        return None
    try:
        return date.fromisoformat(iso)
    except ValueError:
        return iso


def _cabecalho(ws, nomes: list[str], larguras: list[int]) -> None:
    ws.append(nomes)
    for i, largura in enumerate(larguras, start=1):
        c = ws.cell(row=1, column=i)
        c.font = Font(name=FONTE, bold=True, color="FFFFFF")
        c.fill = COR_CAB
        c.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.freeze_panes = "A2"


def _fonte_padrao(ws) -> None:
    for linha in ws.iter_rows(min_row=2):
        for c in linha:
            c.font = Font(name=FONTE)


def _linha_item(item: ItemFinal) -> list:
    valores = []
    for _, campo, _ in COLUNAS:
        v = getattr(item, campo)
        valores.append(_data(v) if campo in CAMPOS_DATA else v)
    return valores


def gerar_xlsx(caminho: Path, itens: list[ItemFinal], extras: list[dict], cond: CondicoesLidas,
               execucao: dict) -> Path:
    wb = Workbook()

    # --- Preços
    ws = wb.active
    assert ws is not None
    ws.title = "Preços"
    _cabecalho(ws, [c[0] for c in COLUNAS], [c[2] for c in COLUNAS])
    for item in itens:
        ws.append(_linha_item(item))
    _fonte_padrao(ws)
    idx = {campo: i for i, (_, campo, _) in enumerate(COLUNAS, start=1)}
    for r, item in enumerate(itens, start=2):
        for campo in CAMPOS_PRECO:
            ws.cell(row=r, column=idx[campo]).number_format = FMT_BRL
        for campo in CAMPOS_DATA:
            ws.cell(row=r, column=idx[campo]).number_format = FMT_DATA
        cor = COR_REVISAR if item.status == "REVISAR" else COR_SEM_PRECO if item.status == "SEM_PRECO" else None
        if cor:
            for c in range(1, len(COLUNAS) + 1):
                ws.cell(row=r, column=c).fill = cor
    ws.auto_filter.ref = ws.dimensions

    # --- Pendências (itens com status diferente de OK ou com alerta, mais as pendências sem item)
    wp = wb.create_sheet("Pendências")
    cab = ["tipo", "código", "variação", "preço", "status", "página", "motivo / alerta"]
    _cabecalho(wp, cab, [16, 10, 38, 13, 11, 8, 90])
    for item in itens:
        if item.status != "OK":
            wp.append([item.status, item.codigo, item.variacao, item.preco, item.status, item.pagina, item.motivo])
        if item.alerta:
            wp.append(["ALERTA", item.codigo, item.variacao, item.preco, item.status, item.pagina, item.alerta])
    for e in extras:
        wp.append([e["tipo"], "", "", e.get("valor"), "REVISAR", e.get("pagina"), e["motivo"]])
    _fonte_padrao(wp)
    for r in range(2, wp.max_row + 1):
        wp.cell(row=r, column=4).number_format = FMT_BRL
    wp.auto_filter.ref = wp.dimensions

    # --- Condições
    wc = wb.create_sheet("Condições")
    _cabecalho(wc, ["campo", "valor"], [22, 110])
    linhas = [
        ("fornecedor", cond.fornecedor), ("tabela nº", cond.numero_tabela),
        ("vigência a partir de", _data(cond.vigencia)), ("substitui", cond.substitui),
        ("moeda", cond.moeda), ("IPI (%)", cond.ipi_pct),
        ("IPI incluso no preço?", "sim" if cond.ipi_incluso else "não" if cond.ipi_incluso is False else ""),
    ] + [(f"regra {i}", r) for i, r in enumerate(cond.regras, start=1)]
    for linha in linhas:
        wc.append(list(linha))
    _fonte_padrao(wc)
    wc.cell(row=4, column=2).number_format = FMT_DATA
    for r in range(2, wc.max_row + 1):
        wc.cell(row=r, column=2).alignment = Alignment(wrap_text=True)

    # --- Execução
    wx = wb.create_sheet("Execução")
    _cabecalho(wx, ["campo", "valor"], [26, 70])
    for k, v in execucao.items():
        wx.append([k, v])
    _fonte_padrao(wx)

    # O texto vem do PDF (dado de terceiros): nada que comece com "=" pode virar fórmula no Excel.
    for planilha in wb.worksheets:
        for linha in planilha.iter_rows():
            for celula in linha:
                if celula.data_type == "f":
                    celula.data_type = "s"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)
    return caminho


INICIO_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def texto_seguro_csv(v):
    """Texto que começa como fórmula ganha um apóstrofo, para o Excel/LibreOffice não executar ao abrir o CSV."""
    if isinstance(v, str) and v.startswith(INICIO_DE_FORMULA):
        return "'" + v
    return v


def gerar_csv(caminho: Path, itens: list[ItemFinal]) -> Path:
    """Formato de integração: UTF-8, vírgula como separador, ponto decimal, datas AAAA-MM-DD."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([c[0] for c in COLUNAS])
        for item in itens:
            linha = []
            for _, campo, _ in COLUNAS:
                v = getattr(item, campo)
                linha.append("" if v is None else f"{v:.2f}" if campo in CAMPOS_PRECO else texto_seguro_csv(v))
            w.writerow(linha)
    return caminho
