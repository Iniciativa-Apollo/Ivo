-- SÓ PARA TESTE. Não é migração e NÃO substitui a detecção de eventos do Ícaro.
-- Cria eventos de "abertura" para os estabelecimentos ativos do DF abertos nos 30 dias
-- anteriores à data mais recente da base, para a tela de Oportunidades mostrar leads
-- e para medir o tempo da função completa.
--
-- Todos os eventos criados aqui têm fonte = 'TESTE (script de exemplo)', então dá para
-- apagar só eles, sem mexer nos eventos reais:
--   DELETE FROM evento_empresa WHERE fonte = 'TESTE (script de exemplo)';
--
-- Pode rodar mais de uma vez (não duplica).

INSERT INTO evento_empresa (cnpj, tipo, data_evento, porque, fonte, competencia, campo, valor_novo)
SELECT
    e.cnpj,
    CASE WHEN e.matriz_filial = '2' THEN 'filial' ELSE 'abertura' END,
    e.data_inicio_atividade,
    CASE WHEN e.matriz_filial = '2'
         THEN 'Nova filial aberta recentemente (evento de teste)'
         ELSE 'Empresa aberta recentemente (evento de teste)' END,
    'TESTE (script de exemplo)',
    e.competencia,
    'data_inicio_atividade',
    e.data_inicio_atividade::text
FROM estabelecimento e
WHERE e.situacao = '02'
  AND e.data_inicio_atividade >= (SELECT max(data_inicio_atividade) FROM estabelecimento) - 30
  AND NOT EXISTS (
        SELECT 1 FROM evento_empresa ev
        WHERE ev.cnpj = e.cnpj AND ev.fonte = 'TESTE (script de exemplo)'
  );

-- Conferência: quantos eventos de teste existem
SELECT tipo, count(*) AS eventos FROM evento_empresa
WHERE fonte = 'TESTE (script de exemplo)' GROUP BY tipo ORDER BY tipo;
