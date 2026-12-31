# Los datos: qué son, cómo se relacionan y qué tan confiables son

Base: evento real **2023-1803**, cargas completas del 18-12-2026 (8145: el evento; 8144: 1 089 núcleos; 8143: 2 905 personas de 1 001 núcleos). Cifras agregadas; ningún dato personal aquí.
Detalle columna por columna: `docs/DICCIONARIO_DATOS.md` (generado). Explicación visual: página "Modelo de datos EVIN".

## 1. El dominio

La **Secretaría Nacional de Gestión de Riesgos (SNGR)** levanta en campo la **Evaluación Inicial de Necesidades (EVIN)**: registra, para cada **evento adverso** (inundación, deslave…), las **edificaciones** afectadas, los **núcleos familiares** que viven en ellas y las **personas** de cada núcleo. DINARDAP expone esos registros como paquetes de interoperabilidad.

```
8145 → sngr03_evento                1 fila = 1 evento (cabecera: tipo, estado, fecha, ubicación de referencia, total_nucleos)
 │   por codigo_evento (1 → N)
 └─ 8144 → sngr01_nucleo_familiar   1 fila = 1 núcleo (+ su edificación, informante y jefe de familia)
      │   por nucleo_familiar_id (1 → N)
      └─ 8143 → sngr02_miembro_familiar   1 fila = 1 persona del núcleo
```

Orden de consulta (desde el 18-12-2026): la entrada es `consumo consultar 8145 <codigo_evento>`, igual que el modelo lógico: el evento (8145) es el **padre**, la cascada consulta el 8144 con el mismo `codigoEvento` y luego el 8143 por cada `nucleoFamiliarId`. El 8144 toma el código del **parámetro**, no de la respuesta del 8145: si el evento falla, los núcleos se consultan igual. Entrar por `consultar 8144` sigue siendo válido (núcleos y miembros, sin cabecera).

| Paquete | Entrada | Devuelve | Volumen observado | Tiempo |
|---|---|---|---|---|
| 8144 núcleos | `codigoEvento` | 40 campos por núcleo; **no incluye el código de evento** (lo agrega el proceso en `codigo_evento`) | 1 089 filas, 3.3 MB | ~3.7 s |
| 8143 miembros | `nucleoFamiliarId` | 26 campos por persona | 1–6 personas por núcleo (≈2.3 de media) | ~0.2 s |
| 8145 evento | `codigoEvento` | Entidad `SGR EVENTO`: 33 campos, 1 fila; sin datos personales | 1 fila, ≈2.8 KB | ~3 s |

La cascada completa de un evento = 1 consulta a 8145 + 1 a 8144 + 1 por núcleo a 8143, menos los núcleos con fallo persistente (fault 13/14 en sus 2 últimas ejecuciones), que se omiten 7 días: en 2023-1803 son 86, cada uno tardaba ≈3 s en fallar. Medido el 18-12-2026: ≈0.41 s por consulta que responde bien y ≈3 s por cada fault 13/14; la cascada completa tardó ≈12,5 min y, omitiendo los fallos persistentes, se estima en **≈8 min**. El tope de 120/min (0.5 s de media) es el límite real: optimizar es hacer menos consultas, no más rápidas. No se ha probado el límite del servicio a propósito; en ≈190 consultas seguidas sin pausa no hubo señales de bloqueo.

## 2. Llaves y granularidad

| Tabla | Clave de consulta | Id del registro (versiona) | Observado |
|---|---|---|---|
| sngr01_nucleo_familiar | `codigo_evento` | `nucleo_familiar_id` | único dentro del evento |
| sngr02_miembro_familiar | `nucleo_familiar_id` | `miembro_familiar_id` | único dentro del núcleo; el `nucleoFamiliarId` devuelto siempre coincide con el consultado |
| sngr03_evento | `codigo_evento` | `codigo_evento` (y `evento_id` interno de la fuente) | 1 fila por evento; `codigo_evento_fuente` = `codigo_evento` |

