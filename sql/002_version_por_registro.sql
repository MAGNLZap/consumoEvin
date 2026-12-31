-- =====================================================================
-- 002 · Versión POR REGISTRO: cambia las PK de las tres tablas sngr y subsana los datos ya cargados.
-- Antes: version por consulta completa y PK con row_num. Después: version cuenta los cambios de cada registro.
--   sngr03_evento            PK (codigo_evento, version)
--   sngr01_nucleo_familiar   PK (codigo_evento, nucleo_familiar_id, version)
--   sngr02_miembro_familiar  PK (nucleo_familiar_id, miembro_familiar_id, version)
-- Se elimina row_num y se agrega ended_at (NULL = vigente).
-- Transforma las MISMAS tablas: conserva permisos, vistas y dependencias.
-- Parte 1: respaldo completo en <tabla>_respaldo_20261231 y cálculo de versiones, sin bloquear a quien consulta.
-- Parte 2: cambio de las tablas en UNA transacción corta; si un control no cuadra, no cambia nada.
-- Ejecutar el archivo completo en una sola sesión y detenerse ante el primer error (psql -v ON_ERROR_STOP=1).
-- Se revierte con sql/002_revertir.sql. PostgreSQL >= 12.
-- Ejecutar una vez en el data lake y una vez en cada réplica, sin cargas en curso.
-- =====================================================================
SET lock_timeout = '15s';
SET statement_timeout = '5min';
SET work_mem = '256MB';
-- mismo candado que usa consumo: mientras dure esta sesión no puede empezar una carga
DO $$ BEGIN
  IF NOT pg_try_advisory_lock(1163283969) THEN RAISE EXCEPTION 'Hay una carga de consumo en curso: esperar a que termine'; END IF;
END $$;
-- ===================================================================== PARTE 1

