# Diccionario de datos · Evaluación Inicial de Necesidades (EVIN)

Datos de la **Evaluación Inicial de Necesidades (EVIN)** que se levanta tras un evento adverso. La información pertenece a la **Secretaría Nacional de Gestión de Riesgos (SNGR)**, de ahí el prefijo `sngr` de las tablas, y se obtiene mediante el interoperador v2 de DINARDAP.

> Generado desde `paquetes.toml` el 21-12-2026 con `consumo diccionario`. No editar a mano.

| Tabla | Paquete DINARDAP | Clave de consulta | Llave primaria |
|---|---|---|---|
| `sngr01_nucleo_familiar` | 8144 MTDH_SGR_EVENT_NUCLEOS_FAMILIARES | codigo_evento | codigo_evento, version, row_num |
| `sngr02_miembro_familiar` | 8143 MTDH_SNGR_EVENT_MIEM_FAMILIARES | nucleo_familiar_id | nucleo_familiar_id, version, row_num |
| `sngr03_evento` | 8145 MTDH_SGR_EVENT_FUENT253 | codigo_evento | codigo_evento, version, row_num |

## `sngr01_nucleo_familiar`

Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): núcleos familiares registrados en un evento adverso. Fuente: DINARDAP paquete 8144, consultado por código de evento. 1 fila = 1 núcleo familiar con su edificación, informante y jefe de familia. Histórico append-only: la versión vigente de un evento es la de mayor version.

