"""Pipeline completo como Workflow do Agno: ler_pdf → extrair → validar → gerar_planilha.

Regras de negócio: checagens de upload, estados da execução, reaproveitamento (mesmo PDF + modelo +
versão do prompt não chama a IA de novo), rastreabilidade e custo gravados no SQLite.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from agno.workflow import Step, StepInput, StepOutput, Workflow

from . import banco
from .agente import VERSAO_PROMPT, Uso, extrair
from .avaliacao import avaliar, carregar_gabarito
from .esquema import ItemFinal, TabelaLida
from .ler_pdf import DocumentoPDF, hash_arquivo, ler_pdf
from .planilha import gerar_csv, gerar_xlsx
from .precos import CAMBIO_PADRAO, custo_usd
from .validar import aplicar_regras, data_br, data_iso

LIMITE_MB = 10
LIMITE_PAGINAS = 10  # protótipo: tabelas maiores vão em janelas (ver ROADMAP)

Progresso = Callable[[float, str], None]


class ErroDeEntrada(ValueError):
    """Arquivo recusado antes de gastar qualquer token."""


def checar_arquivo(caminho: Path) -> None:
    if not caminho.exists():
        raise ErroDeEntrada("Arquivo não encontrado.")
    if caminho.stat().st_size > LIMITE_MB * 1024 * 1024:
        raise ErroDeEntrada(f"Arquivo maior que {LIMITE_MB} MB.")
    with open(caminho, "rb") as f:
        if f.read(5) != b"%PDF-":
            raise ErroDeEntrada("O arquivo não é um PDF.")
    import pdfplumber
    try:
        with pdfplumber.open(caminho) as pdf:
            n = len(pdf.pages)
    except Exception as e:  # PDF com senha ou corrompido
        raise ErroDeEntrada(f"Não foi possível abrir o PDF (protegido por senha ou corrompido): {e}") from e
    if n > LIMITE_PAGINAS:
        raise ErroDeEntrada(f"O protótipo aceita até {LIMITE_PAGINAS} páginas (este tem {n}).")


def slug(texto: str | None) -> str:
    t = unicodedata.normalize("NFKD", texto or "sem-nome").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "sem-nome"


@dataclass
class Resultado:
    execucao_id: int
    itens: list[ItemFinal]
    extras: list[dict]
    tabela: TabelaLida
    uso: Uso
    custo_brl: float | None
    xlsx: Path
    csv: Path
    reaproveitada: bool
    avaliacao: dict | None = None
    contagem: dict = field(default_factory=dict)

    @property
    def resumo(self) -> str:
        c = self.contagem
        custo = "sem preço cadastrado" if self.custo_brl is None else f"R$ {self.custo_brl:.4f}".replace(".", ",")
        extra = f" · {len(self.extras)} pendências sem item" if self.extras else ""
        reuso = " · resposta reaproveitada (0 tokens)" if self.reaproveitada else ""
        return (f"{c.get('total', 0)} linhas · {c.get('OK', 0)} OK · {c.get('REVISAR', 0)} para revisar · "
                f"{c.get('SEM_PRECO', 0)} sem preço{extra} · custo {custo}{reuso}")


@dataclass
class _Contexto:
    caminho: Path
    provedor_modelo: str
    chave: str | None
    banco: Path
    saida: Path
    forcar: bool
    cambio: float
    progresso: Progresso
    execucao_id: int = 0
    doc: DocumentoPDF | None = None
    tabela: TabelaLida | None = None
    uso: Uso | None = None
    bruto: str = ""
    reaproveitada_de: int | None = None
    itens: list[ItemFinal] = field(default_factory=list)
    extras: list[dict] = field(default_factory=list)
    xlsx: Path | None = None
    csv: Path | None = None
    erro: Exception | None = None


def _etapa(ctx: _Contexto, nome: str, fracao: float, func: Callable[[], str]) -> Callable[[StepInput], StepOutput]:
    def executor(_: StepInput) -> StepOutput:
        if ctx.erro is not None:
            return StepOutput(content="interrompido", success=False, stop=True)
        ctx.progresso(fracao, nome)
        try:
            return StepOutput(content=func())
        except Exception as e:  # registra e interrompe: nunca planilha pela metade
            ctx.erro = e
            return StepOutput(content=str(e), success=False, error=str(e), stop=True)
    return executor


def processar(pdf: str | Path, provedor_modelo: str, chave: str | None, *, banco_path: str | Path = "dados/case.db",
              saida: str | Path = "saida", forcar: bool = False, gabarito: str | Path | None = None,
              cambio: float = CAMBIO_PADRAO, progresso: Progresso | None = None) -> Resultado:
    caminho = Path(pdf)
    checar_arquivo(caminho)
    banco.iniciar(banco_path)
    ctx = _Contexto(caminho, provedor_modelo, chave, Path(banco_path), Path(saida), forcar, cambio,
                    progresso or (lambda f, m: None))
    ctx.execucao_id = banco.nova_execucao(banco_path, hash_arquivo(caminho), caminho.name, provedor_modelo, VERSAO_PROMPT)

    def ler() -> str:
        ctx.doc = ler_pdf(caminho)
        return f"{len(ctx.doc.paginas)} páginas lidas"

    def extrair_ia() -> str:
        assert ctx.doc is not None
        anterior = None if ctx.forcar else banco.reaproveitavel(banco_path, ctx.doc.hash, provedor_modelo, VERSAO_PROMPT)
        if anterior is not None:  # mesmo PDF + modelo + prompt: não gasta tokens de novo
            ctx.tabela = TabelaLida.model_validate_json(anterior["resposta_bruta"])
            ctx.bruto = anterior["resposta_bruta"]
            ctx.uso = Uso(provedor_modelo=provedor_modelo)
            ctx.reaproveitada_de = anterior["id"]
            return f"resposta reaproveitada da execução {anterior['id']}"
        ctx.tabela, ctx.uso, ctx.bruto = extrair(ctx.doc, provedor_modelo, chave)
        return f"{len(ctx.tabela.itens)} itens transcritos"

    def validar() -> str:
        assert ctx.doc is not None and ctx.tabela is not None
        ctx.itens, ctx.extras = aplicar_regras(ctx.tabela, ctx.doc)
        return f"{len(ctx.itens)} itens validados"

    def planilhas() -> str:
        assert ctx.tabela is not None and ctx.uso is not None
        cond = ctx.tabela.condicoes
        base = (f"{slug(cond.fornecedor)}_tabela-{slug(cond.numero_tabela)}_vig-{slug(data_iso(cond.vigencia) or cond.vigencia or 'sem-data')}"
                f"_{slug(provedor_modelo.split(':', 1)[1])}_exec-{ctx.execucao_id}_rascunho")
        pasta = ctx.saida / f"exec-{ctx.execucao_id}"
        c = Counter(i.status for i in ctx.itens)
        u = ctx.uso
        usd = 0.0 if ctx.reaproveitada_de else custo_usd(provedor_modelo, u.input_tokens, u.output_tokens,
                                                         u.reasoning_tokens, u.cache_read_tokens)
        info = {
            "execução": ctx.execucao_id, "arquivo PDF": caminho.name, "modelo": provedor_modelo,
            "versão do prompt": VERSAO_PROMPT, "status": "pronto para revisão (rascunho)",
            "resposta reaproveitada da execução": ctx.reaproveitada_de or "",
            "tokens de entrada": u.input_tokens, "tokens de saída": u.output_tokens,
            "tokens de raciocínio": u.reasoning_tokens, "tempo (s)": round(u.duracao_s, 1),
            "custo (US$)": "sem preço cadastrado" if usd is None else round(usd, 6),
            "câmbio usado": ctx.cambio,
            "custo (R$)": "sem preço cadastrado" if usd is None else round(usd * ctx.cambio, 4),
            "linhas": len(ctx.itens), "OK": c["OK"], "REVISAR": c["REVISAR"], "SEM_PRECO": c["SEM_PRECO"],
            "pendências sem item": len(ctx.extras),
            "vigência da tabela": data_br(cond.vigencia),
        }
        pasta.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(caminho, pasta / "original.pdf")  # rastreabilidade: o PDF exato desta execução
        ctx.xlsx = gerar_xlsx(pasta / f"{base}.xlsx", ctx.itens, ctx.extras, cond, info)
        ctx.csv = gerar_csv(pasta / f"{base}.csv", ctx.itens)
        return f"arquivos gerados em {pasta}"

    fluxo = Workflow(
        name="tabela-de-precos",
        telemetry=False,
        steps=[
            Step(name="ler_pdf", executor=_etapa(ctx, "Lendo PDF", 0.05, ler)),
            Step(name="extrair", executor=_etapa(ctx, "Extraindo com IA", 0.15, extrair_ia)),
            Step(name="validar", executor=_etapa(ctx, "Validando", 0.80, validar)),
            Step(name="gerar_planilha", executor=_etapa(ctx, "Gerando planilha", 0.90, planilhas)),
        ],
    )
    fluxo.run(input=str(caminho))

    if ctx.erro is not None or ctx.xlsx is None or ctx.csv is None or ctx.tabela is None or ctx.uso is None:
        msg = str(ctx.erro or "o fluxo terminou sem gerar os arquivos")
        banco.atualizar(banco_path, ctx.execucao_id, status="erro", erro_msg=msg)
        raise RuntimeError(f"Execução {ctx.execucao_id} falhou: {msg}") from ctx.erro

    c = Counter(i.status for i in ctx.itens)
    u = ctx.uso
    usd = 0.0 if ctx.reaproveitada_de else custo_usd(provedor_modelo, u.input_tokens, u.output_tokens,
                                                     u.reasoning_tokens, u.cache_read_tokens)
    brl = None if usd is None else usd * cambio
    aval = avaliar(ctx.itens, carregar_gabarito(gabarito)) if gabarito else None
    cond = ctx.tabela.condicoes
    banco.atualizar(
        banco_path, ctx.execucao_id, status="pronto_revisao", fornecedor=cond.fornecedor,
        tabela_numero=cond.numero_tabela, vigencia=cond.vigencia,
        reaproveitada=1 if ctx.reaproveitada_de else 0, origem_id=ctx.reaproveitada_de,
        input_tokens=u.input_tokens, output_tokens=u.output_tokens, reasoning_tokens=u.reasoning_tokens,
        cache_read_tokens=u.cache_read_tokens, cache_write_tokens=u.cache_write_tokens,
        duracao_s=u.duracao_s, ttft_s=u.ttft_s, custo_usd=usd, cambio=cambio, custo_brl=brl,
        linhas_total=len(ctx.itens), linhas_ok=c["OK"], linhas_revisar=c["REVISAR"],
        linhas_sem_preco=c["SEM_PRECO"], pendencias_extras=len(ctx.extras),
        acuracia=aval and aval["acuracia"], cobertura=aval and aval["cobertura"],
        preco_correto=aval and aval["preco_correto"], status_correto=aval and aval["status_correto"],
        resposta_bruta=None if ctx.reaproveitada_de else ctx.bruto,
        arquivo_xlsx=str(ctx.xlsx), arquivo_csv=str(ctx.csv),
        extras_json=json.dumps(ctx.extras, ensure_ascii=False), pdf_copia=str(ctx.xlsx.parent / "original.pdf"),
    )
    banco.gravar_itens(banco_path, ctx.execucao_id, ctx.itens)
    ctx.progresso(1.0, "Pronto")
    return Resultado(
        execucao_id=ctx.execucao_id, itens=ctx.itens, extras=ctx.extras, tabela=ctx.tabela, uso=u,
        custo_brl=brl, xlsx=ctx.xlsx, csv=ctx.csv, reaproveitada=bool(ctx.reaproveitada_de),
        avaliacao=aval, contagem={"total": len(ctx.itens), **c},
    )
