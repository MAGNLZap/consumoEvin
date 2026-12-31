# Guía básica de comandos

Cómo correr el consumo de la **Evaluación Inicial de Necesidades (EVIN)** de la SNGR desde DINARDAP hacia el data lake y sus réplicas.

## 0. Antes de empezar

Todos los comandos se ejecutan en **PowerShell**, desde la carpeta del proyecto:

```powershell
cd C:\Proyectos\ConsumoEvin
```

El programa se llama `consumo` y vive en el entorno virtual: `.\.venv\Scripts\consumo`.

> **Ojo con Bash.** En Bash (Git Bash, o `!` dentro de Claude Code) las barras `\` se borran y el comando no se encuentra. Ahí se escribe con `/` y `.exe`: `.venv/Scripts/consumo.exe estado`. En esta PC el Bash de Git suele fallar: preferir PowerShell.

La configuración está en `.env`. Nunca se comparte ni se sube al repositorio, porque tiene credenciales:

| Variable | Qué es |
|---|---|
| `DINARDAP_USUARIO`, `DINARDAP_CLAVE` | Acceso al servicio de DINARDAP |
| `DATALAKE_DSN` | Conexión al **data lake**, la única base donde escribe el proceso |
| `REPLICAS` | Nombres de las **réplicas**, separados por coma (vacío = sin réplicas) |
| `REPLICA_<NOMBRE>` | Conexión de cada réplica. Ejemplo: `REPLICAS=local_stage` → `REPLICA_LOCAL_STAGE=postgresql://...` |
| `REPLICA_<NOMBRE>_TIPO` | Qué recibe la réplica: `completa` (todo el histórico; por defecto) o `vigente` (solo lo más actualizado, una fila por registro). Ejemplo: `REPLICA_LOCAL_STAGE_TIPO=vigente` |

## 1. Comprobar que todo está listo

```powershell
.\.venv\Scripts\consumo conexiones
```

Prueba el data lake y cada réplica: conexión, esquema, que existan las tablas y que el usuario tenga permiso para leer e insertar. **No escribe nada ni consulta a DINARDAP.** Si algo falla, dice qué hacer. Úsalo siempre que cambies el `.env`.

```powershell
.\.venv\Scripts\consumo estado
```

Muestra cuántas filas, claves y versiones hay en cada tabla del data lake, y cuándo fue la última carga.

## 2. Mirar un paquete sin guardar nada

```powershell
.\.venv\Scripts\consumo probar 8143 4925
```

Hace **una** consulta a DINARDAP y muestra la estructura de la respuesta y un perfil de cada campo. **No toca ninguna base.** Guarda el XML en `muestras/`, que contiene datos personales, así que no se comparte.

- `--filas 0`: no imprime filas de ejemplo.

### 2b. Buscar códigos de evento (8145) sin guardar nada en la base

No hay un servicio que liste los eventos: el 8145 solo responde a un código exacto. `explorar` prueba códigos candidatos, una consulta a la vez, con el mismo ritmo seguro del proceso, y **anota cada respuesta**. No toca ninguna base.

```powershell
.\.venv\Scripts\consumo explorar 8145 --desde 2026-01-01 --hasta 2026-01-31        # un mes (31 consultas)
.\.venv\Scripts\consumo explorar 8145 --anio 2026 --max 100                        # el año, de 100 en 100
.\.venv\Scripts\consumo explorar 8145 --serie 2026-{:04d} 1 200                    # correlativos 2026-0001 … 2026-0200
.\.venv\Scripts\consumo explorar 8145 --serie 2026-{:04d} 2500 5000 --paso 10      # muestreo: 1 de cada 10 números
.\.venv\Scripts\consumo explorar 8145 --codigos 2026-0102-1 2026-0102-2            # códigos exactos
.\.venv\Scripts\consumo explorar 8145 --resumen                                    # ver lo acumulado, sin consultar
.\.venv\Scripts\consumo explorar 8145 --eventos                                    # CSV solo con los eventos hallados
```

