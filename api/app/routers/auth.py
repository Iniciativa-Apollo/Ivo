"""Login, quem sou eu e troca de senha."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.config import get_config
from app.db import conexao
from app.deps import usuario_atual
from app.security import (
    HASH_FALSO,
    SENHA_MAX,
    criar_token,
    hash_senha,
    limite_login,
    precisa_rehash,
    validar_senha_nova,
    verificar_senha,
)

router = APIRouter(prefix="/auth", tags=["login"])

ERRO_LOGIN = "E-mail ou senha incorretos."  # igual para e-mail inexistente, senha errada e usuário inativo


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    senha: str = Field(min_length=1, max_length=SENHA_MAX)


class TrocarSenhaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    senha_atual: str = Field(min_length=1, max_length=SENHA_MAX)
    senha_nova: str = Field(min_length=1, max_length=SENHA_MAX)


class UsuarioOut(BaseModel):
    id: int
    nome: str
    email: str
    papel: str
    escritorio: str


class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    usuario: UsuarioOut


def _usuario_out(u: dict) -> UsuarioOut:
    return UsuarioOut(id=u["id"], nome=u["nome"], email=u["email"], papel=u["papel"], escritorio=u["escritorio"])


@router.post("/login", response_model=LoginOut)
def login(dados: LoginIn, request: Request):
    email = dados.email.strip().lower()
    ip = request.client.host if request.client else "?"
    chave = f"{ip}|{email}"

    if limite_login.bloqueado(chave):
        raise HTTPException(
            status_code=429,
            detail="Muitas tentativas. Tente de novo em alguns minutos.",
            headers={"Retry-After": str(get_config().login_janela_seg)},
        )

    with conexao() as c:
        u = c.execute(
            """SELECT u.id, u.nome, u.email, u.papel, u.ativo, u.senha_hash, e.nome AS escritorio
               FROM usuario u
               JOIN escritorio e ON e.id = u.escritorio_id
               WHERE lower(u.email) = %s""",
            (email,),
        ).fetchone()

    # sempre verifica uma senha (a de mentira, se o e-mail não existe): mesmo tempo de resposta
    senha_ok = verificar_senha(u["senha_hash"] if u else HASH_FALSO, dados.senha)
    if u is None or not u["ativo"] or not senha_ok:
        limite_login.registrar_falha(chave)
        raise HTTPException(status_code=401, detail=ERRO_LOGIN)

    limite_login.limpar(chave)
    if precisa_rehash(u["senha_hash"]):  # parâmetros do argon2 foram reforçados desde o cadastro
        with conexao() as c:
            c.execute("UPDATE usuario SET senha_hash = %s WHERE id = %s", (hash_senha(dados.senha), u["id"]))

    return LoginOut(access_token=criar_token(u["id"]), usuario=_usuario_out(u))


@router.get("/me", response_model=UsuarioOut)
def quem_sou_eu(usuario: dict = Depends(usuario_atual)):
    return _usuario_out(usuario)


@router.post("/senha", status_code=204)
def trocar_senha(dados: TrocarSenhaIn, usuario: dict = Depends(usuario_atual)):
    with conexao() as c:
        atual = c.execute(
            "SELECT senha_hash FROM usuario WHERE id = %s AND escritorio_id = %s",
            (usuario["id"], usuario["escritorio_id"]),
        ).fetchone()
    if atual is None or not verificar_senha(atual["senha_hash"], dados.senha_atual):
        raise HTTPException(status_code=400, detail="A senha atual está incorreta.")
    motivo = validar_senha_nova(dados.senha_nova, usuario["email"])
    if motivo:
        raise HTTPException(status_code=422, detail=motivo)
    with conexao() as c:
        c.execute(
            "UPDATE usuario SET senha_hash = %s WHERE id = %s AND escritorio_id = %s",
            (hash_senha(dados.senha_nova), usuario["id"], usuario["escritorio_id"]),
        )
