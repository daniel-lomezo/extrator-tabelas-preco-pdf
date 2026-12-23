"""Compara a saída com o gabarito: acurácia, cobertura, preço correto e status correto."""

from __future__ import annotations

import csv
from pathlib import Path

from .esquema import ItemFinal
from .validar import normalizar


def _chave(codigo: str, opcao: str) -> tuple[str, str]:
    return codigo.strip().upper(), normalizar(opcao)


def carregar_gabarito(caminho: str | Path) -> dict[tuple[str, str], dict]:
    with open(caminho, encoding="utf-8") as f:
        return {_chave(r["codigo"], r["opcao"]): r for r in csv.DictReader(f)}


def _cent(v) -> int | None:
    if v in (None, ""):
        return None
    return int(round(float(v) * 100))


def avaliar(itens: list[ItemFinal], gabarito: dict[tuple[str, str], dict]) -> dict:
    """Acerto = item encontrado + preço igual ao centavo (ou ambos sem preço) + status igual."""
    saida = {_chave(i.codigo, i.opcao): i for i in itens}
    repetidos = len(itens) - len(saida)  # linhas duplicadas na saída contam como erro
    encontrados = preco_ok = status_ok = acertos = com_preco = 0
    divergencias = []
    for chave, g in gabarito.items():
        item = saida.get(chave)
        if item is None:
            divergencias.append({"codigo": g["codigo"], "opcao": g["opcao"], "problema": "faltando na saída"})
            continue
        encontrados += 1
        p_ok = _cent(item.preco) == _cent(g["preco"])
        s_ok = item.status == g["status_esperado"]
        if _cent(g["preco"]) is not None:
            com_preco += 1
            preco_ok += p_ok
        status_ok += s_ok
        acertos += p_ok and s_ok
        if not (p_ok and s_ok):
            divergencias.append({
                "codigo": g["codigo"], "opcao": g["opcao"],
                "problema": ("preço " if not p_ok else "") + ("status" if not s_ok else ""),
                "esperado": f"{g['preco'] or '—'} / {g['status_esperado']}",
                "obtido": f"{item.preco if item.preco is not None else '—'} / {item.status}",
            })
    a_mais = [k for k in saida if k not in gabarito]
    for k in a_mais:
        divergencias.append({"codigo": k[0], "opcao": saida[k].opcao, "problema": "item a mais (não está no gabarito)"})
    if repetidos:
        divergencias.append({"codigo": "", "opcao": "", "problema": f"{repetidos} linha(s) duplicada(s) na saída"})
    total = len(gabarito)
    return {
        "total_gabarito": total,
        "acuracia": max(acertos - repetidos - len(a_mais), 0) / total if total else 0.0,
        "cobertura": encontrados / total if total else 0.0,
        "preco_correto": preco_ok / com_preco if com_preco else 0.0,
        "status_correto": status_ok / encontrados if encontrados else 0.0,
        "itens_a_mais": len(a_mais),
        "linhas_duplicadas": repetidos,
        "divergencias": divergencias,
    }
