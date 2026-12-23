"""Preço dos modelos (US$ por 1 milhão de tokens) e cálculo do custo de cada execução.

O Agno não calcula custo em dinheiro para estes provedores: o custo sai desta tabela e é gravado
na execução (o preço do modelo muda com o tempo; o registro guarda o valor da época).
"""

from __future__ import annotations

FONTE_GOOGLE = "aistudio.google.com/docs/pricing (Standard, consultado em 22/12/2026; válido até 31/12/2026)"
FONTE_ANTHROPIC = "tabela da Anthropic (cache de 03/11/2026)"

# provedor:modelo -> (entrada, saída incl. raciocínio, leitura de cache, fonte)
PRECOS: dict[str, tuple[float, float, float, str]] = {
    "google:gemini-2.5-flash-lite": (0.10, 0.40, 0.01, FONTE_GOOGLE),
    "google:gemini-3.1-flash-lite": (0.25, 1.50, 0.025, FONTE_GOOGLE),
    "google:gemini-3.5-flash-lite": (0.30, 2.50, 0.03, FONTE_GOOGLE),
    "google:gemini-3-flash-preview": (0.50, 3.00, 0.05, FONTE_GOOGLE),
    "google:gemini-3.6-flash": (0.75, 3.75, 0.075, FONTE_GOOGLE + " — dobra em 01/01/2027"),
    "google:gemini-3.8-flash": (0.75, 3.75, 0.075, FONTE_GOOGLE + " — dobra em 01/01/2027"),
    "google:gemini-4-hydrogen": (1.50, 7.50, 0.075, FONTE_GOOGLE),
    "google:gemini-helium": (1.50, 7.50, 0.075, FONTE_GOOGLE),
    "google:gemini-4-neon": (3.00, 15.00, 0.15, FONTE_GOOGLE),
    "google:gemini-4-carbon": (4.00, 20.00, 0.20, FONTE_GOOGLE),
    "google:gemini-3.1-pro-preview": (2.00, 12.00, 0.20, FONTE_GOOGLE + " (prompts até 200k tokens)"),
    "anthropic:claude-haiku-5-5": (0.10, 0.50, 0.01, FONTE_ANTHROPIC),
    "anthropic:claude-sonnet-5-5": (2.00, 10.00, 0.10, FONTE_ANTHROPIC),
    "anthropic:claude-opus-5-5": (4.00, 20.00, 0.20, FONTE_ANTHROPIC),
}

# Câmbio de referência para mostrar o custo em reais. Ajustável na tela/linha de comando.
CAMBIO_PADRAO = 5.50


def custo_usd(provedor_modelo: str, input_tokens: int, output_tokens: int,
              reasoning_tokens: int = 0, cache_read_tokens: int = 0) -> float | None:
    """None = modelo sem preço cadastrado (nunca inventar valor). Ollama = 0."""
    if provedor_modelo.startswith("ollama:"):
        return 0.0
    preco = PRECOS.get(provedor_modelo)
    if preco is None:
        return None
    entrada, saida, cache, _ = preco
    sem_cache = max(input_tokens - cache_read_tokens, 0)
    return (sem_cache * entrada + cache_read_tokens * cache + (output_tokens + reasoning_tokens) * saida) / 1_000_000
