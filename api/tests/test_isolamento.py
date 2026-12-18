"""O teste que o cronograma pede: com 2 escritórios falsos, A não vê nada de B (e vice-versa),
em TODA rota que mexe em dados de escritório."""
import io
import csv

from tests.conftest import CNPJ_W, CNPJ_X, CNPJ_Y, CNPJ_Z


def cnpjs(resp):
    return {i["cnpj"] for i in resp.json()["itens"]}


# -------------------------------------------------------------- oportunidades
def test_carteira_de_a_so_some_para_a(client, ha, hb):
    a = cnpjs(client.get("/oportunidades", headers=ha))
    b = cnpjs(client.get("/oportunidades", headers=hb))
    assert CNPJ_Y not in a          # A já é cliente da Oficina: some para A
    assert {CNPJ_X, CNPJ_Z, CNPJ_W} <= a
    assert CNPJ_Y in b              # para B continua aparecendo
    assert {CNPJ_X, CNPJ_Z, CNPJ_W} <= b


def test_etapa_do_funil_e_de_cada_escritorio(client, ha, hb):
    etapa = lambda h: {i["cnpj"]: i["etapa"] for i in client.get("/oportunidades", headers=h).json()["itens"]}
    assert etapa(ha)[CNPJ_Z] == "conversa"   # A tem a Clínica em "conversa"
    assert etapa(hb)[CNPJ_Z] == "novo"       # B nunca mexeu nela


def test_ocultar_em_a_nao_esconde_em_b(client, ha, hb):
    assert client.post("/clientes-ocultos", json={"cnpj": CNPJ_X}, headers=ha).status_code == 201
    assert CNPJ_X not in cnpjs(client.get("/oportunidades", headers=ha))
    assert CNPJ_X in cnpjs(client.get("/oportunidades", headers=hb))


def test_b_nao_desfaz_o_que_a_escondeu(client, ha, hb):
    client.post("/clientes-ocultos", json={"cnpj": CNPJ_X}, headers=ha)
    assert client.delete(f"/clientes-ocultos/{CNPJ_X}", headers=hb).status_code == 204  # não dá erro...
    assert CNPJ_X not in cnpjs(client.get("/oportunidades", headers=ha))                  # ...mas não mexeu em A
    assert client.delete(f"/clientes-ocultos/{CNPJ_X}", headers=ha).status_code == 204
    assert CNPJ_X in cnpjs(client.get("/oportunidades", headers=ha))


def test_lista_de_ocultos_e_so_do_proprio_escritorio(client, ha, hb):
    client.post("/clientes-ocultos", json={"cnpj": CNPJ_X}, headers=ha)
    assert [i["cnpj"] for i in client.get("/clientes-ocultos", headers=ha).json()] == [CNPJ_X]
    assert client.get("/clientes-ocultos", headers=hb).json() == []


def test_ocultar_duas_vezes_nao_da_erro(client, ha):
    assert client.post("/clientes-ocultos", json={"cnpj": CNPJ_X}, headers=ha).status_code == 201
    assert client.post("/clientes-ocultos", json={"cnpj": CNPJ_X}, headers=ha).status_code == 201


def test_cliente_nao_consegue_escolher_o_escritorio(client, ha, hb, dados):
    # no corpo: recusado
    r = client.post("/clientes-ocultos", json={"cnpj": CNPJ_X, "escritorio_id": dados["A"]}, headers=hb)
    assert r.status_code == 422
    # na URL: ignorado, B continua vendo só o que é dele
    r = client.get(f"/oportunidades?escritorio_id={dados['A']}", headers=hb)
    assert CNPJ_Y in cnpjs(r)  # a carteira de A não vazou para a visão de B
    # no simulador: recusado
    r = client.post("/simulador", headers=hb, json={"regime": "simples", "setor": "servico", "faturamento": 100000,
                                                    "insumos": 0.2, "escritorio_id": dados["A"]})
    assert r.status_code == 422


def test_csv_respeita_o_escritorio(client, ha, hb):
    def linhas(h):
        r = client.get("/oportunidades/export.csv", headers=h)
        assert r.status_code == 200
        return r.content.decode("utf-8-sig")
    a, b = linhas(ha), linhas(hb)
    assert CNPJ_Y not in a and CNPJ_Y in b


# -------------------------------------------------------------- simulador
CORPO_SIM = {"regime": "presumido", "setor": "servico", "faturamento": 600000, "insumos": 0.3}


def test_simulacao_salva_e_privada(client, ha, hb):
    r = client.post("/simulador", headers=ha, json={**CORPO_SIM, "salvar": True, "empresa": "Cliente da A"})
    assert r.status_code == 200, r.text
    assert [s["empresa"] for s in client.get("/simulacoes", headers=ha).json()] == ["Cliente da A"]
    assert client.get("/simulacoes", headers=hb).json() == []


def test_simulacao_sem_salvar_nao_grava(client, ha):
    assert client.post("/simulador", headers=ha, json=CORPO_SIM).status_code == 200
    assert client.get("/simulacoes", headers=ha).json() == []


