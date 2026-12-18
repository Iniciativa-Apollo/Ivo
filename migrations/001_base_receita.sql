-- Migração 001: tabelas definitivas da base da Receita (DF) + fonte dos eventos
-- Branch sugerida: beta/coworking-18-12
-- Pode rodar mais de uma vez (IF NOT EXISTS).
-- Ajuste os tipos se o seu esquema atual já tiver algo diferente.

BEGIN;

-- 1) Controle de carga: o que já foi carregado (permite recomeçar da parte que faltou)
CREATE TABLE IF NOT EXISTS carga_base (
    id               BIGSERIAL PRIMARY KEY,
    competencia      CHAR(7)      NOT NULL,          -- ex.: '2026-12'
    arquivo          TEXT         NOT NULL,          -- ex.: 'Estabelecimentos3.csv'
    linhas_lidas     BIGINT       NOT NULL DEFAULT 0,
    linhas_gravadas  BIGINT       NOT NULL DEFAULT 0,
    inicio           TIMESTAMPTZ  NOT NULL DEFAULT now(),
    fim              TIMESTAMPTZ,
    status           TEXT         NOT NULL DEFAULT 'em_andamento'
                     CHECK (status IN ('em_andamento', 'concluida', 'erro')),
    UNIQUE (competencia, arquivo)
);

-- 2) Empresa (só o que as telas usam)
CREATE TABLE IF NOT EXISTS empresa (
    cnpj_basico        CHAR(8)       NOT NULL,
    competencia        CHAR(7)       NOT NULL,
    razao_social       TEXT,
    natureza_juridica  VARCHAR(4),
    porte              VARCHAR(2),
    capital_social     NUMERIC(18,2),
    PRIMARY KEY (cnpj_basico, competencia)
);

-- 3) Estabelecimento
CREATE TABLE IF NOT EXISTS estabelecimento (
    cnpj                   CHAR(14)     NOT NULL,
    competencia            CHAR(7)      NOT NULL,
    cnpj_basico            CHAR(8)      NOT NULL,
    matriz_filial          CHAR(1)      NOT NULL,     -- 1 = matriz, 2 = filial
    nome_fantasia          TEXT,
    situacao               CHAR(2),                   -- '02' = ativa
    data_inicio_atividade  DATE,
    cnae_principal         VARCHAR(7),
    cnaes_secundarios      TEXT,
    bairro                 TEXT,
    municipio              TEXT,
    telefone               TEXT,
    email                  TEXT,
    PRIMARY KEY (cnpj, competencia)
);

CREATE INDEX IF NOT EXISTS idx_estab_cnpj_basico   ON estabelecimento (cnpj_basico);
CREATE INDEX IF NOT EXISTS idx_estab_cnae_principal ON estabelecimento (cnae_principal);
CREATE INDEX IF NOT EXISTS idx_estab_data_inicio    ON estabelecimento (data_inicio_atividade);

-- 4) Sócio (CPF mascarado: guardar como vem da base)
CREATE TABLE IF NOT EXISTS socio (
    id            BIGSERIAL PRIMARY KEY,
    cnpj_basico   CHAR(8)      NOT NULL,
    competencia   CHAR(7)      NOT NULL,
    nome_socio    TEXT,
    qualificacao  VARCHAR(2),
    data_entrada  DATE,
    faixa_etaria  VARCHAR(1)
);

CREATE INDEX IF NOT EXISTS idx_socio_cnpj_basico  ON socio (cnpj_basico);
CREATE INDEX IF NOT EXISTS idx_socio_data_entrada ON socio (data_entrada);

-- 5) Eventos (oportunidades) e a fonte de cada um.
-- Se o banco é novo (ex.: projeto Ivo no Neon), a tabela ainda não existe: cria com as colunas
-- que a 002 espera. Se já existe (banco do Ícaro), não mexe nas colunas atuais, só acrescenta as de fonte.
CREATE TABLE IF NOT EXISTS evento_empresa (
    id           BIGSERIAL PRIMARY KEY,
    cnpj         CHAR(14),
    tipo         TEXT,          -- 'abertura' | 'filial' | 'socio_entrou'
    data_evento  DATE,
    porque       TEXT
);
ALTER TABLE evento_empresa ADD COLUMN IF NOT EXISTS fonte          TEXT;         -- ex.: 'Receita Federal'
ALTER TABLE evento_empresa ADD COLUMN IF NOT EXISTS competencia    CHAR(7);
ALTER TABLE evento_empresa ADD COLUMN IF NOT EXISTS campo          TEXT;         -- ex.: 'data_inicio_atividade'
ALTER TABLE evento_empresa ADD COLUMN IF NOT EXISTS valor_anterior TEXT;
ALTER TABLE evento_empresa ADD COLUMN IF NOT EXISTS valor_novo     TEXT;
ALTER TABLE evento_empresa ADD COLUMN IF NOT EXISTS detectado_em   TIMESTAMPTZ NOT NULL DEFAULT now();

-- 6) "Já é meu cliente": confirmar colunas e chave única
CREATE TABLE IF NOT EXISTS empresa_oculta_cliente (
    escritorio_id  BIGINT       NOT NULL,
    cnpj           CHAR(14)     NOT NULL,
    criado_em      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

ALTER TABLE empresa_oculta_cliente ADD COLUMN IF NOT EXISTS criado_em TIMESTAMPTZ NOT NULL DEFAULT now();

CREATE UNIQUE INDEX IF NOT EXISTS uq_oculta_escritorio_cnpj
    ON empresa_oculta_cliente (escritorio_id, cnpj);

COMMIT;
