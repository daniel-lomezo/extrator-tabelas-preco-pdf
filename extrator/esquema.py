"""Formato fixo que a IA devolve (transcrição) e o item final (após as regras)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---------- O que a IA devolve: transcrição fiel, sem correções ----------

class ItemLido(BaseModel):
    codigo: str = Field(description="Código do item como impresso, ex.: JAT-02, BAS-180.")
    produto: str = Field(description="Nome do produto. Se só aparece na 1ª linha do grupo, repita nas linhas seguintes.")
    config: str = Field(description="Configuração/tamanho que diferencia o código: coluna 'Configuração' na matriz; "
                                    "linha de medidas/especificação após o código nos cartões; medidas se não houver configuração.")
    opcao: str = Field(description="Coluna de preço (Grade 1, Grade 2, Grade 3, Grade 4, Couro) ou acabamento impresso "
                                   "(ex.: 'Freijó', 'Freijó, tecido Grade 1').")
    coluna: Optional[int] = Field(None, description="Posição (1, 2, 3...) da coluna de preço no cabeçalho da matriz. "
                                                    "Nulo em listas/cartões.")
    preco: Optional[float] = Field(None, description="Preço vigente impresso, em reais. Nulo se não houver preço.")
    preco_riscado: Optional[float] = Field(None, description="Preço impresso riscado (tachado), se houver.")
    texto_sem_preco: Optional[str] = Field(None, description="Se não houver preço: o texto impresso, ex.: 'sob consulta', '—'.")
    promo_ate: Optional[str] = Field(None, description="Validade de promoção ligada ao item (nota com asterisco), AAAA-MM-DD.")
    pagina: int = Field(description="Número da página do PDF onde o preço está.")


class ErrataLida(BaseModel):
    tipo: Literal["preco", "descontinuacao", "fim_promocao", "outro"]
    codigo: str
    opcao: Optional[str] = Field(None, description="Coluna/acabamento afetado, se a errata disser.")
    valor: Optional[float] = Field(None, description="Valor citado na errata, em reais.")
    data: Optional[str] = Field(None, description="Data citada na errata, AAAA-MM-DD.")
    texto: str = Field(description="Texto da errata, resumido.")
    pagina: int


class CondicoesLidas(BaseModel):
    fornecedor: str
    numero_tabela: Optional[str] = None
    vigencia: Optional[str] = Field(None, description="Início da vigência, AAAA-MM-DD.")
    substitui: Optional[str] = None
    moeda: str = "BRL"
    ipi_pct: Optional[float] = None
    ipi_incluso: Optional[bool] = None
    regras: list[str] = Field(default_factory=list, description="Outras condições comerciais, uma por frase.")


class TabelaLida(BaseModel):
    condicoes: CondicoesLidas
    itens: list[ItemLido]
    erratas: list[ErrataLida] = Field(default_factory=list)


# ---------- Item final, depois das regras em Python ----------

Status = Literal["OK", "REVISAR", "SEM_PRECO"]


class ItemFinal(BaseModel):
    produto: str
    variacao: str
    preco: Optional[float]
    codigo: str
    opcao: str
    preco_cheio: Optional[float] = None
    promo_ate: Optional[str] = None
    descontinuado_em: Optional[str] = None
    preco_impresso: Optional[float] = None
    fonte: str = "impresso"  # impresso | errata pág. N | visao
    pagina: int
    status: Status = "OK"
    motivo: str = ""
    alerta: str = ""
