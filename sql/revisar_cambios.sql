-- ¿Qué campos cambian entre una versión de un registro y la siguiente? (SOLO LECTURA: únicamente SELECT)
-- Sirve para decidir cada cuánto hay que volver a consultar, y para detectar campos que la fuente
-- devuelve distintos en cada consulta (que generarían versiones nuevas sin un cambio real).
-- Devuelve solo nombres de campos y conteos: no muestra datos de personas.

-- 1) Miembros (8143): por campo, en cuántas versiones nuevas cambió respecto de la anterior.
SELECT 'sngr02_miembro_familiar' AS tabla, d.campo, count(*) AS versiones_donde_cambia
FROM sngr02_miembro_familiar a
JOIN sngr02_miembro_familiar b ON b.nucleo_familiar_id = a.nucleo_familiar_id AND b.miembro_familiar_id = a.miembro_familiar_id AND b.version = a.version + 1
CROSS JOIN LATERAL (SELECT coalesce(x.key, y.key) AS campo
                    FROM jsonb_each_text(a.raw_data) x FULL JOIN jsonb_each_text(b.raw_data) y ON y.key = x.key
                    WHERE x.value IS DISTINCT FROM y.value) d
GROUP BY 2 ORDER BY 3 DESC;

-- 2) Núcleos (8144): lo mismo.
SELECT 'sngr01_nucleo_familiar' AS tabla, d.campo, count(*) AS versiones_donde_cambia
FROM sngr01_nucleo_familiar a
JOIN sngr01_nucleo_familiar b ON b.codigo_evento = a.codigo_evento AND b.nucleo_familiar_id = a.nucleo_familiar_id AND b.version = a.version + 1
CROSS JOIN LATERAL (SELECT coalesce(x.key, y.key) AS campo
                    FROM jsonb_each_text(a.raw_data) x FULL JOIN jsonb_each_text(b.raw_data) y ON y.key = x.key
                    WHERE x.value IS DISTINCT FROM y.value) d
GROUP BY 2 ORDER BY 3 DESC;

-- 3) Eventos (8145): lo mismo.
SELECT 'sngr03_evento' AS tabla, d.campo, count(*) AS versiones_donde_cambia
FROM sngr03_evento a
JOIN sngr03_evento b ON b.codigo_evento = a.codigo_evento AND b.version = a.version + 1
CROSS JOIN LATERAL (SELECT coalesce(x.key, y.key) AS campo
                    FROM jsonb_each_text(a.raw_data) x FULL JOIN jsonb_each_text(b.raw_data) y ON y.key = x.key
                    WHERE x.value IS DISTINCT FROM y.value) d
GROUP BY 2 ORDER BY 3 DESC;

-- 4) Por tabla: registros vigentes, versiones reemplazadas y registros que la fuente ya no envía.
SELECT 'sngr02_miembro_familiar' AS tabla, count(*) FILTER (WHERE vigente) AS vigentes, sum(n - 1) AS versiones_reemplazadas,
       count(*) FILTER (WHERE NOT vigente) AS ya_no_vienen, max(n) AS max_versiones
FROM (SELECT count(*) AS n, bool_or(ended_at IS NULL) AS vigente FROM sngr02_miembro_familiar GROUP BY nucleo_familiar_id, miembro_familiar_id) x
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, count(*) FILTER (WHERE vigente) AS vigentes, sum(n - 1) AS versiones_reemplazadas,
       count(*) FILTER (WHERE NOT vigente) AS ya_no_vienen, max(n) AS max_versiones
FROM (SELECT count(*) AS n, bool_or(ended_at IS NULL) AS vigente FROM sngr01_nucleo_familiar GROUP BY codigo_evento, nucleo_familiar_id) x
UNION ALL
SELECT 'sngr03_evento' AS tabla, count(*) FILTER (WHERE vigente) AS vigentes, sum(n - 1) AS versiones_reemplazadas,
       count(*) FILTER (WHERE NOT vigente) AS ya_no_vienen, max(n) AS max_versiones
FROM (SELECT count(*) AS n, bool_or(ended_at IS NULL) AS vigente FROM sngr03_evento GROUP BY codigo_evento) x;
