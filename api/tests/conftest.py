"""Prepara o ambiente de teste: dois escritórios falsos (A e B) e algumas empresas da "Receita".

Precisa de um Postgres com as migrações 001 a 005 já aplicadas. Aponte para ele com
TEST_DATABASE_URL. ATENÇÃO: os testes apagam e recriam os dados de teste; use um banco
de teste (ou um branch do Neon), NUNCA o banco de verdade.
"""
import os

import psycopg
import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL", "")
if not TEST_DB:
    pytest.exit("Defina TEST_DATABASE_URL (banco de TESTE com as migrações 001-005).", returncode=2)

os.environ["DATABASE_URL"] = TEST_DB
os.environ["SECRET_KEY"] = "chave-de-teste-" + "x" * 40
os.environ["LOGIN_MAX_FALHAS"] = "5"
os.environ["CORS_ORIGENS"] = "https://front.exemplo"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.security import hash_senha, limite_login  # noqa: E402

SENHA = "senha-de-teste-123"

# CNPJs de mentira (14 caracteres; um deles já no formato alfanumérico novo)
CNPJ_X = "11111111000111"   # aparece para todos
CNPJ_Y = "22222222000122"   # é cliente do escritório A: some só para A
CNPJ_Z = "33333333000133"   # aparece para todos
CNPJ_W = "AB123CDE000144"   # alfanumérico; nome começa com "=" (teste de fórmula no Excel)
COMP = "2026-12"


@pytest.fixture(scope="session")
def dados():
    """Recria os dados de teste uma vez por sessão e devolve os ids."""
    with psycopg.connect(TEST_DB, autocommit=True) as c:
        c.execute(
            """TRUNCATE escritorio, estabelecimento, empresa, evento_empresa, empresa_oculta_cliente
               RESTART IDENTITY CASCADE"""
        )
        a = c.execute("INSERT INTO escritorio (nome) VALUES ('Escritório A') RETURNING id").fetchone()[0]
        b = c.execute("INSERT INTO escritorio (nome) VALUES ('Escritório B') RETURNING id").fetchone()[0]

        def usuario(esc, nome, email, ativo=True):
            return c.execute(
                """INSERT INTO usuario (escritorio_id, nome, email, senha_hash, papel, ativo)
                   VALUES (%s, %s, %s, %s, 'gerente', %s) RETURNING id""",
                (esc, nome, email, hash_senha(SENHA), ativo),
            ).fetchone()[0]

        ua = usuario(a, "Ana (A)", "ana@a.test")
        ub = usuario(b, "Bruno (B)", "bruno@b.test")
        usuario(a, "Inativo (A)", "inativo@a.test", ativo=False)

        empresas = [
            (CNPJ_X, "Padaria Xis", "PADARIA XIS LTDA", "ASA SUL", "9999-0001", "4721102", "abertura", "2026-12-10"),
            (CNPJ_Y, "Oficina Ípsilon", "OFICINA IPSILON ME", "TAGUATINGA", "9999-0002", "4520001", "abertura", "2026-12-12"),
            (CNPJ_Z, "Clínica Zê", "CLINICA ZE LTDA", "ASA NORTE", "9999-0003", "8630503", "filial", "2026-12-14"),
            (CNPJ_W, None, "=CMD|' /C calc'!A0", "ASA SUL", "9999-0004", "6201501", "socio_entrou", "2026-12-16"),
        ]
        for cnpj, fantasia, razao, bairro, tel, cnae, tipo, data in empresas:
            c.execute(
                """INSERT INTO empresa (cnpj_basico, competencia, razao_social) VALUES (%s, %s, %s)""",
                (cnpj[:8], COMP, razao),
            )
            c.execute(
                """INSERT INTO estabelecimento (cnpj, competencia, cnpj_basico, matriz_filial, nome_fantasia,
                                                situacao, bairro, telefone, cnae_principal)
                   VALUES (%s, %s, %s, '1', %s, '02', %s, %s, %s)""",
                (cnpj, COMP, cnpj[:8], fantasia, bairro, tel, cnae),
            )
            c.execute(
                """INSERT INTO evento_empresa (cnpj, tipo, data_evento, porque, fonte, competencia, campo, valor_novo)
                   VALUES (%s, %s, %s, 'Empresa nova na região', 'Receita Federal', %s, 'data_inicio_atividade', %s)""",
                (cnpj, tipo, data, COMP, data),
            )
        # A já é cliente da Oficina Ípsilon (carteira própria de A)
        c.execute("INSERT INTO cliente_escritorio (escritorio_id, cnpj, nome) VALUES (%s, %s, 'Oficina Ípsilon')", (a, CNPJ_Y))
        # A tem a Clínica Zê no funil, em "conversa". B não.
        c.execute("INSERT INTO lead_funil (escritorio_id, cnpj, etapa) VALUES (%s, %s, 'conversa')", (a, CNPJ_Z))
    return {"A": a, "B": b, "ua": ua, "ub": ub}


@pytest.fixture(autouse=True)
def _limpa_estado(dados):
    """Cada teste começa sem clientes ocultos, sem simulações e sem contagem de erros de login."""
    limite_login.resetar()
    with psycopg.connect(TEST_DB, autocommit=True) as c:
        c.execute("TRUNCATE empresa_oculta_cliente, simulacao_reforma")
    yield


@pytest.fixture(scope="session")
def client(dados):
    with TestClient(app) as cli:
        yield cli


def _entrar(client, email):
    r = client.post("/auth/login", json={"email": email, "senha": SENHA})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def ha(client):
    """Cabeçalho de login da Ana (escritório A)."""
    return _entrar(client, "ana@a.test")


@pytest.fixture
def hb(client):
    """Cabeçalho de login do Bruno (escritório B)."""
    return _entrar(client, "bruno@b.test")
