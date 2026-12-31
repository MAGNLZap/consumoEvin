-- =====================================================================
-- SNGR · Evaluación Inicial de Necesidades (EVIN): tablas de información sngrNN_<entidad>.
-- GENERADO desde paquetes.toml: no editar a mano.
-- Ejecutar en el data lake y en cada réplica. PostgreSQL >= 12.
-- Histórico por registro: PK = id del registro + version; vigente = ended_at IS NULL.
-- Metadata en: version, created_at, ended_at, content_hash, raw_data.
-- =====================================================================

-- ---------------------------------------------------------------------
-- Paquete 8144 MTDH_SGR_EVENT_NUCLEOS_FAMILIARES
CREATE TABLE IF NOT EXISTS sngr01_nucleo_familiar (
    codigo_evento                            text NOT NULL,
    nucleo_familiar_id                       bigint NOT NULL,
    damnificado                              boolean,
    provincia_id                             integer,
    provincia                                text,
    canton_id                                integer,
    canton                                   text,
    parroquia_id                             integer,
    parroquia                                text,
    edificacion_id                           bigint,
    tipo_edificacion_id                      integer,
    tipo_edificacion                         text,
    tipo_edificacion_otro                    text,
    edificacion_nivel_danio_id               integer,
    edificacion_nivel_danio                  text,
    edificacion_sector                       text,
    edificacion_manzana                      text,
    edificacion_num_vivienda                 text,
    edificacion_direccion                    text,
    edificacion_coord_latitud                numeric,
    edificacion_coord_longitud               numeric,
    edificacion_coord_altitud                numeric,
    edificacion_cantidad_nucleos             integer,
    ocupacion_edificacion_id                 integer,
    edificacion_tipo_tenencia_id             integer,
    actividad_economica_id                   integer,
    tipo_medio_vida_id                       integer,
    nivel_danio_medios_vida_id               integer,
    escala_ingreso_mensual_id                integer,
    nivel_danio_electrodomesticos            text,
    nivel_danio_dormitorios                  text,
    nivel_danio_bienes_educativos            text,
    informante_cedula                        text,
    informante_parentesco_id                 integer,
    informante_parentesco                    text,
    informante_referencia                    text,
    informante_telefono                      text,
    jefe_familia_cedula                      text,
    jefe_familia_nombres                     text,
    jefe_familia_apellidos                   text,
    jefe_familia_tiene_carnet                boolean,
    version                                  integer NOT NULL,
    created_at                               timestamptz NOT NULL,
    ended_at                                 timestamptz,
    content_hash                             char(64) NOT NULL,
    raw_data                                 jsonb NOT NULL,
    CONSTRAINT pk_sngr01_nucleo_familiar PRIMARY KEY (codigo_evento, nucleo_familiar_id, version),
    CONSTRAINT ck_sngr01_nucleo_familiar_vigencia CHECK (version >= 1 AND ended_at >= created_at)
);
-- un solo vigente por id de la fuente
CREATE UNIQUE INDEX IF NOT EXISTS uq_sngr01_nucleo_familiar_vigente ON sngr01_nucleo_familiar (nucleo_familiar_id) WHERE ended_at IS NULL;
COMMENT ON TABLE sngr01_nucleo_familiar IS 'Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): núcleos familiares registrados en un evento adverso. Fuente: DINARDAP paquete 8144, consultado por código de evento. 1 fila = 1 núcleo familiar con su edificación, informante y jefe de familia. Histórico por registro: cada cambio de un núcleo familiar agrega una versión. Vigente = ended_at IS NULL.';
COMMENT ON COLUMN sngr01_nucleo_familiar.codigo_evento IS 'Código del evento consultado (parámetro de entrada; no viene en la respuesta). Ej: 2023-1803. [parámetro de entrada codigoEvento]';
COMMENT ON COLUMN sngr01_nucleo_familiar.nucleo_familiar_id IS 'Id del núcleo familiar en la fuente. Único dentro del evento. Se usa para consultar sus miembros (paquete 8143). [campo DINARDAP ''nucleoFamiliarId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.damnificado IS 'Indica si el núcleo es damnificado. [campo DINARDAP ''damnificado'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.provincia_id IS 'Id de la provincia. [campo DINARDAP ''provinciaId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.provincia IS 'Nombre de la provincia. [campo DINARDAP ''provincia'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.canton_id IS 'Id del cantón. [campo DINARDAP ''cantonId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.canton IS 'Nombre del cantón. [campo DINARDAP ''canton'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.parroquia_id IS 'Id de la parroquia. Puede venir vacío. [campo DINARDAP ''parroquiaId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.parroquia IS 'Nombre de la parroquia. Puede venir vacío. [campo DINARDAP ''parroquia'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_id IS 'Id de la edificación. Una edificación puede albergar varios núcleos. [campo DINARDAP ''edificacionId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.tipo_edificacion_id IS 'Id del tipo de edificación. [campo DINARDAP ''tipoEdificacionId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.tipo_edificacion IS 'Tipo de edificación: Casa/Villa, Departamento, Mediagua, Covacha, Choza, Rancho, Cuarto en inquilinato, Otro tipo. [campo DINARDAP ''tipoEdificacion'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.tipo_edificacion_otro IS 'Texto libre cuando el tipo de edificación es Otro. [campo DINARDAP ''tipoEdificacionOtro'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_nivel_danio_id IS 'Id del nivel de daño de la edificación. [campo DINARDAP ''edificacionNivelDanioId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_nivel_danio IS 'Nivel de daño: Afectada, Destruida, Sin afectación, No habitable, Pendiente de verificación, Zona de impacto/riesgo. [campo DINARDAP ''edificacionNivelDanio'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_sector IS 'Sector o comunidad de la edificación (texto libre). [campo DINARDAP ''edificacionSector'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_manzana IS 'Manzana (texto libre; valores como NN, NA, No aplica). [campo DINARDAP ''edificacionManzana'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_num_vivienda IS 'Número de vivienda (texto libre). [campo DINARDAP ''edificacionNumVivienda'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_direccion IS 'Dirección de la edificación (texto libre). [campo DINARDAP ''edificacionDireccion'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_coord_latitud IS 'Latitud (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. [campo DINARDAP ''edificacionCoordLatitud'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_coord_longitud IS 'Longitud (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. [campo DINARDAP ''edificacionCoordLongitud'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_coord_altitud IS 'Altitud (metros). Acepta ''msnm'' y, con msnm, el punto de miles (2.850 msnm = 2850); fuera de -500..7000 queda NULL con el original en raw_data. [campo DINARDAP ''edificacionCoordAltitud'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_cantidad_nucleos IS 'Cantidad de núcleos declarada en la edificación (dato de campo; no siempre coincide con los núcleos devueltos). [campo DINARDAP ''edificacionCantidadNucleos'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.ocupacion_edificacion_id IS 'Id de ocupación de la edificación (la fuente no envía descripción). [campo DINARDAP ''ocupacionEdificacionId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.edificacion_tipo_tenencia_id IS 'Id del tipo de tenencia de la edificación (sin descripción en la fuente). [campo DINARDAP ''edificacionTipoTenenciaId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.actividad_economica_id IS 'Id de la actividad económica del núcleo (sin descripción en la fuente). [campo DINARDAP ''actividadEconomicaId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.tipo_medio_vida_id IS 'Id del tipo de medio de vida (sin descripción en la fuente). [campo DINARDAP ''tipoMedioVidaId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.nivel_danio_medios_vida_id IS 'Id del nivel de daño a los medios de vida (sin descripción; casi siempre vacío). [campo DINARDAP ''nivelDanioMediosVidaId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.escala_ingreso_mensual_id IS 'Id de la escala de ingreso mensual (sin descripción en la fuente). [campo DINARDAP ''escalaIngresoMensualId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.nivel_danio_electrodomesticos IS 'Daño a electrodomésticos: Sin afectación, Afectación parcial, Pérdida total. [campo DINARDAP ''nivelDanioElectrodomesticos'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.nivel_danio_dormitorios IS 'Daño a dormitorios: Sin afectación, Afectación parcial, Pérdida total. [campo DINARDAP ''nivelDanioDormitorios'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.nivel_danio_bienes_educativos IS 'Daño a bienes educativos: Sin afectación, Afectación parcial, Pérdida total. [campo DINARDAP ''nivelDanioBienesEducativos'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.informante_cedula IS 'DATO PERSONAL. Cédula de quien informó. Texto para conservar ceros a la izquierda. [campo DINARDAP ''informanteCedula'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.informante_parentesco_id IS 'Id del parentesco del informante con el jefe de familia. [campo DINARDAP ''informanteParentescoId'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.informante_parentesco IS 'Parentesco del informante: Jefe/a de familia, Cónyuge, Hijo/hija, Madre/Padre. [campo DINARDAP ''informanteParentesco'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.informante_referencia IS 'DATO PERSONAL. Referencia de ubicación o contacto del informante (texto libre). [campo DINARDAP ''informanteReferencia'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.informante_telefono IS 'DATO PERSONAL. Teléfono del informante. [campo DINARDAP ''informanteTelefono'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.jefe_familia_cedula IS 'DATO PERSONAL. Cédula del jefe de familia. Texto para conservar ceros a la izquierda. [campo DINARDAP ''jefeFamiliaCedula'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.jefe_familia_nombres IS 'DATO PERSONAL. Nombres del jefe de familia. [campo DINARDAP ''jefeFamiliaNombres'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.jefe_familia_apellidos IS 'DATO PERSONAL. Apellidos del jefe de familia. [campo DINARDAP ''jefeFamiliaApellidos'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.jefe_familia_tiene_carnet IS 'Indica si el jefe de familia tiene carnet de discapacidad. [campo DINARDAP ''jefeFamiliaTieneCarnet'']';
COMMENT ON COLUMN sngr01_nucleo_familiar.version IS 'METADATA DEL PROCESO. Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr01_nucleo_familiar.created_at IS 'METADATA DEL PROCESO. Fecha y hora en que se guardó esta versión del registro (inicio de vigencia).';
COMMENT ON COLUMN sngr01_nucleo_familiar.ended_at IS 'METADATA DEL PROCESO. Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente.';
COMMENT ON COLUMN sngr01_nucleo_familiar.content_hash IS 'METADATA DEL PROCESO. SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta ni del cruce sexo/sexoId).';
COMMENT ON COLUMN sngr01_nucleo_familiar.raw_data IS 'METADATA DEL PROCESO. Fila tal cual llegó de DINARDAP (campo -> valor en texto, nombres originales). Respaldo de la conversión de tipos y registro de campos no mapeados.';

-- ---------------------------------------------------------------------
-- Paquete 8143 MTDH_SNGR_EVENT_MIEM_FAMILIARES
CREATE TABLE IF NOT EXISTS sngr02_miembro_familiar (
    nucleo_familiar_id                       bigint NOT NULL,
    miembro_familiar_id                      bigint NOT NULL,
    cedula                                   text,
    nombres                                  text,
    apellidos                                text,
    parentesco_id                            integer,
    parentesco                               text,
    edad                                     integer,
    sexo_id                                  integer,
    sexo                                     text,
    tiene_carnet                             boolean,
    herido                                   boolean,
    fallecido                                boolean,
    desaparecido                             boolean,
    embarazada                               boolean,
    en_lactancia                             boolean,
    pais_id                                  integer,
    pais                                     text,
    con_enfermedad_catastrofica              boolean,
    afectacion_salud                         boolean,
    discapacidad_id                          integer,
    discapacidad                             text,
    tipo_alojamiento_temporal_id             integer,
    tipo_alojamiento_temporal                text,
    tipo_alojamiento_numero_contacto         text,
    tipo_alojamiento_temporal_direccion      text,
    version                                  integer NOT NULL,
    created_at                               timestamptz NOT NULL,
    ended_at                                 timestamptz,
    content_hash                             char(64) NOT NULL,
    raw_data                                 jsonb NOT NULL,
    CONSTRAINT pk_sngr02_miembro_familiar PRIMARY KEY (nucleo_familiar_id, miembro_familiar_id, version),
    CONSTRAINT ck_sngr02_miembro_familiar_vigencia CHECK (version >= 1 AND ended_at >= created_at)
);
-- un solo vigente por id de la fuente
CREATE UNIQUE INDEX IF NOT EXISTS uq_sngr02_miembro_familiar_vigente ON sngr02_miembro_familiar (miembro_familiar_id) WHERE ended_at IS NULL;
COMMENT ON TABLE sngr02_miembro_familiar IS 'Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): miembros (personas) de un núcleo familiar registrado en un evento adverso. Fuente: DINARDAP paquete 8143, consultado por id de núcleo familiar. 1 fila = 1 persona. Histórico por registro: cada cambio de un miembro agrega una versión. Vigente = ended_at IS NULL.';
COMMENT ON COLUMN sngr02_miembro_familiar.nucleo_familiar_id IS 'Id del núcleo familiar consultado. Vincula con sngr01_nucleo_familiar.nucleo_familiar_id. [campo DINARDAP ''nucleoFamiliarId'']';
COMMENT ON COLUMN sngr02_miembro_familiar.miembro_familiar_id IS 'Id de la persona en la fuente. [campo DINARDAP ''miembroFamiliarId'']';
COMMENT ON COLUMN sngr02_miembro_familiar.cedula IS 'DATO PERSONAL. Cédula de la persona. Frecuentemente vacía (menores o sin documento). [campo DINARDAP ''cedula'']';
COMMENT ON COLUMN sngr02_miembro_familiar.nombres IS 'DATO PERSONAL. Nombres. [campo DINARDAP ''nombres'']';
COMMENT ON COLUMN sngr02_miembro_familiar.apellidos IS 'DATO PERSONAL. Apellidos. [campo DINARDAP ''apellidos'']';
COMMENT ON COLUMN sngr02_miembro_familiar.parentesco_id IS 'Id del parentesco con el jefe de familia. [campo DINARDAP ''parentescoId'']';
COMMENT ON COLUMN sngr02_miembro_familiar.parentesco IS 'Parentesco con el jefe de familia: Jefe/a de familia, Cónyuge, Hijo/hija, Otro pariente. Vacío con frecuencia. [campo DINARDAP ''parentesco'']';
COMMENT ON COLUMN sngr02_miembro_familiar.edad IS 'Edad en años. [campo DINARDAP ''edad'']';
COMMENT ON COLUMN sngr02_miembro_familiar.sexo_id IS 'Id del sexo: 1 = Hombre, 2 = Mujer. La fuente lo envió en el campo ''sexo'' hasta el 19-12-2026 y en ''sexoId'' desde el 20-12-2026: se toma el que tiene forma de id. [campo DINARDAP ''sexo'', o ''sexoId'' cuando la fuente los envía cruzados: se asigna según la forma del valor]';
COMMENT ON COLUMN sngr02_miembro_familiar.sexo IS 'Sexo: Hombre / Mujer. La fuente lo envió en el campo ''sexoId'' hasta el 19-12-2026 y en ''sexo'' desde el 20-12-2026: se toma el que tiene forma de texto. [campo DINARDAP ''sexoId'', o ''sexo'' cuando la fuente los envía cruzados: se asigna según la forma del valor]';
COMMENT ON COLUMN sngr02_miembro_familiar.tiene_carnet IS 'Indica si tiene carnet de discapacidad. [campo DINARDAP ''tieneCarnet'']';
COMMENT ON COLUMN sngr02_miembro_familiar.herido IS 'Indica si resultó herido en el evento. [campo DINARDAP ''herido'']';
COMMENT ON COLUMN sngr02_miembro_familiar.fallecido IS 'Indica si falleció en el evento. [campo DINARDAP ''fallecido'']';
COMMENT ON COLUMN sngr02_miembro_familiar.desaparecido IS 'Indica si está desaparecido. [campo DINARDAP ''desaparecido'']';
COMMENT ON COLUMN sngr02_miembro_familiar.embarazada IS 'Indica si está embarazada. [campo DINARDAP ''embarazada'']';
COMMENT ON COLUMN sngr02_miembro_familiar.en_lactancia IS 'Indica si está en período de lactancia. [campo DINARDAP ''enLactancia'']';
COMMENT ON COLUMN sngr02_miembro_familiar.pais_id IS 'Id del país de nacionalidad. [campo DINARDAP ''paisId'']';
COMMENT ON COLUMN sngr02_miembro_familiar.pais IS 'Nacionalidad. Ej: Ecuatoriano/a. [campo DINARDAP ''pais'']';
COMMENT ON COLUMN sngr02_miembro_familiar.con_enfermedad_catastrofica IS 'Indica si tiene enfermedad catastrófica. [campo DINARDAP ''conEnfermedadCatastrofica'']';
COMMENT ON COLUMN sngr02_miembro_familiar.afectacion_salud IS 'Indica si tiene afectación de salud. [campo DINARDAP ''afectacionSalud'']';
COMMENT ON COLUMN sngr02_miembro_familiar.discapacidad_id IS 'Id del tipo de discapacidad. [campo DINARDAP ''discapacidadId'']';
COMMENT ON COLUMN sngr02_miembro_familiar.discapacidad IS 'Tipo de discapacidad. [campo DINARDAP ''discapacidad'']';
COMMENT ON COLUMN sngr02_miembro_familiar.tipo_alojamiento_temporal_id IS 'Id del tipo de alojamiento temporal. [campo DINARDAP ''tipoAlojamientoTemporalId'']';
COMMENT ON COLUMN sngr02_miembro_familiar.tipo_alojamiento_temporal IS 'Tipo de alojamiento temporal. Ej: En el mismo lote/vivienda. [campo DINARDAP ''tipoAlojamientoTemporal'']';
COMMENT ON COLUMN sngr02_miembro_familiar.tipo_alojamiento_numero_contacto IS 'DATO PERSONAL. Teléfono de contacto en el alojamiento temporal. [campo DINARDAP ''tipoAlojamientoNumeroContacto'']';
COMMENT ON COLUMN sngr02_miembro_familiar.tipo_alojamiento_temporal_direccion IS 'Dirección del alojamiento temporal. [campo DINARDAP ''tipoAlojamientoTemporalDireccion'']';
COMMENT ON COLUMN sngr02_miembro_familiar.version IS 'METADATA DEL PROCESO. Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr02_miembro_familiar.created_at IS 'METADATA DEL PROCESO. Fecha y hora en que se guardó esta versión del registro (inicio de vigencia).';
COMMENT ON COLUMN sngr02_miembro_familiar.ended_at IS 'METADATA DEL PROCESO. Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente.';
COMMENT ON COLUMN sngr02_miembro_familiar.content_hash IS 'METADATA DEL PROCESO. SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta ni del cruce sexo/sexoId).';
COMMENT ON COLUMN sngr02_miembro_familiar.raw_data IS 'METADATA DEL PROCESO. Fila tal cual llegó de DINARDAP (campo -> valor en texto, nombres originales). Respaldo de la conversión de tipos y registro de campos no mapeados.';

-- ---------------------------------------------------------------------
-- Paquete 8145 MTDH_SGR_EVENT_FUENT253
CREATE TABLE IF NOT EXISTS sngr03_evento (
    codigo_evento                            text NOT NULL,
    evento_id                                integer,
    codigo_evento_fuente                     text,
    estado_evento_id                         integer,
    estado_evento                            text,
    fecha_ocurrencia                         timestamptz,
    tipo_evento_id                           integer,
    tipo_evento                              text,
    tipo_origen_evento_id                    integer,
    tipo_origen_evento                       text,
    nombre_origen                            text,
    descripcion                              text,
    desarrollo                               text,
    amenazas_futuras                         text,
    recomendaciones                          text,
    provincia_id                             integer,
    provincia                                text,
    canton_id                                integer,
    canton                                   text,
    parroquia_id                             integer,
    parroquia                                text,
    coord_latitud                            numeric,
    coord_longitud                           numeric,
    coord_altitud                            numeric,
    direccion                                text,
    lugar_cercano                            text,
    cultura_predominante                     text,
    estimacion_total_poblacion               integer,
    estimacion_total_familias                integer,
    estimacion_total_edificaciones           integer,
    estimacion_afectados_poblacion           integer,
    estimacion_afectados_familias            integer,
    estimacion_afectados_edificaciones       integer,
    total_nucleos                            integer,
    version                                  integer NOT NULL,
    created_at                               timestamptz NOT NULL,
    ended_at                                 timestamptz,
    content_hash                             char(64) NOT NULL,
    raw_data                                 jsonb NOT NULL,
    CONSTRAINT pk_sngr03_evento PRIMARY KEY (codigo_evento, version),
    CONSTRAINT ck_sngr03_evento_vigencia CHECK (version >= 1 AND ended_at >= created_at)
);
-- un solo vigente por id de la fuente
CREATE UNIQUE INDEX IF NOT EXISTS uq_sngr03_evento_vigente ON sngr03_evento (codigo_evento) WHERE ended_at IS NULL;
COMMENT ON TABLE sngr03_evento IS 'Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): cabecera del evento adverso (entidad ''SGR EVENTO''). Fuente: DINARDAP paquete 8145 (FUENT253), consultado por código de evento. 1 fila = 1 evento: tipo, estado, fecha, ubicación de referencia, descripción y estimaciones. Es el padre lógico de sngr01_nucleo_familiar (mismo codigo_evento). Histórico por registro: cada cambio de un evento agrega una versión. Vigente = ended_at IS NULL.';
COMMENT ON COLUMN sngr03_evento.codigo_evento IS 'Código del evento consultado (parámetro de entrada). Une con sngr01_nucleo_familiar.codigo_evento. Ej: 2023-1803. [parámetro de entrada codigoEvento]';
COMMENT ON COLUMN sngr03_evento.evento_id IS 'Id interno del evento en la fuente. [campo DINARDAP ''idEvento'']';
COMMENT ON COLUMN sngr03_evento.codigo_evento_fuente IS 'Código del evento tal como lo devuelve la fuente (debe coincidir con codigo_evento). [campo DINARDAP ''codigoEvento'']';
COMMENT ON COLUMN sngr03_evento.estado_evento_id IS 'Id del estado del evento. [campo DINARDAP ''estadoEventoId'']';
COMMENT ON COLUMN sngr03_evento.estado_evento IS 'Estado del evento. Ej: Cerrado. [campo DINARDAP ''estadoEvento'']';
COMMENT ON COLUMN sngr03_evento.fecha_ocurrencia IS 'Fecha y hora de ocurrencia del evento (la fuente la envía con zona horaria). [campo DINARDAP ''fechaOcurrencia'']';
COMMENT ON COLUMN sngr03_evento.tipo_evento_id IS 'Id del tipo de evento. [campo DINARDAP ''tipoEventoId'']';
COMMENT ON COLUMN sngr03_evento.tipo_evento IS 'Tipo de evento. Ej: Sismo, Inundación. [campo DINARDAP ''tipoEvento'']';
COMMENT ON COLUMN sngr03_evento.tipo_origen_evento_id IS 'Id del tipo de origen del evento. [campo DINARDAP ''tipoOrigenEventoId'']';
COMMENT ON COLUMN sngr03_evento.tipo_origen_evento IS 'Tipo de origen del evento. Ej: Natural, Antrópico, Otro. [campo DINARDAP ''tipoOrigenEvento'']';
COMMENT ON COLUMN sngr03_evento.nombre_origen IS 'Nombre del origen del evento (texto libre). [campo DINARDAP ''nombreOrigen'']';
COMMENT ON COLUMN sngr03_evento.descripcion IS 'Descripción corta del evento (texto libre). [campo DINARDAP ''descripcion'']';
COMMENT ON COLUMN sngr03_evento.desarrollo IS 'Narrativa del desarrollo del evento (texto libre). [campo DINARDAP ''desarrollo'']';
COMMENT ON COLUMN sngr03_evento.amenazas_futuras IS 'Amenazas futuras identificadas (texto libre). [campo DINARDAP ''amenazasFuturas'']';
COMMENT ON COLUMN sngr03_evento.recomendaciones IS 'Recomendaciones (texto libre). [campo DINARDAP ''recomendaciones'']';
COMMENT ON COLUMN sngr03_evento.provincia_id IS 'Id de la provincia de referencia del evento (p. ej. epicentro); los núcleos pueden estar en otras provincias. [campo DINARDAP ''provinciaId'']';
COMMENT ON COLUMN sngr03_evento.provincia IS 'Provincia de referencia del evento. [campo DINARDAP ''provincia'']';
COMMENT ON COLUMN sngr03_evento.canton_id IS 'Id del cantón de referencia del evento. [campo DINARDAP ''cantonId'']';
COMMENT ON COLUMN sngr03_evento.canton IS 'Cantón de referencia del evento. [campo DINARDAP ''canton'']';
COMMENT ON COLUMN sngr03_evento.parroquia_id IS 'Id de la parroquia de referencia del evento. [campo DINARDAP ''parroquiaId'']';
COMMENT ON COLUMN sngr03_evento.parroquia IS 'Parroquia de referencia del evento. [campo DINARDAP ''parroquia'']';
COMMENT ON COLUMN sngr03_evento.coord_latitud IS 'Latitud del evento (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. [campo DINARDAP ''coordLatitud'']';
COMMENT ON COLUMN sngr03_evento.coord_longitud IS 'Longitud del evento (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. [campo DINARDAP ''coordLongitud'']';
COMMENT ON COLUMN sngr03_evento.coord_altitud IS 'Altitud del evento (metros). Acepta ''msnm'' y, con msnm, el punto de miles (2.850 msnm = 2850); fuera de -500..7000 queda NULL con el original en raw_data. [campo DINARDAP ''coordAltitud'']';
COMMENT ON COLUMN sngr03_evento.direccion IS 'Dirección de referencia del evento (texto libre). [campo DINARDAP ''direccion'']';
COMMENT ON COLUMN sngr03_evento.lugar_cercano IS 'Lugar cercano de referencia (texto libre). [campo DINARDAP ''lugarCercano'']';
COMMENT ON COLUMN sngr03_evento.cultura_predominante IS 'Cultura predominante en la zona afectada. [campo DINARDAP ''culturaPredominante'']';
COMMENT ON COLUMN sngr03_evento.estimacion_total_poblacion IS 'Estimación de la población total de la zona. [campo DINARDAP ''estimacionTotalPoblacion'']';
COMMENT ON COLUMN sngr03_evento.estimacion_total_familias IS 'Estimación del total de familias de la zona. [campo DINARDAP ''estimacionTotalFamilias'']';
COMMENT ON COLUMN sngr03_evento.estimacion_total_edificaciones IS 'Estimación del total de edificaciones de la zona. [campo DINARDAP ''estimacionTotalEdificaciones'']';
COMMENT ON COLUMN sngr03_evento.estimacion_afectados_poblacion IS 'Estimación de población afectada. [campo DINARDAP ''estimacionAfectadosPoblacion'']';
COMMENT ON COLUMN sngr03_evento.estimacion_afectados_familias IS 'Estimación de familias afectadas. [campo DINARDAP ''estimacionAfectadosFamilias'']';
COMMENT ON COLUMN sngr03_evento.estimacion_afectados_edificaciones IS 'Estimación de edificaciones afectadas. [campo DINARDAP ''estimacionAfectadosEdificaciones'']';
COMMENT ON COLUMN sngr03_evento.total_nucleos IS 'Total de núcleos familiares del evento según la fuente. Control: debe coincidir con las filas vigentes (ended_at IS NULL) de sngr01_nucleo_familiar del mismo codigo_evento. [campo DINARDAP ''totalNucleos'']';
COMMENT ON COLUMN sngr03_evento.version IS 'METADATA DEL PROCESO. Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro.';
COMMENT ON COLUMN sngr03_evento.created_at IS 'METADATA DEL PROCESO. Fecha y hora en que se guardó esta versión del registro (inicio de vigencia).';
COMMENT ON COLUMN sngr03_evento.ended_at IS 'METADATA DEL PROCESO. Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente.';
COMMENT ON COLUMN sngr03_evento.content_hash IS 'METADATA DEL PROCESO. SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta ni del cruce sexo/sexoId).';
COMMENT ON COLUMN sngr03_evento.raw_data IS 'METADATA DEL PROCESO. Fila tal cual llegó de DINARDAP (campo -> valor en texto, nombres originales). Respaldo de la conversión de tipos y registro de campos no mapeados.';
