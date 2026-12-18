-- Migração 002: escritório/login, funil, mensagens, rede de sócios e consulta de Oportunidades
-- Baseada no protótipo (prototipoivo.netlify.app). Roda depois da 001_base_receita.sql.
-- Pode rodar mais de uma vez (IF NOT EXISTS).
--
-- SUPOSIÇÃO: evento_empresa já existe com as colunas
--   id, cnpj (14 dígitos), tipo ('abertura' | 'filial' | 'socio_entrou'), data_evento, porque
-- Se o nome de alguma for diferente no seu banco, ajuste a função fn_oportunidades (seção 7).
--
-- Regra de ouro: tudo que é do escritório leva escritorio_id.
-- Dados da Receita (estabelecimento, empresa, socio, evento_empresa) são comuns a todos.

BEGIN;

-- =====================================================================
-- 1) Escritório e usuários (login)
-- =====================================================================
CREATE TABLE IF NOT EXISTS escritorio (
    id              BIGSERIAL PRIMARY KEY,
    nome            TEXT        NOT NULL,
    cor             TEXT        NOT NULL DEFAULT '#1D56E8',   -- marca no relatório
    latitude        NUMERIC(9,6),                              -- para "a X km do escritório"
    longitude       NUMERIC(9,6),
    followup_dias   INT[]       NOT NULL DEFAULT '{1,3,7}',    -- sequência de follow-up
    score_quente    INT         NOT NULL DEFAULT 80,
    score_morno     INT         NOT NULL DEFAULT 50,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS usuario (
    id              BIGSERIAL PRIMARY KEY,
    escritorio_id   BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    nome            TEXT        NOT NULL,
    email           TEXT        NOT NULL,
    senha_hash      TEXT        NOT NULL,                      -- bcrypt ou argon2, NUNCA senha em texto
    papel           TEXT        NOT NULL DEFAULT 'assistente'
                    CHECK (papel IN ('gerente', 'assistente', 'estagiario')),
    ativo           BOOLEAN     NOT NULL DEFAULT TRUE,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_usuario_email ON usuario (lower(email));
CREATE INDEX IF NOT EXISTS idx_usuario_escritorio ON usuario (escritorio_id);

-- Modelos de mensagem do WhatsApp (um por tipo de evento; o escritório pode editar)
CREATE TABLE IF NOT EXISTS modelo_mensagem (
    escritorio_id   BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    tipo_evento     TEXT        NOT NULL,                      -- 'abertura' | 'filial' | 'socio_entrou' | 'rede'
    texto           TEXT        NOT NULL,                      -- placeholders: {empresa} {usuario} {escritorio} {socio} {cliente}
    atualizado_em   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (escritorio_id, tipo_evento)
);

-- =====================================================================
-- 2) "Já é meu cliente": agora com chave estrangeira para o escritório
-- =====================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_oculta_escritorio') THEN
        ALTER TABLE empresa_oculta_cliente
            ADD CONSTRAINT fk_oculta_escritorio
            FOREIGN KEY (escritorio_id) REFERENCES escritorio (id) ON DELETE CASCADE;
    END IF;
END $$;

-- =====================================================================
-- 3) Carteira mínima (só o necessário para a Rede de sócios; honorários ficam na V2)
-- =====================================================================
CREATE TABLE IF NOT EXISTS cliente_escritorio (
    id              BIGSERIAL PRIMARY KEY,
    escritorio_id   BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    cnpj            CHAR(14)    NOT NULL,
    nome            TEXT        NOT NULL,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (escritorio_id, cnpj)
);

