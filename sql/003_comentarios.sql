-- Aplicado en datalake y local_stage el 31-12-2026.
-- Opcional: iguala 4 comentarios de columna a los de 001_tablas_sngr.sql en las bases migradas con el 002.
-- Solo cambia textos descriptivos (COMMENT); no toca datos ni estructura. Ejecutar en el data lake y en cada réplica.
BEGIN;
COMMENT ON COLUMN sngr01_nucleo_familiar.version IS 'METADATA DEL PROCESO. Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr02_miembro_familiar.version IS 'METADATA DEL PROCESO. Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr03_evento.total_nucleos IS 'Total de núcleos familiares del evento según la fuente. Control: debe coincidir con las filas vigentes (ended_at IS NULL) de sngr01_nucleo_familiar del mismo codigo_evento. [campo DINARDAP ''totalNucleos'']';
COMMENT ON COLUMN sngr03_evento.version IS 'METADATA DEL PROCESO. Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMIT;
