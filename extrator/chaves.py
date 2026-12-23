"""Chaves de API: só em memória ou no cofre de senhas do sistema (keyring). Nunca em arquivo do projeto."""

from __future__ import annotations

SERVICO = "extrator-tabelas-preco"


def salvar_chave(provedor: str, chave: str) -> bool:
    try:
        import keyring
        keyring.set_password(SERVICO, provedor, chave)
        return True
    except Exception:
        return False  # sem cofre disponível: a chave fica só na sessão


def ler_chave_salva(provedor: str) -> str | None:
    try:
        import keyring
        return keyring.get_password(SERVICO, provedor)
    except Exception:
        return None


def apagar_chave(provedor: str) -> None:
    try:
        import keyring
        keyring.delete_password(SERVICO, provedor)
    except Exception:
        pass