- **Formato del código**: lo observado (2023) es `AAAA-NNNN`, un **correlativo anual que crece con la fecha** (2023-1401 ocurrió el 15-03, 2023-2709 el 24-04); `2023-1803` ↔ 18-03 fue casualidad. Por eso conviene `--serie` (y `--paso` para muestrear). `--anio/--desde/--hasta` arman códigos con forma de fecha (`--formato`, def. `%Y-%d%m`).
- **Reanudable**: lo que ya respondió *existe* o *no existe* no se vuelve a consultar. Si se corta (Ctrl+C, `--max`, freno), relanzar el mismo comando sigue donde quedó.
- **Tope**: `--max` consultas por ejecución (def. 50).
- **Freno**: se detiene de inmediato con fault 13 (fuente inactiva) o credenciales rechazadas, y tras 3 fallas reales seguidas (`--errores-seguidos`). Un *no existe* no es falla.
- **Resultados**: `logs/exploracion_8145.jsonl` (todo, acumulativo, para análisis), `logs/exploracion_8145.csv` (una fila por código probado) y `logs/exploracion_8145_eventos.csv` (**solo los eventos encontrados en todas las pruebas, con todos sus campos**, ordenados por año y número; para compartir). Los CSV se regeneran desde el JSONL en cada ejecución o con `--eventos`. El 8145 no trae datos personales.

## 3. Cargar datos (el comando principal)

```powershell
.\.venv\Scripts\consumo consultar 8145 2023-1803
```

Consulta el evento y sigue la **cascada**, de padre a hijos:

1. **8145** cabecera del evento (tipo, estado, fecha, total de núcleos) → tabla `sngr03_evento`
2. **8144** núcleos familiares del evento → tabla `sngr01_nucleo_familiar`
3. **8143** miembros de **cada** núcleo → tabla `sngr02_miembro_familiar`
4. Al final, sincroniza las réplicas.

Si el 8145 falla, los núcleos y miembros se consultan igual (el 8144 usa el mismo código de evento, no la respuesta del 8145).
Entrar por `consultar 8144 <codigo_evento>` sigue funcionando: trae núcleos y miembros, sin la cabecera del evento.

En cada consulta:

| Lo que devuelve DINARDAP | Lo que hace |
|---|---|
| Un núcleo o persona nuevo | Lo inserta |
| Un registro que cambió | Inserta una **versión nueva solo de ese registro**; la anterior se conserva con fecha de fin (`ended_at`) |
| Un registro que ya no viene | Le pone fecha de fin; no se borra. Si llegan menos núcleos que los que declara el evento, no se termina ninguno |
| Los mismos datos, aunque en otro orden | **Nada**: "SIN CAMBIOS" |
| Un error | **Nada** en la base: lo explica en pantalla y en `logs/` |

Un evento completo (≈1 100 consultas) tardaba **≈12,5 minutos**; desde que se omiten los núcleos que fallan siempre, **≈8 minutos** (≈1 010 consultas). Las pausas son a propósito, para no bloquear DINARDAP.

Opciones útiles:

| Opción | Para qué | Ejemplo |
|---|---|---|
| `--limite-cascada N` | Prueba rápida: solo los primeros N núcleos | `consultar 8145 2023-1803 --limite-cascada 20` |
| `--sin-cascada` | Solo el paquete indicado, sin consultar sus hijos | `consultar 8143 4925 --sin-cascada` |
| `--sin-replica` | Cargar solo en el data lake; las réplicas se sincronizan después | `consultar 8145 2023-1803 --sin-replica` |
| `--incluir-fallidos` | Consultar también los núcleos que fallan siempre (por defecto se omiten 7 días) | `consultar 8145 2023-1803 --incluir-fallidos` |

Un núcleo suelto: `.\.venv\Scripts\consumo consultar 8143 4925`

### 3b. Cargar muchos eventos de un archivo (lote)

```powershell
.\.venv\Scripts\consumo lote codigos.txt --max-codigos 5   # prueba corta
.\.venv\Scripts\consumo lote codigos.txt                   # todo el archivo; relanzar retoma donde quedó
.\.venv\Scripts\consumo lote codigos.txt --hasta 06:00     # no empieza eventos nuevos después de las 06:00
.\.venv\Scripts\consumo lote codigos.txt --reintentar-errores   # repasa los que terminaron con errores
```

