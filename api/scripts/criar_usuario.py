"""Cria um escritório (se não existir) e um usuário nele. Na beta não há cadastro pelo site.

Uso (dentro de api/):
  python -m scripts.criar_usuario --escritorio "Contabilidade Alfa" --nome "Maria" --email maria@alfa.com --papel gerente

A senha é pedida no terminal (não aparece na tela e não fica no histórico).
"""
import argparse
import getpass
import sys

import psycopg

from app.config import get_config
from app.security import hash_senha, validar_senha_nova

PAPEIS = ("gerente", "assistente", "estagiario")


def principal(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--escritorio", required=True, help="nome do escritório (cria se não existir)")
    p.add_argument("--nome", required=True)
    p.add_argument("--email", required=True)
    p.add_argument("--papel", choices=PAPEIS, default="assistente")
    args = p.parse_args(argv)

    email = args.email.strip().lower()
    senha = getpass.getpass("Senha: ")
    if senha != getpass.getpass("Repita a senha: "):
        print("As senhas não são iguais.", file=sys.stderr)
        return 1
    motivo = validar_senha_nova(senha, email)
    if motivo:
        print(motivo, file=sys.stderr)
        return 1

    with psycopg.connect(get_config().database_url) as conn:
        esc = conn.execute("SELECT id FROM escritorio WHERE nome = %s", (args.escritorio,)).fetchone()
        if esc is None:
            esc = conn.execute("INSERT INTO escritorio (nome) VALUES (%s) RETURNING id", (args.escritorio,)).fetchone()
            print(f"Escritório criado: {args.escritorio} (id {esc[0]})")
        try:
            conn.execute(
                "INSERT INTO usuario (escritorio_id, nome, email, senha_hash, papel) VALUES (%s, %s, %s, %s, %s)",
                (esc[0], args.nome, email, hash_senha(senha), args.papel),
            )
        except psycopg.errors.UniqueViolation:
            print("Já existe um usuário com esse e-mail.", file=sys.stderr)
            return 1
    print(f"Usuário criado: {email} ({args.papel}) em '{args.escritorio}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
