-- Revisión de completitud del data lake (SOLO LECTURA: únicamente SELECT).
-- Complementa `consumo barrido` (que mira logs/) mirando lo que realmente quedó en las tablas.
-- Vigente = ended_at IS NULL (cada registro lleva sus propias versiones).

-- 1) Resumen por evento: núcleos que declara la cabecera (8145) vs núcleos guardados (8144)
--    vs núcleos con miembros guardados (8143). Primero los que no cuadran.
WITH ev AS (
    SELECT codigo_evento, total_nucleos FROM sngr03_evento WHERE ended_at IS NULL
), nuc AS (
    SELECT codigo_evento, nucleo_familiar_id FROM sngr01_nucleo_familiar WHERE ended_at IS NULL
), mie AS (
    SELECT DISTINCT nucleo_familiar_id FROM sngr02_miembro_familiar WHERE ended_at IS NULL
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

-- 2) Núcleos vigentes sin ningún miembro vigente (lista para revisar).
--    Ojo: la fuente puede responder "sin filas" para un núcleo; `consumo barrido` distingue eso
--    (SIN_FILAS cuenta como respondido) de un error que quedó sin recuperar.
SELECT n.codigo_evento, n.nucleo_familiar_id
FROM sngr01_nucleo_familiar n
WHERE n.ended_at IS NULL
  AND NOT EXISTS (SELECT 1 FROM sngr02_miembro_familiar m
                  WHERE m.nucleo_familiar_id = n.nucleo_familiar_id AND m.ended_at IS NULL)
ORDER BY n.codigo_evento, n.nucleo_familiar_id;

-- 3) Integridad del histórico: las versiones de cada registro van 1..n seguidas, sus vigencias no se cruzan
--    y solo la última puede estar vigente. Debe devolver 0 filas.
SELECT 'sngr01_nucleo_familiar' AS tabla, nucleo_familiar_id::text AS registro, version
FROM (SELECT codigo_evento, nucleo_familiar_id, version, created_at, ended_at, row_number() OVER w AS n, lag(ended_at) OVER w AS fin_anterior,
             lead(version) OVER w AS siguiente
      FROM sngr01_nucleo_familiar WINDOW w AS (PARTITION BY codigo_evento, nucleo_familiar_id ORDER BY version)) x
WHERE version <> n OR (ended_at IS NULL AND siguiente IS NOT NULL) OR fin_anterior > created_at
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, miembro_familiar_id::text AS registro, version
FROM (SELECT nucleo_familiar_id, miembro_familiar_id, version, created_at, ended_at, row_number() OVER w AS n, lag(ended_at) OVER w AS fin_anterior,
             lead(version) OVER w AS siguiente
      FROM sngr02_miembro_familiar WINDOW w AS (PARTITION BY nucleo_familiar_id, miembro_familiar_id ORDER BY version)) x
WHERE version <> n OR (ended_at IS NULL AND siguiente IS NOT NULL) OR fin_anterior > created_at
UNION ALL
SELECT 'sngr03_evento' AS tabla, codigo_evento::text AS registro, version
FROM (SELECT codigo_evento, version, created_at, ended_at, row_number() OVER w AS n, lag(ended_at) OVER w AS fin_anterior,
             lead(version) OVER w AS siguiente
      FROM sngr03_evento WINDOW w AS (PARTITION BY codigo_evento ORDER BY version)) x
WHERE version <> n OR (ended_at IS NULL AND siguiente IS NOT NULL) OR fin_anterior > created_at;

-- 4) Miembros vigentes cuyo núcleo no está vigente. Debe devolver 0.
SELECT count(*) AS miembros_sin_nucleo_vigente
FROM sngr02_miembro_familiar m
WHERE m.ended_at IS NULL
  AND NOT EXISTS (SELECT 1 FROM sngr01_nucleo_familiar n
                  WHERE n.nucleo_familiar_id = m.nucleo_familiar_id AND n.ended_at IS NULL);