- **Archivo**: un código por línea (`.txt`, la línea entera), o un `.csv` del que se toma la primera columna. Los valores se envían **tal cual** (también los de formato raro: si la fuente los rechaza, queda en logs y novedades). Solo se ignoran líneas vacías, las que empiezan con `#` y la primera línea si no tiene números (encabezado). Los repetidos se cargan una vez. Sirve copiar la columna del Excel al Bloc de notas.
- **Cada código** se carga exactamente como `consultar` (misma cascada, mismas tablas, mismos registros en `logs/procesos_*.jsonl`, con el campo `lote`). Lo cargado a mano el lote lo ve como "SIN CAMBIOS", y al revés.
- **Un solo proceso**: el ritmo seguro (pausa y tope por minuto) rige para todo el lote, no se reinicia en cada código.
- **Paralelo (opcional)**: con `RITMO_PARALELO_MAX=2` o `3` en el `.env`, las consultas de miembros (8143) de cada evento van hasta 2–3 a la vez. La pausa y el tope por minuto se **comparten** entre todas (con 3, el tope por minuto pasa a ser el límite real). Solo la llamada a DINARDAP va en paralelo: guardar en la BD, logs, avance, novedades y freno siguen en un solo hilo y en el mismo orden que en secuencia. Ante cualquier señal de saturación (reintento por red o HTTP 429/5xx, o error de servicio) baja solo a 1 durante 15 min y luego vuelve. Si algo detiene (freno, Ctrl+C), lo que estaba en vuelo se descarta sin guardar y el código queda pendiente. Si DINARDAP rechaza las credenciales, se detiene: bajar a `RITMO_PARALELO_MAX=1` y relanzar.
- **Avance**: después de cada código, una barra `[████░░░░] 37/1540 (2 %) · ✔ 2026-09430 OK · 24 consultas · 9s · faltan ~3 h 10 min (fin ~20/12 04:30)`.
- **Retomar**: cada código terminado queda en `logs/lote_<archivo>.jsonl`. Si se corta (Ctrl+C, apagón, freno), relanzar el mismo comando sigue con lo pendiente. Al relanzar no se repiten las consultas de miembros respondidas en las últimas 12 h (`--saltar-horas`, 0 = repetir todo): las bien respondidas ya están en el data lake y los fault 13/14 recientes siguen contando como error del código (con `--reintentar-errores` esos sí se repiten). Así, un evento grande que quedó a medias no se vuelve a consultar entero. El código que estaba en curso se rehace; lo ya guardado sale "SIN CAMBIOS".
- **Novedades**: `logs/lote_<archivo>_novedades.csv` (para Excel) lista los códigos con errores, fallidos o con consultas sin filas, con el detalle de cada error.
- **Réplicas**: se sincronizan cada 50 códigos (`--sincronizar-cada`) y al final. Si una réplica falla, el lote sigue y se avisa; luego `consumo replicar`.
- **Errores de la fuente no lo detienen**: fault 13/14 o el HTTP 500 de la institución quedan en logs y novedades, y el lote sigue con lo demás. Tampoco se omiten por "fallo persistente": cada corrida vuelve a intentar todo lo que falló (la espera de 7 días solo aplica a `consultar`).
- **DINARDAP caído o saturado → pausa y sigue**: con 5 errores de servicio seguidos (red, HTTP, respuesta vacía; cuentan aunque crucen de un código a otro), o con el 80 % de errores de servicio en los últimos 20 códigos, el lote hace una **pausa de desfogue** de 60 s (`RITMO_PAUSA_FRENO_SEG`), luego 2, 4, 8 y 15 min si sigue mal, y rehace el código frenado (lo ya guardado sale "SIN CAMBIOS"). Un código limpio reinicia la cuenta.
- **Se detiene solo** (lo hecho queda guardado y sincronizado) si: DINARDAP rechaza las credenciales; tras 5 pausas seguidas sin mejora (≈ 31 min); 10 códigos seguidos fallidos por errores de servicio; o el data lake no puede guardar. Una conexión perdida al data lake se reintenta una vez antes de detener.
- **Mientras corre**, `consultar`, `lote` y `replicar` en otra ventana se niegan ("Hay otra ejecución de consumo en curso") sin tocar nada; `estado` y `verificar` sí funcionan (solo leen).
- **Tiempo aproximado**: `(2 × códigos + núcleos totales) / 120` minutos.

