"""Interface local (Gradio): python app.py  →  http://localhost:7860

Nenhuma regra de negócio aqui: a interface só chama o pacote `extrator`.
"""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path

import gradio as gr
import pandas as pd

from extrator import banco
from extrator.chaves import apagar_chave, ler_chave_salva, salvar_chave
from extrator.modelos import PROVEDORES, listar_modelos
from extrator.pipeline import ErroDeEntrada, processar
from extrator.precos import CAMBIO_PADRAO, PRECOS
from extrator import revisao

RAIZ = Path(__file__).parent
BANCO = RAIZ / "dados" / "case.db"
GABARITO = RAIZ / "gabarito" / "gabarito.csv"
EXEMPLO = RAIZ / "Case_IA_Tabela_de_Precos_Exemplo.pdf"

COLUNAS_TELA = ["status", "produto", "variacao", "preco", "codigo", "preco_cheio", "promo_ate",
                "preco_impresso", "fonte", "pagina", "motivo", "alerta"]
OPCOES_PROVEDOR = [(nome, chave) for chave, nome in PROVEDORES.items()]
MODELOS_PADRAO = sorted(k.split(":", 1)[1] for k in PRECOS if k.startswith("google:"))


# ------------------------------------------------------------ Configurações

def ao_trocar_provedor(provedor: str):
    salva = ler_chave_salva(provedor)
    modelos = sorted(k.split(":", 1)[1] for k in PRECOS if k.startswith(f"{provedor}:"))
    aviso = "Chave encontrada no cofre do sistema." if salva else ""
    return gr.update(choices=modelos, value=modelos[0] if modelos else None), aviso


def testar_conexao(provedor: str, chave: str, lembrar: bool, chave_sessao: dict):
    chave = (chave or "").strip() or ler_chave_salva(provedor) or ""
    if provedor != "ollama" and not chave:
        return gr.update(), "Informe a chave.", chave_sessao
    try:
        modelos = listar_modelos(provedor, chave)
    except NotImplementedError as e:
        modelos, msg = [], str(e)
    except Exception as e:
        return gr.update(), f"❌ Falhou: {e}", chave_sessao
    else:
        msg = f"✅ Conexão ok — {len(modelos)} modelos disponíveis."
    chave_sessao = {**chave_sessao, provedor: chave}
    if lembrar and chave:
        msg += " Chave salva no cofre do sistema." if salvar_chave(provedor, chave) else \
            " (Cofre do sistema indisponível: a chave fica só nesta sessão.)"
    upd = gr.update(choices=modelos, value=modelos[0]) if modelos else gr.update()
    return upd, msg, chave_sessao


def esquecer(provedor: str, chave_sessao: dict):
    apagar_chave(provedor)
    chave_sessao = {k: v for k, v in chave_sessao.items() if k != provedor}
    return "Chave apagada da sessão e do cofre.", chave_sessao


# ------------------------------------------------------------------ Extrair

def tabela_tela(itens) -> pd.DataFrame:
    df = pd.DataFrame([i.model_dump() for i in itens])
    return df[COLUNAS_TELA] if not df.empty else pd.DataFrame(columns=COLUNAS_TELA)


def reais(v) -> str:
    if v is None or pd.isna(v):
        return ""
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(v) -> str:
    return "" if not v or pd.isna(v) else f"{v[8:10]}/{v[5:7]}/{v[0:4]}"


def colorir(df: pd.DataFrame):
    """Texto escuro fixo nas linhas coloridas: legível no tema claro e no escuro."""
    cores = {"REVISAR": "background-color: #FFF2CC; color: #1F1F1F",
             "SEM_PRECO": "background-color: #E7E6E6; color: #1F1F1F"}
    tela = df.copy()
    for col in ("preco", "preco_cheio", "preco_impresso"):
        tela[col] = tela[col].map(reais)
    tela["promo_ate"] = tela["promo_ate"].map(data_br)
    tela = tela.fillna("")
    return tela.style.apply(lambda linha: [cores.get(linha["status"], "")] * len(linha), axis=1)


