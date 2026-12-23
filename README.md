# Extrator de tabelas de preço em PDF

Protótipo do case **Analista de IA e Automação de Processos — Novo Ambiente**.
Lê a tabela de preços de um fornecedor em PDF e gera uma planilha com **produto, variação e preço**.

> **A IA lê, as regras desconfiam, o humano decide.**
> O modelo de IA só transcreve. Tudo o que precisa ser exato (erratas, conferência dos valores contra o
> PDF, ordem das grades) é feito por código. Cada linha sai com `status` e `motivo`, e a pessoa confere
> só as exceções.

## Resultado no PDF de exemplo

| Modelo (Google Gemini) | Acurácia* | Cobertura | Linhas para revisar | Custo por PDF | Tempo |
|---|---|---|---|---|---|
| gemini-3.1-flash-lite | 99,0% | 100% | 8 | R$ 0,09 | 17 s |
| gemini-3.8-flash | **100%** | 100% | 7 | R$ 0,37 | 152 s |
| gemini-2.5-flash | 99,0% | 100% | 8 | sem preço na tabela oficial | 33 s |

\* Contra o gabarito montado à mão (`gabarito/gabarito.csv`): 104 linhas (100 com preço, 4 sem preço).
Acerto = item encontrado + preço igual ao centavo + status igual ao esperado.
O único "erro" do flash-lite é proposital: ele leu o BAS-180 Freijó duas vezes (uma sem preço). As regras
juntaram as duas leituras, ficaram com o valor que confere com o PDF e marcaram a linha para revisão.
O gemini-2.5-flash **inventou um item** (SAL-01 Freijó, que não existe) e pôs nele o preço do ALE-75.
A conferência de posição pegou: o item inventado foi para revisão com o motivo "o valor R$ 1.720,00
pertence a ALE-75 no PDF, não a SAL-01", e o ALE-75 verdadeiro ficou com o seu preço.
Custos com câmbio de R$ 5,50/US$ e preços oficiais do Google em 22/12/2026.

**Planilha entregue:** `entrega/` tem o .xlsx e o .csv exatamente como o protótipo gerou (gemini-3.8-flash,
regras atuais), sem ajuste manual.

### Conferência independente

Para não depender só do gabarito (que também foi feito por mim), `verificacao/conferir_pdf.py` reconstrói
as páginas 2 a 4 direto das palavras e posições do PDF, sem IA e sem usar o código do protótipo, e compara
campo a campo com o CSV: **97 itens, 776 campos, 0 divergências**. A página 5 (escaneada) foi conferida
a olho na imagem ampliada. O script é específico deste layout: serve como prova, não como extrator.

## Como cada ponto de atenção do PDF é tratado

| Caso | Resultado na planilha |
|---|---|
| Matriz de grades (Grade 1–4, Couro) | Uma linha por produto + configuração + grade |
| Nome do produto só na 1ª linha do grupo | Repetido nas linhas seguintes (JAT-02, JAT-03 = "Sofá Jatobá") |
| JAT-02 Grade 2 impresso como R$ 1.389 | Mantido como impresso, **REVISAR**: "menor que a Grade 1 (R$ 12.950)" |
| Quadro de correções: CAM-01 couro | `preço` 7.940, `preço_impresso` 7.490, `fonte` = errata pág. 4 |
| ALE-65 Freijó com R$ 1.650 riscado | `preço` 1.390, `preço_cheio` 1.650, `promo_até` 31/01/2027 + alerta |
| "R$ 2.350" sem centavos | 2.350,00 |
| "—" e "sob consulta" | Preço vazio, **SEM_PRECO**, nunca zero |
| Página 4 em duas colunas (cartões) | Cada preço conferido pelo código do cartão acima do rótulo |
| Página 5 escaneada | Lida pela imagem, `fonte` = visao, **REVISAR** |
| QUA-45 Travertino sai de linha | `descontinuado_em` 31/03/2027 + alerta |

## Conferências automáticas (por que dá para confiar)

1. **O preço existe no texto do PDF:** todo valor devolvido pela IA precisa estar no texto da página. Pega valor inventado.
2. **Posição:** o valor precisa estar na linha do código (matriz) ou ligado ao rótulo do cartão certo. Pega preço no item errado.
3. **Ordem das colunas:** na matriz, Grade 1 → Couro da esquerda para a direita. Pega colunas trocadas.
4. **Cobertura:** todo preço impresso precisa ter sido usado por algum item. Pega item esquecido pela IA.
5. **Ordem das grades:** Grade 1 ≤ … ≤ Couro. Pega erro de digitação do fornecedor.
6. **Erratas aplicadas pelo código**, com trilha (`preço_impresso`, `fonte`). Mudanças futuras ("depois de 31/01 volta a valer") viram alerta, não preço de hoje.
7. **Itens duplicados** viram uma linha só, para revisão.

Os testes (`pytest`, 35 no total) provam cada um desses casos, inclusive com erros inseridos de propósito
(valor inventado, colunas trocadas, preço no cartão errado, item inventado, item esquecido, correção com valor que não está no PDF). Texto vindo do PDF nunca vira fórmula na planilha.

## Conferência humana (aba Conferir)

A planilha sai como **rascunho**. Na aba *Conferir* a pessoa escolhe a execução e vê só as pendências.
Ao clicar numa linha, aparece a página do PDF com o valor **destacado em vermelho**. Para cada linha
REVISAR há três decisões: *aprovar como está*, *corrigir preço* ou *sem preço*.