### 3c. Coherencia de las columnas con `raw_data`

```powershell
.\.venv\Scripts\consumo coherencia                              # solo lee: ¿columnas = mapeo actual de raw_data?
.\.venv\Scripts\consumo coherencia --sql logs\coherencia.sql    # además escribe el SQL de corrección
.\.venv\Scripts\consumo coherencia --base local_stage           # lo mismo en una réplica
```

Cuando mejora el mapeo (p. ej. `sexo`/`sexoId` según la forma del valor, coordenadas con coma), las filas ya cargadas no se corrigen al volver a consultar: el contenido no cambió y sale «SIN CAMBIOS». El SQL generado cambia **solo columnas tipadas** (nunca `raw_data`, `version`, `created_at`, `ended_at` ni `content_hash`) y solo donde la columna aún tiene el valor anterior, así que repetirlo no hace nada. Ejecutarlo con `psql` **solo en el data lake** y luego llevar la corrección a las réplicas:

```powershell
.\.venv\Scripts\consumo replicar --reparar        # copia lo que falta y recopia las cargas con columnas distintas
.\.venv\Scripts\consumo verificar --completo      # compara todas las columnas: debe decir «idéntica» en cada réplica
```

El `replicar` normal y el `verificar` normal solo comparan la identidad, el contenido y la vigencia (`version`, `created_at`, `ended_at`, `content_hash`) y no ven una corrección de columnas. `--reparar` vuelve a copiar cada carga distinta (borrado y copia en una sola transacción por réplica: si falla, la réplica queda como estaba); el data lake no se modifica. Repetirlo no hace nada. El archivo SQL contiene datos: no compartirlo.

### 3e. Calidad: evidencia diaria

```powershell
.\.venv\Scripts\consumo calidad                 # data lake
.\.venv\Scripts\consumo calidad --base todas    # data lake y cada réplica
```

Solo lectura. Por tabla: coherencia con `raw_data` (esperado 0 diferencias), integridad (metadata completa, versiones y vigencias correctas, miembros vigentes con su núcleo vigente, núcleos vigentes no menores al total del evento: esperado 0), volumen (claves, registros, filas, filas vigentes) y cargas por día (filas, versiones nuevas, filas sin convertir). Escribe `logs\calidad\calidad_<base>_<fecha>.md` con **solo conteos**: se puede compartir como evidencia. `scripts\diario.ps1` lo corre al final de cada día.

### 3d. Barrido de errores: qué falta y repetir solo eso

```powershell
.\.venv\Scripts\consumo barrido --prioridad lotes\prioridad.txt  # RECOMENDADO: lee el data lake (solo lectura)
.\.venv\Scripts\consumo barrido --prioridad lotes\prioridad.txt --incluir-fuente   # suma las fallas conocidas de la fuente
.\.venv\Scripts\consumo barrido                                  # todos los eventos de logs/ (sin BD)
```

Con `--prioridad`, la verdad es el **data lake**: por cada evento de la lista revisa si está la cabecera (8145), los núcleos vigentes (8144; si son menos que `total_nucleos`, el evento se vuelve a pedir) y qué núcleos no tienen miembros vigentes (8143). Lo que falta va a listas para `lote`. Los logs de la máquina, si existen, solo sirven para no repetir respuestas definitivas («no existe», la fuente respondió sin datos, falla persistente de la fuente); si se corre en otra máquina sin logs, lo que falta se consulta igual y no se pierde nada. Situación por evento: `COMPLETO`, `POR_BARRER`, `SIN_DATOS` (nada en el data lake), `SOLO_FALLA_DE_FUENTE`, `NO_EXISTE`.

