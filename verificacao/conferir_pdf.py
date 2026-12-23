"""Conferência independente: reconstrói a tabela direto do PDF (sem IA, sem gabarito, sem extrator/)
e compara campo a campo com o CSV gerado.

Uso: python verificacao/conferir_pdf.py Case_IA_Tabela_de_Precos_Exemplo.pdf saida.csv

ATENÇÃO: é um script escrito à mão para o layout DESTE PDF de exemplo (posições, fontes dos títulos,
corte do cabeçalho). Não é o extrator e não serve para outro fornecedor: existe só para provar, por um
caminho que não usa IA nem o código do protótipo, que a planilha bate com o PDF (págs. 2 a 4).
A pág. 5 é imagem escaneada e foi conferida a olho.
"""
import csv
import re
import sys
from collections import defaultdict

import pdfplumber

PDF, CSV = sys.argv[1], sys.argv[2]
RE_PRECO = re.compile(r"^(?:R\$)?(\d{1,3}(?:\.\d{3})*,\d{2}|\d{1,3}(?:\.\d{3})+)\.?$")
RE_COD = re.compile(r"^[A-Z]{3}-\d+$")


def valor(t):
    m = RE_PRECO.match(t)
    if not m:
        return None
    v = m.group(1)
    inteiro, cent = (v.split(",") if "," in v else (v, "00"))
    return int(inteiro.replace(".", "")) + int(cent) / 100


def linhas(palavras, tol=3):
    grupos = []
    for w in sorted(palavras, key=lambda w: (w["top"], w["x0"])):
        if grupos and abs(grupos[-1][0]["top"] - w["top"]) < tol:
            grupos[-1].append(w)
        else:
            grupos.append([w])
    return [sorted(g, key=lambda w: w["x0"]) for g in grupos]


pdf_itens = {}   # (codigo, opcao) -> dict(produto, config, preco, impresso, cheio, promo, descont, sem)
with pdfplumber.open(PDF) as pdf:
    # ---------- páginas 2 e 3: matriz
    produto = None  # o nome continua da pág. 2 para a 3
    for n in (2, 3):
        pg = pdf.pages[n - 1]
        ws = pg.extract_words()
        cab = next(l for l in linhas(ws) if any(w["text"] == "Couro" for w in l))
        colunas = []  # (x, nome) a partir do cabeçalho
        for i, w in enumerate(cab):
            if w["text"] == "Grade":
                colunas.append((w["x0"], "Grade " + cab[i + 1]["text"]))
            elif w["text"] == "Couro":
                colunas.append((w["x0"], "Couro"))
        x_prod = next(w["x0"] for w in cab if w["text"] == "Produto")
        x_conf = next(w["x0"] for w in cab if w["text"].startswith("Configura"))
        x_med = next(w["x0"] for w in cab if w["text"] == "Medidas")
        for l in linhas(ws):
            if not (l and RE_COD.match(l[0]["text"])):
                continue
            cod = l[0]["text"]
            nome = " ".join(w["text"] for w in l if x_prod - 5 <= w["x0"] < x_conf - 5)
            produto = nome or produto  # nome só na 1ª linha do grupo
            config = " ".join(w["text"] for w in l if x_conf - 5 <= w["x0"] < x_med - 5)
            fichas = []
            for i, w in enumerate(l):
                if w["x0"] < colunas[0][0] - 60:
                    continue
                if valor(w["text"]) is not None:
                    fichas.append((w["x1"], valor(w["text"])))
                elif w["text"] == "—":
                    fichas.append((w["x1"], "—"))
                elif w["text"] == "sob":
                    fichas.append((l[i + 1]["x1"], "sob consulta"))
            # cada ficha vai para a coluna cujo cabeçalho termina mais perto (texto alinhado à direita)
            for x1, v in fichas:
                nome_col = min(colunas, key=lambda c: abs(c[0] - (x1 - 40)))[1]
                pdf_itens[(cod, nome_col)] = dict(produto=produto, config=config, preco=None if isinstance(v, str) else v,
                                                  sem=v if isinstance(v, str) else None, pagina=n)

    # ---------- página 4: cartões em duas colunas + quadro de correções
    pg = pdf.pages[3]
    ws = pg.extract_words(extra_attrs=["fontname", "size"])
    topo_correcoes = next(w["top"] for w in ws if w["text"] == "Correções")
    corpo = [w for w in ws if w["top"] < topo_correcoes - 5 and w["top"] > 100]
    for lado in ([w for w in corpo if w["x0"] < 297], [w for w in corpo if w["x0"] >= 297]):
        produto, cod, config, ultimo_titulo = None, None, None, None
        for l in linhas(lado):
            txt = " ".join(w["text"] for w in l)
            m = re.match(r"^([A-Z]{3}-\d+) · (.+)$", txt)
            if m:
                cod, config = m.group(1), m.group(2)
                produto = ultimo_titulo
                continue
            precos = [valor(w["text"]) for w in l if valor(w["text"]) is not None]
            rotulo = " ".join(w["text"] for w in l if not set(w["text"]) <= set(".") and w["text"] != "R$"
                              and valor(w["text"]) is None).replace("*", "").strip()
            if cod and (precos or rotulo.endswith("sob consulta")):
                if precos:
                    opcao = rotulo
                    cheio = precos[0] if len(precos) == 2 else None   # dois preços = o 1º está riscado
                    pdf_itens[(cod, opcao)] = dict(produto=produto, config=config, preco=precos[-1], cheio=cheio, pagina=4)
                else:
                    opcao = rotulo.replace("sob consulta", "").strip()
                    pdf_itens[(cod, opcao)] = dict(produto=produto, config=config, preco=None, sem="sob consulta", pagina=4)
            elif "Bold" in l[0]["fontname"] and round(l[0]["size"]) == 11:
                ultimo_titulo = txt  # título do cartão (negrito, corpo 11)
    correcoes = " ".join(w["text"] for w in ws if w["top"] >= topo_correcoes)

