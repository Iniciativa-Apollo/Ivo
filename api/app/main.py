"""API do Ivo. Para rodar (dentro da pasta api/):  uvicorn app.main:app --reload
Documentação interativa em http://127.0.0.1:8000/docs
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import db
from app.config import get_config
from app.routers import auth, clientes_ocultos, oportunidades, simulador

_cfg = get_config()  # falha já na subida se faltar DATABASE_URL ou SECRET_KEY


@asynccontextmanager
async def ciclo_de_vida(_app: FastAPI):
    db.abrir(_cfg.database_url)
    yield
    db.fechar()


app = FastAPI(title="Ivo API", version="0.1.0", lifespan=ciclo_de_vida)

# Só os endereços do front listados em CORS_ORIGENS podem chamar a API pelo navegador.
# Sem a variável, nenhum site de fora consegue (o certo para quem ainda não configurou).
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_cfg.cors_origens),
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,  # o token vai no cabeçalho Authorization, não em cookie
)

app.include_router(auth.router)
app.include_router(oportunidades.router)
app.include_router(clientes_ocultos.router)
app.include_router(simulador.router)


@app.get("/saude", tags=["infra"])
def saude():
    """Sem login. Confirma que a API e o banco estão de pé."""
    with db.conexao() as c:
        c.execute("SELECT 1")
    return {"ok": True}