def extrair_ui(arquivo, provedor: str, modelo: str, forcar: bool, cambio: float, usar_gabarito: bool,
               chave_sessao: dict, progress=gr.Progress()):
    if arquivo is None:
        raise gr.Error("Envie um PDF.")
    if not modelo:
        raise gr.Error("Escolha o modelo na aba Configurações.")
    chave = chave_sessao.get(provedor) or ler_chave_salva(provedor)
    try:
        r = processar(arquivo, f"{provedor}:{modelo}", chave, banco_path=BANCO, saida=RAIZ / "saida",
                      forcar=forcar, cambio=cambio, gabarito=GABARITO if usar_gabarito else None,
                      progresso=lambda f, m: progress(f, desc=m))
    except ErroDeEntrada as e:
        raise gr.Error(f"Arquivo recusado: {e}")
    except Exception as e:
        if not chave and provedor != "ollama":
            raise gr.Error("Sem chave e sem resultado guardado para este PDF/modelo. "
                           "Informe a chave na aba Configurações (ou use o modo demonstração com o PDF de exemplo).")
        raise gr.Error(str(e))
    resumo = f"**Execução {r.execucao_id}** · {r.resumo}"
    if r.avaliacao:
        av = r.avaliacao
        resumo += (f"\n\n**Gabarito:** acurácia {av['acuracia']:.1%} · cobertura {av['cobertura']:.1%} · "
                   f"preço correto {av['preco_correto']:.1%} · status correto {av['status_correto']:.1%}")
    pend = pd.DataFrame(r.extras) if r.extras else pd.DataFrame(columns=["tipo", "pagina", "valor", "motivo"])
    return (resumo, colorir(tabela_tela(r.itens)), pend, [str(r.xlsx), str(r.csv)],
            gr.update(choices=opcoes_execucao(), value=r.execucao_id))



# ----------------------------------------------------------------- Conferir

COLUNAS_PEND = ["id", "status", "codigo", "produto", "variacao", "preco", "pagina", "motivo", "alerta"]


def opcoes_execucao():
    if not BANCO.exists():
        return []
    banco.iniciar(BANCO)
    return [(f"Execução {e['id']} · {e['modelo']} · {e['status']} · {e['a_revisar']} a revisar", e["id"])
            for e in revisao.execucoes(BANCO)]


def carregar_execucao(execucao_id):
    vazio = pd.DataFrame(columns=COLUNAS_PEND)
    if not execucao_id:
        return vazio, pd.DataFrame(), "Escolha uma execução.", None, None, None
    linhas = revisao.pendencias(BANCO, execucao_id)
    df = pd.DataFrame(linhas, columns=COLUNAS_PEND) if linhas else vazio
    tela = df.copy()
    tela["preco"] = tela["preco"].map(reais)
    tela = tela.fillna("")
    cores = {"REVISAR": "background-color: #FFF2CC; color: #1F1F1F",
             "SEM_PRECO": "background-color: #E7E6E6; color: #1F1F1F"}
    estilo = tela.style.apply(lambda l: [cores.get(l["status"], "")] * len(l), axis=1)
    ext = pd.DataFrame(revisao.extras(BANCO, execucao_id))
    return estilo, ext, texto_situacao(execucao_id), None, None, None


def texto_situacao(execucao_id) -> str:
    s = revisao.situacao(BANCO, execucao_id)
    if s["status"] == "aprovado":
        return f"✅ **Execução {execucao_id} aprovada.** {s['OK']} OK · {s['SEM_PRECO']} sem preço."
    falta = f"**{s['REVISAR']} linha(s) para revisar**" if s["REVISAR"] else "Nenhuma linha para revisar"
    extra = f" · {s['extras']} pendência(s) sem item para conferir" if s["extras"] else ""
    return f"{falta}{extra} · {s['OK']} OK · {s['SEM_PRECO']} sem preço."


