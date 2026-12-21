-- ¿Qué campos cambian entre una versión y la anterior? (SOLO LECTURA: únicamente SELECT)
-- Sirve para decidir cada cuánto hay que volver a consultar, y para detectar campos que la fuente
-- devuelve distintos en cada consulta (que generarían versiones nuevas sin un cambio real).
-- Devuelve solo nombres de campos y conteos: no muestra datos de personas.

-- 1) Miembros (8143): por campo, en cuántas versiones nuevas cambió respecto de la anterior.
WITH v AS (
    SELECT t.nucleo_familiar_id AS k, t.version, kv.key AS campo,
           array_agg(coalesce(kv.value, '∅') ORDER BY coalesce(kv.value, '∅')) AS valores
    FROM sngr02_miembro_familiar t, jsonb_each_text(t.raw_data) kv
    GROUP BY 1, 2, 3
), total AS (
    SELECT count(DISTINCT (k, version)) AS n FROM v WHERE version > 1
)
SELECT 'sngr02_miembro_familiar' AS tabla, a.campo, count(*) AS versiones_donde_cambia,
       (SELECT n FROM total) AS versiones_nuevas_comparadas
FROM v a
JOIN v b ON b.k = a.k AND b.campo = a.campo AND b.version = a.version - 1
WHERE a.valores IS DISTINCT FROM b.valores
GROUP BY a.campo
ORDER BY versiones_donde_cambia DESC;

-- 2) Núcleos (8144): lo mismo.
WITH v AS (
    SELECT t.codigo_evento AS k, t.version, kv.key AS campo,
           array_agg(coalesce(kv.value, '∅') ORDER BY coalesce(kv.value, '∅')) AS valores
    FROM sngr01_nucleo_familiar t, jsonb_each_text(t.raw_data) kv
    GROUP BY 1, 2, 3
), total AS (
    SELECT count(DISTINCT (k, version)) AS n FROM v WHERE version > 1
)
SELECT 'sngr01_nucleo_familiar' AS tabla, a.campo, count(*) AS versiones_donde_cambia,
       (SELECT n FROM total) AS versiones_nuevas_comparadas
FROM v a
JOIN v b ON b.k = a.k AND b.campo = a.campo AND b.version = a.version - 1
WHERE a.valores IS DISTINCT FROM b.valores
GROUP BY a.campo
ORDER BY versiones_donde_cambia DESC;

-- 3) Cuántas claves tienen más de una versión, por tabla.
SELECT 'sngr02_miembro_familiar' AS tabla, count(*) FILTER (WHERE max_v > 1) AS claves_con_varias_versiones,
       count(*) AS claves, max(max_v) AS max_versiones
FROM (SELECT nucleo_familiar_id, max(version) AS max_v FROM sngr02_miembro_familiar GROUP BY 1) x
UNION ALL
SELECT 'sngr01_nucleo_familiar', count(*) FILTER (WHERE max_v > 1), count(*), max(max_v)
FROM (SELECT codigo_evento, max(version) AS max_v FROM sngr01_nucleo_familiar GROUP BY 1) x
UNION ALL
SELECT 'sngr03_evento', count(*) FILTER (WHERE max_v > 1), count(*), max(max_v)
FROM (SELECT codigo_evento, max(version) AS max_v FROM sngr03_evento GROUP BY 1) x;
