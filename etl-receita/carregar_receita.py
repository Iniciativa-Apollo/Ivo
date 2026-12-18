#!/usr/bin/env python3
"""
Carrega a base aberta de CNPJ da Receita (só o DF) nas tabelas da migração 001.

Lê direto dos .zip, em pedaços (não abre o arquivo inteiro na memória), e grava com COPY.
Cada arquivo é gravado numa transação só, junto com a linha de controle em carga_base:
se cair no meio, nada fica pela metade, e rodar de novo pula o que já foi concluído.

Comandos:
  contar    Conta linhas do DF, ativas e filiais de UM arquivo de Estabelecimentos (sem banco).
  carregar  Grava no banco (Estabelecimentos -> Empresas -> Socios).

Exemplos:
  python carregar_receita.py contar --zip dados-receita/2026-12/Estabelecimentos0.zip
  python carregar_receita.py carregar --competencia 2026-12 --partes 0 --tabelas estabelecimento
  python carregar_receita.py carregar --competencia 2026-12
  python carregar_receita.py carregar --competencia 2026-12 --so-ativas

A conexão vem da variável DATABASE_URL (arquivo .env). Use a string "direct" do Neon (sem -pooler).
"""
import argparse
import os
import sys
import time
import zipfile
from pathlib import Path

import pandas as pd
import psycopg

CHUNK = 200_000

# posições das colunas nos arquivos da Receita (sem cabeçalho, separador ;, latin-1)
ESTAB = {0: "cnpj_basico", 1: "cnpj_ordem", 2: "cnpj_dv", 3: "matriz_filial", 4: "nome_fantasia",
         5: "situacao", 10: "data_inicio", 11: "cnae_principal", 12: "cnae_secundarios",
         17: "bairro", 19: "uf", 20: "municipio", 21: "ddd1", 22: "tel1", 27: "email"}
EMPRESA = {0: "cnpj_basico", 1: "razao_social", 2: "natureza_juridica", 4: "capital_social", 5: "porte"}
SOCIO = {0: "cnpj_basico", 2: "nome_socio", 3: "cpf_mascarado", 4: "qualificacao",
         5: "data_entrada", 10: "faixa_etaria"}
PREFIXO = {"estabelecimento": "Estabelecimentos", "empresa": "Empresas", "socio": "Socios"}


def fmt(x):
    """1234567 -> 1.234.567"""
    return f"{x:,}".replace(",", ".")


def carregar_env():
    """Lê o arquivo .env (se existir) sem precisar de biblioteca extra."""
    p = Path(".env")
    if p.exists():
        for linha in p.read_text(encoding="utf-8").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                k, v = linha.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def ler_zip(caminho, colunas):
    """Gera DataFrames de até CHUNK linhas do primeiro CSV dentro do zip."""
    with zipfile.ZipFile(caminho) as z:
        interno = z.namelist()[0]
        with z.open(interno) as f:
            yield from pd.read_csv(
                f, sep=";", header=None, usecols=sorted(colunas), names=[colunas[i] for i in sorted(colunas)],
                dtype=str, keep_default_na=False, encoding="latin-1", chunksize=CHUNK,
            )


def datas(serie):
    ts = pd.to_datetime(serie, format="%Y%m%d", errors="coerce")  # '0', '00000000' ou inválida -> vazio
    return [None if pd.isna(x) else x.date() for x in ts]


def vazio(serie):
    return [v if v != "" else None for v in serie]


# ---------------------------------------------------------------- contar
def cmd_contar(args):
    lidas = df = ativas = filiais = 0
    t0 = time.time()
    for ch in ler_zip(args.zip, ESTAB):
        lidas += len(ch)
        d = ch[ch.uf == args.uf]
        df += len(d)
        ativas += int((d.situacao == "02").sum())
        filiais += int((d.matriz_filial == "2").sum())
    print(f"Arquivo: {args.zip}  ({time.time() - t0:.0f}s)")
    print(f"  linhas no arquivo:            {fmt(lidas)}")
    print(f"  linhas de {args.uf}:                  {fmt(df)}")
    print(f"  ativas (situacao = 02):       {fmt(ativas)}")
    print(f"  filiais (matriz_filial = 2):  {fmt(filiais)}")
    print(f"  estimativa dos 10 arquivos:   ~{fmt(df * 10)} estabelecimentos de {args.uf} (~{fmt(ativas * 10)} ativos)")


# ---------------------------------------------------------------- carregar
def iniciar_arquivo(cur, comp, nome):
    cur.execute(
        """INSERT INTO carga_base (competencia, arquivo, status, inicio, fim, linhas_lidas, linhas_gravadas)
           VALUES (%s, %s, 'em_andamento', now(), NULL, 0, 0)
           ON CONFLICT (competencia, arquivo)
           DO UPDATE SET status = 'em_andamento', inicio = now(), fim = NULL, linhas_lidas = 0, linhas_gravadas = 0""",
        (comp, nome))


