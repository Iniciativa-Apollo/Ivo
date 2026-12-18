#!/usr/bin/env python3
"""
Baixa os arquivos abertos de CNPJ da Receita Federal (Estabelecimentos, Empresas e Socios).

Os arquivos ficam num compartilhamento público (Nextcloud/WebDAV) da Receita, com uma pasta por
mês (ex.: 2026-12/). O servidor é lento por conexão, então o script baixa cada arquivo em pedaços
de 4 MB com várias conexões ao mesmo tempo e RETOMA de onde parou se a internet cair
(é só rodar o mesmo comando de novo).

Exemplos:
  python baixar_receita.py --listar                         # mostra os meses e os arquivos
  python baixar_receita.py --arquivos Estabelecimentos0.zip # só a amostra (1 das 10 partes)
  python baixar_receita.py                                  # tudo do mês mais recente (~vários GB)
  python baixar_receita.py --competencia 2026-12 --conexoes 8

Variáveis opcionais: RFB_BASE (endereço) e RFB_TOKEN (token do compartilhamento).
"""
import argparse
import os
import re
import sys
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

BASE = os.environ.get("RFB_BASE", "https://arquivos.receitafederal.gov.br/public.php/webdav/")
TOKEN = os.environ.get("RFB_TOKEN", "YggdBLfdninEJX9")  # usuário do compartilhamento público; senha vazia
SEGMENTO = 4 * 1024 * 1024
PADRAO_ARQUIVO = re.compile(r"^(Estabelecimentos|Empresas|Socios)\d\.zip$", re.I)
PADRAO_MES = re.compile(r"^\d{4}-\d{2}$")
DAV = "{DAV:}"
MAX_CONEXOES = 16  # com muitas conexões o servidor pode bloquear o seu IP


def nova_sessao():
    s = requests.Session()
    s.auth = (TOKEN, "")
    return s


def propfind(url):
    """Lista o conteúdo de uma pasta: [(nome, tamanho_ou_None, é_pasta)]."""
    r = nova_sessao().request("PROPFIND", url, headers={"Depth": "1"}, timeout=60)
    r.raise_for_status()
    caminho_pedido = urlparse(url).path.rstrip("/")
    itens = []
    for resp in ET.fromstring(r.content).findall(DAV + "response"):
        href = unquote(resp.findtext(DAV + "href") or "")
        if href.rstrip("/") == caminho_pedido:
            continue  # a própria pasta aparece na lista
        nome = href.rstrip("/").split("/")[-1]
        tam = resp.find(f".//{DAV}getcontentlength")
        itens.append((nome, int(tam.text) if tam is not None and tam.text else None, href.endswith("/")))
    return itens


def mb(n):
    return f"{n / 1024 / 1024:,.0f} MB".replace(",", ".")


