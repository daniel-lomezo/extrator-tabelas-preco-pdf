"""Conferência humana: aprovar, corrigir ou marcar sem preço; gerar a versão aprovada.

Regras:
- Só linhas REVISAR exigem ação. SEM_PRECO e alertas são informativos.
- Toda decisão exige o nome de quem revisou e fica na tabela `revisoes` (valor e status anteriores).
- A versão aprovada só sai quando não resta nenhum REVISAR e as pendências sem item foram vistas.
- O rascunho original continua no disco: a aprovação gera arquivos novos (`_aprovado`).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw

from . import banco
from .esquema import ItemFinal, TabelaLida
from .ler_pdf import escala_segura, hash_arquivo, preco_para_centavos
from .planilha import gerar_csv, gerar_xlsx
from .validar import brl, data_br

ACOES = {"aprovar": "aprovado como está", "corrigir": "preço corrigido", "sem_preco": "marcado como sem preço"}
CAMPOS_ITEM = list(ItemFinal.model_fields)


class ErroDeRevisao(ValueError):
    pass


def execucoes(db) -> list[dict]:
    return banco.consultar(db, """
        SELECT e.id, e.criado_em, e.provedor_modelo AS modelo, e.status,
               (SELECT COUNT(*) FROM itens i WHERE i.execucao_id = e.id AND i.status = 'REVISAR') AS a_revisar
        FROM execucoes e WHERE e.status IN ('pronto_revisao', 'aprovado') ORDER BY e.id DESC""")


def pendencias(db, execucao_id: int) -> list[dict]:
    return banco.consultar(db, """
        SELECT id, status, codigo, produto, variacao, preco, pagina, motivo, alerta
        FROM itens WHERE execucao_id = ? AND (status <> 'OK' OR COALESCE(alerta, '') <> ''
              OR id IN (SELECT item_id FROM revisoes))
        ORDER BY CASE status WHEN 'REVISAR' THEN 0 WHEN 'SEM_PRECO' THEN 1 ELSE 2 END, id""", (execucao_id,))


def extras(db, execucao_id: int) -> list[dict]:
    linha = banco.consultar(db, "SELECT extras_json FROM execucoes WHERE id = ?", (execucao_id,))
    return json.loads(linha[0]["extras_json"] or "[]") if linha else []


def situacao(db, execucao_id: int) -> dict:
    c = Counter(r["status"] for r in banco.consultar(db, "SELECT status FROM itens WHERE execucao_id = ?", (execucao_id,)))
    st = banco.consultar(db, "SELECT status FROM execucoes WHERE id = ?", (execucao_id,))
    return {"REVISAR": c["REVISAR"], "OK": c["OK"], "SEM_PRECO": c["SEM_PRECO"], "extras": len(extras(db, execucao_id)),
            "status": st[0]["status"] if st else None}


def revisar(db, item_id: int, acao: str, revisor: str, valor: float | None = None, comentario: str = "") -> dict:
    revisor = (revisor or "").strip()
    if acao not in ACOES:
        raise ErroDeRevisao(f"Ação desconhecida: {acao}")
    if not revisor:
        raise ErroDeRevisao("Informe o nome de quem está revisando.")
    linha = banco.consultar(db, "SELECT * FROM itens WHERE id = ?", (item_id,))
    if not linha:
        raise ErroDeRevisao(f"Item {item_id} não encontrado.")
    item = linha[0]
    exec_status = banco.consultar(db, "SELECT status FROM execucoes WHERE id = ?", (item["execucao_id"],))[0]["status"]
    if exec_status == "aprovado":
        raise ErroDeRevisao("Esta execução já foi aprovada; processe de novo para revisar outra versão.")

    novo_preco, novo_status, fonte = item["preco"], "OK", item["fonte"]
    if acao == "corrigir":
        if valor is None or valor <= 0:
            raise ErroDeRevisao("Informe o preço correto (maior que zero).")
        novo_preco, fonte = float(valor), f"{item['fonte']} + revisão"
    elif acao == "sem_preco":
        novo_preco, novo_status = None, "SEM_PRECO"
    elif item["preco"] is None:
        raise ErroDeRevisao("Item sem preço: corrija o valor ou marque como sem preço.")

    nota = f"{ACOES[acao]} por {revisor} em {banco.agora()[:16].replace('T', ' ')}"
    if acao == "corrigir":
        nota += f" (de {brl(item['preco'])} para {brl(novo_preco)})"
    if comentario.strip():
        nota += f": {comentario.strip()}"
    motivo = f"{item['motivo']} → {nota}" if item["motivo"] else nota
    with banco.conectar(db) as con:
        con.execute("UPDATE itens SET preco = ?, status = ?, fonte = ?, motivo = ? WHERE id = ?",
                    (novo_preco, novo_status, fonte, motivo, item_id))
        con.execute("INSERT INTO revisoes (item_id, acao, valor_novo, revisor, criado_em, valor_anterior, "
                    "status_anterior, comentario) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (item_id, acao, novo_preco, revisor, banco.agora(), item["preco"], item["status"], comentario))
    return banco.consultar(db, "SELECT * FROM itens WHERE id = ?", (item_id,))[0]


def _tabela_lida(db, execucao_id: int) -> TabelaLida:
    e = banco.consultar(db, "SELECT resposta_bruta, origem_id FROM execucoes WHERE id = ?", (execucao_id,))[0]
    bruto = e["resposta_bruta"]
    if bruto is None and e["origem_id"]:
        bruto = banco.consultar(db, "SELECT resposta_bruta FROM execucoes WHERE id = ?", (e["origem_id"],))[0]["resposta_bruta"]
    return TabelaLida.model_validate_json(bruto)


def aprovar_execucao(db, execucao_id: int, revisor: str, conferi_extras: bool = False) -> tuple[Path, Path]:
    revisor = (revisor or "").strip()
    if not revisor:
        raise ErroDeRevisao("Informe o nome de quem está aprovando.")
    s = situacao(db, execucao_id)
    if s["status"] == "aprovado":
        raise ErroDeRevisao("Esta execução já foi aprovada.")
    if s["REVISAR"]:
        raise ErroDeRevisao(f"Ainda há {s['REVISAR']} linha(s) para revisar.")
    if s["extras"] and not conferi_extras:
        raise ErroDeRevisao(f"Confirme que conferiu as {s['extras']} pendência(s) sem item antes de aprovar.")

    e = banco.consultar(db, "SELECT * FROM execucoes WHERE id = ?", (execucao_id,))[0]
    itens = [ItemFinal(**{k: r[k] for k in CAMPOS_ITEM})
             for r in banco.consultar(db, "SELECT * FROM itens WHERE execucao_id = ? ORDER BY id", (execucao_id,))]
    n_revisoes = banco.consultar(db, "SELECT COUNT(*) n FROM revisoes r JOIN itens i ON i.id = r.item_id "
                                     "WHERE i.execucao_id = ?", (execucao_id,))[0]["n"]
    quando = banco.agora()
    rascunho = Path(e["arquivo_xlsx"])
    base = rascunho.stem.replace("_rascunho", "_aprovado")
    c = Counter(i.status for i in itens)
    info = {
        "execução": execucao_id, "arquivo PDF": e["pdf_nome"], "modelo": e["provedor_modelo"],
        "versão do prompt": e["versao_prompt"], "status": "aprovado",
        "aprovado por": revisor, "aprovado em": quando.replace("T", " "),
        "linhas revisadas por pessoa": n_revisoes, "pendências sem item conferidas": s["extras"],
        "custo (R$)": e["custo_brl"] if e["custo_brl"] is not None else "sem preço cadastrado",
        "linhas": len(itens), "OK": c["OK"], "SEM_PRECO": c["SEM_PRECO"],
        "vigência da tabela": data_br(e["vigencia"]), "rascunho de origem": rascunho.name,
    }
    tab = _tabela_lida(db, execucao_id)
    xlsx = gerar_xlsx(rascunho.with_name(f"{base}.xlsx"), itens, extras(db, execucao_id), tab.condicoes, info)
    csv = gerar_csv(rascunho.with_name(f"{base}.csv"), itens)
    banco.atualizar(db, execucao_id, status="aprovado", aprovado_em=quando, aprovado_por=revisor,
                    linhas_ok=c["OK"], linhas_revisar=0, linhas_sem_preco=c["SEM_PRECO"],
                    arquivo_xlsx=str(xlsx), arquivo_csv=str(csv))
    return xlsx, csv


# ------------------------------------------------------------ imagem da pendência

def localizar_pdf(db, execucao_id: int, exemplos: list[Path]) -> Path | None:
    e = banco.consultar(db, "SELECT pdf_copia, pdf_hash FROM execucoes WHERE id = ?", (execucao_id,))
    if not e:
        return None
    if e[0]["pdf_copia"] and Path(e[0]["pdf_copia"]).exists():
        return Path(e[0]["pdf_copia"])
    for p in exemplos:  # bancos de demonstração: o PDF de exemplo, se for o mesmo arquivo
        if p.exists() and hash_arquivo(p) == e[0]["pdf_hash"]:
            return p
    return None


def imagem_destacada(pdf: Path, pagina: int, valor: float | None, dpi: int = 110) -> Image.Image:
    """Página do PDF com o valor da pendência destacado em vermelho (quando o texto existe)."""
    import pdfplumber
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    escala = escala_segura(doc[pagina - 1], dpi)
    img = doc[pagina - 1].render(scale=escala).to_pil().convert("RGB")
    doc.close()
    if valor is not None:
        alvo = int(round(valor * 100))
        desenho = ImageDraw.Draw(img)
        with pdfplumber.open(pdf) as p:
            for w in p.pages[pagina - 1].extract_words():
                if preco_para_centavos(w["text"]) == alvo:
                    caixa = [w["x0"] * escala - 6, w["top"] * escala - 4, w["x1"] * escala + 6, w["bottom"] * escala + 4]
                    desenho.rectangle(caixa, outline=(220, 0, 0), width=3)
    return img
