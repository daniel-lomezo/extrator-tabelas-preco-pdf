"""Linha de comando: python main.py tabela.pdf --modelo google:gemini-3.8-flash

A chave de API nunca fica em arquivo: é pedida na hora (campo oculto), lida da entrada padrão
(ex.: gerenciador de segredos | python main.py ...) ou do cofre do sistema, se salva pela interface.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from extrator.chaves import ler_chave_salva
from extrator.modelos import separar
from extrator.pipeline import ErroDeEntrada, processar
from extrator.precos import CAMBIO_PADRAO


def obter_chave(provedor: str) -> str | None:
    if provedor == "ollama":
        return None
    salva = ler_chave_salva(provedor)
    if salva:
        return salva
    if not sys.stdin.isatty():
        return sys.stdin.readline().strip() or None
    return getpass.getpass(f"Chave de API ({provedor}): ").strip() or None


def main() -> int:
    ap = argparse.ArgumentParser(description="Extrai uma tabela de preços em PDF para .xlsx e .csv.")
    ap.add_argument("pdf")
    ap.add_argument("--modelo", default="google:gemini-3.8-flash", help="provedor:modelo")
    ap.add_argument("--forcar", action="store_true", help="chama a IA mesmo se este PDF já foi processado")
    ap.add_argument("--gabarito", help="CSV de gabarito para medir a acurácia (opcional)")
    ap.add_argument("--banco", default="dados/case.db")
    ap.add_argument("--saida", default="saida")
    ap.add_argument("--cambio", type=float, default=CAMBIO_PADRAO, help="R$ por US$ para mostrar o custo")
    a = ap.parse_args()

    provedor, _ = separar(a.modelo)
    try:
        r = processar(a.pdf, a.modelo, obter_chave(provedor), banco_path=a.banco, saida=a.saida,
                      forcar=a.forcar, gabarito=a.gabarito, cambio=a.cambio,
                      progresso=lambda f, m: print(f"[{int(f * 100):3d}%] {m}", file=sys.stderr))
    except ErroDeEntrada as e:
        print(f"Arquivo recusado: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1

    print(r.resumo)
    if r.avaliacao:
        av = r.avaliacao
        print(f"Gabarito: acurácia {av['acuracia']:.1%} · cobertura {av['cobertura']:.1%} · "
              f"preço correto {av['preco_correto']:.1%} · status correto {av['status_correto']:.1%}")
        for d in av["divergencias"]:
            print(f"  - {d}")
    print(f"XLSX: {r.xlsx}\nCSV:  {r.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
