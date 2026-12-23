"""SQLite: execuções, itens, preço dos modelos e visões para o painel de custos."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .esquema import ItemFinal
from .precos import PRECOS

ESQUEMA = """
CREATE TABLE IF NOT EXISTS execucoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    criado_em TEXT NOT NULL,
    pdf_hash TEXT NOT NULL,
    pdf_nome TEXT NOT NULL,
    fornecedor TEXT, tabela_numero TEXT, vigencia TEXT,
    provedor_modelo TEXT NOT NULL,
    versao_prompt TEXT NOT NULL,
    status TEXT NOT NULL,                 -- processando | pronto_revisao | aprovado | erro
    erro_msg TEXT,
    reaproveitada INTEGER DEFAULT 0,      -- 1 = mesmo PDF + modelo + prompt: sem nova chamada à IA
    origem_id INTEGER,                    -- execução cuja resposta foi reaproveitada
    input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0, reasoning_tokens INTEGER DEFAULT 0,
    cache_read_tokens INTEGER DEFAULT 0, cache_write_tokens INTEGER DEFAULT 0,
    duracao_s REAL, ttft_s REAL,
    custo_usd REAL, cambio REAL, custo_brl REAL,
    linhas_total INTEGER, linhas_ok INTEGER, linhas_revisar INTEGER, linhas_sem_preco INTEGER,
    pendencias_extras INTEGER,
    acuracia REAL, cobertura REAL, preco_correto REAL, status_correto REAL,
    resposta_bruta TEXT,
    arquivo_xlsx TEXT, arquivo_csv TEXT
);
CREATE TABLE IF NOT EXISTS itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execucao_id INTEGER NOT NULL REFERENCES execucoes(id),
    codigo TEXT, produto TEXT, variacao TEXT, opcao TEXT, preco REAL, preco_cheio REAL, promo_ate TEXT,
    descontinuado_em TEXT, preco_impresso REAL, fonte TEXT, pagina INTEGER, status TEXT, motivo TEXT, alerta TEXT
);
CREATE TABLE IF NOT EXISTS precos_modelo (
    provedor_modelo TEXT PRIMARY KEY,
    usd_entrada_mtok REAL, usd_saida_mtok REAL, usd_cache_leitura_mtok REAL, fonte TEXT
);
CREATE TABLE IF NOT EXISTS revisoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES itens(id),
    acao TEXT NOT NULL, valor_novo REAL, revisor TEXT, criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_exec_reuso ON execucoes(pdf_hash, provedor_modelo, versao_prompt, status);

DROP VIEW IF EXISTS vw_custo_por_modelo;
CREATE VIEW vw_custo_por_modelo AS
WITH chamadas AS (   -- execuções que realmente chamaram a IA: base do custo e do tempo
    SELECT * FROM execucoes WHERE status = 'pronto_revisao' AND reaproveitada = 0
), ultima AS (       -- validação mais recente de cada modelo (as regras podem ter melhorado)
    SELECT provedor_modelo, acuracia, linhas_revisar
    FROM execucoes e
    WHERE status = 'pronto_revisao'
      AND id = (SELECT MAX(id) FROM execucoes x WHERE x.provedor_modelo = e.provedor_modelo AND x.status = 'pronto_revisao')
)
SELECT c.provedor_modelo AS modelo,
       COUNT(*) AS chamadas_ia,
       ROUND(AVG(c.custo_brl), 4) AS custo_medio_brl,
       ROUND(AVG(c.input_tokens), 0) AS tokens_entrada_medio,
       ROUND(AVG(c.output_tokens + c.reasoning_tokens), 0) AS tokens_saida_medio,
       ROUND(AVG(c.duracao_s), 1) AS tempo_medio_s,
       ROUND(MAX(u.acuracia) * 100, 1) AS acuracia_pct,
       MAX(u.linhas_revisar) AS linhas_revisar
FROM chamadas c LEFT JOIN ultima u ON u.provedor_modelo = c.provedor_modelo
GROUP BY c.provedor_modelo;