def test_simulador_rejeita_entrada_ruim(client, ha):
    assert client.post("/simulador", headers=ha, json={**CORPO_SIM, "setor": "inexistente"}).status_code == 422
    assert client.post("/simulador", headers=ha, json={**CORPO_SIM, "faturamento": -5}).status_code == 422
    assert client.post("/simulador", headers=ha, json={**CORPO_SIM, "regime": "mei"}).status_code == 422
    assert client.post("/simulador", headers=ha, json={**CORPO_SIM, "salvar": True}).status_code == 422  # sem nome


# -------------------------------------------------------------- tudo exige login
ROTAS_PROTEGIDAS = [
    ("get", "/oportunidades"),
    ("get", "/oportunidades/export.csv"),
    ("get", "/clientes-ocultos"),
    ("post", "/clientes-ocultos"),
    ("delete", f"/clientes-ocultos/{CNPJ_X}"),
    ("get", "/simulacoes"),
    ("get", "/simulador/opcoes"),
    ("post", "/simulador"),
    ("get", "/auth/me"),
    ("post", "/auth/senha"),
]


def test_nenhuma_rota_funciona_sem_login(client):
    for metodo, rota in ROTAS_PROTEGIDAS:
        r = getattr(client, metodo)(rota)
        assert r.status_code == 401, f"{metodo.upper()} {rota} respondeu {r.status_code} sem login"
        assert r.headers.get("www-authenticate") == "Bearer"


def test_so_a_saude_e_publica(client):
    assert client.get("/saude").json() == {"ok": True}


# -------------------------------------------------------------- filtros e CSV
def test_filtros(client, ha):
    r = client.get("/oportunidades?evento=filial", headers=ha)
    assert cnpjs(r) == {CNPJ_Z}
    r = client.get("/oportunidades?bairro=asa sul", headers=ha)
    assert cnpjs(r) == {CNPJ_X, CNPJ_W}
    r = client.get("/oportunidades?desde=2026-12-15", headers=ha)
    assert cnpjs(r) == {CNPJ_W}
    r = client.get("/oportunidades?q=padaria", headers=ha)
    assert cnpjs(r) == {CNPJ_X}


def test_busca_com_porcentagem_e_texto_literal(client, ha):
    # "%" e "_" digitados não podem virar curinga e trazer tudo
    assert client.get("/oportunidades?q=%25", headers=ha).json()["total"] == 0
    assert client.get("/oportunidades?q=_", headers=ha).json()["total"] == 0


def test_filtro_roda_antes_do_limite_e_total_conta_tudo(client, ha):
    r = client.get("/oportunidades?limite=1", headers=ha).json()
    assert r["total"] == 3 and len(r["itens"]) == 1          # A vê 3 (a Oficina é cliente dela)
    r2 = client.get("/oportunidades?limite=1&pagina=3", headers=ha).json()
    assert len(r2["itens"]) == 1 and r2["itens"][0]["cnpj"] != r["itens"][0]["cnpj"]
    # filtro por bairro com limite 1: ainda acha, mesmo a empresa não sendo a primeira da lista geral
    assert client.get("/oportunidades?q=clinica&limite=1", headers=ha).json()["total"] == 1


def test_formato_json_combinado(client, ha):
    item = next(i for i in client.get("/oportunidades", headers=ha).json()["itens"] if i["cnpj"] == CNPJ_X)
    for chave in ("cnpj", "nome", "razao_social", "evento", "data_evento", "porque", "fonte", "telefone", "bairro", "cnae"):
        assert chave in item
    assert set(item["fonte"]) == {"origem", "competencia", "campo", "valor"}
    assert item["fonte"]["competencia"] == "2026-12" and item["nome"] == "Padaria Xis"


def test_csv_formato_excel_e_sem_formula(client, ha):
    r = client.get("/oportunidades/export.csv?evento=socio_entrou", headers=ha)
    assert r.content.startswith(b"\xef\xbb\xbf")                      # BOM UTF-8
    linhas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert linhas[0][:3] == ["CNPJ", "Nome", "Razão social"] and len(linhas) == 2
    assert linhas[1][2].startswith("'=")                              # "=CMD..." vira texto, não fórmula
    assert "attachment" in r.headers["content-disposition"]


# -------------------------------------------------------------- CNPJ
def test_cnpj_com_pontuacao_e_alfanumerico(client, ha):
    assert client.post("/clientes-ocultos", json={"cnpj": "11.111.111/0001-11"}, headers=ha).json()["cnpj"] == CNPJ_X
    assert client.post("/clientes-ocultos", json={"cnpj": "ab123cde000144"}, headers=ha).json()["cnpj"] == CNPJ_W
    assert CNPJ_W not in cnpjs(client.get("/oportunidades", headers=ha))


def test_cnpj_invalido(client, ha):
    for ruim in ("123", "1" * 15, "1111111100011!", "' OR 1=1 --", ""):
        assert client.post("/clientes-ocultos", json={"cnpj": ruim}, headers=ha).status_code == 422
    assert client.delete("/clientes-ocultos/abc", headers=ha).status_code == 422