- `edificacion_id` agrupa núcleos: 1 066 edificaciones distintas para 1 089 núcleos.
- Relación evento → núcleos: por valor (`codigo_evento`). Núcleo → miembros: por valor (`nucleo_familiar_id`). Sin FK física porque todas las tablas guardan varias versiones y hay eventos con núcleos cuya cabecera la fuente no entrega; la relación la cuida el proceso.
- **Control de completitud**: `sngr03_evento.total_nucleos` debe ser igual al número de filas vigentes de `sngr01_nucleo_familiar` del mismo evento. En 2023-1803: **1 089 = 1 089** ✔.
- **Llave primaria** = clave de consulta + id del registro + `version`. Cada evento, núcleo o persona lleva sus propias versiones: si cambia uno, solo ese agrega fila.
- **Vigente** = `ended_at IS NULL` (como mucho una fila por id). No usar `max(version)`: un registro que la fuente dejó de enviar conserva su última versión, ya terminada.
- **Cómo estaba en una fecha** = `created_at <= fecha AND (ended_at IS NULL OR ended_at > fecha)`. Son las fechas de nuestras cargas, no las del sistema de la SNGR.
- **Qué significa `ended_at`**: con una versión posterior, el registro cambió; sin ella, la fuente dejó de enviarlo.

## 3. Semántica de la fuente (cómo interpretar)

- Todo llega como **texto**; el proceso tipa según `paquetes.toml`. Vacío → NULL. Booleanos llegan `true`/`false`.
- **`sexo` y `sexoId` vienen invertidos en 8143**: `sexo` trae el id (1 = Hombre, 2 = Mujer) y `sexoId` la descripción. En la tabla quedan corregidos como `sexo_id` (integer) y `sexo` (text).
- Muchos catálogos llegan **solo como id sin descripción**: `ocupacion_edificacion_id`, `edificacion_tipo_tenencia_id`, `actividad_economica_id`, `tipo_medio_vida_id`, `nivel_danio_medios_vida_id`, `escala_ingreso_mensual_id`. No inventar significados; pedir los catálogos a la fuente.
- Otros catálogos sí traen id + texto (provincia, cantón, parroquia, tipo de edificación, nivel de daño, parentesco, alojamiento).
- **Catálogos explicativos de la fuente** (`catalogos.toml`, solo documentación; salen en el diccionario). Primero: `tipo_alojamiento_temporal_id` (8143, fuente 254), «tipo de alojamiento o lugar de permanencia de la persona afectada». La SNGR lo define con los códigos **6 a 11** (6 se desconoce su ubicación · 7 su vivienda · 8 otra propiedad · 9 alojamiento temporal · 10 casa de acogida · 11 refugio espontáneo), pero **los datos cargados usan 1 a 6** con otros textos (1 En el mismo lote/vivienda 2 129 · 2 En casa de acogida 499 · 3 En albergue 146 · 4 En refugio 61 · 5 Otra vivienda de su propiedad 62 · 6 Se desconoce su ubicación 8; 2 905 personas). Solo el 6 coincide. Mientras la SNGR no lo aclare, **no traducir códigos con esa definición**: usar el texto de `tipo_alojamiento_temporal`, que llega en cada fila.
- `edificacion_cantidad_nucleos` es lo **declarado en campo**, no un conteo; no coincide con los núcleos devueltos en 238 casos. No usarlo como control.
- Cédulas y teléfonos se guardan como texto (ceros a la izquierda).
- **Ubicación del evento ≠ ubicación de los núcleos**: el 8145 da una ubicación *de referencia* (en 2023-1803: EL ORO / BALAO / BALAO, la zona del sismo), pero **ningún** núcleo está en Balao: 1 045 están en Machala, 39 en El Guabo y 5 en Cuenca. Para análisis territorial de afectación usar la provincia/cantón/parroquia de **cada núcleo**, no la del evento.
- **`fecha_ocurrencia` llega como medianoche UTC** (`2023-03-18T00:00:00+00:00`): la fuente parece guardar solo la fecha. Se guarda fiel como `timestamptz`, pero **vista en hora de Ecuador (UTC−5) aparece como el día anterior a las 19:00**. Para la fecha del evento usar `(fecha_ocurrencia AT TIME ZONE 'UTC')::date`.
- En 2023-1803 el 8145 trae vacíos: coordenadas, dirección, lugar cercano, amenazas futuras, recomendaciones, cultura predominante y **todas las estimaciones** (población, familias, edificaciones). Con un solo evento no se sabe si es la norma.
- La respuesta es **estable** en contenido: dos consultas seguidas dieron los mismos datos. El **orden** de las filas puede variar y no es un cambio: `content_hash` se calcula por registro. No hay campos volátiles (fechas de consulta) que generen versiones falsas.

## 4. Calidad observada (para reportar o tener en cuenta)