DROP VIEW IF EXISTS vw_resumo;
CREATE VIEW vw_resumo AS
SELECT COUNT(*) AS execucoes,
       SUM(reaproveitada) AS reaproveitadas,
       ROUND(SUM(COALESCE(custo_brl, 0)), 4) AS total_gasto_brl,
       ROUND(AVG(CASE WHEN reaproveitada = 0 THEN custo_brl END), 4) AS custo_medio_pdf_brl
FROM execucoes WHERE status = 'pronto_revisao';

DROP VIEW IF EXISTS vw_pendencias;
CREATE VIEW vw_pendencias AS
SELECT i.execucao_id, i.codigo, i.produto, i.variacao, i.preco, i.status, i.motivo, i.alerta, i.pagina
FROM itens i WHERE i.status <> 'OK' OR COALESCE(i.alerta, '') <> '';
"""


@contextmanager
def conectar(caminho: str | Path):
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


# Colunas acrescentadas depois da 1ª versão do banco (bancos antigos recebem a coluna na hora).
MIGRACOES = [
    ("execucoes", "extras_json TEXT"),      # pendências sem item (errata órfã, preço não usado)
    ("execucoes", "pdf_copia TEXT"),        # cópia do PDF original (rastreabilidade)
    ("execucoes", "aprovado_em TEXT"),
    ("execucoes", "aprovado_por TEXT"),
    ("revisoes", "valor_anterior REAL"),
    ("revisoes", "status_anterior TEXT"),
    ("revisoes", "comentario TEXT"),
]


def iniciar(caminho: str | Path) -> None:
    with conectar(caminho) as con:
        con.executescript(ESQUEMA)
        for tabela, coluna in MIGRACOES:
            existentes = {r["name"] for r in con.execute(f"PRAGMA table_info({tabela})")}
            if coluna.split()[0] not in existentes:
                con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna}")
        con.executemany(
            "INSERT OR REPLACE INTO precos_modelo VALUES (?, ?, ?, ?, ?)",
            [(k, *v) for k, v in PRECOS.items()],
        )


def agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def nova_execucao(caminho, pdf_hash: str, pdf_nome: str, provedor_modelo: str, versao_prompt: str) -> int:
    with conectar(caminho) as con:
        cur = con.execute(
            "INSERT INTO execucoes (criado_em, pdf_hash, pdf_nome, provedor_modelo, versao_prompt, status) "
            "VALUES (?, ?, ?, ?, ?, 'processando')",
            (agora(), pdf_hash, pdf_nome, provedor_modelo, versao_prompt),
        )
        return int(cur.lastrowid or 0)


def atualizar(caminho, execucao_id: int, **campos) -> None:
    if not campos:
        return
    cols = ", ".join(f"{k} = ?" for k in campos)
    with conectar(caminho) as con:
        con.execute(f"UPDATE execucoes SET {cols} WHERE id = ?", (*campos.values(), execucao_id))


def reaproveitavel(caminho, pdf_hash: str, provedor_modelo: str, versao_prompt: str) -> sqlite3.Row | None:
    """Mesmo PDF + mesmo modelo + mesma versão do prompt já processados com sucesso."""
    with conectar(caminho) as con:
        return con.execute(
            "SELECT * FROM execucoes WHERE pdf_hash = ? AND provedor_modelo = ? AND versao_prompt = ? "
            "AND status = 'pronto_revisao' AND reaproveitada = 0 AND resposta_bruta IS NOT NULL "
            "ORDER BY id DESC LIMIT 1",
            (pdf_hash, provedor_modelo, versao_prompt),
        ).fetchone()


def gravar_itens(caminho, execucao_id: int, itens: list[ItemFinal]) -> None:
    with conectar(caminho) as con:
        con.executemany(
            "INSERT INTO itens (execucao_id, codigo, produto, variacao, opcao, preco, preco_cheio, promo_ate, "
            "descontinuado_em, preco_impresso, fonte, pagina, status, motivo, alerta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(execucao_id, i.codigo, i.produto, i.variacao, i.opcao, i.preco, i.preco_cheio, i.promo_ate,
              i.descontinuado_em, i.preco_impresso, i.fonte, i.pagina, i.status, i.motivo, i.alerta) for i in itens],
        )


def consultar(caminho, sql: str, params: tuple = ()) -> list[dict]:
    with conectar(caminho) as con:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
