# Próximos passos

O protótipo resolve a leitura e a conferência de **uma** tabela. Abaixo, o que vem depois e **por quê**.
Todo ganho citado é hipótese a ser medida no discovery, não promessa.

Formato: **o quê** · por quê (a dor) · como saber se deu certo · esforço (P/M/G) · depende de

## 30 dias — piloto com 5 fornecedores

| Funcionalidade | Por quê | Como saber se deu certo | Esforço | Depende de |
|---|---|---|---|---|
| **Tela de conferência** (clicar na pendência, ver a página ao lado, aprovar/corrigir, gerar a versão `aprovado`) | Depois da extração, o gargalo passa a ser conferir | Tempo de conferência por tabela (meta a definir com a linha de base) | M | — |
| **Memória do fornecedor em 2 camadas** (perfil fixo × registro de cada edição) | Regra fixa (IPI, tecido do cliente, tolerâncias) não é redigitada; a errata de uma edição não contamina a próxima | Nº de regras reaproveitadas; zero erratas antigas aplicadas por engano | M | Tela de conferência |
| **Comparação com a edição anterior** (reajuste por item, itens novos e que sumiram) | Reajuste fora do padrão é o erro mais caro e só aparece com histórico | % de reajustes fora da faixa barrados antes do ERP | P | Memória do fornecedor |
| **Fluxo de fornecedor novo** (1ª tabela gera perfil sugerido; analista aprova) | Sem isso, cada fornecedor novo exige um programador | Tempo para colocar um fornecedor novo no ar | M | Memória do fornecedor |

## 60 dias

| Funcionalidade | Por quê | Como saber se deu certo | Esforço | Depende de |
|---|---|---|---|---|
| **Triagem de quem já manda Excel/CSV** | Não faz sentido pagar IA e correr risco de leitura com quem já tem o dado estruturado | % de tabelas que pulam a IA | P | Discovery com Compras |
| **Agente de de-para de SKU** (consulta o catálogo do ERP, propõe o código interno, pede confirmação quando a semelhança é baixa) | Sem o código interno, a planilha não entra no ERP — provavelmente metade da dor real | % de itens com SKU casado automaticamente | G | Acesso ao catálogo do ERP |
| **Cascata de modelos** (modelo barato lê tudo; páginas reprovadas nas regras sobem para o modelo forte) | Segura o custo quando o volume crescer, sem perder acurácia | Custo por tabela × acurácia no painel | P | Painel de custos (pronto) |
| **PDFs longos em janelas de 4–5 páginas** | Tabelas de 30–80 páginas não cabem numa chamada | Acurácia igual em PDFs longos | M | — |

## 90 dias

| Funcionalidade | Por quê | Como saber se deu certo | Esforço | Depende de |
|---|---|---|---|---|
| **Integração com o ERP após a aprovação** | Elimina a última digitação | Tempo entre o PDF chegar e o preço valer no sistema | G | De-para de SKU |
| **Orquestração no n8n** (e-mail do fornecedor → extrator → revisão → ERP) + **processamento em lote** (−50% no custo) | Ninguém precisa baixar o PDF e subir na mão; a tabela é mensal e não exige resposta na hora | Nº de tabelas que entram sem toque manual até a conferência | M | Integração ERP |
| **Alertas de custo e de qualidade** (painel do Agno / AgentOS) | Saber na hora se a acurácia caiu ou o custo subiu | Alertas disparados × incidentes | P | — |
| **Modelo local (Ollama) para fornecedores sensíveis** | Tabela de preço é informação comercial; opção sem enviar nada para fora | Acurácia do modelo local no gabarito | P | Comparação de modelos (pronta) |

## Depois

| Funcionalidade | Por quê |
|---|---|
| **Alertas de vigência** (ex.: ALE-65 volta a R$ 1.650 em 01/02/2027; QUA-45 Travertino sai de linha em 31/03/2027) | Promoção vencida ou item descontinuado ainda ativo no sistema é erro silencioso |
| **Portal/modelo padrão para o fornecedor enviar** | Ataca a causa: o formato livre |

## Já está no protótipo
Leitura com IA (texto + imagem), erratas aplicadas pelo código, conferência contra o texto do PDF (existência,
posição, ordem das colunas, cobertura), ordem das grades, itens duplicados, página escaneada, reaproveitamento
sem custo, modelo de IA configurável, painel de custos (SQLite) e comparação de modelos contra o gabarito.
