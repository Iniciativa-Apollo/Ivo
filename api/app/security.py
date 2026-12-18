"""Senha (argon2id), token de login (JWT) e limite de tentativas de login.

Regras que este arquivo garante:
- a senha nunca é guardada nem comparada em texto: só o hash argon2id;
- o token é assinado com SECRET_KEY e expira; o algoritmo é fixo (HS256), então um token
  "sem assinatura" (alg=none) ou assinado com outra chave é recusado;
- erro de login nunca diz se foi o e-mail ou a senha que estava errado.
"""
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import get_config

SENHA_MIN = 10
SENHA_MAX = 256  # limite para ninguém mandar uma "senha" gigante só para gastar processador

_ph = PasswordHasher()  # argon2id com os parâmetros padrão da biblioteca

# Hash de mentira: quando o e-mail não existe, ainda gastamos o mesmo tempo verificando
# a senha, para ninguém descobrir quais e-mails existem medindo a resposta.
HASH_FALSO = _ph.hash("senha-falsa-para-igualar-o-tempo-de-resposta")


def hash_senha(senha: str) -> str:
    return _ph.hash(senha)


def verificar_senha(hash_guardado: str, senha: str) -> bool:
    try:
        return _ph.verify(hash_guardado, senha)
    except (VerificationError, InvalidHashError):
        return False


def precisa_rehash(hash_guardado: str) -> bool:
    try:
        return _ph.check_needs_rehash(hash_guardado)
    except InvalidHashError:
        return False


def validar_senha_nova(senha: str, email: str = "") -> Optional[str]:
    """Devolve o motivo da recusa, ou None se a senha serve."""
    if len(senha) < SENHA_MIN:
        return f"A senha precisa ter pelo menos {SENHA_MIN} caracteres."
    if len(senha) > SENHA_MAX:
        return f"A senha pode ter no máximo {SENHA_MAX} caracteres."
    if email and senha.lower() == email.lower():
        return "A senha não pode ser igual ao e-mail."
    if senha.isdigit():
        return "A senha não pode ter só números."
    return None


# ----------------------------------------------------------------- token
ALGORITMO = "HS256"


def criar_token(usuario_id: int) -> str:
    cfg = get_config()
    agora = int(time.time())
    carga = {"sub": str(usuario_id), "iat": agora, "exp": agora + cfg.token_horas * 3600}
    return jwt.encode(carga, cfg.secret_key, algorithm=ALGORITMO)


def ler_token(token: str) -> Optional[int]:
    """Devolve o id do usuário se o token é válido; senão None."""
    try:
        dados = jwt.decode(
            token,
            get_config().secret_key,
            algorithms=[ALGORITMO],
            options={"require": ["exp", "sub"]},
        )
        return int(dados["sub"])
    except (jwt.PyJWTError, ValueError, TypeError):
        return None


# ----------------------------------------------------------- limite de login
class LimiteLogin:
    """Bloqueia por um tempo quem erra a senha muitas vezes (por IP + e-mail).

    Fica na memória do processo: reiniciar a API zera, e com vários processos cada um
    conta separado. Para a beta basta; antes de abrir ao público, mover para o banco ou Redis.
    """

    def __init__(self) -> None:
        self._falhas = defaultdict(deque)
        self._trava = Lock()

    def _limpar_velhas(self, chave: str, agora: float, janela: int) -> deque:
        fila = self._falhas[chave]
        while fila and agora - fila[0] > janela:
            fila.popleft()
        return fila

    def bloqueado(self, chave: str) -> bool:
        cfg = get_config()
        with self._trava:
            fila = self._limpar_velhas(chave, time.time(), cfg.login_janela_seg)
            return len(fila) >= cfg.login_max_falhas

    def registrar_falha(self, chave: str) -> None:
        with self._trava:
            self._falhas[chave].append(time.time())

    def limpar(self, chave: str) -> None:
        with self._trava:
            self._falhas.pop(chave, None)

    def resetar(self) -> None:
        with self._trava:
            self._falhas.clear()


limite_login = LimiteLogin()