def md(texto) -> str:
    """Texto vindo do PDF ou da IA aparece literal: sem HTML, links ou formatação Markdown."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|>~])", r"\\\1", html.escape(str(texto or "")))


def selecionar(execucao_id, evt: gr.SelectData):
    linhas = revisao.pendencias(BANCO, execucao_id) if execucao_id else []
    if not linhas or evt.index is None:
        return None, "", None, None
    item = linhas[evt.index[0]]
    pdf = revisao.localizar_pdf(BANCO, execucao_id, [EXEMPLO])
    img = revisao.imagem_destacada(pdf, item["pagina"], item["preco"]) if pdf else None
    detalhe = (f"**{md(item['codigo'])} · {md(item['variacao'])}** — {reais(item['preco']) or 'sem preço'} "
               f"(página {item['pagina']}, status {item['status']})\n\n{md(item['motivo'])}"
               + (f"\n\n⚠️ {md(item['alerta'])}" if item["alerta"] else "")
               + ("" if pdf else "\n\n(PDF original não encontrado para mostrar a página.)"))
    return item["id"], detalhe, img, item["preco"]


def decidir(acao, execucao_id, item_id, revisor, valor, comentario):
    if not item_id:
        raise gr.Error("Clique numa linha da tabela de pendências primeiro.")
    try:
        revisao.revisar(BANCO, item_id, acao, revisor, valor, comentario or "")
    except revisao.ErroDeRevisao as e:
        raise gr.Error(str(e))
    estilo, ext, situacao, *_ = carregar_execucao(execucao_id)
    return estilo, ext, situacao, None, "", None, gr.update(choices=opcoes_execucao(), value=execucao_id)


def aprovar(execucao_id, revisor, conferi):
    if not execucao_id:
        raise gr.Error("Escolha uma execução.")
    try:
        xlsx, csv = revisao.aprovar_execucao(BANCO, execucao_id, revisor, conferi)
    except revisao.ErroDeRevisao as e:
        raise gr.Error(str(e))
    return [str(xlsx), str(csv)], texto_situacao(execucao_id), gr.update(choices=opcoes_execucao(), value=execucao_id)


# ------------------------------------------------------------------- Custos

def painel_custos():
    if not BANCO.exists():
        vazio = pd.DataFrame()
        return "Nenhuma execução registrada ainda.", vazio, vazio, vazio
    banco.iniciar(BANCO)
    resumo = banco.consultar(BANCO, "SELECT * FROM vw_resumo")[0]
    por_modelo = pd.DataFrame(banco.consultar(BANCO, "SELECT * FROM vw_custo_por_modelo ORDER BY custo_medio_brl"))
    execs = pd.DataFrame(banco.consultar(BANCO,
        "SELECT id, criado_em, provedor_modelo AS modelo, status, reaproveitada, input_tokens, output_tokens, "
        "reasoning_tokens, ROUND(duracao_s, 1) AS tempo_s, ROUND(custo_brl, 4) AS custo_brl, linhas_revisar, "
        "ROUND(acuracia * 100, 1) AS acuracia_pct FROM execucoes ORDER BY id DESC"))
    medio = resumo.get("custo_medio_pdf_brl") or 0
    reais = lambda v, casas=4: f"R$ {v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    texto = (f"**{resumo['execucoes'] or 0} execuções** · {resumo['reaproveitadas'] or 0} reaproveitadas (sem custo) · "
             f"total gasto **{reais(resumo['total_gasto_brl'] or 0)}** · custo médio por PDF {reais(medio)}\n\n"
             f"Projeção (hipótese a medir no discovery): 50 tabelas/mês ≈ **{reais(medio * 50, 2)}/mês** "
             f"com o custo médio das execuções até agora.")
    grafico = por_modelo[["modelo", "custo_medio_brl"]] if not por_modelo.empty else pd.DataFrame()
    return texto, por_modelo, grafico, execs


# -------------------------------------------------------------------- Telas

def montar() -> gr.Blocks:
    with gr.Blocks(title="Extrator de tabelas de preço") as app:
        chave_sessao = gr.State({})
        gr.Markdown("# Extrator de tabelas de preço em PDF\nA IA lê, as regras desconfiam, o humano decide.")

        with gr.Tab("Configurações"):
            provedor = gr.Dropdown(OPCOES_PROVEDOR, value="google", label="Provedor de IA")
            chave = gr.Textbox(label="Chave de API", type="password",
                               placeholder="cole aqui — fica só na memória desta sessão")
            lembrar = gr.Checkbox(label="Lembrar neste computador (cofre de senhas do sistema)", value=False)
            with gr.Row():
                testar = gr.Button("Testar conexão e listar modelos", variant="primary")
                apagar = gr.Button("Esquecer chave")
            modelo = gr.Dropdown(MODELOS_PADRAO, value="gemini-3.8-flash", label="Modelo", allow_custom_value=True)
            status_cfg = gr.Markdown()
            provedor.change(ao_trocar_provedor, provedor, [modelo, status_cfg])
            testar.click(testar_conexao, [provedor, chave, lembrar, chave_sessao], [modelo, status_cfg, chave_sessao])
            apagar.click(esquecer, [provedor, chave_sessao], [status_cfg, chave_sessao])
            gr.Markdown("A chave nunca vai para o banco, para os logs nem para o repositório. "
                        "Sem chave, a aba Extrair funciona em **modo demonstração** para PDFs já processados.")

        with gr.Tab("Extrair"):
            with gr.Row():
                arquivo = gr.File(label="PDF da tabela de preços", file_types=[".pdf"], type="filepath",
                                  value=str(EXEMPLO) if EXEMPLO.exists() else None)
                with gr.Column():
                    forcar = gr.Checkbox(label="Forçar nova leitura pela IA (mesmo PDF já processado)", value=False)
                    usar_gab = gr.Checkbox(label="Comparar com o gabarito do PDF de exemplo", value=True)
                    cambio = gr.Number(value=CAMBIO_PADRAO, label="Câmbio (R$ por US$) para o custo")
                    rodar = gr.Button("Extrair", variant="primary")
            resumo = gr.Markdown()
            downloads = gr.File(label="Downloads (rascunho: .xlsx para pessoas, .csv para sistemas)", file_count="multiple")
            tabela = gr.Dataframe(label="Preços (amarelo = revisar, cinza = sem preço)", wrap=True)
            pend = gr.Dataframe(label="Pendências sem item (errata órfã, preço do PDF não usado)")

        with gr.Tab("Conferir"):
            gr.Markdown("Revise só o que as regras marcaram. Cada decisão fica registrada com o nome de quem revisou.")
            with gr.Row():
                execucao = gr.Dropdown(opcoes_execucao(), label="Execução", scale=3)
                revisor = gr.Textbox(label="Seu nome (obrigatório)", scale=1)
                recarregar = gr.Button("Atualizar lista", scale=0)
            situacao = gr.Markdown()
            with gr.Row():
                with gr.Column(scale=3):
                    pend_itens = gr.Dataframe(label="Pendências (clique numa linha)", wrap=True, interactive=False)
                    pend_extras = gr.Dataframe(label="Pendências sem item (não são linhas da planilha)")
                with gr.Column(scale=2):
                    item_id = gr.State(None)
                    detalhe = gr.Markdown("Clique numa pendência para ver a página do PDF.")
                    pagina_img = gr.Image(label="Página do PDF (valor em vermelho)", type="pil", height=520)
                    valor = gr.Number(label="Preço correto (só para corrigir)")
                    comentario = gr.Textbox(label="Comentário (opcional)")
                    with gr.Row():
                        b_aprovar = gr.Button("Aprovar como está", variant="primary")
                        b_corrigir = gr.Button("Corrigir preço")
                        b_sem = gr.Button("Sem preço")
            with gr.Row():
                conferi = gr.Checkbox(label="Conferi as pendências sem item", value=False)
                b_final = gr.Button("Gerar versão aprovada", variant="primary")
            arquivos_aprov = gr.File(label="Versão aprovada (.xlsx e .csv)", file_count="multiple")

            saidas_carga = [pend_itens, pend_extras, situacao, item_id, pagina_img, valor]
            execucao.change(carregar_execucao, execucao, saidas_carga)
            recarregar.click(lambda: gr.update(choices=opcoes_execucao()), None, execucao)
            pend_itens.select(selecionar, execucao, [item_id, detalhe, pagina_img, valor])
            saidas_decisao = [pend_itens, pend_extras, situacao, item_id, detalhe, pagina_img, execucao]
            for botao, acao in ((b_aprovar, "aprovar"), (b_corrigir, "corrigir"), (b_sem, "sem_preco")):
                botao.click(lambda e, i, r, v, c, a=acao: decidir(a, e, i, r, v, c),
                            [execucao, item_id, revisor, valor, comentario], saidas_decisao)
            b_final.click(aprovar, [execucao, revisor, conferi], [arquivos_aprov, situacao, execucao])

        rodar.click(extrair_ui, [arquivo, provedor, modelo, forcar, cambio, usar_gab, chave_sessao],
                    [resumo, tabela, pend, downloads, execucao],
                    show_progress="full", show_progress_on=[tabela])  # uma barra só, sobre a tabela

        with gr.Tab("Custos"):
            atualizar = gr.Button("Atualizar")
            texto_custos = gr.Markdown()
            por_modelo = gr.Dataframe(label="Custo × acurácia por modelo")
            grafico = gr.BarPlot(x="modelo", y="custo_medio_brl", title="Custo médio por PDF (R$)")
            execs = gr.Dataframe(label="Execuções (tokens lidos das métricas do Agno)")
            atualizar.click(painel_custos, None, [texto_custos, por_modelo, grafico, execs])
            app.load(painel_custos, None, [texto_custos, por_modelo, grafico, execs])

        with gr.Tab("Próximos passos"):
            roadmap = RAIZ / "ROADMAP.md"
            gr.Markdown(roadmap.read_text(encoding="utf-8") if roadmap.exists() else "ROADMAP.md não encontrado.")
    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--banco", default=str(BANCO), help="ex.: dados/demo.db para o modo demonstração")
    ap.add_argument("--porta", type=int, default=7860)
    a = ap.parse_args()
    BANCO = Path(a.banco)
    montar().launch(server_port=a.porta)
