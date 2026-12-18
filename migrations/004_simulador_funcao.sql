-- Migração 004: a CONTA do simulador da reforma dentro do banco (V1)
-- Roda depois da 001, 002 e 003. Pode rodar mais de uma vez.
--
-- Porta, com a mesma lógica, a função simular() do protótipo (ivo-prototipo, index.html).
-- A API chama uma função SQL e recebe um JSON pronto, no mesmo formato que o protótipo usa:
--   SELECT fn_simular_reforma('presumido', 'saude', 1200000, 0.2);
--   SELECT fn_simular_e_salvar(:escritorio_id, :usuario_id, :cnpj, :empresa, :regime, :setor, :faturamento, :insumos);
-- Faturamento e insumos são NUMERIC: passe-os como texto ('1200000', '0.2') ou com ::numeric.
-- (Um double do driver, sem conversão, dá "function does not exist".)
--
-- ESTIMATIVA ILUSTRATIVA, como no protótipo. Não é o motor oficial da Receita (ver README do chat):
-- os números vêm das tabelas da 003 e dos parâmetros abaixo. Mudar uma alíquota é um UPDATE.
-- Um contador deve conferir antes de qualquer número ir para um cliente de verdade.

BEGIN;

-- Constantes que estavam soltas no código do protótipo
CREATE TABLE IF NOT EXISTS reforma_param (
    chave      TEXT          PRIMARY KEY,
    valor      NUMERIC(14,6) NOT NULL,
    descricao  TEXT          NOT NULL
);

INSERT INTO reforma_param (chave, valor, descricao) VALUES
    ('aliq_irpj',              0.15,    'IRPJ sobre a base presumida (sem adicional)'),
    ('aliq_csll',              0.09,    'CSLL sobre a base presumida'),
    ('pis_cofins_presumido',   0.0365,  'PIS/COFINS do Lucro Presumido, usado só em 2026'),
    ('teto_simples',           4800000, 'Faturamento anual máximo do Simples Nacional'),
    ('piso_das',               0.04,    'Alíquota efetiva mínima do DAS'),
    ('hibrido_credito_base',   0.15,    'Parcela do DAS que já gera crédito no Simples híbrido'),
    ('hibrido_saida_comercio', 0.45,    'Parcela do DAS que vira crédito pleno em 2033 (comércio)'),
    ('hibrido_saida_demais',   0.50,    'Parcela do DAS que vira crédito pleno em 2033 (demais setores)')
ON CONFLICT (chave) DO NOTHING;

-- Origem de cada versão da tabela de alíquotas (fica registrada no próprio banco)
ALTER TABLE reforma_versao ADD COLUMN IF NOT EXISTS observacao TEXT;

UPDATE reforma_versao
SET observacao = 'Valores do protótipo, anteriores à fixação da CBS de 2027 pelo Senado (09/12/2026). Não usar em cliente.'
WHERE versao IN ('2026.11', '2026.12') AND observacao IS NULL;

-- Nova versão vigente, só na primeira vez (rodar de novo não desfaz uma troca de versão feita depois).
-- CBS = 10,5%, a alíquota de referência de 2027 fixada pelo Senado em 09/12/2026.
-- IBS = 16,0%: NÃO está fixado. É o espaço que sobra até o teto de 26,5% (26,5% - 10,5%), usado
-- como estimativa. Quando o IBS for fixado, crie outra versão e troque a vigente (exemplo no fim do arquivo).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM reforma_versao WHERE versao = '2026.12.1') THEN
        UPDATE reforma_versao SET vigente = FALSE WHERE vigente;
        INSERT INTO reforma_versao (versao, aliquota_cbs, aliquota_ibs, vigente, observacao)
        VALUES ('2026.12.1', 0.1050, 0.1600, TRUE,
                'CBS 10,5% (referência de 2027, Senado, 09/12/2026). IBS 16,0% é estimativa: teto de 26,5% menos a CBS, ainda não fixado.');
    END IF;
END $$;

CREATE OR REPLACE FUNCTION fn_simular_reforma(
    p_regime       TEXT,
    p_setor        TEXT,
    p_faturamento  NUMERIC,
    p_insumos      NUMERIC,
    p_versao       TEXT DEFAULT NULL      -- NULL = versão vigente da tabela de alíquotas
) RETURNS JSONB
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_ver     TEXT;
    v_cbs     DOUBLE PRECISION;
    v_ibs     DOUBLE PRECISION;
    s         reforma_setor%ROWTYPE;
    fat       DOUBLE PRECISION := p_faturamento;
    va        DOUBLE PRECISION;               -- 1 - insumos (parte sem crédito)
    r         DOUBLE PRECISION;               -- 1 - redução do setor
    irc       DOUBLE PRECISION;
    prm       JSONB;
    v_teto    DOUBLE PRECISION;
    piso      DOUBLE PRECISION;
    pis       DOUBLE PRECISION;
    h_base    DOUBLE PRECISION;
    h_saida   DOUBLE PRECISION;
    f_aliq    DOUBLE PRECISION;
    f_ded     DOUBLE PRECISION;
    eff       DOUBLE PRECISION;
    ok_s      BOOLEAN;
    k         DOUBLE PRECISION;
    i         INT;
    simp      DOUBLE PRECISION[] := ARRAY[]::DOUBLE PRECISION[];
    hib       DOUBLE PRECISION[] := ARRAY[]::DOUBLE PRECISION[];
    pres      DOUBLE PRECISION[] := ARRAY[]::DOUBLE PRECISION[];
    novo      DOUBLE PRECISION[];
    atual     DOUBLE PRECISION;
    d33       DOUBLE PRECISION;
    anos      JSONB := '[]'::JSONB;
    pts       TEXT[] := ARRAY[]::TEXT[];
    cen       JSONB;
