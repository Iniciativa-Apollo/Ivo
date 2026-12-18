# API do Ivo (Python / FastAPI)

Login por escritório e as rotas da V1: oportunidades, "já é meu cliente", simulador da reforma.
**Rascunho para o Ícaro revisar**: ele é o dono da API. Se ele usa Flask ou Django, a parte
que vale aproveitar é o SQL, as regras de isolamento (`app/deps.py`) e os testes.

## Rodar

```bash
cd api
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # preencha DATABASE_URL e SECRET_KEY (o arquivo explica como gerar)
python -m scripts.criar_usuario --escritorio "Nome do escritório" --nome "Fulano" --email fulano@x.com --papel gerente
uvicorn app.main:app --reload
```

Documentação interativa: http://127.0.0.1:8000/docs (botão "Authorize" aceita o token do `/auth/login`).
Antes: rodar as migrações `migrations/001` a `005` no banco.

## Rotas

| Rota | O que faz |
|---|---|
| `POST /auth/login` | e-mail + senha, devolve o token (vale 8 h) |
| `GET /auth/me` · `POST /auth/senha` | quem sou eu · trocar a própria senha |
| `GET /oportunidades` | lista, formato JSON combinado. Filtros: `evento`, `q`, `bairro`, `desde`, `limite`, `pagina` |
| `GET /oportunidades/export.csv` | mesmos filtros; `;`, UTF-8 com BOM |
| `POST /clientes-ocultos` `{cnpj}` · `DELETE /clientes-ocultos/{cnpj}` · `GET /clientes-ocultos` | botão "já é meu cliente" e o desfazer |
| `GET /simulador/opcoes` · `POST /simulador` · `GET /simulacoes` | simulador da reforma (estimativa) |
| `GET /saude` | única rota sem login |

## Regras de segurança (e onde estão)

- **O escritório vem só do usuário logado** (`app/deps.py`, lido do banco a cada requisição). Nenhuma rota aceita `escritorio_id` do cliente; no corpo é erro 422, na URL é ignorado.
- Senha: argon2id (`app/security.py`). Mensagem de erro igual para e-mail inexistente, senha errada e usuário inativo; bloqueio após 5 erros em 15 min (em memória, ver aviso no código).
- Token: HS256 com `SECRET_KEY` (mínimo 32 caracteres; a API não sobe sem). Usuário desativado perde o acesso na hora.
- Todo SQL é parametrizado. CSV neutraliza células que começam com `= + - @`.
- Nada de segredo no GitHub: `.env` está no `.gitignore`.

## Testes

Precisam de um banco **de teste** com as migrações aplicadas (os testes apagam os dados dele).
No Neon, crie um *branch* só para isso.

```bash
pip install -r requirements-dev.txt
TEST_DATABASE_URL="postgresql://..." pytest
```

Cobrem: 2 escritórios (A não vê nem altera nada de B em cada rota), toda rota exige login, token
expirado/forjado/`alg=none`, bloqueio de tentativas, filtros, CSV, CNPJ alfanumérico.

## Fora do escopo desta versão

Funil/kanban, mensagens de WhatsApp, rede de sócios (as tabelas e `fn_rede_socios` já existem no banco),
cadastro pelo site, recuperação de senha por e-mail.