-- =====================================================================
-- 4) Funil: onde cada lead está, para cada escritório
-- =====================================================================
CREATE TABLE IF NOT EXISTS lead_funil (
    escritorio_id        BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    cnpj                 CHAR(14)    NOT NULL,
    etapa                TEXT        NOT NULL DEFAULT 'novo'
                         CHECK (etapa IN ('novo', 'contatado', 'conversa', 'reuniao', 'fechado', 'perdido')),
    responsavel_id       BIGINT      REFERENCES usuario (id) ON DELETE SET NULL,
    ultimo_contato       TIMESTAMPTZ,
    followups_enviados   INT         NOT NULL DEFAULT 0,
    motivo_perda         TEXT,
    valor_fechado        NUMERIC(12,2),
    notas                TEXT,
    tags                 TEXT[]      NOT NULL DEFAULT '{}',
    criado_em            TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (escritorio_id, cnpj)
);

CREATE INDEX IF NOT EXISTS idx_funil_etapa ON lead_funil (escritorio_id, etapa);

-- Linha do tempo de cada lead ("Pedro enviou a primeira mensagem", "Lead respondeu"...)
CREATE TABLE IF NOT EXISTS lead_historico (
    id              BIGSERIAL PRIMARY KEY,
    escritorio_id   BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    cnpj            CHAR(14)    NOT NULL,
    usuario_id      BIGINT      REFERENCES usuario (id) ON DELETE SET NULL,
    texto           TEXT        NOT NULL,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_historico_lead ON lead_historico (escritorio_id, cnpj, criado_em DESC);

-- =====================================================================
-- 5) Mensagens de WhatsApp e relatório enviado por link
-- =====================================================================
CREATE TABLE IF NOT EXISTS mensagem_whatsapp (
    id              BIGSERIAL PRIMARY KEY,
    escritorio_id   BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    cnpj            CHAR(14)    NOT NULL,
    usuario_id      BIGINT      REFERENCES usuario (id) ON DELETE SET NULL,
    evento_id       BIGINT,                                    -- evento que originou a abordagem
    tipo            TEXT        NOT NULL DEFAULT 'primeira'
                    CHECK (tipo IN ('primeira', 'followup', 'manual')),
    texto           TEXT        NOT NULL,
    enviada_em      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_msg_lead ON mensagem_whatsapp (escritorio_id, cnpj, enviada_em DESC);

CREATE TABLE IF NOT EXISTS relatorio_lead (
    id              BIGSERIAL PRIMARY KEY,
    escritorio_id   BIGINT      NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    cnpj            CHAR(14)    NOT NULL,
    token           TEXT        NOT NULL UNIQUE,               -- vai na URL pública do relatório
    aberturas       INT         NOT NULL DEFAULT 0,            -- "abriu o relatório 3 vezes" = hora de ligar
    ultima_abertura TIMESTAMPTZ,
    criado_em       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- =====================================================================
-- 6) Dados da Receita que a tela usa (complementos da 001)
-- =====================================================================
-- O CPF do sócio vem mascarado na base (ex.: ***123456**). Guardar como vem.
ALTER TABLE socio ADD COLUMN IF NOT EXISTS cpf_cnpj_mascarado TEXT;

CREATE INDEX IF NOT EXISTS idx_socio_nome        ON socio (nome_socio, cpf_cnpj_mascarado);
CREATE INDEX IF NOT EXISTS idx_evento_data       ON evento_empresa (data_evento DESC);
CREATE INDEX IF NOT EXISTS idx_evento_cnpj       ON evento_empresa (cnpj);

-- =====================================================================
-- 7) Tela de Oportunidades
--    Uso: SELECT * FROM fn_oportunidades(:escritorio_id);
--    Esconde o que o escritório marcou como "já é meu cliente" e traz a etapa do funil.
--    A fonte do lead sai pronta para o card (origem, competência, campo, valor).
-- =====================================================================
CREATE OR REPLACE FUNCTION fn_oportunidades(p_escritorio BIGINT, p_limite INT DEFAULT 200)
RETURNS TABLE (
    evento_id          BIGINT,
    cnpj               CHAR(14),
    nome               TEXT,
    razao_social       TEXT,
    evento             TEXT,
    data_evento        DATE,
    porque             TEXT,
    fonte_origem       TEXT,
    fonte_competencia  CHAR(7),
    fonte_campo        TEXT,
    fonte_valor        TEXT,
    telefone           TEXT,
    bairro             TEXT,
    cnae               VARCHAR(7),
    etapa              TEXT
)
LANGUAGE sql STABLE AS $$
    SELECT
        ev.id,
        e.cnpj,
        COALESCE(NULLIF(e.nome_fantasia, ''), emp.razao_social),
        emp.razao_social,
        ev.tipo,
        ev.data_evento,
        ev.porque,
        COALESCE(ev.fonte, 'Receita Federal'),
        ev.competencia,
        ev.campo,
        ev.valor_novo,
        e.telefone,
        e.bairro,
        e.cnae_principal,
        COALESCE(f.etapa, 'novo')
    FROM evento_empresa ev
    JOIN estabelecimento e
           ON e.cnpj = ev.cnpj
          AND e.competencia = ev.competencia
    LEFT JOIN empresa emp
           ON emp.cnpj_basico = e.cnpj_basico
          AND emp.competencia = e.competencia
    LEFT JOIN lead_funil f
           ON f.escritorio_id = p_escritorio
          AND f.cnpj = e.cnpj
    WHERE NOT EXISTS (
        SELECT 1
        FROM empresa_oculta_cliente o
        WHERE o.escritorio_id = p_escritorio
          AND o.cnpj = ev.cnpj
    )
    AND NOT EXISTS (
        SELECT 1
        FROM cliente_escritorio c
        WHERE c.escritorio_id = p_escritorio
          AND c.cnpj = ev.cnpj
    )
    ORDER BY ev.data_evento DESC, ev.id DESC
    LIMIT p_limite;