| Hallazgo | Magnitud | Implicación |
|---|---|---|
| Núcleos cuyo 8143 falla **siempre** (fault 13 «fuente inactiva», fault 14, o fault sin código) | Cascada completa 18-12: **87 de 1 089 (8%)**: 58 fault 13 + 29 fault 14; 79 con id < 7000 y 8 con id ≥ 7000. Además 2 núcleos responden OK **sin filas** (sin miembros registrados). Reintentar no cambia nada | Registros rotos en la fuente. El proceso los informa y sigue; reportar ids a DINARDAP |
| 8144 respondió fault 13 el 17-12 y OK el 18-12 | — | El fault 13 también puede ser transitorio a nivel de paquete |
| **Valores de relleno** en texto libre: `S/N`, `SN`, `Sn`, `N/A`, `NA`, `N.A`, `N/R`, `S/M`, `S/L`, `NN`, `.`, `Ninguna`, `No aplica`… (incluso `𝑆𝑛` en letras Unicode matemáticas) | ≈900 en 1 089 núcleos, sobre todo `edificacion_manzana` y `edificacion_num_vivienda`; también dirección, sector y referencia del informante | Se guardan **tal cual** (decisión 18-12: no transformar hasta analizar el universo de valores de cada campo). También aparecen `0`, `00`, `000` en manzana (160 núcleos). Pendiente: perfil de valores y reglas de limpieza validadas |
| 8143 con **fault 05** «error no determinado» (primera carga real, 18-12) | 8 de 20, intercalados con respuestas OK | **Transitorio**: el mismo id respondió bien minutos después. El proceso lo reintenta una vez al final de la ejecución (60 s después) |
| 8143 con **fault sin código** `java.lang.String cannot be cast to ...Paquete` (error interno de DINARDAP) | 1 de 20 (núcleo 4903, que antes respondió OK) | **Transitorio**: se reintenta una vez al final de la ejecución |
| 8143 con **filas sin ningún campo** (`<fila>` vacía) | 1 de 20 (núcleo 4626) | **Transitorio**: minutos después llegó completo (26 campos). Desde el 18-12 se rechaza como error `INCOMPLETA` y no se guarda |
| Núcleos de AZUAY/CUENCA sin parroquia en un evento de El Oro | 5 | Revisar con la fuente si pertenecen al evento |
| Coordenadas fuera de la zona (lat hasta 0.33, lon hasta −75.7) | algunos puntos | Validar antes de mapear |
| Cédula de jefe con < 10 dígitos | 13 | Posible pérdida de ceros en la fuente |
| Jefe de familia vacío | 38 núcleos (3.5%); en 16 el informante dice ser el jefe | Usar `informante_*` como respaldo |
| `parentesco` vacío en miembros | ~43% de las personas | Limita análisis por rol familiar |
| `nivel_danio_medios_vida_id` | 99% vacío | Poco útil hoy |

Distribuciones de referencia (evento 2023-1803): EL ORO 99.5% (MACHALA 96%, EL GUABO 4%); damnificado 43%; daño de edificación: Afectada 71%, Destruida 26%; tipo: Casa/Villa 64%.

## 5. Riesgos de interpretación

- **Versión ≠ evento nuevo**: una versión nueva solo dice que la fuente cambió algo para esa clave. Para saber qué, comparar `raw_data` entre versiones.
- **Ausencia ≠ cero**: si un núcleo falla en 8143, no tiene filas en `sngr02_miembro_familiar`. No significa que no tenga miembros. Ver `logs/procesos_*.jsonl`.
- **Una respuesta vacía no se registra**: si un núcleo pasa a devolver 0 filas, su última versión con datos sigue siendo la vigente. Está en la lista de decisiones abiertas.
- **Datos personales** (cédula, nombres, teléfonos, referencias): están marcados en los comentarios de columna. Aplica LOPDP.

## 6. Preguntas abiertas sobre los datos

1. ¿Catálogos de los 6 ids sin descripción?
2. ¿Por qué ~10% de los núcleos antiguos (id < 7000) fallan en 8143?
3. 8145: ¿las estimaciones y coordenadas del evento vienen siempre vacías? ¿`fecha_ocurrencia` es siempre medianoche (solo fecha)? ¿La ubicación del evento es el epicentro? (La fuente registra el cantón BALAO bajo la provincia EL ORO; verificar con la SNGR.)
4. ¿Los 5 núcleos de Cuenca pertenecen realmente al evento 2023-1803?
4b. `tipoAlojamientoTemporalId`: la definición de la fuente 254 usa los códigos 6–11 y los datos 1–6. ¿Es otra versión del catálogo? ¿Desde qué fecha o evento aplica cada una?
5. ¿Las coordenadas están en WGS84?
