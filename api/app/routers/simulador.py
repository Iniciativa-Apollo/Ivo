"""Simulador da reforma tributária. A conta mora no banco (migração 004); aqui só validamos
a entrada, chamamos a função e guardamos a simulação no escritório de quem pediu.

ESTIMATIVA ILUSTRATIVA: um contador deve conferir antes de qualquer número ir para um cliente.
"""
from datetime import datetime
from decimal import Decimal
from typing import List, Literal, Optional

import psycopg.errors
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db import conexao
from app.deps import usuario_atual
from app.routers.clientes_ocultos import normalizar_cnpj

router = APIRouter(tags=["simulador"])

REGIMES = [("simples", "Simples Nacional"), ("presumido", "Lucro Presumido"), ("hibrido", "Simples híbrido")]


class SimularIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    regime: Literal["simples", "presumido", "hibrido"]
    setor: str = Field(min_length=1, max_length=40)
    faturamento: Decimal = Field(gt=0, le=Decimal("1000000000"), description="faturamento anual em R$")
    insumos: Decimal = Field(ge=0, le=1, description="parte do faturamento que é insumo com crédito, de 0 a 1")
    salvar: bool = False
    empresa: Optional[str] = Field(None, max_length=120)
    cnpj: Optional[str] = None

    @field_validator("cnpj")
    @classmethod
    def _cnpj(cls, v):
        return normalizar_cnpj(v) if v else None


class SimulacaoSalva(BaseModel):
    id: int
    cnpj: Optional[str] = None
    empresa: str
    regime: str
    setor: str
    faturamento: Decimal
    insumos: Decimal
    versao: str
    criado_em: datetime
    desatualizada: bool


def _erro_do_banco(e: Exception) -> HTTPException:
    mensagem = getattr(getattr(e, "diag", None), "message_primary", None) or "Dados inválidos."
    codigo = 403 if isinstance(e, psycopg.errors.InsufficientPrivilege) else 422
    return HTTPException(status_code=codigo, detail=mensagem)


@router.get("/simulador/opcoes")
def opcoes(usuario: dict = Depends(usuario_atual)):
    """Para montar o formulário: regimes, setores e a versão das alíquotas em uso."""
    with conexao() as c:
        setores = c.execute("SELECT setor, nome, reducao FROM reforma_setor ORDER BY nome").fetchall()
        versao = c.execute("SELECT versao, observacao FROM reforma_versao WHERE vigente").fetchone()
    return {
        "regimes": [{"regime": k, "nome": n} for k, n in REGIMES],
        "setores": [{"setor": s["setor"], "nome": s["nome"], "reducao": float(s["reducao"])} for s in setores],
        "versao": versao,
    }


@router.post("/simulador")
def simular(dados: SimularIn, usuario: dict = Depends(usuario_atual)):
    try:
        with conexao() as c:
            if dados.salvar:
                if not dados.empresa or not dados.empresa.strip():
                    raise HTTPException(status_code=422, detail="Para salvar a simulação, informe o nome da empresa.")
                linha = c.execute(
                    "SELECT fn_simular_e_salvar(%s, %s, %s, %s, %s, %s, %s, %s) AS r",
                    (usuario["escritorio_id"], usuario["id"], dados.cnpj, dados.empresa.strip(),
                     dados.regime, dados.setor, dados.faturamento, dados.insumos),
                ).fetchone()
            else:
                linha = c.execute(
                    "SELECT fn_simular_reforma(%s, %s, %s, %s) AS r",
                    (dados.regime, dados.setor, dados.faturamento, dados.insumos),
                ).fetchone()
    except (psycopg.errors.InvalidParameterValue, psycopg.errors.InsufficientPrivilege) as e:
        raise _erro_do_banco(e) from None
    return linha["r"]


@router.get("/simulacoes", response_model=List[SimulacaoSalva])
def listar_simulacoes(usuario: dict = Depends(usuario_atual)):
    with conexao() as c:
        linhas = c.execute(
            """SELECT id, cnpj, empresa, regime, setor, faturamento, insumos, versao, criado_em,
                      versao IS DISTINCT FROM (SELECT versao FROM reforma_versao WHERE vigente) AS desatualizada
               FROM simulacao_reforma
               WHERE escritorio_id = %s
               ORDER BY criado_em DESC
               LIMIT 100""",
            (usuario["escritorio_id"],),
        ).fetchall()
    return [SimulacaoSalva(**{**r, "cnpj": (r["cnpj"] or "").strip() or None}) for r in linhas]