$$;

-- =====================================================================
-- 8) Rede de sócios: sócio de um cliente do escritório que abriu empresa nova
--    (cruza nome + CPF mascarado para reduzir homônimos)
--    Uso: SELECT * FROM fn_rede_socios(:escritorio_id);
-- =====================================================================
CREATE OR REPLACE FUNCTION fn_rede_socios(p_escritorio BIGINT, p_dias INT DEFAULT 60)
RETURNS TABLE (
    cnpj_novo       CHAR(14),
    empresa_nova    TEXT,
    data_abertura   DATE,
    socio           TEXT,
    cliente_cnpj    CHAR(14),
    cliente_nome    TEXT
)
LANGUAGE sql STABLE AS $$
    WITH comp AS (
        SELECT max(competencia) AS c FROM carga_base WHERE status = 'concluida'
    )
    SELECT
        en.cnpj,
        COALESCE(NULLIF(en.nome_fantasia, ''), emp.razao_social),
        en.data_inicio_atividade,
        sn.nome_socio,
        c.cnpj,
        c.nome
    FROM comp
    JOIN cliente_escritorio c
           ON c.escritorio_id = p_escritorio
    JOIN socio sc
           ON sc.cnpj_basico = left(c.cnpj, 8)
          AND sc.competencia = comp.c
    JOIN socio sn
           ON sn.competencia = comp.c
          AND sn.nome_socio = sc.nome_socio
          AND sn.cpf_cnpj_mascarado IS NOT DISTINCT FROM sc.cpf_cnpj_mascarado
          AND sn.cnpj_basico <> sc.cnpj_basico
    JOIN estabelecimento en
           ON en.cnpj_basico = sn.cnpj_basico
          AND en.competencia = comp.c
          AND en.matriz_filial = '1'
          AND en.data_inicio_atividade >= current_date - p_dias
    LEFT JOIN empresa emp
           ON emp.cnpj_basico = en.cnpj_basico
          AND emp.competencia = comp.c
    WHERE NOT EXISTS (
        SELECT 1 FROM empresa_oculta_cliente o
        WHERE o.escritorio_id = p_escritorio AND o.cnpj = en.cnpj
    )
    ORDER BY en.data_inicio_atividade DESC;
$$;

COMMIT;