- Toda decisão exige o nome de quem revisou e fica gravada na tabela `revisoes`, com o valor e o status anteriores.
- Aprovar "como está" uma linha sem preço é recusado: é preciso corrigir ou marcar como sem preço.
- A versão aprovada (`_aprovado.xlsx/.csv`) só é gerada quando não resta nenhum REVISAR e a pessoa
  confirma que viu as pendências sem item. O rascunho original continua guardado.
- Cada execução guarda uma cópia do PDF original (`saida/exec-N/original.pdf`) para rastreabilidade.

## Arquitetura

```mermaid
flowchart LR
    A[PDF] --> B[ler_pdf<br/>texto + posição + imagem]
    B --> C[extrair<br/>agente Agno + LLM<br/>saída em formato fixo]
    C --> D[validar<br/>regras em Python]
    D --> E[gerar_planilha<br/>.xlsx + .csv]
    E --> F[(SQLite<br/>execuções, itens, custo)]
    D -->|REVISAR / SEM_PRECO| G[Conferência humana<br/>aba Conferir]
    G --> I[.xlsx + .csv aprovados]
    F --> H[Painel de custos]
```

- **Workflow do Agno** com 4 etapas (`extrator/pipeline.py`). Só a etapa `extrair` usa IA.
- **Modelo configurável** no formato `provedor:modelo` (Google, Anthropic, OpenAI, Ollama). Trocar de modelo não muda prompt, regras, planilha nem banco.
- **Reaproveitamento:** o mesmo PDF + modelo + versão do prompt não chama a IA de novo. As regras são reaplicadas na resposta guardada, sem custo.
- **Estados:** `processando → pronto_revisao → aprovado` (ou `erro`, com o motivo). Nunca sai planilha pela metade.
- **Custo:** os tokens vêm das métricas do Agno (`run_output.metrics`). O custo em R$ é calculado pela tabela de preços (`extrator/precos.py`) e gravado em cada execução.

## Como rodar

Requer Python 3.12+ (testado no 3.14).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python app.py                      # interface em http://localhost:7860
python app.py --banco dados/demo.db  # modo demonstração (sem chave, com as execuções já feitas)
```

Na aba **Configurações**: escolha o provedor, cole a chave e clique em *Testar conexão*. A lista de modelos
disponíveis é preenchida automaticamente.
A chave fica **só na memória da sessão**. A opção "lembrar" usa o cofre de senhas do sistema (keyring).
Ela nunca vai para arquivo, banco, log ou repositório.

Linha de comando (a chave é pedida na hora, em campo oculto):

```bash
python main.py Case_IA_Tabela_de_Precos_Exemplo.pdf --modelo google:gemini-3.8-flash --gabarito gabarito/gabarito.csv
```

Testes: `pytest`

Conferência independente: `python verificacao/conferir_pdf.py Case_IA_Tabela_de_Precos_Exemplo.pdf entrega/*.csv`

O `dados/demo.db` tem as chamadas reais à IA (com custo e tempo originais, inclusive um erro 503 do
gemini-4-hydrogen) e uma revalidação de cada modelo com as regras atuais, feita sem custo.

## Estrutura

```
extrator/
  ler_pdf.py     texto, palavras com posição, PNG de cada página
  esquema.py     formato de saída da IA e item final (Pydantic)
  modelos.py     cria o modelo do Agno a partir de "provedor:modelo"
  agente.py      agente Agno, prompt e leitura das métricas de tokens
  validar.py     erratas e conferências
  planilha.py    .xlsx (Preços, Pendências, Condições, Execução) e .csv
  banco.py       SQLite e visões do painel
  precos.py      preço por modelo e cálculo do custo
  pipeline.py    Workflow do Agno + regras de negócio
  avaliacao.py   comparação com o gabarito
  chaves.py      chave de API em memória ou no cofre do sistema
  revisao.py     conferência humana: decisões, trilha e versão aprovada
app.py           interface Gradio (Configurações, Extrair, Conferir, Custos, Próximos passos)
main.py          linha de comando
gabarito/        gabarito feito à mão
tests/           um teste por armadilha + fluxo de revisão
verificacao/     conferidor independente (sem IA) específico do PDF de exemplo
entrega/         planilha enviada no formulário, como o protótipo gerou
dados/demo.db    execuções reais para a demonstração
ROADMAP.md       próximos passos e o porquê de cada um
```

## Limitações conhecidas
- Testado com um fornecedor (o PDF de exemplo). O próximo passo é o piloto com 5 fornecedores reais.
- A conferência de posição supõe que o código aparece na linha do preço (matriz) ou acima do rótulo (cartões). Layouts diferentes caem na revisão humana, não passam calados.
- Página escaneada não tem texto para conferir os dígitos: sempre vai para revisão.
- Protótipo limitado a 10 páginas por PDF. Tabelas longas entram em janelas (ver ROADMAP).

## Ferramentas
Python 3.14 · Agno 3.3.5 (agente, workflow, métricas) · Google Gemini (gemini-3.8-flash; comparados: 3.1-flash-lite, 2.5-flash) ·
pdfplumber + pypdfium2 · Pydantic · openpyxl · SQLite · Gradio · pytest · Claude Code (assistente de desenvolvimento).