def concluir_arquivo(cur, comp, nome, lidas, gravadas):
    cur.execute(
        """UPDATE carga_base SET status = 'concluida', fim = now(), linhas_lidas = %s, linhas_gravadas = %s
           WHERE competencia = %s AND arquivo = %s""", (lidas, gravadas, comp, nome))


def carga_estab(cur, zip_path, comp, uf, so_ativas):
    cur.execute("CREATE TEMP TABLE stg_estab (LIKE estabelecimento) ON COMMIT DROP")
    cols = ("cnpj, competencia, cnpj_basico, matriz_filial, nome_fantasia, situacao, data_inicio_atividade, "
            "cnae_principal, cnaes_secundarios, bairro, municipio, telefone, email")
    lidas = gravadas = 0
    for ch in ler_zip(zip_path, ESTAB):
        lidas += len(ch)
        d = ch[ch.uf == uf]
        if so_ativas:
            d = d[d.situacao == "02"]
        if d.empty:
            continue
        basico = d.cnpj_basico.str.zfill(8)
        cnpj = basico + d.cnpj_ordem.str.zfill(4) + d.cnpj_dv.str.zfill(2)
        tel = (d.ddd1 + d.tel1).where(d.tel1 != "", "")
        linhas = zip(cnpj, [comp] * len(d), basico, d.matriz_filial, vazio(d.nome_fantasia), d.situacao,
                     datas(d.data_inicio), vazio(d.cnae_principal), vazio(d.cnae_secundarios),
                     vazio(d.bairro), vazio(d.municipio), vazio(tel), vazio(d.email))
        with cur.copy(f"COPY stg_estab ({cols}) FROM STDIN") as cp:
            for r in linhas:
                cp.write_row(r)
        cur.execute(f"INSERT INTO estabelecimento ({cols}) SELECT {cols} FROM stg_estab ON CONFLICT DO NOTHING")
        gravadas += cur.rowcount
        cur.execute("TRUNCATE stg_estab")
    return lidas, gravadas


def carga_empresa(cur, zip_path, comp, basicos):
    cur.execute("CREATE TEMP TABLE stg_emp (LIKE empresa) ON COMMIT DROP")
    cols = "cnpj_basico, competencia, razao_social, natureza_juridica, porte, capital_social"
    lidas = gravadas = 0
    for ch in ler_zip(zip_path, EMPRESA):
        lidas += len(ch)
        d = ch[ch.cnpj_basico.str.zfill(8).isin(basicos)]
        if d.empty:
            continue
        capital = d.capital_social.str.replace(",", ".", regex=False)
        linhas = zip(d.cnpj_basico.str.zfill(8), [comp] * len(d), vazio(d.razao_social),
                     vazio(d.natureza_juridica), vazio(d.porte), vazio(capital))
        with cur.copy(f"COPY stg_emp ({cols}) FROM STDIN") as cp:
            for r in linhas:
                cp.write_row(r)
        cur.execute(f"INSERT INTO empresa ({cols}) SELECT {cols} FROM stg_emp ON CONFLICT DO NOTHING")
        gravadas += cur.rowcount
        cur.execute("TRUNCATE stg_emp")
    return lidas, gravadas


def carga_socio(cur, zip_path, comp, basicos):
    cur.execute("""CREATE TEMP TABLE stg_socio (cnpj_basico char(8), competencia char(7), nome_socio text,
                   qualificacao varchar(2), data_entrada date, faixa_etaria varchar(1),
                   cpf_cnpj_mascarado text) ON COMMIT DROP""")
    cols = "cnpj_basico, competencia, nome_socio, qualificacao, data_entrada, faixa_etaria, cpf_cnpj_mascarado"
    lidas = gravadas = 0
    for ch in ler_zip(zip_path, SOCIO):
        lidas += len(ch)
        d = ch[ch.cnpj_basico.str.zfill(8).isin(basicos)]
        if d.empty:
            continue
        linhas = zip(d.cnpj_basico.str.zfill(8), [comp] * len(d), vazio(d.nome_socio), vazio(d.qualificacao),
                     datas(d.data_entrada), vazio(d.faixa_etaria), vazio(d.cpf_mascarado))
        with cur.copy(f"COPY stg_socio ({cols}) FROM STDIN") as cp:
            for r in linhas:
                cp.write_row(r)
        cur.execute(f"INSERT INTO socio ({cols}) SELECT {cols} FROM stg_socio")
        gravadas += cur.rowcount
        cur.execute("TRUNCATE stg_socio")
    return lidas, gravadas


def achar_arquivos(pasta, tabela, partes):
    existentes = {p.name.lower(): p for p in pasta.glob("*.zip")}
    achados, faltando = [], []
    for parte in partes:
        nome = f"{PREFIXO[tabela]}{parte}.zip"
        (achados if nome.lower() in existentes else faltando).append(existentes.get(nome.lower(), nome))
    return achados, faltando


