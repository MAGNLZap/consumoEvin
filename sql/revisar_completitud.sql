-- Revisión de completitud del data lake (SOLO LECTURA: únicamente SELECT).
-- Complementa `consumo barrido` (que mira logs/) mirando lo que realmente quedó en las tablas.
-- Versión vigente de cada clave = la de mayor version.

-- 1) Resumen por evento: núcleos que declara la cabecera (8145) vs núcleos guardados (8144)
--    vs núcleos con miembros guardados (8143). Primero los que no cuadran.
WITH ev AS (
    SELECT DISTINCT ON (codigo_evento) codigo_evento, total_nucleos
    FROM sngr03_evento
    ORDER BY codigo_evento, version DESC, row_num
), nuc AS (
    SELECT t.codigo_evento, t.nucleo_familiar_id
    FROM sngr01_nucleo_familiar t
    WHERE t.version = (SELECT max(x.version) FROM sngr01_nucleo_familiar x WHERE x.codigo_evento = t.codigo_evento)
), mie AS (
    SELECT DISTINCT nucleo_familiar_id FROM sngr02_miembro_familiar
), resumen AS (
    SELECT coalesce(ev.codigo_evento, n.codigo_evento)            AS codigo_evento,
           ev.total_nucleos                                       AS nucleos_segun_cabecera,
           count(DISTINCT n.nucleo_familiar_id)                   AS nucleos_guardados,
           count(DISTINCT n.nucleo_familiar_id)
               FILTER (WHERE m.nucleo_familiar_id IS NOT NULL)    AS nucleos_con_miembros
    FROM ev
    FULL JOIN nuc n ON n.codigo_evento = ev.codigo_evento
    LEFT JOIN mie m ON m.nucleo_familiar_id = n.nucleo_familiar_id
    GROUP BY 1, 2
)
SELECT * FROM (
SELECT *,
       CASE
           WHEN nucleos_segun_cabecera IS NULL                     THEN 'SIN_CABECERA'
           WHEN nucleos_guardados = 0 AND nucleos_segun_cabecera > 0 THEN 'SIN_NUCLEOS'
           WHEN nucleos_guardados <> nucleos_segun_cabecera        THEN 'NUCLEOS_NO_CUADRAN'
           WHEN nucleos_con_miembros < nucleos_guardados           THEN 'NUCLEOS_SIN_MIEMBROS'
           ELSE 'COMPLETO'
       END AS situacion
FROM resumen
) r
ORDER BY situacion = 'COMPLETO', codigo_evento;

-- 2) Núcleos vigentes sin ningún miembro guardado (lista para revisar).
--    Ojo: la fuente puede responder "sin filas" para un núcleo; `consumo barrido` distingue eso
--    (SIN_FILAS cuenta como respondido) de un error que quedó sin recuperar.
SELECT n.codigo_evento, n.nucleo_familiar_id
FROM sngr01_nucleo_familiar n
WHERE n.version = (SELECT max(x.version) FROM sngr01_nucleo_familiar x WHERE x.codigo_evento = n.codigo_evento)
  AND NOT EXISTS (SELECT 1 FROM sngr02_miembro_familiar m WHERE m.nucleo_familiar_id = n.nucleo_familiar_id)
ORDER BY n.codigo_evento, n.nucleo_familiar_id;

-- 3) Integridad del histórico append-only: cada (clave, version) debe tener un solo content_hash
--    y row_num 1..N sin huecos. Debe devolver 0 filas.
SELECT 'sngr01_nucleo_familiar' AS tabla, codigo_evento::text AS clave, version
FROM sngr01_nucleo_familiar GROUP BY codigo_evento, version
HAVING count(DISTINCT content_hash) > 1 OR max(row_num) <> count(*)
UNION ALL
SELECT 'sngr02_miembro_familiar', nucleo_familiar_id::text, version
FROM sngr02_miembro_familiar GROUP BY nucleo_familiar_id, version
HAVING count(DISTINCT content_hash) > 1 OR max(row_num) <> count(*)
UNION ALL
SELECT 'sngr03_evento', codigo_evento::text, version
FROM sngr03_evento GROUP BY codigo_evento, version
HAVING count(DISTINCT content_hash) > 1 OR max(row_num) <> count(*);