Flujo diario: `lote prioridad.txt` → `barrido --prioridad prioridad.txt` → `lote` con las listas que indique → repetir el barrido hasta que el plan quede en 0.

- Toma la **última respuesta de cada consulta** en `logs/procesos_*.jsonl`: lo que falló y luego se recuperó (reintento diferido, relanzar, un barrido anterior) cuenta como capturado y **no se repite**.
- Clasifica lo pendiente: **BD** (respondió y no se guardó: va primero), **servicio** (red, HTTP, respuesta vacía), **momentáneo** (fault 05, filas vacías) y **fuente** (fault 13/14: solo con `--incluir-fuente`).
- Escribe en `logs/barrido/` una lista por paquete con lo mínimo a repetir e imprime el comando de cada una, en este orden:
  1. `consumo lote …_8145.txt --paquete 8145 --sin-cascada`: solo la cabecera (los núcleos ya se pidieron aparte).
  2. `consumo lote …_8144.txt --paquete 8144 --saltar-horas 720`: núcleos del evento y su cascada, sin repetir miembros ya respondidos en 30 días.
  3. `consumo lote …_8143.txt --paquete 8143`: miembros de núcleos sueltos (los de eventos que van en la lista 8144 no se repiten aquí).
- `…_eventos.csv` (Excel): situación de cada evento (`COMPLETO`, `POR_BARRER`, `SOLO_FALLA_DE_FUENTE`, `SIN_CONSULTAR`) y conteo por tipo de error.
- Después de correr los lotes, volver a ejecutar `consumo barrido` para ver lo que quedó.
- Para cruzar con lo que realmente está en las tablas: `sql/revisar_completitud.sql` (solo `SELECT`): cabecera vs núcleos guardados vs núcleos con miembros, e integridad de las versiones.

## 4. Réplicas

```powershell
.\.venv\Scripts\consumo replicar                       # copia a todas las réplicas lo que les falte
.\.venv\Scripts\consumo replicar --destino local_stage # solo una
.\.venv\Scripts\consumo verificar                      # ¿cada réplica tiene lo que le toca?
```

Cada réplica es de un tipo, según `REPLICA_<NOMBRE>_TIPO` en el `.env`:

| Tipo | Contenido | Para qué |
|---|---|---|
| `completa` (por defecto) | Todas las versiones, idéntica al data lake | Respaldo; ver qué cambió y cuándo |
| `vigente` | Solo `ended_at IS NULL`: una fila por registro | Análisis |

En una `vigente`, el registro que cambia se reemplaza y el que la fuente deja de enviar se retira; su historia sigue en el data lake y en las completas. `version` puede empezar en 2 o más: es correcto. Para cambiar el tipo: editar el `.env`, `consumo replicar` y `consumo verificar --completo`. El `.env` de **todas** las máquinas que cargan debe decir lo mismo: si una no tiene el tipo, la trata como `completa` y le vuelve a copiar el histórico.

`replicar` **no consulta a DINARDAP**: copia del data lake a las réplicas solo las cargas que les faltan o que cambiaron. Se puede repetir sin riesgo. También repara una réplica que se cayó a mitad de una carga.

`verificar` debe terminar con `✔ <réplica>: idéntica al data lake` (completa) o `✔ <réplica>: idéntica a lo vigente del data lake` (vigente).

## 5. Cómo leer el resultado

Al final de `consultar` aparece un resumen:

```
▶ Resumen ...: CON_ERRORES en 751s
   consultas: 1097 (incl. 6 reintento(s) diferido(s), 6 recuperada(s)) · con cambios: 1 · sin cambios: 1001 · sin filas: 2 · errores: 86 · filas insertadas: 3
   ritmo: 95.2 consultas/min · latencia media 331 ms · ...
   ✖ Consultas con error (86): ...
```

| Estado | Significa | Código de salida |
|---|---|---|
| `OK` | Todo respondió y se guardó o no tenía cambios | 0 |
| `CON_ERRORES` | Hubo errores en algunas consultas, normalmente de la fuente; lo demás se guardó | 1 |
| `FALLIDA` / `DETENIDA` | No se pudo ejecutar, o se activó el freno de emergencia | 2 |

