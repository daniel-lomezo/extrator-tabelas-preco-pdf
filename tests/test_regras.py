"""Um teste por armadilha do PDF de exemplo, sem chamar a IA.

Base: resposta real do gemini-3.1-flash-lite (tests/dados), que já traz um erro do modelo
(esqueceu o preço do BAS-180 Freijó). Os outros erros são inseridos de propósito.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from extrator.esquema import TabelaLida
from extrator.ler_pdf import ler_pdf, preco_para_centavos
from extrator.pipeline import ErroDeEntrada, checar_arquivo
from extrator.validar import aplicar_regras

RAIZ = Path(__file__).resolve().parents[1]
PDF = RAIZ / "Case_IA_Tabela_de_Precos_Exemplo.pdf"
RESPOSTA = RAIZ / "tests" / "dados" / "resposta_gemini-3.1-flash-lite.json"


@pytest.fixture(scope="module")
def doc():
    return ler_pdf(PDF)


def tabela() -> TabelaLida:
    return TabelaLida.model_validate_json(RESPOSTA.read_text(encoding="utf-8"))


def achar(itens, codigo, opcao):
    return next(i for i in itens if i.codigo == codigo and i.opcao == opcao)


def item_lido(tab, codigo, opcao):
    return next(i for i in tab.itens if i.codigo == codigo and i.opcao.lower() == opcao.lower())


# ------------------------------------------------------------- leitura

@pytest.mark.parametrize("texto,esperado", [
    ("12.950,00", 1295000), ("R$2.350", 235000), ("7.940,00.", 794000), ("1.389,00", 138900),
    ("180", None), ("sob", None), ("45", None),
])
def test_preco_para_centavos(texto, esperado):
    assert preco_para_centavos(texto) == esperado


def test_pagina_5_escaneada(doc):
    assert [p.tem_texto for p in doc.paginas] == [True, True, True, True, False]


def test_arquivo_que_nao_e_pdf_e_recusado(tmp_path):
    falso = tmp_path / "tabela.pdf"
    falso.write_text("isto não é um PDF")
    with pytest.raises(ErroDeEntrada):
        checar_arquivo(falso)


# ------------------------------------------------------------- armadilhas

def test_armadilha_5_erro_de_digitacao_vai_para_revisao_sem_correcao(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    jat = achar(itens, "JAT-02", "Grade 2")
    assert jat.preco == 1389.0            # não corrige sozinho
    assert jat.status == "REVISAR"
    assert "menor que o de Grade 1" in jat.motivo


def test_armadilha_6_errata_aplicada_pelo_codigo_com_trilha(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    cam = achar(itens, "CAM-01", "Couro")
    assert (cam.preco, cam.preco_impresso, cam.status) == (7940.0, 7490.0, "OK")
    assert cam.fonte == "errata pág. 4"


def test_armadilha_7_promocao_vigente_e_volta_futura(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    ale = achar(itens, "ALE-65", "Freijó")
    assert (ale.preco, ale.preco_cheio, ale.promo_ate) == (1390.0, 1650.0, "2027-01-31")
    assert ale.status == "OK" and "promoção até 31/01/2027" in ale.alerta


def test_descontinuado_recebe_data(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    assert achar(itens, "QUA-45", "Travertino").descontinuado_em == "2027-03-31"


def test_armadilha_8_preco_sem_centavos(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    assert achar(itens, "QUA-45", "Travertino").preco == 2350.0


def test_armadilha_9_sem_preco_nunca_vira_zero(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    sem = [i for i in itens if i.status == "SEM_PRECO"]
    assert {(i.codigo, i.opcao) for i in sem} == {
        ("CAM-01", "Grade 4"), ("IPE-01", "Couro"), ("ARD-160", "Laca colorida"), ("JUC-01", "Grade 4")}
    assert all(i.preco is None for i in sem)


def test_armadilha_11_pagina_escaneada_vai_para_revisao(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    p5 = [i for i in itens if i.pagina == 5 and i.preco is not None]
    assert len(p5) == 6 and all(i.status == "REVISAR" and i.fonte == "visao" for i in p5)


def test_variacao_dos_cartoes_vem_do_texto(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    assert achar(itens, "ARD-160", "Freijó").variacao == "160 × 45 × 80 cm · Freijó"
    assert achar(itens, "ALE-65", "Freijó").variacao == "Assento a 65 cm (balcão) · Freijó"


# --------------------------------------------------- erros do modelo

def test_cobertura_pega_preco_esquecido_pelo_modelo(doc):
    itens, extras = aplicar_regras(tabela(), doc)
    assert achar(itens, "BAS-180", "Freijó").status == "REVISAR"
    assert any(e["tipo"] == "PRECO_SEM_ITEM" and e["valor"] == 6850.0 for e in extras)


def test_valor_inventado_nao_passa(doc):
    tab = tabela()
    item_lido(tab, "ING-01", "Grade 1").preco = 3691.0
    itens, _ = aplicar_regras(tab, doc)
    assert "não aparece no texto" in achar(itens, "ING-01", "Grade 1").motivo


def test_colunas_trocadas_nao_passam(doc):
    tab = tabela()
    g2, g3 = item_lido(tab, "JAT-01", "Grade 2"), item_lido(tab, "JAT-01", "Grade 3")
    g2.preco, g3.preco = g3.preco, g2.preco
    itens, _ = aplicar_regras(tab, doc)
    assert achar(itens, "JAT-01", "Grade 3").status == "REVISAR"


def test_preco_no_cartao_errado_nao_passa(doc):
    tab = tabela()
    a, b = item_lido(tab, "BAS-220", "Nogueira"), item_lido(tab, "ARD-160", "Nogueira")
    a.preco, b.preco = b.preco, a.preco
    itens, _ = aplicar_regras(tab, doc)
    assert "posição no PDF não confere" in achar(itens, "BAS-220", "Nogueira").motivo


def test_modelo_que_aplica_a_errata_sozinho_e_pego(doc):
    tab = tabela()
    tab.erratas = [e for e in tab.erratas if e.codigo != "CAM-01"]
    item_lido(tab, "CAM-01", "Couro").preco = 7940.0
    itens, _ = aplicar_regras(tab, doc)
    assert "não aparece no texto da página 2" in achar(itens, "CAM-01", "Couro").motivo


def test_item_lido_duas_vezes_vira_uma_linha_para_revisao(doc):
    tab = tabela()
    original = item_lido(tab, "ING-02", "Couro")
    copia = original.model_copy()
    copia.preco, copia.texto_sem_preco = None, None
    tab.itens.append(copia)
    itens, _ = aplicar_regras(tab, doc)
    linhas = [i for i in itens if i.codigo == "ING-02" and i.opcao == "Couro"]
    assert len(linhas) == 1 and linhas[0].preco == 5080.0
    assert linhas[0].status == "REVISAR" and "2 vezes" in linhas[0].motivo


def test_item_inventado_nao_rouba_o_preco_do_verdadeiro(doc):
    """Caso real do gemini-2.5-flash: criou 'SAL-01 Freijó' com o preço do ALE-75 Freijó (duas colunas)."""
    tab = tabela()
    falso = item_lido(tab, "ALE-75", "Freijó").model_copy()
    falso.codigo, falso.produto = "SAL-01", "Cadeira Sálvia"
    tab.itens.insert(0, falso)  # o inventado vem antes, como na resposta real
    itens, _ = aplicar_regras(tab, doc)
    assert achar(itens, "ALE-75", "Freijó").status == "OK"
    inventado = achar(itens, "SAL-01", "Freijó")
    assert inventado.status == "REVISAR" and "ALE-75" in inventado.motivo


def test_medidas_sem_unidade_ganham_cm(doc):
    itens, _ = aplicar_regras(tabela(), doc)
    assert achar(itens, "JUC-01", "Grade 1").variacao == "80 × 85 × 90 cm · Grade 1"
    assert achar(itens, "JAT-01", "Grade 1").variacao == "2 lugares · Grade 1"  # configuração não muda


# ------------------------------------------------------------- segurança

def test_correcao_com_valor_que_nao_esta_no_pdf_vai_para_revisao(doc):
    tab = tabela()
    errata = next(e for e in tab.erratas if e.tipo == "preco" and e.codigo == "CAM-01")
    errata.valor = 8940.0  # valor inventado: não aparece em lugar nenhum do PDF
    itens, _ = aplicar_regras(tab, doc)
    cam = achar(itens, "CAM-01", "Couro")
    assert cam.status == "REVISAR" and "não foi encontrado" in cam.motivo


def test_texto_do_pdf_nunca_vira_formula(tmp_path):
    import csv
    from openpyxl import load_workbook
    from extrator.esquema import ItemFinal
    from extrator.planilha import gerar_csv, gerar_xlsx
    malicioso = '=HYPERLINK("http://exemplo.invalido","clique")'
    item = ItemFinal(produto=malicioso, variacao="+1", preco=10.0, codigo="X-1", opcao="A", fonte="impresso",
                     pagina=1, status="OK", motivo="@SUM(A1)")
    xlsx = gerar_xlsx(tmp_path / "t.xlsx", [item], [], tabela().condicoes, {"execução": 1})
    celula = load_workbook(xlsx)["Preços"]["A2"]
    assert celula.data_type == "s" and celula.value == malicioso
    linha = list(csv.reader(open(gerar_csv(tmp_path / "t.csv", [item]), encoding="utf-8")))[1]
    assert linha[0] == "'" + malicioso and linha[1] == "'+1"


def test_vigencia_estranha_nao_sai_da_pasta():
    from extrator.pipeline import slug
    from extrator.validar import data_iso
    vig = "../../etc/x"
    assert "/" not in slug(data_iso(vig) or vig) and ".." not in slug(data_iso(vig) or vig)


def test_correcao_com_valor_de_outra_linha_vai_para_revisao(doc):
    tab = tabela()
    errata = next(e for e in tab.erratas if e.tipo == "preco" and e.codigo == "CAM-01")
    errata.valor = 1650.0  # existe na pág. 4, mas na linha da Banqueta Alecrim, não na do CAM-01
    itens, _ = aplicar_regras(tab, doc)
    cam = achar(itens, "CAM-01", "Couro")
    assert cam.status == "REVISAR" and "junto do código CAM-01" in cam.motivo


def test_pagina_gigante_respeita_o_teto_de_pixels():
    from extrator.ler_pdf import MAX_PIXELS, escala_segura

    class PaginaFalsa:
        def get_size(self):
            return (14400.0, 14400.0)  # 200 × 200 polegadas

    escala = escala_segura(PaginaFalsa(), 150)
    assert (14400 * escala) ** 2 <= MAX_PIXELS * 1.001


def test_texto_do_pdf_aparece_literal_na_tela_conferir():
    import app
    seguro = app.md('[clique](http://x) <img src=x onerror=alert(1)> **negrito**')
    assert "<img" not in seguro and "](" not in seguro and "**" not in seguro
