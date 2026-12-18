"""Conexão com o Postgres (Neon). Um pool de conexões, aberto quando a API sobe."""
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool = None


def abrir(url: str) -> None:
    global _pool
    if _pool is not None:
        return
    _pool = ConnectionPool(
        url,
        min_size=1,
        max_size=5,
        open=False,
        timeout=15,
        # cada comando é sua própria transação; linhas viram dicionários
        kwargs={"row_factory": dict_row, "autocommit": True},
        # o Neon grátis "dorme": confere a conexão antes de entregá-la
        check=ConnectionPool.check_connection,
    )
    _pool.open(wait=True, timeout=30)


def fechar() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def conexao():
    if _pool is None:
        raise RuntimeError("Banco não aberto: a API ainda não terminou de subir.")
    with _pool.connection() as conn:
        yield conn