# erratas lidas do quadro (texto livre, regex simples)
for cod, opc, v in re.findall(r"\(([A-Z]{3}-\d+)\),\s*(\w+):\s*R\$\s*([\d.,]+)", correcoes):
    chave = next(k for k in pdf_itens if k[0] == cod and k[1].lower() == opc.lower())
    pdf_itens[chave]["impresso"] = pdf_itens[chave]["preco"]
    pdf_itens[chave]["preco"] = valor(v.rstrip("."))
for txt, cod, d in re.findall(r"(em (\w+)\) sai de linha em (\d{2}/\d{2}/\d{4}))", correcoes):
    pass
m = re.search(r"Quartzo em (\w+) \(([A-Z]{3}-\d+)\) sai de linha em (\d{2})/(\d{2})/(\d{4})", correcoes)
pdf_itens[(m.group(2), m.group(1))]["descont"] = f"{m.group(5)}-{m.group(4)}-{m.group(3)}"
m = re.search(r"\(([A-Z]{3}-\d+)\): depois de (\d{2})/(\d{2})/(\d{4}), volta a valer R\$ ([\d.,]+)", correcoes)
alvo = next(k for k in pdf_itens if k[0] == m.group(1) and pdf_itens[k].get("cheio"))
pdf_itens[alvo]["promo"] = f"{m.group(4)}-{m.group(3)}-{m.group(2)}"
pdf_itens[alvo]["volta"] = valor(m.group(5).rstrip("."))

# ---------- comparação com o CSV
with open(CSV, encoding="utf-8") as f:
    linhas_csv = list(csv.DictReader(f))
num = lambda s: float(s) if s not in ("", None) else None
problemas, conferidos, campos = [], 0, 0
vistos = set()
for r in linhas_csv:
    if r["página"] == "5":
        continue
    opcao = r["variação"].split(" · ", 1)[1] if " · " in r["variação"] else r["variação"]
    chave = (r["código"], opcao)
    if chave in vistos:
        problemas.append(f"{chave}: linha repetida no CSV")
    vistos.add(chave)
    p = pdf_itens.get(chave)
    if p is None:
        problemas.append(f"{chave}: está no CSV mas não existe no PDF")
        continue
    conferidos += 1
    testes = [
        ("produto", r["produto"], p["produto"]),
        ("configuração", r["variação"].split(" · ", 1)[0], p["config"]),
        ("preço", num(r["preço"]), p["preco"]),
        ("preço_impresso", num(r["preço_impresso"]), p.get("impresso")),
        ("preço_cheio", num(r["preço_cheio"]), p.get("cheio")),
        ("promo_até", r["promo_até"] or None, p.get("promo")),
        ("descontinuado_em", r["descontinuado_em"] or None, p.get("descont")),
        ("sem preço", r["status"] == "SEM_PRECO", p.get("sem") is not None),
    ]
    for campo, csv_v, pdf_v in testes:
        campos += 1
        if csv_v != pdf_v:
            problemas.append(f"{chave} {campo}: CSV={csv_v!r} PDF={pdf_v!r}")
faltando = [k for k in pdf_itens if k not in vistos]
for k in faltando:
    problemas.append(f"{k}: está no PDF mas falta no CSV")

print(f"PDF (págs. 2–4) reconstruído sem IA: {len(pdf_itens)} itens "
      f"({sum(1 for v in pdf_itens.values() if v['preco'] is not None)} com preço)")
print(f"CSV: {len(linhas_csv)} linhas; conferidas contra o PDF (págs. 2–4): {conferidos}; campos comparados: {campos}")
print(f"Divergências: {len(problemas)}")
for p in problemas:
    print("  -", p)
