-- Migração 003: simulador da reforma tributária (parâmetros + simulações salvas)
-- Vem do protótipo. Roda depois da 001 e da 002. Pode rodar mais de uma vez.
--
-- DECISÃO DO GRUPO (18/12/2026): o simulador entra na V1. Rodar esta (003) e depois a 004.
-- (O PDF do coworking colocava o simulador na V2; isto só vale porque o grupo decidiu antecipar.)
--
-- O QUE FICA NESTA MIGRAÇÃO: as tabelas de parâmetros (alíquotas, setores, transição, faixas do Simples)
-- e as simulações salvas por escritório.
-- A CONTA em si fica na 004 (fn_simular_reforma). Mudar uma alíquota é um UPDATE, não um deploy.
-- As alíquotas desta migração são as do protótipo (estimativa ilustrativa); a 004 cria a versão vigente
-- atualizada com a CBS de 2027 fixada pelo Senado. Um contador deve conferir antes de valer para cliente.

BEGIN;

-- 1) Versões da tabela de alíquotas (o protótipo mostra "3 simulações ficaram desatualizadas" quando muda)
CREATE TABLE IF NOT EXISTS reforma_versao (
    versao      TEXT PRIMARY KEY,                -- ex.: '2026.12'
    aliquota_cbs  NUMERIC(6,4) NOT NULL,
    aliquota_ibs  NUMERIC(6,4) NOT NULL,
    vigente     BOOLEAN     NOT NULL DEFAULT FALSE,
    criado_em   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- só uma versão pode ser a vigente
CREATE UNIQUE INDEX IF NOT EXISTS uq_reforma_versao_vigente
    ON reforma_versao ((TRUE)) WHERE vigente;

-- 2) Setores: presunção de lucro, ISS/ICMS local e redução de CBS/IBS
CREATE TABLE IF NOT EXISTS reforma_setor (
    setor            TEXT PRIMARY KEY,           -- 'servico', 'saude', ...
    nome             TEXT         NOT NULL,
    presuncao_irpj   NUMERIC(5,4) NOT NULL,      -- base de presunção usada no IRPJ
    presuncao_csll   NUMERIC(5,4) NOT NULL,      -- base de presunção usada na CSLL
    imposto_local    NUMERIC(5,4) NOT NULL,      -- ISS/ICMS que sai na transição
    reducao          NUMERIC(5,4) NOT NULL DEFAULT 0   -- redução de CBS e IBS (ex.: saúde 60%)
);

-- 3) Transição do IBS: quanto do IBS já vale em cada ano
CREATE TABLE IF NOT EXISTS reforma_transicao (
    ano          INT PRIMARY KEY,
    fator_ibs    NUMERIC(4,3) NOT NULL CHECK (fator_ibs BETWEEN 0 AND 1)
);

-- 4) Faixas do Simples Nacional (Anexo I = comércio, Anexo III = serviços)
CREATE TABLE IF NOT EXISTS simples_faixa (
    anexo       TEXT          NOT NULL CHECK (anexo IN ('I', 'III')),
    teto        NUMERIC(14,2) NOT NULL,          -- faturamento anual até este valor
    aliquota    NUMERIC(6,4)  NOT NULL,
    deducao     NUMERIC(14,2) NOT NULL,
    PRIMARY KEY (anexo, teto)
);

-- 5) Simulações salvas (por escritório; podem ou não estar ligadas a um lead/cliente)
CREATE TABLE IF NOT EXISTS simulacao_reforma (
    id              BIGSERIAL PRIMARY KEY,
    escritorio_id   BIGINT        NOT NULL REFERENCES escritorio (id) ON DELETE CASCADE,
    usuario_id      BIGINT        REFERENCES usuario (id) ON DELETE SET NULL,
    cnpj            CHAR(14),                    -- opcional: lead ou cliente
    empresa         TEXT          NOT NULL,
    regime          TEXT          NOT NULL CHECK (regime IN ('simples', 'presumido', 'hibrido')),
    setor           TEXT          NOT NULL REFERENCES reforma_setor (setor),
    faturamento     NUMERIC(14,2) NOT NULL CHECK (faturamento >= 0),
    insumos         NUMERIC(4,3)  NOT NULL DEFAULT 0 CHECK (insumos BETWEEN 0 AND 1),  -- % de insumos com crédito
    versao          TEXT          NOT NULL REFERENCES reforma_versao (versao),
    criado_em       TIMESTAMPTZ   NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_simulacao_escritorio ON simulacao_reforma (escritorio_id, criado_em DESC);

-- Simulações feitas com uma versão que não é mais a vigente ("desatualizadas")
CREATE OR REPLACE VIEW vw_simulacao_desatualizada AS
SELECT s.*
FROM simulacao_reforma s
WHERE s.versao <> (SELECT versao FROM reforma_versao WHERE vigente);

-- =====================================================================
-- Dados iniciais (valores do protótipo)
-- =====================================================================
INSERT INTO reforma_versao (versao, aliquota_cbs, aliquota_ibs, vigente) VALUES
    ('2026.11', 0.0880, 0.1770, FALSE),
    ('2026.12', 0.0880, 0.1810, TRUE)
ON CONFLICT (versao) DO NOTHING;

INSERT INTO reforma_setor (setor, nome, presuncao_irpj, presuncao_csll, imposto_local, reducao) VALUES
    ('servico',    'Serviços',                0.32, 0.32, 0.05, 0.0),
    ('saude',      'Saúde',                   0.32, 0.32, 0.03, 0.6),
    ('educacao',   'Educação',                0.32, 0.32, 0.03, 0.6),
    ('liberal',    'Profissão regulamentada', 0.32, 0.32, 0.05, 0.3),
    ('comercio',   'Comércio',                0.08, 0.12, 0.07, 0.0),
    ('construcao', 'Construção',              0.08, 0.12, 0.04, 0.0)
ON CONFLICT (setor) DO NOTHING;

INSERT INTO reforma_transicao (ano, fator_ibs) VALUES
    (2026, 0), (2027, 0), (2028, 0), (2029, 0.1),
    (2030, 0.2), (2031, 0.3), (2032, 0.4), (2033, 1)
ON CONFLICT (ano) DO NOTHING;

INSERT INTO simples_faixa (anexo, teto, aliquota, deducao) VALUES
    ('I',   180000, 0.0400,      0),
    ('I',   360000, 0.0730,   5940),
    ('I',   720000, 0.0950,  13860),
    ('I',  1800000, 0.1070,  22500),
    ('I',  3600000, 0.1430,  87300),
    ('I',  4800000, 0.1900, 378000),
    ('III', 180000, 0.0600,      0),
    ('III', 360000, 0.1120,   9360),
    ('III', 720000, 0.1350,  17640),
    ('III',1800000, 0.1600,  35640),
    ('III',3600000, 0.2100, 125640),
    ('III',4800000, 0.3300, 648000)
ON CONFLICT (anexo, teto) DO NOTHING;

COMMIT;
