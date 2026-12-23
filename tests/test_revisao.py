"""Conferência humana: regras da aba Conferir (sem chamar a IA)."""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from extrator import banco, revisao
from extrator.agente import VERSAO_PROMPT
from extrator.ler_pdf import hash_arquivo
from extrator.pipeline import processar

RAIZ = Path(__file__).resolve().parents[1]
PDF = RAIZ / "Case_IA_Tabela_de_Precos_Exemplo.pdf"
RESPOSTA = RAIZ / "tests" / "dados" / "resposta_gemini-3.1-flash-lite.json"
MODELO = "google:gemini-3.1-flash-lite"


@pytest.fixture
def execucao(tmp_path):
    """Processa o PDF reaproveitando uma resposta real guardada (0 tokens)."""
    db = tmp_path / "teste.db"
    banco.iniciar(db)
    anterior = banco.nova_execucao(db, hash_arquivo(PDF), PDF.name, MODELO, VERSAO_PROMPT)
    banco.atualizar(db, anterior, status="pronto_revisao", resposta_bruta=RESPOSTA.read_text(encoding="utf-8"))
    r = processar(PDF, MODELO, None, banco_path=db, saida=tmp_path / "saida")
    return db, r


def id_item(db, execucao_id, codigo, opcao):
    return banco.consultar(db, "SELECT id FROM itens WHERE execucao_id = ? AND codigo = ? AND opcao = ?",
                           (execucao_id, codigo, opcao))[0]["id"]


def test_nao_aprova_com_linhas_para_revisar(execucao):
    db, r = execucao
    assert revisao.situacao(db, r.execucao_id)["REVISAR"] > 0
    with pytest.raises(revisao.ErroDeRevisao, match="para revisar"):
        revisao.aprovar_execucao(db, r.execucao_id, "Daniel", conferi_extras=True)


def test_revisao_exige_nome(execucao):
    db, r = execucao
    with pytest.raises(revisao.ErroDeRevisao, match="nome"):
        revisao.revisar(db, id_item(db, r.execucao_id, "JAT-02", "Grade 2"), "aprovar", "")


def test_fluxo_completo_corrige_aprova_e_gera_versao_aprovada(execucao):
    db, r = execucao
    eid = r.execucao_id
    # o humano corrige o erro de digitação do fornecedor e aprova o resto
    jat = id_item(db, eid, "JAT-02", "Grade 2")
    revisao.revisar(db, jat, "corrigir", "Daniel", 13890.0, "confirmado com o fornecedor")
    bas = id_item(db, eid, "BAS-180", "Freijó")  # o modelo esqueceu este preço: aprovar "como está" é recusado
    with pytest.raises(revisao.ErroDeRevisao, match="sem preço"):
        revisao.revisar(db, bas, "aprovar", "Daniel")
    revisao.revisar(db, bas, "corrigir", "Daniel", 6850.0, "valor da página 4")
    for p in revisao.pendencias(db, eid):
        if p["status"] == "REVISAR":
            revisao.revisar(db, p["id"], "aprovar", "Daniel")
    assert revisao.situacao(db, eid)["REVISAR"] == 0

    with pytest.raises(revisao.ErroDeRevisao, match="sem item"):  # a resposta guardada tem 1 preço sem item
        revisao.aprovar_execucao(db, eid, "Daniel", conferi_extras=False)
    xlsx, csv = revisao.aprovar_execucao(db, eid, "Daniel", conferi_extras=True)

    assert xlsx.name.endswith("_aprovado.xlsx") and csv.exists()
    assert r.xlsx.exists() and r.xlsx.name.endswith("_rascunho.xlsx")  # o rascunho continua lá
    ws = load_workbook(xlsx)["Preços"]
    cab = [c.value for c in ws[1]]
    linha = next(row for row in ws.iter_rows(min_row=2, values_only=True)
                 if row[cab.index("código")] == "JAT-02" and str(row[cab.index("variação")]).endswith("Grade 2"))
    assert linha[cab.index("preço")] == 13890.0 and linha[cab.index("status")] == "OK"
    assert "corrigido por Daniel" in linha[cab.index("motivo")]

    trilha = banco.consultar(db, "SELECT * FROM revisoes WHERE item_id = ?", (jat,))[0]
    assert (trilha["valor_anterior"], trilha["valor_novo"], trilha["status_anterior"]) == (1389.0, 13890.0, "REVISAR")
    assert banco.consultar(db, "SELECT status, aprovado_por FROM execucoes WHERE id = ?", (eid,))[0] == \
        {"status": "aprovado", "aprovado_por": "Daniel"}
    with pytest.raises(revisao.ErroDeRevisao, match="já foi aprovada"):
        revisao.revisar(db, jat, "aprovar", "Daniel")


def test_imagem_destaca_o_valor(execucao):
    db, r = execucao
    pdf = revisao.localizar_pdf(db, r.execucao_id, [])
    assert pdf is not None and pdf.name == "original.pdf"
    img = revisao.imagem_destacada(pdf, 2, 1389.0)
    cores = dict((cor, n) for n, cor in img.getcolors(maxcolors=10_000_000) or [])
    vermelhos = cores.get((220, 0, 0), 0)
    assert vermelhos > 50