BEGIN
    -- validações (erro claro para a API devolver ao usuário)
    IF p_regime NOT IN ('simples', 'presumido', 'hibrido') THEN
        RAISE EXCEPTION 'regime inválido: %', p_regime USING ERRCODE = '22023';
    END IF;
    IF p_faturamento IS NULL OR p_faturamento <= 0 THEN
        RAISE EXCEPTION 'faturamento deve ser maior que zero' USING ERRCODE = '22023';
    END IF;
    IF p_insumos IS NULL OR p_insumos < 0 OR p_insumos > 1 THEN
        RAISE EXCEPTION 'insumos deve estar entre 0 e 1 (ex.: 0.2 = 20%%)' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO s FROM reforma_setor WHERE setor = p_setor;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'setor desconhecido: %', p_setor USING ERRCODE = '22023';
    END IF;

    SELECT versao, aliquota_cbs, aliquota_ibs INTO v_ver, v_cbs, v_ibs
    FROM reforma_versao
    WHERE CASE WHEN p_versao IS NULL THEN vigente ELSE versao = p_versao END;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'versão da tabela de alíquotas não encontrada: %', COALESCE(p_versao, '(vigente)')
            USING ERRCODE = '22023';
    END IF;

    SELECT jsonb_object_agg(chave, valor) INTO prm FROM reforma_param;
    v_teto  := (prm ->> 'teto_simples')::DOUBLE PRECISION;
    piso    := (prm ->> 'piso_das')::DOUBLE PRECISION;
    pis     := (prm ->> 'pis_cofins_presumido')::DOUBLE PRECISION;
    h_base  := (prm ->> 'hibrido_credito_base')::DOUBLE PRECISION;
    h_saida := CASE WHEN p_setor = 'comercio'
                    THEN (prm ->> 'hibrido_saida_comercio')::DOUBLE PRECISION
                    ELSE (prm ->> 'hibrido_saida_demais')::DOUBLE PRECISION END;
    irc := s.presuncao_irpj * (prm ->> 'aliq_irpj')::DOUBLE PRECISION
         + s.presuncao_csll * (prm ->> 'aliq_csll')::DOUBLE PRECISION;
    r   := 1 - s.reducao;
    va  := 1 - p_insumos;
    ok_s := fat <= v_teto;

    -- alíquota efetiva do Simples (Anexo I para comércio, Anexo III para o resto);
    -- acima da última faixa usa a última, como o protótipo
    SELECT aliquota, deducao INTO f_aliq, f_ded
    FROM simples_faixa sf
    WHERE sf.anexo = CASE WHEN p_setor = 'comercio' THEN 'I' ELSE 'III' END AND fat <= sf.teto
    ORDER BY sf.teto LIMIT 1;
    IF NOT FOUND THEN
        SELECT aliquota, deducao INTO f_aliq, f_ded
        FROM simples_faixa sf
        WHERE sf.anexo = CASE WHEN p_setor = 'comercio' THEN 'I' ELSE 'III' END
        ORDER BY sf.teto DESC LIMIT 1;
    END IF;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'tabela simples_faixa vazia' USING ERRCODE = '22023';
    END IF;
    eff := GREATEST(piso, (fat * f_aliq - f_ded) / fat);

    -- 2026 a 2033
    FOR i IN 2026..2033 LOOP
        SELECT fator_ibs INTO k FROM reforma_transicao WHERE ano = i;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'reforma_transicao sem o ano %', i USING ERRCODE = '22023';
        END IF;
        simp := simp || (fat * eff);
        IF i = 2026 THEN
            pres := pres || (fat * (pis + s.imposto_local + irc));
            hib  := hib  || (fat * eff);
        ELSE
            pres := pres || (fat * (irc + v_cbs * r * va + s.imposto_local * (1 - k) + v_ibs * r * va * k));
            hib  := hib  || (fat * (eff * (1 - (h_base + (h_saida - h_base) * k)) + v_cbs * r * va + v_ibs * r * va * k));
        END IF;
    END LOOP;

    -- regime escolhido (híbrido fora do teto do Simples cai para o Simples comum, como no protótipo)
    novo := CASE WHEN p_regime = 'presumido' THEN pres
                 WHEN p_regime = 'hibrido' AND ok_s THEN hib
                 ELSE simp END;
    atual := CASE WHEN p_regime = 'presumido' THEN pres[1] ELSE simp[1] END;
    d33 := novo[8] - atual;

    FOR i IN 1..8 LOOP
        anos := anos || jsonb_build_object('y', 2025 + i, 'atual', round(atual::NUMERIC, 2), 'novo', round(novo[i]::NUMERIC, 2));
    END LOOP;

    cen := jsonb_build_array(
        jsonb_build_object('k', 'simples',   'n', 'Simples Nacional',
            'v', CASE WHEN ok_s THEN jsonb_build_object('y27', round(simp[2]::NUMERIC, 2), 'y33', round(simp[8]::NUMERIC, 2)) END),
        jsonb_build_object('k', 'hibrido',   'n', 'Simples híbrido',
            'v', CASE WHEN ok_s THEN jsonb_build_object('y27', round(hib[2]::NUMERIC, 2),  'y33', round(hib[8]::NUMERIC, 2)) END),
        jsonb_build_object('k', 'presumido', 'n', 'Lucro Presumido',
            'v', jsonb_build_object('y27', round(pres[2]::NUMERIC, 2), 'y33', round(pres[8]::NUMERIC, 2)))
    );

    -- pontos de atenção (mesmo texto e mesma ordem do protótipo; no máximo 3)
    IF p_regime = 'presumido' AND d33 > 0 THEN
        pts := array_append(pts, 'Atividade com poucos insumos gera pouco crédito: a carga sobe aos poucos até 2033.'::TEXT);
    END IF;
    IF s.reducao > 0 THEN
        pts := array_append(pts, format('%s tem redução de %s%% na alíquota de CBS e IBS: confirmar se a atividade se enquadra.',
                                        s.nome, round(s.reducao * 100)::INT));
    END IF;
    IF p_regime = 'simples' THEN
        pts := array_append(pts, 'Se a empresa vende para outras empresas, avaliar o Simples híbrido a partir de 2027: o cliente dela passa a ter crédito cheio.'::TEXT);
    END IF;
    pts := array_append(pts, 'Split payment a partir de 2027: parte do imposto sai na hora do recebimento, o que pede mais capital de giro.'::TEXT);
    IF NOT ok_s THEN
        pts := array_append(pts, 'Faturamento acima de R$ 4,8 milhões: Simples Nacional não se aplica.'::TEXT);
    END IF;

    RETURN jsonb_build_object(
        'versao', v_ver,
        'anos',   anos,
        'atual',  round(atual::NUMERIC, 2),
        'd33',    round(d33::NUMERIC, 2),
        'cen',    cen,
        'pts',    to_jsonb(pts[1:3]),
        'eff',    round(eff::NUMERIC, 6)
    );
