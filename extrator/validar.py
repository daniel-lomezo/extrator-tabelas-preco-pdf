"""Regras em Python: erratas, conferência contra o texto do PDF, ordem das grades, cobertura.

A IA só transcreve. Tudo o que precisa ser exato e auditável acontece aqui.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from .esquema import ErrataLida, ItemFinal, ItemLido, TabelaLida
from .ler_pdf import DocumentoPDF, Pagina, Palavra

TOL_LINHA = 3.0        # pontos: palavras na mesma linha
GAP_CADEIA = 30.0      # pontos: distância máxima entre palavras do mesmo rótulo/pontilhado
TOL_COLUNA = 40.0      # pontos: código do cartão alinhado com o rótulo


# ---------------------------------------------------------------- utilidades

def normalizar(texto: str | None) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def centavos(valor: float) -> int:
    return int(round(valor * 100))


def brl(valor: float | None) -> str:
    if valor is None:
        return "—"
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_iso(texto: str | None) -> str | None:
    """Aceita AAAA-MM-DD ou DD/MM/AAAA (inclusive dentro de uma frase)."""
    if not texto:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", texto)
    if m:
        return m.group(0)
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", texto)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return None


def data_br(iso: str | None) -> str:
    return "" if not iso else f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}"


def opcao_padrao(opcao: str, coluna: int | None) -> str:
    """Padroniza nomes de coluna de matriz ('grade 1' -> 'Grade 1'); acabamentos ficam como impressos."""
    o = opcao.strip()
    if coluna is not None:
        m = re.fullmatch(r"(?i)grade\s*(\d+)", o)
        if m:
            return f"Grade {m.group(1)}"
        if normalizar(o) == "couro":
            return "Couro"
    return o


def limpar_config(config: str, opcao: str) -> str:
    """Remove o acabamento repetido dentro da configuração ('Assento a 65 cm, Freijó' -> 'Assento a 65 cm')."""
    c = config.strip().strip(",·- ")
    if opcao and normalizar(c).endswith(normalizar(opcao)) and normalizar(c) != normalizar(opcao):
        corte = c.lower().rfind(opcao.lower()[:4])
        if corte > 0:
            c = c[:corte].strip().strip(",·- ")
    return c


def unidade_medidas(config: str) -> str:
    """'80 × 85 × 90' -> '80 × 85 × 90 cm' (medidas sem unidade, comum em página escaneada)."""
    if re.fullmatch(r"Ø?\s*\d+(?:[.,]\d+)?(?:\s*[×x]\s*\d+(?:[.,]\d+)?){1,2}", config.strip()):
        return f"{config.strip()} cm"
    return config


def montar_variacao(config: str, opcao: str) -> str:
    config = unidade_medidas(config)
    if not config or normalizar(config) == normalizar(opcao):
        return opcao
    return f"{config} · {opcao}"


def marcar(item: ItemFinal, motivo: str) -> None:
    if item.status != "SEM_PRECO":
        item.status = "REVISAR"
    item.motivo = f"{item.motivo}; {motivo}" if item.motivo else motivo


def alertar(item: ItemFinal, texto: str) -> None:
    item.alerta = f"{item.alerta}; {texto}" if item.alerta else texto


# ------------------------------------------------ fichas de preço do PDF

@dataclass
class Fichas:
    """Preços encontrados no texto de cada página; cada uso 'consome' uma ficha (checagem de cobertura)."""
    doc: DocumentoPDF
    usadas: set[tuple[int, int]] = field(default_factory=set)  # (página, índice da palavra)

    def pagina(self, n: int) -> Pagina | None:
        return next((p for p in self.doc.paginas if p.numero == n), None)

    def candidatas(self, n: int, cent: int) -> list[tuple[int, Palavra]]:
        pag = self.pagina(n)
        if not pag:
            return []
        return [(i, w) for i, w in enumerate(pag.palavras)
                if w.centavos == cent and (n, i) not in self.usadas]

    def consumir(self, n: int, cent: int, aceitar=None, so_aceitas: bool = False) -> Palavra | None:
        """Consome uma ficha com esse valor; prefere a que passa em `aceitar(palavra)`."""
        cands = self.candidatas(n, cent)
        if not cands:
            return None
        aceita = next(((i, w) for i, w in cands if aceitar and aceitar(w)), None)
        if so_aceitas and aceita is None:
            return None
        escolhida = aceita or cands[0]
        self.usadas.add((n, escolhida[0]))
        return escolhida[1]

    def sobras(self) -> list[tuple[int, Palavra]]:
        out = []
        for p in self.doc.paginas:
            if not p.tem_texto:
                continue
            for i, w in enumerate(p.palavras):
                if w.centavos is not None and (p.numero, i) not in self.usadas:
                    out.append((p.numero, w))
        return out


def codigo_de_referencia(pag: Pagina, token: Palavra, matriz: bool, ignorar: set[int]) -> str | None:
    """A que código pertence este preço, olhando a posição no PDF.

    Matriz: o código está na mesma linha, à esquerda.
    Cartão/lista: o rótulo está à esquerda (ligado por pontilhado) e o código está acima, alinhado ao rótulo.
    """
    linha = [w for w in pag.palavras if abs(w.top - token.top) < TOL_LINHA]
    if matriz:
        cods = [w for w in linha if w.eh_codigo and w.x1 <= token.x0]
        return max(cods, key=lambda w: w.x0).texto if cods else None

    # cadeia contígua para a esquerda: pontilhado, "R$", preço riscado do próprio item, rótulo
    esquerda = sorted([w for w in linha if w.x1 <= token.x0 + 0.5 and w is not token], key=lambda w: -w.x1)
    borda, inicio = token.x0, None
    for w in esquerda:
        if borda - w.x1 > GAP_CADEIA:
            break
        if w.centavos is not None and w.centavos not in ignorar:
            break  # outro preço: acabou o rótulo deste item
        if not set(w.texto) <= set(".") and w.texto != "R$" and w.centavos is None:
            inicio = w
        borda = w.x0
    if inicio is None:
        return None
    acima = [w for w in pag.palavras
             if w.eh_codigo and w.top < inicio.top - 1 and abs(w.x0 - inicio.x0) < TOL_COLUNA]
    return max(acima, key=lambda w: w.top).texto if acima else None


# ------------------------------------------------------------- regras

def _para_final(it: ItemLido) -> ItemFinal:
    opcao = opcao_padrao(it.opcao, it.coluna)
    config = limpar_config(it.config, opcao)
    final = ItemFinal(
        produto=it.produto.strip(),
        variacao=montar_variacao(config, opcao),
        preco=it.preco,
        codigo=it.codigo.strip().upper(),
        opcao=opcao,
        preco_cheio=it.preco_riscado,
        promo_ate=data_iso(it.promo_ate),
        pagina=it.pagina,
    )
    if final.preco is None:
        texto = (it.texto_sem_preco or "").strip()
        if texto:
            final.status = "SEM_PRECO"
            final.motivo = f"sem preço no PDF ('{texto}')"
        else:  # nada impresso no lugar do preço? então o modelo não leu: humano confere
            final.status = "REVISAR"
            final.motivo = "o modelo não leu preço nem indicação de 'sem preço'"
    return final


def _completar_config(pares: list[tuple[ItemLido, ItemFinal]]) -> None:
    """Se a configuração veio vazia ou igual ao acabamento, usa a mais comum do mesmo código."""
    from collections import Counter
    por_codigo: dict[str, Counter] = {}
    for lido, f in pares:
        c = limpar_config(lido.config, f.opcao)
        if c and normalizar(c) != normalizar(f.opcao):
            por_codigo.setdefault(f.codigo, Counter())[c] += 1
    for lido, f in pares:
        c = limpar_config(lido.config, f.opcao)
        if (not c or normalizar(c) == normalizar(f.opcao)) and f.codigo in por_codigo:
            f.variacao = montar_variacao(por_codigo[f.codigo].most_common(1)[0][0], f.opcao)


def _config_do_texto(pares: list[tuple[ItemLido, ItemFinal]], doc: DocumentoPDF) -> None:
    """Cartões/listas: se o texto tem a linha 'CÓDIGO · especificação', ela é a configuração (determinístico)."""
    specs: dict[str, str] = {}
    for p in doc.paginas:
        for linha in p.texto.splitlines():
            for m in re.finditer(r"\b([A-Z]{2,4}-\d{1,4})\s*·\s*([^·]+?)(?=\s{2,}|\s+[A-Z]{2,4}-\d|$)", linha):
                specs.setdefault(m.group(1), m.group(2).strip())
    for lido, f in pares:
        if lido.coluna is None and f.codigo in specs:
            f.variacao = montar_variacao(specs[f.codigo], f.opcao)


def _remover_duplicados(pares: list[tuple[ItemLido, ItemFinal]], doc: DocumentoPDF) -> list[tuple[ItemLido, ItemFinal]]:
    """A IA às vezes lê o mesmo item duas vezes. Fica uma linha só: a que confere com o texto do PDF."""
    precos_pag = {p.numero: {w.centavos for w in p.precos} for p in doc.paginas}
    grupos: dict[tuple[str, str], list[tuple[ItemLido, ItemFinal]]] = {}
    for par in pares:
        grupos.setdefault((par[1].codigo, normalizar(par[1].opcao)), []).append(par)
    resultado = []
    for par in pares:
        grupo = grupos[(par[1].codigo, normalizar(par[1].opcao))]
        if len(grupo) == 1:
            resultado.append(par)
            continue
        if par is not grupo[0]:
            continue  # o grupo é resolvido uma vez, na primeira ocorrência
        confere = [g for g in grupo if g[1].preco is not None
                   and centavos(g[1].preco) in precos_pag.get(g[1].pagina, set())]
        escolhido = (confere or [g for g in grupo if g[1].preco is not None] or grupo)[0]
        valores = ", ".join(brl(g[1].preco) for g in grupo)
        escolhido[1].status = "OK" if escolhido[1].preco is not None else escolhido[1].status
        escolhido[1].motivo = ""
        marcar(escolhido[1], f"a IA leu este item {len(grupo)} vezes ({valores}); mantido o valor que confere com o PDF")
        resultado.append(escolhido)
    return resultado


def _alvos(itens: list[tuple[ItemLido, ItemFinal]], e: ErrataLida) -> list[tuple[ItemLido, ItemFinal]]:
    mesmos = [(l, f) for l, f in itens if f.codigo == e.codigo.strip().upper()]
    if e.opcao:
        por_opcao = [(l, f) for l, f in mesmos if normalizar(f.opcao) == normalizar(e.opcao)]
        if por_opcao:
            return por_opcao
    texto = normalizar(e.texto)
    citados = [(l, f) for l, f in mesmos if normalizar(f.opcao) and normalizar(f.opcao) in texto]
    if citados:
        return citados
    return mesmos if len(mesmos) == 1 else []


def aplicar_regras(tab: TabelaLida, doc: DocumentoPDF) -> tuple[list[ItemFinal], list[dict]]:
    """Devolve os itens finais e as pendências que não pertencem a um item (errata órfã, preço sobrando)."""
    pares = _remover_duplicados([(it, _para_final(it)) for it in tab.itens], doc)
    _completar_config(pares)
    _config_do_texto(pares, doc)
    extras: list[dict] = []
    vigencia = data_iso(tab.condicoes.vigencia)
    fichas = Fichas(doc)
    posicao_x: dict[int, float] = {}  # id(item) -> x do preço no PDF

    # 1) Erratas — aplicadas pelo código, com trilha de auditoria
    for e in tab.erratas:
        quando = data_iso(e.data) or data_iso(e.texto)
        futura = bool(quando and vigencia and quando > vigencia) or "volta a valer" in e.texto.lower()
        alvos = _alvos(pares, e)
        # O valor da correção também precisa estar impresso no PDF: correção inventada pela IA não vira preço calado.
        sem_prova = False
        if e.valor is not None:
            pag = fichas.pagina(e.pagina)
            codigo = (e.codigo or "").strip().upper()
            tops = [w.top for w in pag.palavras if codigo and codigo in w.texto.upper()] if pag else []

            def na_linha_do_codigo(w, tops=tops):
                return any(abs(w.top - t) < 3 for t in tops)

            sem_prova = (pag is None or not pag.tem_texto or not tops or
                         fichas.consumir(e.pagina, centavos(e.valor), na_linha_do_codigo, so_aceitas=True) is None)
        if not alvos:
            extras.append({"tipo": "ERRATA_SEM_ITEM", "pagina": e.pagina, "valor": e.valor,
                           "motivo": f"errata não casou com nenhum item: {e.texto}"})
            continue
        for _, f in alvos:
            if e.tipo == "descontinuacao":
                f.descontinuado_em = quando
                alertar(f, f"sai de linha em {data_br(quando)}" if quando else "sai de linha (sem data)")
            elif e.tipo == "fim_promocao" or (e.tipo == "preco" and futura):
                f.promo_ate = f.promo_ate or quando
                if e.valor is not None and f.preco_cheio is not None and centavos(e.valor) != centavos(f.preco_cheio):
                    marcar(f, f"errata diz que volta a {brl(e.valor)}, mas o preço riscado é {brl(f.preco_cheio)}")
                elif e.valor is not None and f.preco_cheio is None:
                    f.preco_cheio = e.valor
            elif e.tipo == "preco" and e.valor is not None:
                f.preco_impresso = f.preco
                f.preco = e.valor
                f.fonte = f"errata pág. {e.pagina}"
                if f.status == "SEM_PRECO":
                    f.status, f.motivo = "OK", ""
            if sem_prova:
                marcar(f, f"o valor da correção ({brl(e.valor)}) não foi encontrado junto do código {f.codigo} "
                          f"no texto da pág. {e.pagina}")
            else:
                alertar(f, f"errata: {e.texto}")

    # 2) Conferência contra o texto do PDF (existência + posição).
    #    Duas passadas: primeiro cada item tenta o preço na posição certa; só depois os que sobraram
    #    pegam qualquer ficha. Assim um item inventado pela IA não "rouba" o preço do item verdadeiro.
    pendentes = []
    for lido, f in pares:
        pag = fichas.pagina(f.pagina)
        if pag is None:
            marcar(f, f"página {f.pagina} não existe no PDF")
            continue
        if not pag.tem_texto:
            f.fonte = "visao"
            if f.status != "SEM_PRECO":
                marcar(f, "página escaneada: conferir o valor na imagem")
            continue
        impresso = f.preco_impresso if f.preco_impresso is not None else f.preco
        if impresso is None:
            continue
        matriz = lido.coluna is not None
        ignorar: set[int] = {centavos(f.preco_cheio)} if f.preco_cheio is not None else set()
        confere = lambda w, f=f, pag=pag, matriz=matriz, ignorar=ignorar: \
            codigo_de_referencia(pag, w, matriz, ignorar) == f.codigo
        token = fichas.consumir(f.pagina, centavos(impresso), confere, so_aceitas=True)
        if token is not None:
            posicao_x[id(f)] = token.x0
        else:
            pendentes.append((f, pag, impresso, matriz, ignorar, confere))
    for f, pag, impresso, matriz, ignorar, confere in pendentes:
        token = fichas.consumir(f.pagina, centavos(impresso), confere)
        if token is None:
            donos = {codigo_de_referencia(pag, w, matriz, ignorar) for w in pag.palavras if w.centavos == centavos(impresso)}
            donos.discard(None)
            if donos:  # o valor existe, mas é de outro item: a IA duplicou/inventou esta linha
                marcar(f, f"o valor {brl(impresso)} pertence a {', '.join(sorted(donos))} no PDF, não a {f.codigo}")
            else:
                marcar(f, f"{brl(impresso)} não aparece no texto da página {f.pagina}")
            continue
        posicao_x[id(f)] = token.x0
        ref = codigo_de_referencia(pag, token, matriz, ignorar)
        marcar(f, f"posição no PDF não confere: o valor está ligado a {ref or 'nenhum código'}")
    for _, f in pares:
        if f.preco_cheio is not None and fichas.pagina(f.pagina) and fichas.pagina(f.pagina).tem_texto:
            if fichas.consumir(f.pagina, centavos(f.preco_cheio)) is None:
                marcar(f, f"preço cheio {brl(f.preco_cheio)} não aparece no texto da página {f.pagina}")

    # 3) Matriz: ordem das colunas no PDF e ordem dos preços (Grade 1 ≤ ... ≤ Couro)
    grupos: dict[str, list[tuple[ItemLido, ItemFinal]]] = {}
    for lido, f in pares:
        if lido.coluna is not None:
            grupos.setdefault(f.codigo, []).append((lido, f))
    for grupo in grupos.values():
        grupo.sort(key=lambda p: p[0].coluna)
        xs = [(f, posicao_x.get(id(f))) for _, f in grupo]
        com_x = [(f, x) for f, x in xs if x is not None]
        for (fa, xa), (fb, xb) in zip(com_x, com_x[1:]):
            if xb <= xa:
                marcar(fb, f"ordem das colunas não confere com o PDF ({fa.opcao} × {fb.opcao})")
        maior, de = None, None
        for _, f in grupo:
            if f.preco is None:
                continue
            if maior is not None and de is not None and f.preco < maior:
                marcar(f, f"preço menor que o de {de.opcao} do mesmo item ({brl(maior)}): possível erro de digitação")
            if maior is None or f.preco > maior:
                maior, de = f.preco, f

    # 4) Alertas de promoção
    for _, f in pares:
        if f.preco_cheio is not None and f.promo_ate:
            alertar(f, f"promoção até {data_br(f.promo_ate)}; depois volta a {brl(f.preco_cheio)}")
        elif f.preco_cheio is not None:
            alertar(f, f"preço riscado {brl(f.preco_cheio)} sem data de fim da promoção")

    # 5) Cobertura: todo preço do texto do PDF precisa ter sido usado
    for n, w in fichas.sobras():
        valor = (w.centavos or 0) / 100
        extras.append({"tipo": "PRECO_SEM_ITEM", "pagina": n, "valor": valor,
                       "motivo": f"{brl(valor)} aparece na página {n} e não foi usado por nenhum item"})

    return [f for _, f in pares], extras
