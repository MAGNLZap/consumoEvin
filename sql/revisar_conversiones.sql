-- Valores que llegaron de la fuente y NO convirtieron al tipo de la columna (quedaron NULL; el original
-- está en raw_data). SOLO LECTURA. Generado desde paquetes.toml.
-- Muestra la FORMA del valor con los dígitos como # (p. ej. '#,####' = decimal con coma; 'Hombre' = texto
-- donde se esperaba un id), por día de carga: si una forma aparece de golpe un día, la fuente cambió su formato.

-- 1) Valores no convertidos: tabla, columna, forma y día de carga.
SELECT * FROM (
SELECT 'sngr01_nucleo_familiar' AS tabla, 'nucleo_familiar_id' AS columna, 'nucleoFamiliarId' AS campo_fuente, 'bigint' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'nucleoFamiliarId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE nucleo_familiar_id IS NULL AND coalesce(btrim(raw_data->>'nucleoFamiliarId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'damnificado' AS columna, 'damnificado' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'damnificado', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE damnificado IS NULL AND coalesce(btrim(raw_data->>'damnificado'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'provincia_id' AS columna, 'provinciaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'provinciaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE provincia_id IS NULL AND coalesce(btrim(raw_data->>'provinciaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'canton_id' AS columna, 'cantonId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'cantonId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE canton_id IS NULL AND coalesce(btrim(raw_data->>'cantonId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'parroquia_id' AS columna, 'parroquiaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'parroquiaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE parroquia_id IS NULL AND coalesce(btrim(raw_data->>'parroquiaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_id' AS columna, 'edificacionId' AS campo_fuente, 'bigint' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_id IS NULL AND coalesce(btrim(raw_data->>'edificacionId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'tipo_edificacion_id' AS columna, 'tipoEdificacionId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'tipoEdificacionId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE tipo_edificacion_id IS NULL AND coalesce(btrim(raw_data->>'tipoEdificacionId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_nivel_danio_id' AS columna, 'edificacionNivelDanioId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionNivelDanioId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_nivel_danio_id IS NULL AND coalesce(btrim(raw_data->>'edificacionNivelDanioId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_coord_latitud' AS columna, 'edificacionCoordLatitud' AS campo_fuente, 'numeric' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionCoordLatitud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_coord_latitud IS NULL AND coalesce(btrim(raw_data->>'edificacionCoordLatitud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_coord_longitud' AS columna, 'edificacionCoordLongitud' AS campo_fuente, 'numeric' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionCoordLongitud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_coord_longitud IS NULL AND coalesce(btrim(raw_data->>'edificacionCoordLongitud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_coord_altitud' AS columna, 'edificacionCoordAltitud' AS campo_fuente, 'numeric' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionCoordAltitud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_coord_altitud IS NULL AND coalesce(btrim(raw_data->>'edificacionCoordAltitud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_cantidad_nucleos' AS columna, 'edificacionCantidadNucleos' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionCantidadNucleos', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_cantidad_nucleos IS NULL AND coalesce(btrim(raw_data->>'edificacionCantidadNucleos'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'ocupacion_edificacion_id' AS columna, 'ocupacionEdificacionId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'ocupacionEdificacionId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE ocupacion_edificacion_id IS NULL AND coalesce(btrim(raw_data->>'ocupacionEdificacionId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'edificacion_tipo_tenencia_id' AS columna, 'edificacionTipoTenenciaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edificacionTipoTenenciaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE edificacion_tipo_tenencia_id IS NULL AND coalesce(btrim(raw_data->>'edificacionTipoTenenciaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'actividad_economica_id' AS columna, 'actividadEconomicaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'actividadEconomicaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE actividad_economica_id IS NULL AND coalesce(btrim(raw_data->>'actividadEconomicaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'tipo_medio_vida_id' AS columna, 'tipoMedioVidaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'tipoMedioVidaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE tipo_medio_vida_id IS NULL AND coalesce(btrim(raw_data->>'tipoMedioVidaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'nivel_danio_medios_vida_id' AS columna, 'nivelDanioMediosVidaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'nivelDanioMediosVidaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE nivel_danio_medios_vida_id IS NULL AND coalesce(btrim(raw_data->>'nivelDanioMediosVidaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'escala_ingreso_mensual_id' AS columna, 'escalaIngresoMensualId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'escalaIngresoMensualId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE escala_ingreso_mensual_id IS NULL AND coalesce(btrim(raw_data->>'escalaIngresoMensualId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'informante_parentesco_id' AS columna, 'informanteParentescoId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'informanteParentescoId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE informante_parentesco_id IS NULL AND coalesce(btrim(raw_data->>'informanteParentescoId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr01_nucleo_familiar' AS tabla, 'jefe_familia_tiene_carnet' AS columna, 'jefeFamiliaTieneCarnet' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'jefeFamiliaTieneCarnet', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr01_nucleo_familiar
WHERE jefe_familia_tiene_carnet IS NULL AND coalesce(btrim(raw_data->>'jefeFamiliaTieneCarnet'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'nucleo_familiar_id' AS columna, 'nucleoFamiliarId' AS campo_fuente, 'bigint' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'nucleoFamiliarId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE nucleo_familiar_id IS NULL AND coalesce(btrim(raw_data->>'nucleoFamiliarId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'miembro_familiar_id' AS columna, 'miembroFamiliarId' AS campo_fuente, 'bigint' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'miembroFamiliarId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE miembro_familiar_id IS NULL AND coalesce(btrim(raw_data->>'miembroFamiliarId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'parentesco_id' AS columna, 'parentescoId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'parentescoId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE parentesco_id IS NULL AND coalesce(btrim(raw_data->>'parentescoId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'edad' AS columna, 'edad' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'edad', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE edad IS NULL AND coalesce(btrim(raw_data->>'edad'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'sexo_id' AS columna, 'sexo' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'sexo', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE sexo_id IS NULL AND coalesce(btrim(raw_data->>'sexo'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'tiene_carnet' AS columna, 'tieneCarnet' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'tieneCarnet', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE tiene_carnet IS NULL AND coalesce(btrim(raw_data->>'tieneCarnet'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'herido' AS columna, 'herido' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'herido', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE herido IS NULL AND coalesce(btrim(raw_data->>'herido'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'fallecido' AS columna, 'fallecido' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'fallecido', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE fallecido IS NULL AND coalesce(btrim(raw_data->>'fallecido'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'desaparecido' AS columna, 'desaparecido' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'desaparecido', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE desaparecido IS NULL AND coalesce(btrim(raw_data->>'desaparecido'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'embarazada' AS columna, 'embarazada' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'embarazada', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE embarazada IS NULL AND coalesce(btrim(raw_data->>'embarazada'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'en_lactancia' AS columna, 'enLactancia' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'enLactancia', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE en_lactancia IS NULL AND coalesce(btrim(raw_data->>'enLactancia'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'pais_id' AS columna, 'paisId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'paisId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE pais_id IS NULL AND coalesce(btrim(raw_data->>'paisId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'con_enfermedad_catastrofica' AS columna, 'conEnfermedadCatastrofica' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'conEnfermedadCatastrofica', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE con_enfermedad_catastrofica IS NULL AND coalesce(btrim(raw_data->>'conEnfermedadCatastrofica'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'afectacion_salud' AS columna, 'afectacionSalud' AS campo_fuente, 'boolean' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'afectacionSalud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE afectacion_salud IS NULL AND coalesce(btrim(raw_data->>'afectacionSalud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'discapacidad_id' AS columna, 'discapacidadId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'discapacidadId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE discapacidad_id IS NULL AND coalesce(btrim(raw_data->>'discapacidadId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr02_miembro_familiar' AS tabla, 'tipo_alojamiento_temporal_id' AS columna, 'tipoAlojamientoTemporalId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'tipoAlojamientoTemporalId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr02_miembro_familiar
WHERE tipo_alojamiento_temporal_id IS NULL AND coalesce(btrim(raw_data->>'tipoAlojamientoTemporalId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'evento_id' AS columna, 'idEvento' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'idEvento', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE evento_id IS NULL AND coalesce(btrim(raw_data->>'idEvento'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estado_evento_id' AS columna, 'estadoEventoId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estadoEventoId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estado_evento_id IS NULL AND coalesce(btrim(raw_data->>'estadoEventoId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'fecha_ocurrencia' AS columna, 'fechaOcurrencia' AS campo_fuente, 'timestamptz' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'fechaOcurrencia', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE fecha_ocurrencia IS NULL AND coalesce(btrim(raw_data->>'fechaOcurrencia'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'tipo_evento_id' AS columna, 'tipoEventoId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'tipoEventoId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE tipo_evento_id IS NULL AND coalesce(btrim(raw_data->>'tipoEventoId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'tipo_origen_evento_id' AS columna, 'tipoOrigenEventoId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'tipoOrigenEventoId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE tipo_origen_evento_id IS NULL AND coalesce(btrim(raw_data->>'tipoOrigenEventoId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'provincia_id' AS columna, 'provinciaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'provinciaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE provincia_id IS NULL AND coalesce(btrim(raw_data->>'provinciaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'canton_id' AS columna, 'cantonId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'cantonId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE canton_id IS NULL AND coalesce(btrim(raw_data->>'cantonId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'parroquia_id' AS columna, 'parroquiaId' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'parroquiaId', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE parroquia_id IS NULL AND coalesce(btrim(raw_data->>'parroquiaId'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'coord_latitud' AS columna, 'coordLatitud' AS campo_fuente, 'numeric' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'coordLatitud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE coord_latitud IS NULL AND coalesce(btrim(raw_data->>'coordLatitud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'coord_longitud' AS columna, 'coordLongitud' AS campo_fuente, 'numeric' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'coordLongitud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE coord_longitud IS NULL AND coalesce(btrim(raw_data->>'coordLongitud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'coord_altitud' AS columna, 'coordAltitud' AS campo_fuente, 'numeric' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'coordAltitud', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE coord_altitud IS NULL AND coalesce(btrim(raw_data->>'coordAltitud'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estimacion_total_poblacion' AS columna, 'estimacionTotalPoblacion' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estimacionTotalPoblacion', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estimacion_total_poblacion IS NULL AND coalesce(btrim(raw_data->>'estimacionTotalPoblacion'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estimacion_total_familias' AS columna, 'estimacionTotalFamilias' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estimacionTotalFamilias', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estimacion_total_familias IS NULL AND coalesce(btrim(raw_data->>'estimacionTotalFamilias'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estimacion_total_edificaciones' AS columna, 'estimacionTotalEdificaciones' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estimacionTotalEdificaciones', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estimacion_total_edificaciones IS NULL AND coalesce(btrim(raw_data->>'estimacionTotalEdificaciones'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estimacion_afectados_poblacion' AS columna, 'estimacionAfectadosPoblacion' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estimacionAfectadosPoblacion', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estimacion_afectados_poblacion IS NULL AND coalesce(btrim(raw_data->>'estimacionAfectadosPoblacion'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estimacion_afectados_familias' AS columna, 'estimacionAfectadosFamilias' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estimacionAfectadosFamilias', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estimacion_afectados_familias IS NULL AND coalesce(btrim(raw_data->>'estimacionAfectadosFamilias'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'estimacion_afectados_edificaciones' AS columna, 'estimacionAfectadosEdificaciones' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'estimacionAfectadosEdificaciones', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE estimacion_afectados_edificaciones IS NULL AND coalesce(btrim(raw_data->>'estimacionAfectadosEdificaciones'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
UNION ALL
SELECT 'sngr03_evento' AS tabla, 'total_nucleos' AS columna, 'totalNucleos' AS campo_fuente, 'integer' AS tipo,
       created_at::date AS dia_carga,
       regexp_replace(raw_data->>'totalNucleos', '[0-9]', '#', 'g') AS forma_del_valor, count(*) AS filas
FROM sngr03_evento
WHERE total_nucleos IS NULL AND coalesce(btrim(raw_data->>'totalNucleos'), '') <> ''
GROUP BY 1, 2, 3, 4, 5, 6
) x
ORDER BY tabla, columna, dia_carga, filas DESC;

-- 2) Campos sexo / sexoId de miembros: forma de cada uno por día de carga.
--    La fuente los enviaba con los nombres invertidos ('sexo' = id 1/2, 'sexoId' = Hombre/Mujer).
--    Si desde algún día llegan al revés, la fuente corrigió la inversión y el mapeo debe ajustarse.
SELECT created_at::date AS dia_carga,
       regexp_replace(coalesce(raw_data->>'sexo', '∅'), '[0-9]', '#', 'g')   AS forma_campo_sexo,
       regexp_replace(coalesce(raw_data->>'sexoId', '∅'), '[0-9]', '#', 'g') AS forma_campo_sexoId,
       count(*) AS filas,
       count(DISTINCT nucleo_familiar_id) AS nucleos
FROM sngr02_miembro_familiar
GROUP BY 1, 2, 3
ORDER BY 1, 4 DESC;

-- 3) Lo mismo pero solo en la versión VIGENTE de cada núcleo: cómo queda hoy la tabla para quien la consulta.
SELECT regexp_replace(coalesce(t.raw_data->>'sexo', '∅'), '[0-9]', '#', 'g')   AS forma_campo_sexo,
       regexp_replace(coalesce(t.raw_data->>'sexoId', '∅'), '[0-9]', '#', 'g') AS forma_campo_sexoId,
       count(*) AS filas, count(*) FILTER (WHERE t.sexo_id IS NULL) AS sexo_id_null
FROM sngr02_miembro_familiar t
WHERE t.version = (SELECT max(x.version) FROM sngr02_miembro_familiar x
                   WHERE x.nucleo_familiar_id = t.nucleo_familiar_id)
GROUP BY 1, 2
ORDER BY 3 DESC;