END;
$$;

-- Simula com a versão vigente e guarda na lista do escritório (usada pelo "3 simulações desatualizadas")
CREATE OR REPLACE FUNCTION fn_simular_e_salvar(
    p_escritorio   BIGINT,
    p_usuario      BIGINT,
    p_cnpj         CHAR(14),
    p_empresa      TEXT,
    p_regime       TEXT,
    p_setor        TEXT,
    p_faturamento  NUMERIC,
    p_insumos      NUMERIC
) RETURNS JSONB
LANGUAGE plpgsql AS $$
DECLARE
    v_ver  TEXT;
    v_res  JSONB;
    v_id   BIGINT;
BEGIN
    IF p_usuario IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM usuario WHERE id = p_usuario AND escritorio_id = p_escritorio
    ) THEN
        RAISE EXCEPTION 'usuário não pertence a este escritório' USING ERRCODE = '42501';
    END IF;

    SELECT versao INTO v_ver FROM reforma_versao WHERE vigente;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'nenhuma versão vigente da tabela de alíquotas' USING ERRCODE = '22023';
    END IF;

    v_res := fn_simular_reforma(p_regime, p_setor, p_faturamento, p_insumos, v_ver);

    INSERT INTO simulacao_reforma (escritorio_id, usuario_id, cnpj, empresa, regime, setor, faturamento, insumos, versao)
    VALUES (p_escritorio, p_usuario, p_cnpj, p_empresa, p_regime, p_setor, p_faturamento, p_insumos, v_ver)
    RETURNING id INTO v_id;

    RETURN jsonb_build_object('id', v_id) || v_res;
END;
$$;

COMMIT;

-- =====================================================================
-- COMO ATUALIZAR AS ALÍQUOTAS NO FUTURO (exemplo, não roda sozinho)
--   BEGIN;
--   UPDATE reforma_versao SET vigente = FALSE WHERE vigente;
--   INSERT INTO reforma_versao (versao, aliquota_cbs, aliquota_ibs, vigente, observacao)
--   VALUES ('2027.02', 0.1050, 0.1750, TRUE, 'fonte e data aqui');
--   COMMIT;
-- As simulações salvas com a versão antiga aparecem em vw_simulacao_desatualizada.
-- =====================================================================
