"""Tela de Oportunidades: lista (com filtros) e exportação em CSV.

O formato do JSON é o combinado no cronograma de 18/12. O escritório vem do usuário logado;
quem decide o que aparece (e o que fica escondido por "já é meu cliente") é o banco,
na função fn_oportunidades_busca (migração 005).
"""
import csv
import io
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel

from app.db import conexao
from app.deps import usuario_atual

router = APIRouter(prefix="/oportunidades", tags=["oportunidades"])

SQL_BUSCA = "SELECT * FROM fn_oportunidades_busca(%s, %s, %s, %s, %s, %s, %s)"
LIMITE_CSV = 50_000


class Fonte(BaseModel):
    origem: str
    competencia: Optional[str] = None
    campo: Optional[str] = None
    valor: Optional[str] = None


class Oportunidade(BaseModel):
    cnpj: str
    nome: Optional[str] = None
    razao_social: Optional[str] = None
    evento: str
    data_evento: Optional[date] = None
    porque: Optional[str] = None
    fonte: Fonte
    telefone: Optional[str] = None
    bairro: Optional[str] = None
    cnae: Optional[str] = None
    etapa: str = "novo"


class ListaOportunidades(BaseModel):
    total: int
    pagina: int
    limite: int
    itens: List[Oportunidade]


def filtros(
    evento: Optional[str] = Query(None, max_length=40, description="abertura, filial ou socio_entrou"),
    q: Optional[str] = Query(None, max_length=100, description="busca por nome, razão social, CNPJ ou bairro"),
    bairro: Optional[str] = Query(None, max_length=80),
    desde: Optional[date] = Query(None, description="eventos a partir desta data (AAAA-MM-DD)"),
) -> dict:
    return {
        "evento": (evento or "").strip() or None,
        "busca": (q or "").strip() or None,
        "bairro": (bairro or "").strip() or None,
        "desde": desde,
    }


def _item(r: dict) -> Oportunidade:
    return Oportunidade(
        cnpj=r["cnpj"].strip(),
        nome=r["nome"],
        razao_social=r["razao_social"],
        evento=r["evento"],
        data_evento=r["data_evento"],
        porque=r["porque"],
        fonte=Fonte(
            origem=r["fonte_origem"],
            competencia=(r["fonte_competencia"] or "").strip() or None,
            campo=r["fonte_campo"],
            valor=r["fonte_valor"],
        ),
        telefone=r["telefone"],
        bairro=r["bairro"],
        cnae=r["cnae"],
        etapa=r["etapa"],
    )


def _buscar(escritorio_id: int, f: dict, limite: int, deslocamento: int) -> list:
    with conexao() as c:
        return c.execute(
            SQL_BUSCA,
            (escritorio_id, f["evento"], f["busca"], f["bairro"], f["desde"], limite, deslocamento),
        ).fetchall()


@router.get("", response_model=ListaOportunidades)
def listar(
    f: dict = Depends(filtros),
    limite: int = Query(50, ge=1, le=200),
    pagina: int = Query(1, ge=1, le=10_000),
    usuario: dict = Depends(usuario_atual),
):
    linhas = _buscar(usuario["escritorio_id"], f, limite, (pagina - 1) * limite)
    return ListaOportunidades(
        total=linhas[0]["total"] if linhas else 0,
        pagina=pagina,
        limite=limite,
        itens=[_item(r) for r in linhas],
    )


# ------------------------------------------------------------------- CSV
COLUNAS_CSV = ["CNPJ", "Nome", "Razão social", "Evento", "Data do evento", "Por que é oportunidade",
               "Telefone", "Bairro", "CNAE", "Fonte"]


def _celula(valor) -> str:
    """Texto seguro para planilha. Razão social e nome vêm da base pública: se começarem com
    = + - @ o Excel executaria como fórmula. O apóstrofo força a leitura como texto."""
    texto = "" if valor is None else str(valor)
    if texto and texto[0] in "=+-@\t\r":
        return "'" + texto
    return texto


def _fonte_texto(r: dict) -> str:
    partes = [r["fonte_origem"]]
    if r["fonte_competencia"]:
        partes.append(f"base {r['fonte_competencia'].strip()}")
    if r["fonte_campo"]:
        partes.append(f"{r['fonte_campo']}: {r['fonte_valor']}")
    return " · ".join(partes)


@router.get("/export.csv")
def exportar_csv(f: dict = Depends(filtros), usuario: dict = Depends(usuario_atual)):
    """Mesmos filtros da lista. Separador ; e UTF-8 com BOM: abre certo no Excel em português."""
    linhas = _buscar(usuario["escritorio_id"], f, LIMITE_CSV, 0)
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(COLUNAS_CSV)
    for r in linhas:
        escritor.writerow([_celula(x) for x in (
            r["cnpj"].strip(), r["nome"], r["razao_social"], r["evento"],
            r["data_evento"].strftime("%d/%m/%Y") if r["data_evento"] else "",
            r["porque"], r["telefone"], r["bairro"], r["cnae"], _fonte_texto(r),
        )])
    conteudo = ("\ufeff" + saida.getvalue()).encode("utf-8")
    return Response(
        content=conteudo,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="oportunidades-{date.today().isoformat()}.csv"'},
    )
