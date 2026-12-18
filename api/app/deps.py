"""Quem está logado? Toda rota protegida usa `usuario_atual`.

REGRA DE OURO DO ISOLAMENTO: o escritório da requisição vem SEMPRE daqui
(`usuario["escritorio_id"]`, lido do banco). Nenhuma rota aceita escritorio_id vindo do
cliente, nem na URL, nem no corpo, nem em parâmetro.
"""
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import conexao
from app.security import ler_token

_bearer = HTTPBearer(auto_error=False)


def nao_autenticado() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Sessão inválida ou expirada. Entre de novo.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def usuario_atual(cred: HTTPAuthorizationCredentials = Depends(_bearer)) -> dict:
    if cred is None or cred.scheme.lower() != "bearer":
        raise nao_autenticado()
    usuario_id = ler_token(cred.credentials)
    if usuario_id is None:
        raise nao_autenticado()

    # Confere no banco a cada requisição: usuário desativado perde o acesso na hora,
    # e o escritório vem do banco, não do token.
    with conexao() as c:
        usuario = c.execute(
            """SELECT u.id, u.nome, u.email, u.papel, u.escritorio_id, e.nome AS escritorio
               FROM usuario u
               JOIN escritorio e ON e.id = u.escritorio_id
               WHERE u.id = %s AND u.ativo""",
            (usuario_id,),
        ).fetchone()
    if usuario is None:
        raise nao_autenticado()
    return usuario