def cmd_carregar(args):
    carregar_env()
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("Faltou DATABASE_URL. Copie .env.example para .env e preencha com a string de conexão do Neon.")
    pasta = Path(args.pasta or Path("dados-receita") / args.competencia)
    partes = [p.strip() for p in args.partes.split(",")] if args.partes else [str(i) for i in range(10)]
    tabelas = [t.strip() for t in args.tabelas.split(",")]
    for t in tabelas:
        if t not in PREFIXO:
            sys.exit(f"Tabela desconhecida: {t}. Use: {', '.join(PREFIXO)}")

    plano = {}
    for t in ("estabelecimento", "empresa", "socio"):  # ordem importa: empresa e sócio dependem dos estabelecimentos
        if t in tabelas:
            achados, faltando = achar_arquivos(pasta, t, partes)
            if faltando:
                sys.exit(f"Faltam arquivos em {pasta}: {', '.join(map(str, faltando))}. Rode o baixar_receita.py.")
            plano[t] = achados

    conn = psycopg.connect(url, autocommit=True, client_encoding="UTF8")
    basicos = None
    for tabela, arquivos in plano.items():
        for zip_path in arquivos:
            nome = zip_path.name
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM carga_base WHERE competencia = %s AND arquivo = %s AND status = 'concluida'",
                            (args.competencia, nome))
                if cur.fetchone():
                    print(f"[pula] {nome}: já foi carregado nessa competência.")
                    continue
            if tabela != "estabelecimento" and basicos is None:
                with conn.cursor() as cur:
                    cur.execute("SELECT DISTINCT cnpj_basico FROM estabelecimento WHERE competencia = %s",
                                (args.competencia,))
                    basicos = {r[0].strip() for r in cur.fetchall()}
                if not basicos:
                    sys.exit("Não há estabelecimentos dessa competência no banco. Carregue 'estabelecimento' primeiro.")
                print(f"{fmt(len(basicos))} empresas do {args.uf} para filtrar Empresas e Socios.")
            t0 = time.time()
            print(f"[..] {nome}")
            try:
                with conn.transaction(), conn.cursor() as cur:
                    iniciar_arquivo(cur, args.competencia, nome)
                    if tabela == "estabelecimento":
                        lidas, grav = carga_estab(cur, zip_path, args.competencia, args.uf, args.so_ativas)
                    elif tabela == "empresa":
                        lidas, grav = carga_empresa(cur, zip_path, args.competencia, basicos)
                    else:
                        lidas, grav = carga_socio(cur, zip_path, args.competencia, basicos)
                    concluir_arquivo(cur, args.competencia, nome, lidas, grav)
            except Exception as erro:  # a transação já foi desfeita: nada ficou pela metade
                with conn.cursor() as cur:
                    cur.execute(
                        """INSERT INTO carga_base (competencia, arquivo, status, inicio, fim)
                           VALUES (%s, %s, 'erro', now(), now())
                           ON CONFLICT (competencia, arquivo) DO UPDATE SET status = 'erro', fim = now()""",
                        (args.competencia, nome))
                sys.exit(f"ERRO em {nome}: {erro}\nNada ficou pela metade. Corrija e rode o mesmo comando de novo.")
            print(f"[ok] {nome}: {fmt(lidas)} lidas, {fmt(grav)} gravadas ({time.time() - t0:.0f}s)")

    with conn.cursor() as cur:
        cur.execute("SELECT pg_size_pretty(pg_database_size(current_database()))")
        print("Tamanho do banco agora:", cur.fetchone()[0])
        cur.execute("""SELECT relname, pg_size_pretty(pg_total_relation_size(relid))
                       FROM pg_catalog.pg_statio_user_tables ORDER BY pg_total_relation_size(relid) DESC LIMIT 5""")
        for r in cur.fetchall():
            print(f"  {r[0]:24s} {r[1]}")
        cur.execute("SELECT count(*) FROM estabelecimento WHERE competencia = %s", (args.competencia,))
        print("count(*) de estabelecimento nessa competência:", cur.fetchone()[0])
    conn.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("contar", help="conta linhas de um arquivo de Estabelecimentos (sem banco)")
    c.add_argument("--zip", required=True)
    c.add_argument("--uf", default="DF")
    g = sub.add_parser("carregar", help="grava no banco")
    g.add_argument("--competencia", required=True, help="AAAA-MM, ex.: 2026-12")
    g.add_argument("--pasta", help="pasta dos zips (padrão: dados-receita/<competencia>)")
    g.add_argument("--partes", help="ex.: 0 ou 0,1,2 (padrão: as 10 partes)")
    g.add_argument("--tabelas", default="estabelecimento,empresa,socio")
    g.add_argument("--uf", default="DF")
    g.add_argument("--so-ativas", action="store_true", help="só estabelecimentos ativos (economiza espaço)")
    args = ap.parse_args()
    cmd_contar(args) if args.cmd == "contar" else cmd_carregar(args)


if __name__ == "__main__":
    main()
