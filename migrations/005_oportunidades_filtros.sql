-- Migração 005: busca de oportunidades com filtros e paginação (usada pela API)
-- Roda depois da 001 a 004. Pode rodar mais de uma vez.
--
-- A fn_oportunidades (002) devolve só as N mais recentes. Filtrar DEPOIS do limite esconderia
-- resultados (um filtro por bairro veria só o bairro dentro das 200 primeiras). Esta função
-- aplica os filtros ANTES do limite e devolve também o total, para a paginação.
-- Continua escondendo o que o escritório marcou como "já é meu cliente" e a carteira dele.
--
--   SELECT * FROM fn_oportunidades_busca(:escritorio_id, 'abertura', 'padaria', 'Asa Sul', '2026-12-01', 50, 0);
-- Todos os filtros são opcionais (NULL = sem filtro).

BEGIN;

CREATE OR REPLACE FUNCTION fn_oportunidades_busca(
    p_escritorio  BIGINT,
    p_evento      TEXT DEFAULT NULL,    -- tipo do evento: 'abertura', 'filial', 'socio_entrou'
    p_busca       TEXT DEFAULT NULL,    -- texto livre: nome fantasia, razão social, CNPJ ou bairro
    p_bairro      TEXT DEFAULT NULL,    -- bairro exato, sem diferenciar maiúsculas
    p_desde       DATE DEFAULT NULL,    -- eventos a partir desta data
    p_limite      INT  DEFAULT 50,
    p_offset      INT  DEFAULT 0
)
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
    etapa              TEXT,
    total              BIGINT           -- quantas linhas batem com os filtros (antes do limite)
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
        COALESCE(f.etapa, 'novo'),
        count(*) OVER ()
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
        SELECT 1 FROM empresa_oculta_cliente o
        WHERE o.escritorio_id = p_escritorio AND o.cnpj = ev.cnpj
    )
    AND NOT EXISTS (
        SELECT 1 FROM cliente_escritorio c
        WHERE c.escritorio_id = p_escritorio AND c.cnpj = ev.cnpj
    )
    AND (p_evento IS NULL OR ev.tipo = p_evento)
    AND (p_desde  IS NULL OR ev.data_evento >= p_desde)
    AND (p_bairro IS NULL OR upper(e.bairro) = upper(p_bairro))
    -- strpos (e não ILIKE) para o texto digitado nunca virar curinga (% e _)
    AND (p_busca  IS NULL OR strpos(
            lower(concat_ws(' ', e.nome_fantasia, emp.razao_social, e.cnpj, e.bairro)),
            lower(p_busca)) > 0)
    ORDER BY ev.data_evento DESC, ev.id DESC
    LIMIT GREATEST(p_limite, 0) OFFSET GREATEST(p_offset, 0);
$$;

COMMIT;
