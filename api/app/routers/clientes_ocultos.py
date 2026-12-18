"""Botão "Já é meu cliente": esconde a empresa só para o escritório de quem clicou."""
import re
from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, field_validator

from app.db import conexao
from app.deps import usuario_atual

router = APIRouter(prefix="/clientes-ocultos", tags=["clientes ocultos"])

# CNPJ novo pode ter letras (CNPJ alfanumérico, a partir de julho de 2026): 14 letras ou números
_CNPJ = re.compile(r"[0-9A-Z]{14}")


def normalizar_cnpj(valor: str) -> str:
    limpo = re.sub(r"[.\-/\s]", "", valor).upper()
    if not _CNPJ.fullmatch(limpo):
        raise ValueError("CNPJ inválido: use 14 caracteres (com ou sem pontos, barra e traço).")
    return limpo


class OcultarIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # escritorio_id no corpo = erro 422, nunca aceito
    cnpj: str

    @field_validator("cnpj")
    @classmethod
    def _cnpj_valido(cls, v: str) -> str:
        return normalizar_cnpj(v)


class OcultaOut(BaseModel):
    cnpj: str
    escondida: bool = True


class ItemOculto(BaseModel):
    cnpj: str
    criado_em: datetime


@router.post("", status_code=201, response_model=OcultaOut)
def ocultar(dados: OcultarIn, usuario: dict = Depends(usuario_atual)):
    """Idempotente: clicar duas vezes não dá erro."""
    with conexao() as c:
        c.execute(
            """INSERT INTO empresa_oculta_cliente (escritorio_id, cnpj)
               VALUES (%s, %s)
               ON CONFLICT (escritorio_id, cnpj) DO NOTHING""",
            (usuario["escritorio_id"], dados.cnpj),
        )
    return OcultaOut(cnpj=dados.cnpj)


@router.delete("/{cnpj}", status_code=204)
def desfazer(cnpj: str, usuario: dict = Depends(usuario_atual)):
    """O "Desfazer". Só mexe no escritório de quem pediu; se não estava escondida, também dá 204."""
    try:
        cnpj = normalizar_cnpj(cnpj)
    except ValueError as erro:
        raise HTTPException(status_code=422, detail=str(erro)) from None
    with conexao() as c:
        c.execute(
            "DELETE FROM empresa_oculta_cliente WHERE escritorio_id = %s AND cnpj = %s",
            (usuario["escritorio_id"], cnpj),
        )
    return Response(status_code=204)


@router.get("", response_model=List[ItemOculto])
def listar(usuario: dict = Depends(usuario_atual)):
    with conexao() as c:
        linhas = c.execute(
            """SELECT cnpj, criado_em FROM empresa_oculta_cliente
               WHERE escritorio_id = %s ORDER BY criado_em DESC LIMIT 1000""",
            (usuario["escritorio_id"],),
        ).fetchall()
    return [ItemOculto(cnpj=r["cnpj"].strip(), criado_em=r["criado_em"]) for r in linhas]
