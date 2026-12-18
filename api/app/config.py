"""Configuração lida do ambiente (arquivo .env). Nenhum segredo fica no código."""
import os
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()  # lê api/.env, se existir


class ConfigErro(RuntimeError):
    """Configuração faltando ou fraca: a API se recusa a subir."""


@dataclass(frozen=True)
class Config:
    database_url: str
    secret_key: str
    token_horas: int
    cors_origens: tuple
    login_max_falhas: int
    login_janela_seg: int


def _inteiro(nome: str, padrao: int, minimo: int) -> int:
    bruto = os.environ.get(nome, "").strip()
    if not bruto:
        return padrao
    try:
        valor = int(bruto)
    except ValueError:
        raise ConfigErro(f"{nome} precisa ser um número inteiro (veio: {bruto!r}).") from None
    if valor < minimo:
        raise ConfigErro(f"{nome} precisa ser pelo menos {minimo}.")
    return valor


@lru_cache
def get_config() -> Config:
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise ConfigErro("Falta DATABASE_URL. Copie .env.example para .env e preencha.")

    secret_key = os.environ.get("SECRET_KEY", "")
    if len(secret_key) < 32:
        raise ConfigErro(
            "SECRET_KEY precisa ter pelo menos 32 caracteres. Gere uma com:\n"
            '  python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )

    origens = tuple(o.strip() for o in os.environ.get("CORS_ORIGENS", "").split(",") if o.strip())
    return Config(
        database_url=database_url,
        secret_key=secret_key,
        token_horas=_inteiro("TOKEN_HORAS", 8, 1),
        cors_origens=origens,
        login_max_falhas=_inteiro("LOGIN_MAX_FALHAS", 5, 1),
        login_janela_seg=_inteiro("LOGIN_JANELA_SEG", 900, 60),
    )
