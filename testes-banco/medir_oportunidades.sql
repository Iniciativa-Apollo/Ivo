-- Mede a função completa da tela de Oportunidades (meta do cronograma: menos de 1 segundo).
-- Rode DEPOIS de eventos_de_teste.sql. O 1 é o id de um escritório qualquer (a função não exige
-- que ele exista; só filtra "já é meu cliente" e o funil desse escritório).
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM fn_oportunidades(1, 200);