Errores habituales de DINARDAP:

| Error | Qué es | Qué hace el proceso |
|---|---|---|
| Fault **14** con «No existe evento» / «no devolvió datos» | El código no existe en la fuente | **No es error**: queda como `NO_EXISTE` en logs y en el lote, y **no se reintenta** |
| Fault **14** con `"title":"An error occurred"` o 404 | Error interno intermitente de la SNGR (de 08 a 14 h falla mucho más) | **Se reintenta** al final de la ejecución, hasta 3 rondas cortas; si sigue, entra en `consumo barrido` |
| Fault **05**, error de Java sin código, **filas vacías** | Fallo momentáneo de la fuente | Igual: hasta 3 rondas al final (`RITMO_RONDAS_REINTENTO`), esperando solo lo que falte para 20 s desde el fallo |
| Lo anterior, pero la consulta **nunca respondió bien y falla en 2 o más días** | Falla persistente de la fuente (p. ej. cabeceras 8145 con HTTP 500) | Se intenta **una vez por corrida, sin rondas**; el barrido la marca `SIN_RESPUESTA` y no la lista (salvo `--incluir-fuente`) |
| Fault **13** «fuente inactiva» / otros fault **14** | Problema del registro en la fuente; suele repetirse | Lo informa y sigue |
| Fault **13/14** en **2 ejecuciones seguidas** | El registro está roto en la fuente | En las cascadas **lo omite 7 días** (lo avisa en pantalla y en el resumen como «omitidas por fallo persistente»); después lo vuelve a consultar solo. Sus datos guardados, si los hay, siguen vigentes |
| Credenciales rechazadas | Usuario o clave mal | **Se detiene de inmediato** (para no bloquear la cuenta) |
| 5 errores de red/servicio seguidos | DINARDAP caído o saturado | **Freno de emergencia**: `consultar` se detiene (volver a correr más tarde); `lote` hace una pausa creciente (60 s, 2, 4, 8, 15 min) y sigue solo |

Volver a correr siempre es seguro: lo que no cambió no se duplica.

## 6. Dónde quedan los registros

| Archivo | Contenido |
|---|---|
| `logs/consumo_AAAAMMDD.log` | Lo mismo que se ve en pantalla |
| `logs/procesos_AAAAMM.jsonl` | Una línea por consulta: resultado, tiempos y errores (sirve para auditoría) |
| `logs/errores/*.xml` | La respuesta cruda de cada error, para reportar a DINARDAP |
| `logs/lote_<archivo>.jsonl` / `_novedades.csv` | Avance de `lote` (una línea por código terminado; de aquí retoma) y códigos con algo que revisar (CSV para Excel) |
| `logs/exploracion_<paquete>.jsonl` / `.csv` | Lo probado con `explorar`: una línea por consulta (JSONL) y una fila por código (CSV para Excel) |

Contienen datos de las consultas: no se comparten.

## 7. Recetas

**Primera vez, o después de cambiar el `.env`:**
```powershell
.\.venv\Scripts\consumo conexiones
.\.venv\Scripts\consumo consultar 8145 2023-1803 --limite-cascada 20   # prueba corta
.\.venv\Scripts\consumo estado
```

**Carga completa de un evento:**
```powershell
.\.venv\Scripts\consumo consultar 8145 <codigo_evento>
.\.venv\Scripts\consumo verificar
```

**Volver a consultar para traer cambios** (y completar los núcleos que fallaron): el mismo comando. Solo se guardan las diferencias.

**Una réplica no quedó igual:**
```powershell
.\.venv\Scripts\consumo replicar --destino local_stage
.\.venv\Scripts\consumo verificar
```

## 8. Otros comandos

| Comando | Para qué |
|---|---|
| `consumo paquetes` | Lista los paquetes configurados, sus tablas y la cascada |
| `consumo ddl` | Imprime el SQL que crea las tablas (el mismo de `sql/001_tablas_sngr.sql`) |
| `consumo diccionario [--html]` | Imprime el diccionario de datos |
| `consumo --help` / `consumo consultar --help` | Ayuda de cada comando |