-- JSON canónico (claves ordenadas), igual a consumo.normalizar.json_canonico
CREATE FUNCTION pg_temp.canonico(j jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT '{' || coalesce(string_agg(to_json(key)::text || ':' || value::text, ',' ORDER BY key COLLATE "C"), '') || '}' FROM jsonb_each(j) $$;
-- sexo/sexoId llegaron con los nombres cruzados hasta el 20-12-2026: el id va siempre en 'sexo' solo para comparar
CREATE FUNCTION pg_temp.ordenar(j jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(j->>'sexoId') ~ '^[+-]?[0-9]+$' AND NOT coalesce(btrim(j->>'sexo'), '') ~ '^[+-]?[0-9]+$'
              THEN j || jsonb_build_object('sexo', j->'sexoId', 'sexoId', j->'sexo') ELSE j END $$;
CREATE FUNCTION pg_temp.huella(j jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT encode(sha256(convert_to(pg_temp.canonico(pg_temp.ordenar(j)), 'UTF8')), 'hex') $$;

-- --------------------------------------------------------------------- sngr03_evento
CREATE TABLE IF NOT EXISTS sngr03_evento_respaldo_20261231 AS TABLE sngr03_evento;
ANALYZE sngr03_evento_respaldo_20261231;
COMMENT ON TABLE sngr03_evento_respaldo_20261231 IS 'Respaldo completo de sngr03_evento antes de aplicar sql/002_version_por_registro.sql. Contiene datos personales. Eliminar cuando el cambio esté aceptado.';
DO $$ DECLARE a text; b text; BEGIN
  SELECT count(*) || md5(coalesce(string_agg(md5(x::text), '' ORDER BY codigo_evento, version, row_num), '')) INTO a FROM sngr03_evento x;
  SELECT count(*) || md5(coalesce(string_agg(md5(x::text), '' ORDER BY codigo_evento, version, row_num), '')) INTO b FROM sngr03_evento_respaldo_20261231 x;
  IF a IS DISTINCT FROM b THEN RAISE EXCEPTION 'sngr03_evento: el respaldo no es igual al original'; END IF;
  IF EXISTS (SELECT 1 FROM sngr03_evento_respaldo_20261231 WHERE codigo_evento IS NULL) THEN RAISE EXCEPTION 'sngr03_evento: hay ids vacíos'; END IF;
  IF EXISTS (SELECT 1 FROM sngr03_evento_respaldo_20261231 GROUP BY codigo_evento, version HAVING count(*) > 1) THEN RAISE EXCEPTION 'sngr03_evento: hay ids repetidos en una misma carga'; END IF;
  IF EXISTS (SELECT 1 FROM sngr03_evento_respaldo_20261231 GROUP BY codigo_evento, version HAVING min(created_at) <> max(created_at)) THEN RAISE EXCEPTION 'sngr03_evento: una carga tiene varias fechas'; END IF;
END $$;
CREATE TEMP TABLE h_evento AS
  SELECT codigo_evento, version, created_at, pg_temp.huella(raw_data) AS h FROM sngr03_evento_respaldo_20261231;
ANALYZE h_evento;
CREATE TEMP TABLE v_evento AS
  WITH cargas AS (SELECT codigo_evento, version, lead(min(created_at)) OVER (PARTITION BY codigo_evento ORDER BY version) AS siguiente FROM h_evento GROUP BY codigo_evento, version),
       l AS (SELECT x.*, lag(h) OVER w AS h_ant, lag(version) OVER w AS v_ant FROM h_evento x WINDOW w AS (PARTITION BY codigo_evento ORDER BY version)),
       n AS (SELECT l.*, sum(CASE WHEN h_ant = h AND version = v_ant + 1 THEN 0 ELSE 1 END) OVER (PARTITION BY codigo_evento ORDER BY version) AS nueva FROM l),
       g AS (SELECT codigo_evento, nueva, min(version) AS v_ini, max(version) AS v_fin, min(h) AS h FROM n GROUP BY codigo_evento, nueva)
  SELECT g.*, c.siguiente AS ended_at FROM g JOIN cargas c ON c.codigo_evento = g.codigo_evento AND c.version = g.v_fin;
ANALYZE v_evento;

-- --------------------------------------------------------------------- sngr01_nucleo_familiar
CREATE TABLE IF NOT EXISTS sngr01_nucleo_familiar_respaldo_20261231 AS TABLE sngr01_nucleo_familiar;
ANALYZE sngr01_nucleo_familiar_respaldo_20261231;
COMMENT ON TABLE sngr01_nucleo_familiar_respaldo_20261231 IS 'Respaldo completo de sngr01_nucleo_familiar antes de aplicar sql/002_version_por_registro.sql. Contiene datos personales. Eliminar cuando el cambio esté aceptado.';
DO $$ DECLARE a text; b text; BEGIN
  SELECT count(*) || md5(coalesce(string_agg(md5(x::text), '' ORDER BY codigo_evento, version, row_num), '')) INTO a FROM sngr01_nucleo_familiar x;
  SELECT count(*) || md5(coalesce(string_agg(md5(x::text), '' ORDER BY codigo_evento, version, row_num), '')) INTO b FROM sngr01_nucleo_familiar_respaldo_20261231 x;
  IF a IS DISTINCT FROM b THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: el respaldo no es igual al original'; END IF;
  IF EXISTS (SELECT 1 FROM sngr01_nucleo_familiar_respaldo_20261231 WHERE codigo_evento IS NULL OR nucleo_familiar_id IS NULL) THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: hay ids vacíos'; END IF;
  IF EXISTS (SELECT 1 FROM sngr01_nucleo_familiar_respaldo_20261231 GROUP BY codigo_evento, nucleo_familiar_id, version HAVING count(*) > 1) THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: hay ids repetidos en una misma carga'; END IF;
  IF EXISTS (SELECT 1 FROM sngr01_nucleo_familiar_respaldo_20261231 GROUP BY codigo_evento, version HAVING min(created_at) <> max(created_at)) THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: una carga tiene varias fechas'; END IF;
END $$;
CREATE TEMP TABLE h_nucleo AS
  SELECT codigo_evento, nucleo_familiar_id, version, created_at, pg_temp.huella(raw_data) AS h FROM sngr01_nucleo_familiar_respaldo_20261231;
ANALYZE h_nucleo;
CREATE TEMP TABLE v_nucleo AS
  WITH cargas AS (SELECT codigo_evento, version, lead(min(created_at)) OVER (PARTITION BY codigo_evento ORDER BY version) AS siguiente FROM h_nucleo GROUP BY codigo_evento, version),
       l AS (SELECT x.*, lag(h) OVER w AS h_ant, lag(version) OVER w AS v_ant FROM h_nucleo x WINDOW w AS (PARTITION BY codigo_evento, nucleo_familiar_id ORDER BY version)),
       n AS (SELECT l.*, sum(CASE WHEN h_ant = h AND version = v_ant + 1 THEN 0 ELSE 1 END) OVER (PARTITION BY codigo_evento, nucleo_familiar_id ORDER BY version) AS nueva FROM l),
       g AS (SELECT codigo_evento, nucleo_familiar_id, nueva, min(version) AS v_ini, max(version) AS v_fin, min(h) AS h FROM n GROUP BY codigo_evento, nucleo_familiar_id, nueva)
  SELECT g.*, c.siguiente AS ended_at FROM g JOIN cargas c ON c.codigo_evento = g.codigo_evento AND c.version = g.v_fin;
ANALYZE v_nucleo;

-- --------------------------------------------------------------------- sngr02_miembro_familiar
CREATE TABLE IF NOT EXISTS sngr02_miembro_familiar_respaldo_20261231 AS TABLE sngr02_miembro_familiar;
ANALYZE sngr02_miembro_familiar_respaldo_20261231;
COMMENT ON TABLE sngr02_miembro_familiar_respaldo_20261231 IS 'Respaldo completo de sngr02_miembro_familiar antes de aplicar sql/002_version_por_registro.sql. Contiene datos personales. Eliminar cuando el cambio esté aceptado.';
DO $$ DECLARE a text; b text; BEGIN
  SELECT count(*) || md5(coalesce(string_agg(md5(x::text), '' ORDER BY nucleo_familiar_id, version, row_num), '')) INTO a FROM sngr02_miembro_familiar x;
  SELECT count(*) || md5(coalesce(string_agg(md5(x::text), '' ORDER BY nucleo_familiar_id, version, row_num), '')) INTO b FROM sngr02_miembro_familiar_respaldo_20261231 x;
  IF a IS DISTINCT FROM b THEN RAISE EXCEPTION 'sngr02_miembro_familiar: el respaldo no es igual al original'; END IF;
  IF EXISTS (SELECT 1 FROM sngr02_miembro_familiar_respaldo_20261231 WHERE nucleo_familiar_id IS NULL OR miembro_familiar_id IS NULL) THEN RAISE EXCEPTION 'sngr02_miembro_familiar: hay ids vacíos'; END IF;
  IF EXISTS (SELECT 1 FROM sngr02_miembro_familiar_respaldo_20261231 GROUP BY nucleo_familiar_id, miembro_familiar_id, version HAVING count(*) > 1) THEN RAISE EXCEPTION 'sngr02_miembro_familiar: hay ids repetidos en una misma carga'; END IF;
  IF EXISTS (SELECT 1 FROM sngr02_miembro_familiar_respaldo_20261231 GROUP BY nucleo_familiar_id, version HAVING min(created_at) <> max(created_at)) THEN RAISE EXCEPTION 'sngr02_miembro_familiar: una carga tiene varias fechas'; END IF;
END $$;
CREATE TEMP TABLE h_miembro AS
  SELECT nucleo_familiar_id, miembro_familiar_id, version, created_at, pg_temp.huella(raw_data) AS h FROM sngr02_miembro_familiar_respaldo_20261231;
ANALYZE h_miembro;
CREATE TEMP TABLE v_miembro AS
  WITH cargas AS (SELECT nucleo_familiar_id, version, lead(min(created_at)) OVER (PARTITION BY nucleo_familiar_id ORDER BY version) AS siguiente FROM h_miembro GROUP BY nucleo_familiar_id, version),
       l AS (SELECT x.*, lag(h) OVER w AS h_ant, lag(version) OVER w AS v_ant FROM h_miembro x WINDOW w AS (PARTITION BY nucleo_familiar_id, miembro_familiar_id ORDER BY version)),
       n AS (SELECT l.*, sum(CASE WHEN h_ant = h AND version = v_ant + 1 THEN 0 ELSE 1 END) OVER (PARTITION BY nucleo_familiar_id, miembro_familiar_id ORDER BY version) AS nueva FROM l),
       g AS (SELECT nucleo_familiar_id, miembro_familiar_id, nueva, min(version) AS v_ini, max(version) AS v_fin, min(h) AS h FROM n GROUP BY nucleo_familiar_id, miembro_familiar_id, nueva)
  SELECT g.*, c.siguiente AS ended_at FROM g JOIN cargas c ON c.nucleo_familiar_id = g.nucleo_familiar_id AND c.version = g.v_fin;
ANALYZE v_miembro;

-- ===================================================================== PARTE 2
BEGIN;
LOCK TABLE sngr03_evento, sngr01_nucleo_familiar, sngr02_miembro_familiar IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
  IF (SELECT (count(*), max(created_at)) FROM sngr03_evento) IS DISTINCT FROM (SELECT (count(*), max(created_at)) FROM sngr03_evento_respaldo_20261231) THEN RAISE EXCEPTION 'sngr03_evento cambió después del respaldo'; END IF;
END $$;
ALTER TABLE sngr03_evento DROP CONSTRAINT pk_sngr03_evento;
TRUNCATE TABLE sngr03_evento;
ALTER TABLE sngr03_evento DROP COLUMN row_num, ADD COLUMN ended_at timestamptz;
INSERT INTO sngr03_evento (codigo_evento, evento_id, codigo_evento_fuente, estado_evento_id, estado_evento, fecha_ocurrencia, tipo_evento_id, tipo_evento, tipo_origen_evento_id, tipo_origen_evento, nombre_origen, descripcion, desarrollo, amenazas_futuras, recomendaciones, provincia_id, provincia, canton_id, canton, parroquia_id, parroquia, coord_latitud, coord_longitud, coord_altitud, direccion, lugar_cercano, cultura_predominante, estimacion_total_poblacion, estimacion_total_familias, estimacion_total_edificaciones, estimacion_afectados_poblacion, estimacion_afectados_familias, estimacion_afectados_edificaciones, total_nucleos, version, created_at, ended_at, content_hash, raw_data)
  SELECT r.codigo_evento, r.evento_id, r.codigo_evento_fuente, r.estado_evento_id, r.estado_evento, r.fecha_ocurrencia, r.tipo_evento_id, r.tipo_evento, r.tipo_origen_evento_id, r.tipo_origen_evento, r.nombre_origen, r.descripcion, r.desarrollo, r.amenazas_futuras, r.recomendaciones, r.provincia_id, r.provincia, r.canton_id, r.canton, r.parroquia_id, r.parroquia, r.coord_latitud, r.coord_longitud, r.coord_altitud, r.direccion, r.lugar_cercano, r.cultura_predominante, r.estimacion_total_poblacion, r.estimacion_total_familias, r.estimacion_total_edificaciones, r.estimacion_afectados_poblacion, r.estimacion_afectados_familias, r.estimacion_afectados_edificaciones, r.total_nucleos, v.nueva, r.created_at, v.ended_at, v.h, r.raw_data
  FROM sngr03_evento_respaldo_20261231 r JOIN v_evento v ON r.codigo_evento = v.codigo_evento AND r.version = v.v_ini;
ANALYZE sngr03_evento;

DO $$ BEGIN
  IF (SELECT (count(*), max(created_at)) FROM sngr01_nucleo_familiar) IS DISTINCT FROM (SELECT (count(*), max(created_at)) FROM sngr01_nucleo_familiar_respaldo_20261231) THEN RAISE EXCEPTION 'sngr01_nucleo_familiar cambió después del respaldo'; END IF;
END $$;
ALTER TABLE sngr01_nucleo_familiar DROP CONSTRAINT pk_sngr01_nucleo_familiar;
TRUNCATE TABLE sngr01_nucleo_familiar;
ALTER TABLE sngr01_nucleo_familiar DROP COLUMN row_num, ADD COLUMN ended_at timestamptz;
INSERT INTO sngr01_nucleo_familiar (codigo_evento, nucleo_familiar_id, damnificado, provincia_id, provincia, canton_id, canton, parroquia_id, parroquia, edificacion_id, tipo_edificacion_id, tipo_edificacion, tipo_edificacion_otro, edificacion_nivel_danio_id, edificacion_nivel_danio, edificacion_sector, edificacion_manzana, edificacion_num_vivienda, edificacion_direccion, edificacion_coord_latitud, edificacion_coord_longitud, edificacion_coord_altitud, edificacion_cantidad_nucleos, ocupacion_edificacion_id, edificacion_tipo_tenencia_id, actividad_economica_id, tipo_medio_vida_id, nivel_danio_medios_vida_id, escala_ingreso_mensual_id, nivel_danio_electrodomesticos, nivel_danio_dormitorios, nivel_danio_bienes_educativos, informante_cedula, informante_parentesco_id, informante_parentesco, informante_referencia, informante_telefono, jefe_familia_cedula, jefe_familia_nombres, jefe_familia_apellidos, jefe_familia_tiene_carnet, version, created_at, ended_at, content_hash, raw_data)
  SELECT r.codigo_evento, r.nucleo_familiar_id, r.damnificado, r.provincia_id, r.provincia, r.canton_id, r.canton, r.parroquia_id, r.parroquia, r.edificacion_id, r.tipo_edificacion_id, r.tipo_edificacion, r.tipo_edificacion_otro, r.edificacion_nivel_danio_id, r.edificacion_nivel_danio, r.edificacion_sector, r.edificacion_manzana, r.edificacion_num_vivienda, r.edificacion_direccion, r.edificacion_coord_latitud, r.edificacion_coord_longitud, r.edificacion_coord_altitud, r.edificacion_cantidad_nucleos, r.ocupacion_edificacion_id, r.edificacion_tipo_tenencia_id, r.actividad_economica_id, r.tipo_medio_vida_id, r.nivel_danio_medios_vida_id, r.escala_ingreso_mensual_id, r.nivel_danio_electrodomesticos, r.nivel_danio_dormitorios, r.nivel_danio_bienes_educativos, r.informante_cedula, r.informante_parentesco_id, r.informante_parentesco, r.informante_referencia, r.informante_telefono, r.jefe_familia_cedula, r.jefe_familia_nombres, r.jefe_familia_apellidos, r.jefe_familia_tiene_carnet, v.nueva, r.created_at, v.ended_at, v.h, r.raw_data
  FROM sngr01_nucleo_familiar_respaldo_20261231 r JOIN v_nucleo v ON r.codigo_evento = v.codigo_evento AND r.nucleo_familiar_id = v.nucleo_familiar_id AND r.version = v.v_ini;
ANALYZE sngr01_nucleo_familiar;

DO $$ BEGIN
  IF (SELECT (count(*), max(created_at)) FROM sngr02_miembro_familiar) IS DISTINCT FROM (SELECT (count(*), max(created_at)) FROM sngr02_miembro_familiar_respaldo_20261231) THEN RAISE EXCEPTION 'sngr02_miembro_familiar cambió después del respaldo'; END IF;
END $$;
ALTER TABLE sngr02_miembro_familiar DROP CONSTRAINT pk_sngr02_miembro_familiar;
TRUNCATE TABLE sngr02_miembro_familiar;
ALTER TABLE sngr02_miembro_familiar DROP COLUMN row_num, ADD COLUMN ended_at timestamptz;
INSERT INTO sngr02_miembro_familiar (nucleo_familiar_id, miembro_familiar_id, cedula, nombres, apellidos, parentesco_id, parentesco, edad, sexo_id, sexo, tiene_carnet, herido, fallecido, desaparecido, embarazada, en_lactancia, pais_id, pais, con_enfermedad_catastrofica, afectacion_salud, discapacidad_id, discapacidad, tipo_alojamiento_temporal_id, tipo_alojamiento_temporal, tipo_alojamiento_numero_contacto, tipo_alojamiento_temporal_direccion, version, created_at, ended_at, content_hash, raw_data)
  SELECT r.nucleo_familiar_id, r.miembro_familiar_id, r.cedula, r.nombres, r.apellidos, r.parentesco_id, r.parentesco, r.edad, r.sexo_id, r.sexo, r.tiene_carnet, r.herido, r.fallecido, r.desaparecido, r.embarazada, r.en_lactancia, r.pais_id, r.pais, r.con_enfermedad_catastrofica, r.afectacion_salud, r.discapacidad_id, r.discapacidad, r.tipo_alojamiento_temporal_id, r.tipo_alojamiento_temporal, r.tipo_alojamiento_numero_contacto, r.tipo_alojamiento_temporal_direccion, v.nueva, r.created_at, v.ended_at, v.h, r.raw_data
  FROM sngr02_miembro_familiar_respaldo_20261231 r JOIN v_miembro v ON r.nucleo_familiar_id = v.nucleo_familiar_id AND r.miembro_familiar_id = v.miembro_familiar_id AND r.version = v.v_ini;
ANALYZE sngr02_miembro_familiar;

-- Los miembros de un núcleo que ya no está en el evento tampoco están vigentes
UPDATE sngr02_miembro_familiar m SET ended_at = greatest(n.fin, m.created_at)
  FROM (SELECT nucleo_familiar_id, max(ended_at) AS fin FROM sngr01_nucleo_familiar GROUP BY 1 HAVING bool_and(ended_at IS NOT NULL)) n
  WHERE m.nucleo_familiar_id = n.nucleo_familiar_id AND m.ended_at IS NULL;

ALTER TABLE sngr03_evento
  ALTER COLUMN codigo_evento SET NOT NULL,
  ADD CONSTRAINT pk_sngr03_evento PRIMARY KEY (codigo_evento, version),
  ADD CONSTRAINT ck_sngr03_evento_vigencia CHECK (version >= 1 AND ended_at >= created_at);
CREATE UNIQUE INDEX uq_sngr03_evento_vigente ON sngr03_evento (codigo_evento) WHERE ended_at IS NULL;
COMMENT ON TABLE sngr03_evento IS 'Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): cabecera del evento adverso (entidad ''SGR EVENTO''). Fuente: DINARDAP paquete 8145 (FUENT253), consultado por código de evento. 1 fila = 1 evento: tipo, estado, fecha, ubicación de referencia, descripción y estimaciones. Es el padre lógico de sngr01_nucleo_familiar (mismo codigo_evento). Histórico por registro: cada cambio de un evento agrega una versión. Vigente = ended_at IS NULL.';
COMMENT ON COLUMN sngr03_evento.version IS 'METADATA DEL PROCESO. Versión de un evento (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr03_evento.created_at IS 'METADATA DEL PROCESO. Fecha y hora en que se guardó esta versión del registro (inicio de vigencia).';
COMMENT ON COLUMN sngr03_evento.ended_at IS 'METADATA DEL PROCESO. Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente.';
COMMENT ON COLUMN sngr03_evento.content_hash IS 'METADATA DEL PROCESO. SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta ni del cruce sexo/sexoId).';

ALTER TABLE sngr01_nucleo_familiar
  ALTER COLUMN codigo_evento SET NOT NULL,
  ALTER COLUMN nucleo_familiar_id SET NOT NULL,
  ADD CONSTRAINT pk_sngr01_nucleo_familiar PRIMARY KEY (codigo_evento, nucleo_familiar_id, version),
  ADD CONSTRAINT ck_sngr01_nucleo_familiar_vigencia CHECK (version >= 1 AND ended_at >= created_at);
CREATE UNIQUE INDEX uq_sngr01_nucleo_familiar_vigente ON sngr01_nucleo_familiar (nucleo_familiar_id) WHERE ended_at IS NULL;
COMMENT ON TABLE sngr01_nucleo_familiar IS 'Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): núcleos familiares registrados en un evento adverso. Fuente: DINARDAP paquete 8144, consultado por código de evento. 1 fila = 1 núcleo familiar con su edificación, informante y jefe de familia. Histórico por registro: cada cambio de un núcleo familiar agrega una versión. Vigente = ended_at IS NULL.';
COMMENT ON COLUMN sngr01_nucleo_familiar.version IS 'METADATA DEL PROCESO. Versión de un núcleo familiar (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr01_nucleo_familiar.created_at IS 'METADATA DEL PROCESO. Fecha y hora en que se guardó esta versión del registro (inicio de vigencia).';
COMMENT ON COLUMN sngr01_nucleo_familiar.ended_at IS 'METADATA DEL PROCESO. Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente.';
COMMENT ON COLUMN sngr01_nucleo_familiar.content_hash IS 'METADATA DEL PROCESO. SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta ni del cruce sexo/sexoId).';

ALTER TABLE sngr02_miembro_familiar
  ALTER COLUMN nucleo_familiar_id SET NOT NULL,
  ALTER COLUMN miembro_familiar_id SET NOT NULL,
  ADD CONSTRAINT pk_sngr02_miembro_familiar PRIMARY KEY (nucleo_familiar_id, miembro_familiar_id, version),
  ADD CONSTRAINT ck_sngr02_miembro_familiar_vigencia CHECK (version >= 1 AND ended_at >= created_at);
CREATE UNIQUE INDEX uq_sngr02_miembro_familiar_vigente ON sngr02_miembro_familiar (miembro_familiar_id) WHERE ended_at IS NULL;
COMMENT ON TABLE sngr02_miembro_familiar IS 'Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): miembros (personas) de un núcleo familiar registrado en un evento adverso. Fuente: DINARDAP paquete 8143, consultado por id de núcleo familiar. 1 fila = 1 persona. Histórico por registro: cada cambio de un miembro agrega una versión. Vigente = ended_at IS NULL.';
COMMENT ON COLUMN sngr02_miembro_familiar.version IS 'METADATA DEL PROCESO. Versión de un miembro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr02_miembro_familiar.created_at IS 'METADATA DEL PROCESO. Fecha y hora en que se guardó esta versión del registro (inicio de vigencia).';
COMMENT ON COLUMN sngr02_miembro_familiar.ended_at IS 'METADATA DEL PROCESO. Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente.';
COMMENT ON COLUMN sngr02_miembro_familiar.content_hash IS 'METADATA DEL PROCESO. SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta ni del cruce sexo/sexoId).';

-- --------------------------------------------------------------------- controles: si uno falla, no se cambia nada
DO $$ DECLARE a bigint; b bigint; BEGIN
  -- sngr03_evento: cada carga original se puede reconstruir por fecha, con el mismo contenido y sin filas de más
  SELECT count(*) INTO a FROM h_evento;
  SELECT count(*) INTO b FROM h_evento o JOIN sngr03_evento n ON n.codigo_evento = o.codigo_evento
    AND n.created_at <= o.created_at AND (n.ended_at IS NULL OR n.ended_at > o.created_at) AND n.content_hash = o.h;
  IF a <> b THEN RAISE EXCEPTION 'sngr03_evento: se reconstruyen % de % filas', b, a; END IF;
  SELECT count(*) INTO b FROM (SELECT DISTINCT codigo_evento, created_at FROM h_evento) o JOIN sngr03_evento n ON n.codigo_evento = o.codigo_evento
    AND n.created_at <= o.created_at AND (n.ended_at IS NULL OR n.ended_at > o.created_at);
  IF a <> b THEN RAISE EXCEPTION 'sngr03_evento: las cargas reconstruidas tienen % filas y eran %', b, a; END IF;
  SELECT count(*) INTO a FROM (SELECT DISTINCT codigo_evento FROM sngr03_evento_respaldo_20261231) x; SELECT count(*) INTO b FROM (SELECT DISTINCT codigo_evento FROM sngr03_evento) x;
  IF a <> b THEN RAISE EXCEPTION 'sngr03_evento: ids % y eran %', b, a; END IF;
  -- sngr01_nucleo_familiar: cada carga original se puede reconstruir por fecha, con el mismo contenido y sin filas de más
  SELECT count(*) INTO a FROM h_nucleo;
  SELECT count(*) INTO b FROM h_nucleo o JOIN sngr01_nucleo_familiar n ON n.codigo_evento = o.codigo_evento AND n.nucleo_familiar_id = o.nucleo_familiar_id
    AND n.created_at <= o.created_at AND (n.ended_at IS NULL OR n.ended_at > o.created_at) AND n.content_hash = o.h;
  IF a <> b THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: se reconstruyen % de % filas', b, a; END IF;
  SELECT count(*) INTO b FROM (SELECT DISTINCT codigo_evento, created_at FROM h_nucleo) o JOIN sngr01_nucleo_familiar n ON n.codigo_evento = o.codigo_evento
    AND n.created_at <= o.created_at AND (n.ended_at IS NULL OR n.ended_at > o.created_at);
  IF a <> b THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: las cargas reconstruidas tienen % filas y eran %', b, a; END IF;
  SELECT count(*) INTO a FROM (SELECT DISTINCT codigo_evento, nucleo_familiar_id FROM sngr01_nucleo_familiar_respaldo_20261231) x; SELECT count(*) INTO b FROM (SELECT DISTINCT codigo_evento, nucleo_familiar_id FROM sngr01_nucleo_familiar) x;
  IF a <> b THEN RAISE EXCEPTION 'sngr01_nucleo_familiar: ids % y eran %', b, a; END IF;
  -- sngr02_miembro_familiar: cada carga original se puede reconstruir por fecha, con el mismo contenido y sin filas de más
  SELECT count(*) INTO a FROM h_miembro;
  SELECT count(*) INTO b FROM h_miembro o JOIN sngr02_miembro_familiar n ON n.nucleo_familiar_id = o.nucleo_familiar_id AND n.miembro_familiar_id = o.miembro_familiar_id
    AND n.created_at <= o.created_at AND (n.ended_at IS NULL OR n.ended_at > o.created_at) AND n.content_hash = o.h;
  IF a <> b THEN RAISE EXCEPTION 'sngr02_miembro_familiar: se reconstruyen % de % filas', b, a; END IF;
  SELECT count(*) INTO b FROM (SELECT DISTINCT nucleo_familiar_id, created_at FROM h_miembro) o JOIN sngr02_miembro_familiar n ON n.nucleo_familiar_id = o.nucleo_familiar_id
    AND n.created_at <= o.created_at AND (n.ended_at IS NULL OR n.ended_at > o.created_at);
  IF a <> b THEN RAISE EXCEPTION 'sngr02_miembro_familiar: las cargas reconstruidas tienen % filas y eran %', b, a; END IF;
  SELECT count(*) INTO a FROM (SELECT DISTINCT nucleo_familiar_id, miembro_familiar_id FROM sngr02_miembro_familiar_respaldo_20261231) x; SELECT count(*) INTO b FROM (SELECT DISTINCT nucleo_familiar_id, miembro_familiar_id FROM sngr02_miembro_familiar) x;
  IF a <> b THEN RAISE EXCEPTION 'sngr02_miembro_familiar: ids % y eran %', b, a; END IF;
  SELECT count(*) INTO a FROM h_nucleo x JOIN (SELECT codigo_evento, max(version) AS version FROM h_nucleo GROUP BY 1) y USING (codigo_evento, version);
  SELECT count(*) INTO b FROM sngr01_nucleo_familiar WHERE ended_at IS NULL;
  IF a <> b THEN RAISE EXCEPTION 'núcleos vigentes: % y eran %', b, a; END IF;
  IF EXISTS (SELECT 1 FROM sngr02_miembro_familiar mi WHERE ended_at IS NULL AND NOT EXISTS (SELECT 1 FROM sngr01_nucleo_familiar nu WHERE nu.nucleo_familiar_id = mi.nucleo_familiar_id AND nu.ended_at IS NULL)) THEN
    RAISE EXCEPTION 'hay miembros vigentes sin núcleo vigente'; END IF;
END $$;
COMMIT;
ANALYZE sngr03_evento; ANALYZE sngr01_nucleo_familiar; ANALYZE sngr02_miembro_familiar;
RESET ALL;
SELECT pg_advisory_unlock(1163283969);
