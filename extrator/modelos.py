"""Cria o modelo do Agno a partir de "provedor:modelo". Trocar de LLM não muda mais nada."""

from __future__ import annotations

PROVEDORES = {
    "google": "Google Gemini",
    "anthropic": "Anthropic Claude",
    "openai": "OpenAI",
    "ollama": "Ollama (local, sem chave)",
}

MAX_SAIDA = 32000  # folga para o raciocínio do modelo não cortar o JSON


def separar(modelo: str) -> tuple[str, str]:
    if ":" not in modelo:
        raise ValueError(f"Use o formato provedor:modelo (ex.: google:gemini-4-hydrogen). Recebido: {modelo!r}")
    provedor, nome = modelo.split(":", 1)
    provedor = provedor.strip().lower()
    if provedor not in PROVEDORES:
        raise ValueError(f"Provedor desconhecido: {provedor}. Opções: {', '.join(PROVEDORES)}")
    return provedor, nome.strip()


def criar_modelo(modelo: str, chave: str | None):
    """Devolve a instância de modelo do Agno. A chave fica só em memória."""
    provedor, nome = separar(modelo)
    if provedor != "ollama" and not chave:
        raise ValueError(f"Informe a chave de API do provedor {PROVEDORES[provedor]}.")

    if provedor == "google":
        from agno.models.google import Gemini
        return Gemini(id=nome, api_key=chave, max_output_tokens=MAX_SAIDA)
    if provedor == "anthropic":  # requer: pip install anthropic
        from agno.models.anthropic import Claude
        return Claude(id=nome, api_key=chave, max_tokens=MAX_SAIDA)
    if provedor == "openai":  # requer: pip install openai
        from agno.models.openai import OpenAIResponses
        return OpenAIResponses(id=nome, api_key=chave)
    from agno.models.ollama import Ollama  # requer: pip install ollama e o Ollama rodando
    return Ollama(id=nome)


def listar_modelos(provedor: str, chave: str | None) -> list[str]:
    """Modelos que a chave pode usar (para a tela de Configurações)."""
    if provedor == "google":
        from google import genai
        cliente = genai.Client(api_key=chave)
        nomes = []
        for m in cliente.models.list():
            acoes = getattr(m, "supported_actions", None) or []
            nome = m.name.split("/")[-1]
            if "generateContent" in acoes and "gemini" in nome and not any(
                x in nome for x in ("tts", "image", "banana", "transcribe", "robotics", "computer-use")
            ):
                nomes.append(nome)
        return sorted(nomes)
    if provedor == "ollama":
        import json
        import urllib.request
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as r:
            return [m["name"] for m in json.load(r).get("models", [])]
    raise NotImplementedError("Listagem automática ainda não implementada para este provedor: digite o nome do modelo.")