def baixar_arquivo(url, destino: Path, tamanho: int, conexoes: int):
    if destino.exists() and destino.stat().st_size == tamanho:
        print(f"[ok] {destino.name} já está baixado ({mb(tamanho)}).")
        return
    parte = destino.with_name(destino.name + ".part")
    estado = destino.with_name(destino.name + ".estado")
    if not parte.exists() or parte.stat().st_size != tamanho:
        with open(parte, "wb") as f:
            f.truncate(tamanho)
        estado.write_text("")
    feitos = {int(x) for x in estado.read_text().split()} if estado.exists() else set()

    n_seg = (tamanho + SEGMENTO - 1) // SEGMENTO
    pendentes = [i for i in range(n_seg) if i not in feitos]
    print(f"[..] {destino.name}: {mb(tamanho)} em {n_seg} pedaços ({len(feitos)} já prontos).")
    trava = threading.Lock()
    progresso = {"feitos": len(feitos), "ultimo_pct": -1}

    def baixa_segmento(i):
        ini = i * SEGMENTO
        fim = min(ini + SEGMENTO, tamanho) - 1
        for tentativa in range(6):
            try:
                r = nova_sessao().get(url, headers={"Range": f"bytes={ini}-{fim}"}, timeout=120)
                if r.status_code != 206:
                    raise RuntimeError(f"o servidor respondeu {r.status_code} (esperado 206 para Range)")
                if len(r.content) != fim - ini + 1:
                    raise RuntimeError("pedaço veio incompleto")
                with trava:
                    with open(parte, "r+b") as f:
                        f.seek(ini)
                        f.write(r.content)
                    with open(estado, "a") as e:
                        e.write(f"{i}\n")
                    progresso["feitos"] += 1
                    pct = progresso["feitos"] * 100 // n_seg
                    if pct // 5 != progresso["ultimo_pct"] // 5:
                        progresso["ultimo_pct"] = pct
                        print(f"     {destino.name}: {pct}%")
                return
            except Exception as erro:  # noqa: BLE001
                if tentativa == 5:
                    raise
                espera = 2 ** tentativa
                print(f"     pedaço {i}: {erro}. Tentando de novo em {espera}s...")
                time.sleep(espera)

    with ThreadPoolExecutor(max_workers=conexoes) as pool:
        futuros = [pool.submit(baixa_segmento, i) for i in pendentes]
        for fut in as_completed(futuros):
            fut.result()  # se algum pedaço falhar de vez, mostra o erro

    if parte.stat().st_size != tamanho:
        raise RuntimeError(f"{destino.name}: tamanho final diferente do esperado")
    parte.replace(destino)
    estado.unlink(missing_ok=True)
    print(f"[ok] {destino.name} baixado.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--competencia", help="mês no formato AAAA-MM (padrão: o mais recente)")
    ap.add_argument("--destino", default="dados-receita", help="pasta onde salvar (padrão: dados-receita)")
    ap.add_argument("--arquivos", help="lista separada por vírgula, ex.: Estabelecimentos0.zip,Empresas0.zip")
    ap.add_argument("--conexoes", type=int, default=8, help=f"conexões em paralelo (padrão 8, máximo {MAX_CONEXOES})")
    ap.add_argument("--listar", action="store_true", help="só lista os meses e arquivos, sem baixar")
    args = ap.parse_args()
    conexoes = max(1, min(args.conexoes, MAX_CONEXOES))

    meses = sorted(n for n, _, pasta in propfind(BASE) if pasta and PADRAO_MES.match(n))
    if not meses:
        sys.exit("Não encontrei nenhuma pasta de mês. O endereço da Receita pode ter mudado: veja dados.gov.br (CNPJ).")
    comp = args.competencia or meses[-1]
    if comp not in meses:
        sys.exit(f"Mês {comp} não existe. Disponíveis: {', '.join(meses[-6:])}")

    url_pasta = f"{BASE.rstrip('/')}/{comp}/"
    disponiveis = {n.lower(): (n, t) for n, t, pasta in propfind(url_pasta) if not pasta and PADRAO_ARQUIVO.match(n)}
    if args.listar:
        print("Meses (últimos 6):", ", ".join(meses[-6:]))
        print(f"Arquivos de {comp}:")
        for n, t in sorted(disponiveis.values()):
            print(f"  {n:28s} {mb(t) if t else '?'}")
        return

    if args.arquivos:
        pedidos = []
        for nome in (x.strip() for x in args.arquivos.split(",") if x.strip()):
            if nome.lower() not in disponiveis:
                sys.exit(f"Arquivo {nome} não existe em {comp}. Use --listar para ver os nomes.")
            pedidos.append(disponiveis[nome.lower()])
    else:
        pedidos = sorted(disponiveis.values())
    if not pedidos:
        sys.exit("Nenhum arquivo de Estabelecimentos/Empresas/Socios encontrado nessa pasta.")

    pasta_saida = Path(args.destino) / comp
    pasta_saida.mkdir(parents=True, exist_ok=True)
    total = sum(t or 0 for _, t in pedidos)
    print(f"Competência {comp}: {len(pedidos)} arquivo(s), {mb(total)} no total, {conexoes} conexões.")
    print(f"Salvando em: {pasta_saida.resolve()}")
    for nome, tam in pedidos:
        if not tam:
            sys.exit(f"Não consegui saber o tamanho de {nome}.")
        baixar_arquivo(url_pasta + nome, pasta_saida / nome, tam, conexoes)
    print("Pronto. Próximo passo: python carregar_receita.py contar --zip", pasta_saida / "Estabelecimentos0.zip")


if __name__ == "__main__":
    main()
