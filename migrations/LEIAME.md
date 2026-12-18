# Migrações do banco (Postgres / Neon)

Rodar **nesta ordem**, uma de cada vez, parando se der erro:

| Arquivo | O que faz |
|---|---|
| `001_base_receita.sql` | Tabelas da base da Receita (empresa, estabelecimento, socio), controle de carga e colunas da fonte em `evento_empresa` |
| `002_escritorio_funil_oportunidades.sql` | Escritório, usuário (login), funil, mensagens, rede de sócios e as funções `fn_oportunidades` e `fn_rede_socios` |
| `003_simulador_reforma.sql` | Tabelas de parâmetros do simulador da reforma tributária e simulações salvas |
| `004_simulador_funcao.sql` | A conta do simulador: `fn_simular_reforma` e `fn_simular_e_salvar`; cria a versão vigente das alíquotas |
| `005_oportunidades_filtros.sql` | `fn_oportunidades_busca`: oportunidades com filtros e paginação aplicados antes do limite (usada pela API) |

```
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/001_base_receita.sql
```

Todas podem rodar mais de uma vez. A 002 supõe que `evento_empresa` já existe com `id`, `cnpj`, `tipo`, `data_evento` e `porque`.

As alíquotas do simulador são **estimativas**: um contador deve conferir antes de valer para cliente.
