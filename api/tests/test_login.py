"""Login: senha, token, bloqueio por tentativas."""
import time

import jwt

from app.config import get_config
from tests.conftest import SENHA


def test_login_certo_devolve_token_e_usuario(client):
    r = client.post("/auth/login", json={"email": "Ana@A.test ", "senha": SENHA})  # maiúscula e espaço são aceitos
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["usuario"]["escritorio"] == "Escritório A" and "senha_hash" not in str(corpo)
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {corpo['access_token']}"})
    assert me.json()["email"] == "ana@a.test"


def test_erro_de_login_e_igual_para_tudo(client):
    msgs = set()
    for email, senha in [("ana@a.test", "errada-errada"), ("ninguem@a.test", SENHA), ("inativo@a.test", SENHA)]:
        r = client.post("/auth/login", json={"email": email, "senha": senha})
        assert r.status_code == 401
        msgs.add(r.json()["detail"])
    assert len(msgs) == 1  # não revela se o e-mail existe ou está inativo


def test_bloqueia_depois_de_5_erros(client):
    for _ in range(5):
        assert client.post("/auth/login", json={"email": "ana@a.test", "senha": "errada-errada"}).status_code == 401
    r = client.post("/auth/login", json={"email": "ana@a.test", "senha": SENHA})  # até a senha certa é barrada
    assert r.status_code == 429 and "Retry-After" in r.headers
    # outro e-mail não é afetado
    assert client.post("/auth/login", json={"email": "bruno@b.test", "senha": SENHA}).status_code == 200


def test_campo_extra_no_login_e_recusado(client):
    assert client.post("/auth/login", json={"email": "ana@a.test", "senha": SENHA, "papel": "admin"}).status_code == 422


# ------------------------------------------------------------------ token
def _token(carga, chave=None, alg="HS256"):
    return jwt.encode(carga, chave or get_config().secret_key, algorithm=alg)


def _acessa(client, token):
    return client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code


def test_token_valido_de_outro_modo_funciona(client, dados):
    agora = int(time.time())
    assert _acessa(client, _token({"sub": str(dados["ua"]), "exp": agora + 60})) == 200


def test_token_expirado(client, dados):
    assert _acessa(client, _token({"sub": str(dados["ua"]), "exp": int(time.time()) - 10})) == 401


def test_token_com_outra_chave(client, dados):
    assert _acessa(client, _token({"sub": str(dados["ua"]), "exp": int(time.time()) + 60}, chave="y" * 40)) == 401


def test_token_sem_assinatura_alg_none(client, dados):
    sem = jwt.encode({"sub": str(dados["ua"]), "exp": int(time.time()) + 60}, key=None, algorithm="none")
    assert _acessa(client, sem) == 401


def test_token_sem_validade_ou_lixo(client, dados):
    assert _acessa(client, _token({"sub": str(dados["ua"])})) == 401           # sem exp
    assert _acessa(client, _token({"sub": "abc", "exp": int(time.time()) + 60})) == 401
    assert _acessa(client, "isso.nao.e-token") == 401


def test_token_de_usuario_inativo_nao_vale(client, dados):
    import psycopg
    from tests.conftest import TEST_DB
    with psycopg.connect(TEST_DB, autocommit=True) as c:
        inativo = c.execute("SELECT id FROM usuario WHERE email = 'inativo@a.test'").fetchone()[0]
    assert _acessa(client, _token({"sub": str(inativo), "exp": int(time.time()) + 60})) == 401


def test_escritorio_vem_do_banco_nao_do_token(client, dados):
    """Mesmo um token com 'escritorio_id' de outro escritório não muda quem a pessoa é."""
    t = _token({"sub": str(dados["ua"]), "exp": int(time.time()) + 60, "escritorio_id": dados["B"]})
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {t}"}).json()
    assert me["escritorio"] == "Escritório A"


# ------------------------------------------------------------------ senha
def test_trocar_senha(client, ha):
    h = ha
    assert client.post("/auth/senha", headers=h, json={"senha_atual": "errada!!!!", "senha_nova": "nova-senha-123"}).status_code == 400
    assert client.post("/auth/senha", headers=h, json={"senha_atual": SENHA, "senha_nova": "curta"}).status_code == 422
    assert client.post("/auth/senha", headers=h, json={"senha_atual": SENHA, "senha_nova": "1234567890123"}).status_code == 422
    assert client.post("/auth/senha", headers=h, json={"senha_atual": SENHA, "senha_nova": "nova-senha-123"}).status_code == 204
    assert client.post("/auth/login", json={"email": "ana@a.test", "senha": SENHA}).status_code == 401
    assert client.post("/auth/login", json={"email": "ana@a.test", "senha": "nova-senha-123"}).status_code == 200
    # volta ao normal para os outros testes
    h2 = {"Authorization": "Bearer " + client.post("/auth/login", json={"email": "ana@a.test", "senha": "nova-senha-123"}).json()["access_token"]}
    assert client.post("/auth/senha", headers=h2, json={"senha_atual": "nova-senha-123", "senha_nova": SENHA}).status_code == 204


def test_senha_guardada_e_hash_argon2(dados):
    import psycopg
    from tests.conftest import TEST_DB
    with psycopg.connect(TEST_DB) as c:
        hashes = [r[0] for r in c.execute("SELECT senha_hash FROM usuario")]
    assert hashes and all(h.startswith("$argon2id$") and SENHA not in h for h in hashes)