| # | Columna | Tipo | Origen | Descripción |
|---|---|---|---|---|
| 1 | `codigo_evento` (PK) | text | parámetro `codigoEvento` | Código del evento consultado (parámetro de entrada; no viene en la respuesta). Ej: 2023-1803. |
| 2 | `nucleo_familiar_id` | bigint | `nucleoFamiliarId` | Id del núcleo familiar en la fuente. Único dentro del evento. Se usa para consultar sus miembros (paquete 8143). |
| 3 | `damnificado` | boolean | `damnificado` | Indica si el núcleo es damnificado. |
| 4 | `provincia_id` | integer | `provinciaId` | Id de la provincia. |
| 5 | `provincia` | text | `provincia` | Nombre de la provincia. |
| 6 | `canton_id` | integer | `cantonId` | Id del cantón. |
| 7 | `canton` | text | `canton` | Nombre del cantón. |
| 8 | `parroquia_id` | integer | `parroquiaId` | Id de la parroquia. Puede venir vacío. |
| 9 | `parroquia` | text | `parroquia` | Nombre de la parroquia. Puede venir vacío. |
| 10 | `edificacion_id` | bigint | `edificacionId` | Id de la edificación. Una edificación puede albergar varios núcleos. |
| 11 | `tipo_edificacion_id` | integer | `tipoEdificacionId` | Id del tipo de edificación. |
| 12 | `tipo_edificacion` | text | `tipoEdificacion` | Tipo de edificación: Casa/Villa, Departamento, Mediagua, Covacha, Choza, Rancho, Cuarto en inquilinato, Otro tipo. |
| 13 | `tipo_edificacion_otro` | text | `tipoEdificacionOtro` | Texto libre cuando el tipo de edificación es Otro. |
| 14 | `edificacion_nivel_danio_id` | integer | `edificacionNivelDanioId` | Id del nivel de daño de la edificación. |
| 15 | `edificacion_nivel_danio` | text | `edificacionNivelDanio` | Nivel de daño: Afectada, Destruida, Sin afectación, No habitable, Pendiente de verificación, Zona de impacto/riesgo. |
| 16 | `edificacion_sector` | text | `edificacionSector` | Sector o comunidad de la edificación (texto libre). |
| 17 | `edificacion_manzana` | text | `edificacionManzana` | Manzana (texto libre; valores como NN, NA, No aplica). |
| 18 | `edificacion_num_vivienda` | text | `edificacionNumVivienda` | Número de vivienda (texto libre). |
| 19 | `edificacion_direccion` | text | `edificacionDireccion` | Dirección de la edificación (texto libre). |
| 20 | `edificacion_coord_latitud` | numeric | `edificacionCoordLatitud` | Latitud (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. |
| 21 | `edificacion_coord_longitud` | numeric | `edificacionCoordLongitud` | Longitud (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. |
| 22 | `edificacion_coord_altitud` | numeric | `edificacionCoordAltitud` | Altitud (metros). Acepta 'msnm' y, con msnm, el punto de miles (2.850 msnm = 2850); fuera de -500..7000 queda NULL con el original en raw_data. |
| 23 | `edificacion_cantidad_nucleos` | integer | `edificacionCantidadNucleos` | Cantidad de núcleos declarada en la edificación (dato de campo; no siempre coincide con los núcleos devueltos). |
| 24 | `ocupacion_edificacion_id` | integer | `ocupacionEdificacionId` | Id de ocupación de la edificación (la fuente no envía descripción). |
| 25 | `edificacion_tipo_tenencia_id` | integer | `edificacionTipoTenenciaId` | Id del tipo de tenencia de la edificación (sin descripción en la fuente). |
| 26 | `actividad_economica_id` | integer | `actividadEconomicaId` | Id de la actividad económica del núcleo (sin descripción en la fuente). |
| 27 | `tipo_medio_vida_id` | integer | `tipoMedioVidaId` | Id del tipo de medio de vida (sin descripción en la fuente). |
| 28 | `nivel_danio_medios_vida_id` | integer | `nivelDanioMediosVidaId` | Id del nivel de daño a los medios de vida (sin descripción; casi siempre vacío). |
| 29 | `escala_ingreso_mensual_id` | integer | `escalaIngresoMensualId` | Id de la escala de ingreso mensual (sin descripción en la fuente). |
| 30 | `nivel_danio_electrodomesticos` | text | `nivelDanioElectrodomesticos` | Daño a electrodomésticos: Sin afectación, Afectación parcial, Pérdida total. |
| 31 | `nivel_danio_dormitorios` | text | `nivelDanioDormitorios` | Daño a dormitorios: Sin afectación, Afectación parcial, Pérdida total. |
| 32 | `nivel_danio_bienes_educativos` | text | `nivelDanioBienesEducativos` | Daño a bienes educativos: Sin afectación, Afectación parcial, Pérdida total. |
| 33 | `informante_cedula` | text | `informanteCedula` | DATO PERSONAL. Cédula de quien informó. Texto para conservar ceros a la izquierda. |
| 34 | `informante_parentesco_id` | integer | `informanteParentescoId` | Id del parentesco del informante con el jefe de familia. |
| 35 | `informante_parentesco` | text | `informanteParentesco` | Parentesco del informante: Jefe/a de familia, Cónyuge, Hijo/hija, Madre/Padre. |
| 36 | `informante_referencia` | text | `informanteReferencia` | DATO PERSONAL. Referencia de ubicación o contacto del informante (texto libre). |
| 37 | `informante_telefono` | text | `informanteTelefono` | DATO PERSONAL. Teléfono del informante. |
| 38 | `jefe_familia_cedula` | text | `jefeFamiliaCedula` | DATO PERSONAL. Cédula del jefe de familia. Texto para conservar ceros a la izquierda. |
| 39 | `jefe_familia_nombres` | text | `jefeFamiliaNombres` | DATO PERSONAL. Nombres del jefe de familia. |
| 40 | `jefe_familia_apellidos` | text | `jefeFamiliaApellidos` | DATO PERSONAL. Apellidos del jefe de familia. |
| 41 | `jefe_familia_tiene_carnet` | boolean | `jefeFamiliaTieneCarnet` | Indica si el jefe de familia tiene carnet de discapacidad. |

## `sngr02_miembro_familiar`

Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): miembros (personas) de un núcleo familiar registrado en un evento adverso. Fuente: DINARDAP paquete 8143, consultado por id de núcleo familiar. 1 fila = 1 persona. Histórico append-only: la versión vigente de un núcleo es la de mayor version.

| # | Columna | Tipo | Origen | Descripción |
|---|---|---|---|---|
| 1 | `nucleo_familiar_id` (PK) | bigint | `nucleoFamiliarId` | Id del núcleo familiar consultado. Vincula con sngr01_nucleo_familiar.nucleo_familiar_id. |
| 2 | `miembro_familiar_id` | bigint | `miembroFamiliarId` | Id de la persona en la fuente. |
| 3 | `cedula` | text | `cedula` | DATO PERSONAL. Cédula de la persona. Frecuentemente vacía (menores o sin documento). |
| 4 | `nombres` | text | `nombres` | DATO PERSONAL. Nombres. |
| 5 | `apellidos` | text | `apellidos` | DATO PERSONAL. Apellidos. |
| 6 | `parentesco_id` | integer | `parentescoId` | Id del parentesco con el jefe de familia. |
| 7 | `parentesco` | text | `parentesco` | Parentesco con el jefe de familia: Jefe/a de familia, Cónyuge, Hijo/hija, Otro pariente. Vacío con frecuencia. |
| 8 | `edad` | integer | `edad` | Edad en años. |
| 9 | `sexo_id` | integer | `sexo` o `sexoId` (según la forma del valor) | Id del sexo: 1 = Hombre, 2 = Mujer. La fuente lo envió en el campo 'sexo' hasta el 19-12-2026 y en 'sexoId' desde el 20-12-2026: se toma el que tiene forma de id. |
| 10 | `sexo` | text | `sexoId` o `sexo` (según la forma del valor) | Sexo: Hombre / Mujer. La fuente lo envió en el campo 'sexoId' hasta el 19-12-2026 y en 'sexo' desde el 20-12-2026: se toma el que tiene forma de texto. |
| 11 | `tiene_carnet` | boolean | `tieneCarnet` | Indica si tiene carnet de discapacidad. |
| 12 | `herido` | boolean | `herido` | Indica si resultó herido en el evento. |
| 13 | `fallecido` | boolean | `fallecido` | Indica si falleció en el evento. |
| 14 | `desaparecido` | boolean | `desaparecido` | Indica si está desaparecido. |
| 15 | `embarazada` | boolean | `embarazada` | Indica si está embarazada. |
| 16 | `en_lactancia` | boolean | `enLactancia` | Indica si está en período de lactancia. |
| 17 | `pais_id` | integer | `paisId` | Id del país de nacionalidad. |
| 18 | `pais` | text | `pais` | Nacionalidad. Ej: Ecuatoriano/a. |
| 19 | `con_enfermedad_catastrofica` | boolean | `conEnfermedadCatastrofica` | Indica si tiene enfermedad catastrófica. |
| 20 | `afectacion_salud` | boolean | `afectacionSalud` | Indica si tiene afectación de salud. |
| 21 | `discapacidad_id` | integer | `discapacidadId` | Id del tipo de discapacidad. |
| 22 | `discapacidad` | text | `discapacidad` | Tipo de discapacidad. |
| 23 | `tipo_alojamiento_temporal_id` | integer | `tipoAlojamientoTemporalId` | Id del tipo de alojamiento temporal. Ver catálogo de la fuente abajo. |
| 24 | `tipo_alojamiento_temporal` | text | `tipoAlojamientoTemporal` | Tipo de alojamiento temporal. Ej: En el mismo lote/vivienda. |
| 25 | `tipo_alojamiento_numero_contacto` | text | `tipoAlojamientoNumeroContacto` | DATO PERSONAL. Teléfono de contacto en el alojamiento temporal. |
| 26 | `tipo_alojamiento_temporal_direccion` | text | `tipoAlojamientoTemporalDireccion` | Dirección del alojamiento temporal. |

## `sngr03_evento`

Evaluación Inicial de Necesidades (EVIN) de la Secretaría Nacional de Gestión de Riesgos (SNGR): cabecera del evento adverso (entidad 'SGR EVENTO'). Fuente: DINARDAP paquete 8145 (FUENT253), consultado por código de evento. 1 fila = 1 evento: tipo, estado, fecha, ubicación de referencia, descripción y estimaciones. Es el padre lógico de sngr01_nucleo_familiar (mismo codigo_evento). Histórico append-only: la versión vigente es la de mayor version.

| # | Columna | Tipo | Origen | Descripción |
|---|---|---|---|---|
| 1 | `codigo_evento` (PK) | text | parámetro `codigoEvento` | Código del evento consultado (parámetro de entrada). Une con sngr01_nucleo_familiar.codigo_evento. Ej: 2023-1803. |
| 2 | `evento_id` | integer | `idEvento` | Id interno del evento en la fuente. |
| 3 | `codigo_evento_fuente` | text | `codigoEvento` | Código del evento tal como lo devuelve la fuente (debe coincidir con codigo_evento). |
| 4 | `estado_evento_id` | integer | `estadoEventoId` | Id del estado del evento. |
| 5 | `estado_evento` | text | `estadoEvento` | Estado del evento. Ej: Cerrado. |
| 6 | `fecha_ocurrencia` | timestamptz | `fechaOcurrencia` | Fecha y hora de ocurrencia del evento (la fuente la envía con zona horaria). |
| 7 | `tipo_evento_id` | integer | `tipoEventoId` | Id del tipo de evento. |
| 8 | `tipo_evento` | text | `tipoEvento` | Tipo de evento. Ej: Sismo, Inundación. |
| 9 | `tipo_origen_evento_id` | integer | `tipoOrigenEventoId` | Id del tipo de origen del evento. |
| 10 | `tipo_origen_evento` | text | `tipoOrigenEvento` | Tipo de origen del evento. Ej: Natural, Antrópico, Otro. |
| 11 | `nombre_origen` | text | `nombreOrigen` | Nombre del origen del evento (texto libre). |
| 12 | `descripcion` | text | `descripcion` | Descripción corta del evento (texto libre). |
| 13 | `desarrollo` | text | `desarrollo` | Narrativa del desarrollo del evento (texto libre). |
| 14 | `amenazas_futuras` | text | `amenazasFuturas` | Amenazas futuras identificadas (texto libre). |
| 15 | `recomendaciones` | text | `recomendaciones` | Recomendaciones (texto libre). |
| 16 | `provincia_id` | integer | `provinciaId` | Id de la provincia de referencia del evento (p. ej. epicentro); los núcleos pueden estar en otras provincias. |
| 17 | `provincia` | text | `provincia` | Provincia de referencia del evento. |
| 18 | `canton_id` | integer | `cantonId` | Id del cantón de referencia del evento. |
| 19 | `canton` | text | `canton` | Cantón de referencia del evento. |
| 20 | `parroquia_id` | integer | `parroquiaId` | Id de la parroquia de referencia del evento. |
| 21 | `parroquia` | text | `parroquia` | Parroquia de referencia del evento. |
| 22 | `coord_latitud` | numeric | `coordLatitud` | Latitud del evento (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. |
| 23 | `coord_longitud` | numeric | `coordLongitud` | Longitud del evento (grados decimales, WGS84 supuesto). Acepta coma decimal, ° y grados-minutos-segundos (S/O = negativo); lo ambiguo queda NULL con el original en raw_data. |
| 24 | `coord_altitud` | numeric | `coordAltitud` | Altitud del evento (metros). Acepta 'msnm' y, con msnm, el punto de miles (2.850 msnm = 2850); fuera de -500..7000 queda NULL con el original en raw_data. |
| 25 | `direccion` | text | `direccion` | Dirección de referencia del evento (texto libre). |
| 26 | `lugar_cercano` | text | `lugarCercano` | Lugar cercano de referencia (texto libre). |
| 27 | `cultura_predominante` | text | `culturaPredominante` | Cultura predominante en la zona afectada. |
| 28 | `estimacion_total_poblacion` | integer | `estimacionTotalPoblacion` | Estimación de la población total de la zona. |
| 29 | `estimacion_total_familias` | integer | `estimacionTotalFamilias` | Estimación del total de familias de la zona. |
| 30 | `estimacion_total_edificaciones` | integer | `estimacionTotalEdificaciones` | Estimación del total de edificaciones de la zona. |
| 31 | `estimacion_afectados_poblacion` | integer | `estimacionAfectadosPoblacion` | Estimación de población afectada. |
| 32 | `estimacion_afectados_familias` | integer | `estimacionAfectadosFamilias` | Estimación de familias afectadas. |
| 33 | `estimacion_afectados_edificaciones` | integer | `estimacionAfectadosEdificaciones` | Estimación de edificaciones afectadas. |
| 34 | `total_nucleos` | integer | `totalNucleos` | Total de núcleos familiares del evento según la fuente. Control: debe coincidir con las filas de sngr01_nucleo_familiar del mismo codigo_evento y versión vigente. |

## Cómo se enlazan las tablas

```
sngr03_evento ──codigo_evento (1→N)──▶ sngr01_nucleo_familiar ──nucleo_familiar_id (1→N)──▶ sngr02_miembro_familiar
```

| Desde | Hacia | Columna | Cardinalidad | Qué significa |
|---|---|---|---|---|
| `sngr03_evento` | `sngr01_nucleo_familiar` | `codigo_evento` | 1 → N | Un evento tiene muchos núcleos familiares. Los dos paquetes (8145 y 8144) se consultan con el mismo código de evento. |
| `sngr01_nucleo_familiar` | `sngr02_miembro_familiar` | `nucleo_familiar_id` | 1 → N | Un núcleo tiene muchas personas. El 8143 se consulta con cada nucleo_familiar_id que devuelve el 8144. |

- **Versión vigente.** Cada tabla se versiona por su propia clave (evento: codigo_evento; núcleos: codigo_evento; miembros: nucleo_familiar_id). Para unir, tomar la versión mayor de cada una, como en el SQL.
- **Control de completitud.** sngr03_evento.total_nucleos debe ser igual a los núcleos de sngr01 en su versión vigente. Si los miembros cargados son menos, faltan núcleos cuyo 8143 falló (ver logs).
- **Ubicación.** La provincia, cantón y parroquia del evento son de referencia (zona del evento). Para analizar la afectación usar la ubicación de cada núcleo.
- **Fecha.** fecha_ocurrencia llega como medianoche UTC: para la fecha del evento usar (fecha_ocurrencia AT TIME ZONE 'UTC')::date; en hora de Ecuador se ve como el día anterior.

```sql
-- Un evento con sus núcleos y personas, tomando la versión vigente de cada tabla
WITH ev AS (SELECT * FROM sngr03_evento e
            WHERE version = (SELECT max(version) FROM sngr03_evento WHERE codigo_evento = e.codigo_evento)),
     nu AS (SELECT * FROM sngr01_nucleo_familiar n
            WHERE version = (SELECT max(version) FROM sngr01_nucleo_familiar WHERE codigo_evento = n.codigo_evento)),
     mi AS (SELECT * FROM sngr02_miembro_familiar m
            WHERE version = (SELECT max(version) FROM sngr02_miembro_familiar WHERE nucleo_familiar_id = m.nucleo_familiar_id))
SELECT ev.codigo_evento, ev.tipo_evento, ev.total_nucleos,
       count(DISTINCT nu.nucleo_familiar_id) AS nucleos_cargados,
       count(mi.miembro_familiar_id)         AS personas_cargadas
FROM ev
JOIN nu      ON nu.codigo_evento = ev.codigo_evento
LEFT JOIN mi ON mi.nucleo_familiar_id = nu.nucleo_familiar_id
GROUP BY 1, 2, 3;
```

## Catálogos explicativos de la fuente

Definiciones entregadas por la SNGR para interpretar códigos. Solo documentación: los datos se guardan tal como llegan.

### `sngr02_miembro_familiar.tipo_alojamiento_temporal_id`

- **Fuente:** 254 · paquete 8143 · variable `tipoAlojamientoTemporalId`
- **Descripción:** Identifica el tipo de alojamiento o lugar de permanencia de la persona afectada.
- **Tipo de respuesta:** Entero, asociado al catálogo de tipos de alojamiento temporal.

| Código | Categoría (según la fuente) |
|---|---|
| 6 | Se desconoce su ubicación. |
| 7 | Permanece en su vivienda. |
| 8 | Permanece en otra propiedad. |
| 9 | Permanece en alojamiento temporal. |
| 10 | Permanece en casa de acogida. |
| 11 | Permanece en refugio espontáneo. |

La variable permite diferenciar las condiciones de permanencia de la población afectada, incluyendo a las personas que permanecen en sus viviendas, otras propiedades, alojamientos temporales, casas de acogida o refugios espontáneos.

Según la SNGR, esta información contribuye a la caracterización de la población afectada y al desarrollo de las acciones institucionales de la estrategia de contención emocional.

**Observado en los datos cargados:**

| Código | Texto que llega | Personas |
|---|---|---|
| 1 | En el mismo lote/vivienda | 2 129 |
| 2 | En casa de acogida | 499 |
| 3 | En albergue | 146 |
| 4 | En refugio | 61 |
| 5 | Otra vivienda de su propiedad | 62 |
| 6 | Se desconoce su ubicación | 8 |

> ⚠ Evento 2023-1803, versión vigente, 2 905 personas (18-12-2026). Los datos usan los códigos 1 a 6 y solo el 6 coincide con la definición; los códigos 7 a 11 no aparecen. Parece otra versión del catálogo: hasta confirmarlo con la SNGR, no traducir los códigos con esta tabla y usar el texto de la columna tipo_alojamiento_temporal, que llega en cada fila.

## Columnas de metadata (en todas las tablas)

| Columna | Tipo | Descripción |
|---|---|---|
| `version` | integer | Versión de la carga para la clave de consulta (1, 2, 3...). Se crea una versión nueva solo si el contenido devuelto por DINARDAP cambió. La vigente es la mayor. |
| `created_at` | timestamptz | Fecha y hora en que se guardó esta versión. Igual para todas las filas de la misma versión. |
| `row_num` | integer | Posición de la fila dentro de la respuesta DINARDAP (1..n). |
| `content_hash` | char(64) | SHA-256 del contenido completo de la respuesta (independiente del orden de las filas). Igual en todas las filas de la versión; si la siguiente consulta da el mismo hash no se inserta nada. |
| `raw_data` | jsonb | Fila tal cual llegó de DINARDAP (campo -> valor en texto, nombres originales). Respaldo de la conversión de tipos y registro de campos no mapeados. |
