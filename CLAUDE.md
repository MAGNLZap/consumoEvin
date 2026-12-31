# ConsumoEvin

**Dominio:** Evaluación Inicial de Necesidades (**EVIN**) tras eventos adversos. La información es de la **Secretaría Nacional de Gestión de Riesgos (SNGR)**, de ahí el prefijo `sngr` de las tablas. Se obtiene por SOAP del **interoperador v2 de DINARDAP**.

CLI en Python (`consumo`) que consulta los paquetes y los guarda en un **data lake** PostgreSQL como histórico por registro (nada se borra), con cascada entre paquetes y copia a N **réplicas** (completas o solo lo vigente). Corre local o en un servidor vía SSH/cron.

Antes de tocar datos o modelo, leer **`docs/DATOS.md`** (qué es cada paquete, cómo se relacionan, calidad de la fuente).

## Decisiones del usuario (no revertir sin preguntar)

- **"EVIN" es un concepto de negocio, no un identificador técnico.** Va en la documentación y en los comentarios, no en nombres de código, comandos, variables ni esquemas. El paquete y el comando se llaman `consumo` y las variables son genéricas, para poder sumar más servicios. No inventar nombres a partir de la carpeta.
- **Terminología:** *data lake* = base principal donde escribe el proceso (`DATALAKE_DSN`). *Réplicas* = copias del data lake (`REPLICAS`, `REPLICA_<NOMBRE>`, `REPLICA_<NOMBRE>_TIPO`). No usar "canónica" ni "espejo" en textos visibles.
- **La BD solo contiene tablas de información**, una por paquete: `sngrNN_<entidad>` (NN = orden en que se incorporó): `sngr01_nucleo_familiar` (8144), `sngr02_miembro_familiar` (8143), `sngr03_evento` (8145, cabecera y padre lógico por `codigo_evento`). Nada de tablas de control, ejecución, auditoría o sincronización.
- **Sin esquema en la documentación ni en el DDL por defecto:** los nombres van sin calificar y se crean en `public`. El esquema solo se configura por conexión (`?options=-csearch_path%3D<esquema>`), y el código valida con `current_schema()`. `consumo ddl --esquema X` genera el DDL calificado para otro esquema.
- La metadata del proceso va **como columnas en inglés** al final de cada tabla: `version`, `created_at`, `ended_at`, `content_hash`, `raw_data`. Llave primaria (decisión del usuario, 31-12-2026) = clave de consulta + id del registro (`registro` en `paquetes.toml`) + `version`: evento (`codigo_evento`, `version`), núcleo (`codigo_evento`, `nucleo_familiar_id`, `version`), miembro (`nucleo_familiar_id`, `miembro_familiar_id`, `version`). `row_num` se eliminó: el orden de la respuesta no es dato. Un solo vigente por id (índice único parcial). Sin FK: hay eventos cuya cabecera la fuente no entrega y no se inventan.
- **Sin transformaciones de contenido**: los valores se guardan tal cual llegan (S/N, N/A, 0... incluidos); solo el vacío pasa a NULL y lo que no convierte al tipo queda NULL con el original en `raw_data`. Cualquier limpieza se decide **después** de analizar el universo de valores de cada campo, con el usuario. Excepciones aprobadas (21-12, tras ver los valores reales): tipos `coordenada`/`altitud` (`numeric` en la BD) aceptan coma decimal, `°`, grados-minutos-segundos y `msnm`; y `intercambiables = [["sexo","sexoId"]]` en el 8143 asigna cada valor a su columna según su forma (la SNGR corrigió el 20-12 los nombres que enviaba cruzados). `raw_data` y `content_hash` no cambian.
- **Coherencia columnas ↔ `raw_data`**: si mejora el mapeo, las filas ya cargadas no se corrigen solas (el contenido no cambió, sale SIN CAMBIOS). `consumo coherencia --sql` genera el UPDATE (solo columnas tipadas, idempotente) que el usuario ejecuta **solo en el data lake**; después `consumo replicar --reparar` recopia a las réplicas las cargas con columnas distintas (huella md5 de todas las columnas por carga) y `consumo verificar --completo` lo comprueba. Sin esas opciones, `replicar`/`verificar` solo miran identidad, `version`, `created_at`, `ended_at` y `content_hash`, y no lo detectan.
- **Histórico por registro** (31-12-2026; antes era por respuesta completa): cada respuesta se compara registro por registro con lo vigente. Nuevo → se inserta; igual → nada (ni el orden ni el cruce `sexo`/`sexoId` cuentan); cambió → la vigente termina (`ended_at`) y se inserta la siguiente versión; no vino → termina, y con un núcleo terminan sus miembros. **No se termina nada** si la respuesta viene vacía, con error, o con menos núcleos que `total_nucleos` de la cabecera vigente (`total_en`). Id vacío, repetido con datos distintos o ya vigente en otra clave → error `DATOS` y no se guarda nada de esa respuesta. En el data lake el único UPDATE del proceso es `ended_at`; nunca DELETE. Vigente = `ended_at IS NULL`, no `max(version)`.
- **Paso desde la estructura anterior**: `sql/002_version_por_registro.sql` (aplicado en producción el 31-12-2026; los respaldos se borraron ese día tras verificar las dos bases, así que `002_revertir.sql` ya no sirve ahí). El código rechaza una base sin `ended_at`.
- **Errores de consulta no van a la BD**: consola explicativa (qué pasó / qué hacer) + `logs/` (log de texto, `procesos_AAAAMM.jsonl` con la metadata de cada consulta, `errores/*.xml`).
- **Réplicas de dos tipos** (decisión del usuario, 31-12-2026), por variable de entorno `REPLICA_<NOMBRE>_TIPO`: `completa` (def., idéntica al data lake) o `vigente` (solo `ended_at IS NULL`, para análisis; `local_stage` es de este tipo). La vigente reemplaza lo que cambia y retira lo que terminó, pero nunca borra cargas que el data lake no conoce. Mismas tablas y DDL en ambas. Accesos seguros; reciben datos personales. Se sincronizan al final de `consultar` (salvo `--sin-replica`) o con `consumo replicar`.
- **Documentación por lector** (decisión del usuario, 31-12-2026): las páginas públicas (`docs/diccionario_datos.html`, generado, y `docs/modelo_explicado.html`) describen **solo lo vigente**: nada de versiones, histórico, réplicas ni configuración. El histórico va en lo técnico: `docs/DICCIONARIO_DATOS.md`, `docs/DATOS.md`, `docs/modelo_tecnico.html`.
- Toda tabla y columna lleva `COMMENT ON`. El usuario ejecuta el DDL él mismo: entregar SQL, no ejecutarlo en sus servidores.
- Python garantiza la consistencia (transacción por carga, advisory locks, comparación de conjuntos en las réplicas).
- **Reintentos y «no existe»** (decisión del usuario, 21-12): el fault 14 con el error interno de la SNGR (JSON `"title":"An error occurred"` o 404; ~47 % del 8143, 98 % se recupera) es **momentáneo**: se reintenta al final de cada ejecución en hasta `RITMO_RONDAS_REINTENTO` rondas (def. 3) con esperas cortas (`RITMO_ESPERA_DIFERIDA_SEG`, def. 20 s, solo lo que falte desde el fallo). El fault 14 «no existe / no devolvió datos» es **definitivo**: resultado `NO_EXISTE` en logs, no es error, no se reintenta, y el lote lo da por terminado. Ninguno de los dos cuenta como fallo persistente (`fallidos.py`). Excepción por historial (21-12, 134 cabeceras 8145 con HTTP 500 sin recuperarse nunca): lo momentáneo que **nunca respondió bien y falló en 2+ días** (`fallidos.sin_respuesta`) se intenta una vez por corrida, sin rondas, y el barrido lo clasifica `SIN_RESPUESTA` (fuera del plan salvo `--incluir-fuente`). Ritmo aprobado en producción: pausa 0.15 s, 300/min, paralelo 3. Correr lotes de 15:00 a 02:00 (de 08 a 14 h la SNGR falla el 73–99 %).
- **No arriesgar bloqueos de DINARDAP**: el usuario no quiere probar límites por ahora. Todo pasa por `ritmo.py` (pausa 0.3 s, ≤120/min, reintentos solo red/429-503, freno tras 5 errores de servicio, parada inmediata ante credenciales rechazadas; fallos momentáneos —fault 05 e INCOMPLETA— se reintentan una sola vez al final, cuando cada uno lleva 60 s desde que falló; fallos persistentes —fault 13/14 en las 2 últimas ejecuciones— se omiten en las cascadas 7 días, detectados desde `logs/` por `fallidos.py`). **En `lote`** (decisión del usuario, 19-12): los errores de la fuente (fault 13/14, HTTP 500 de la SNGR) no frenan ni se omiten —se registran y cada corrida los reintenta—; solo los errores de servicio frenan, y el freno hace una pausa de desfogue (60 s `RITMO_PAUSA_FRENO_SEG`, duplicando hasta 15 min; 5 pausas sin mejora → se detiene) y rehace el código; credenciales rechazadas detienen siempre. **Paralelo** (decisión del usuario, 19-12): `RITMO_PARALELO_MAX` (1–3, def. 1) solo para la cascada de miembros 8143; únicamente la llamada a DINARDAP corre en hilos (`Proceso._pedir`), y BD, contadores, freno, logs y consola se procesan en el hilo principal y en el orden de los valores; pausa y tope por minuto compartidos (`ritmo.py`, con candado); cualquier señal de saturación baja a 1 por 15 min. El tope por minuto es el límite real: no subir de 3 ni sacar del hilo principal la escritura en BD sin que el usuario lo pida. No bajar esos valores ni hacer pruebas de carga sin que el usuario lo pida.

## Fuente única del modelo: `paquetes.toml`

Define por paquete: parámetros, tabla, clave, columnas `[campo DINARDAP, columna, tipo, comentario]` y cascada. De él se **generan** (no editar a mano):

```bash
python scripts/generar_docs.py   # sql/001_tablas_sngr.sql + docs/DICCIONARIO_DATOS.md + docs/diccionario_datos.html
```

Cambiar el modelo = editar `paquetes.toml` → regenerar → el usuario aplica el SQL.

`catalogos.toml` = catálogos explicativos que entrega la fuente (código → categoría), **solo documentación** para quienes consumen los datos: el generador los agrega al diccionario, no cambian tablas, `COMMENT ON`, datos ni el proceso. Registrar también lo observado en los datos (conteos agregados) y avisar si no coincide con la definición. Ojo: `CREATE TABLE IF NOT EXISTS` no altera tablas existentes; un cambio de columnas requiere un `ALTER` escrito a mano.

## Código (`src/consumo/`)

| Módulo | Responsabilidad |
|---|---|
| `soap.py` | Sobre SOAP, transporte HTTP (Basic + CA de `certs/`) o simulado, parser tolerante, catálogo de errores explicados |
| `normalizar.py` | JSON canónico, base de `content_hash` (`modelo.huella_registro`: SHA-256 por registro) |
| `modelo.py` | Metadata, conversión de tipos (lo que no convierte → NULL + aviso; original en `raw_data`), DDL |
| `repositorio.py` | `guardar`: compara por registro (nuevo/igual/cambió/no vino), COPY, lock por clave, `ErrorDatos`; candado global de ejecución |
| `ritmo.py` | Transporte protegido: pausa, tope/min, reintentos de red/saturación |
| `fallidos.py` | Lee `logs/procesos_*.jsonl`: consultas con fault 13/14 persistente que `consultar` omite unos días, y consultas de cascada respondidas hace poco que `lote` no repite al relanzar (`--saltar-horas`, def. 12) |
| `proceso.py` | Orquestación + cascada + freno de emergencia + eventos JSONL |
| `espejo.py` | Réplicas: carga = todas las filas de una clave; copia (borrar + COPY) las que faltan o difieren en huella, incluido `ended_at`; con `vigente` compara contra lo vigente del data lake y retira lo terminado |
| `explorar.py` | Sin BD: prueba códigos candidatos de un paquete de un parámetro (8145), distingue "no existe" de falla, acumula en `logs/exploracion_<paq>.jsonl` + `.csv` |
| `diccionario.py` | Diccionario Markdown/HTML con diagrama |
| `lote.py` | Sin BD: lectura del archivo de valores, avance en `logs/lote_<archivo>.jsonl` (retomar), novedades CSV, frenos del lote (fallidos seguidos, tasa de fallas, BD), barra de avance. `cli.cmd_lote` reutiliza la misma ejecución que `consultar` (`_correr`/`_resumir`) con un solo transporte y un solo candado |
| `coherencia.py` | Solo lectura: columnas tipadas vs mapeo actual aplicado a `raw_data`; escribe el SQL de corrección (tabla temporal + UPDATE por columna, solo donde sigue el valor anterior) |
| `calidad.py` | Solo lectura: indicadores por base (coherencia, integridad de metadata, volumen, cargas por día) generados desde `paquetes.toml`; informe con solo conteos en `logs/calidad/` |
| `barrido.py` | Con `--prioridad`: lee el **data lake** (solo lectura; fuente de verdad) y por evento ve cabecera 8145, núcleos vigentes 8144 (menos que `total_nucleos` → se vuelve a pedir) y núcleos sin miembros vigentes 8143; los logs, si hay, solo clasifican lo que falta (no existe / sin datos / falla de la fuente) y sin logs se consulta todo. Sin `--prioridad` o con `--solo-logs`: sin BD ni DINARDAP, última respuesta de cada consulta en `logs/procesos_*.jsonl`, agrupada por evento (origen de la cascada); clasifica BD/servicio/momentáneo/fuente y escribe en `logs/barrido/` listas mínimas por paquete para `lote` + `eventos.csv` |
| `cli.py` | Comandos: `conexiones paquetes ddl diccionario probar explorar consultar lote barrido coherencia calidad replicar verificar estado` |

## Comandos

```bash
.venv\Scripts\consumo conexiones                  # prueba las BD del .env (solo lectura)
.venv\Scripts\consumo probar 8143 4925            # sin BD: estructura y perfil, guarda XML en muestras/
.venv\Scripts\consumo consultar 8145 2023-1803    # flujo completo: evento → núcleos → miembros
.venv\Scripts\consumo lote codigos.txt            # muchos eventos; avance en logs/lote_*.jsonl, relanzar retoma
.venv\Scripts\consumo barrido --prioridad f.txt   # data lake (solo lectura): qué falta por evento y listas para lote
$env:SIMULADO_DIR="tests/fixtures"                # modo sin DINARDAP
```

Tests: `pytest` (unitarios). Con PostgreSQL desechable: `TEST_ADMIN_DSN=postgresql://postgres@localhost:55432/postgres pytest` (crea/borra `consumo_test_*`). En esta PC hay binarios PG 18 en `C:\Tools\pgsql\18\bin` para levantar un clúster temporal (no hay servidor local permanente).

## Entorno y seguridad

- Windows, Python 3.14, venv en `.venv`. El Bash de Git falla en esta PC: usar PowerShell. En PowerShell 5, `>` escribe UTF-16: generar archivos desde Python.
- DINARDAP no envía el certificado intermedio de Sectigo: se usa `certs/dinardap_ca.pem` (público) por defecto.
- `.env` (credenciales), `muestras/` y `logs/` tienen datos personales: nunca imprimirlos en documentos, páginas ni commits. Los ejemplos van ficticios; `tests/fixtures` tiene estructura real con datos personales ficticios.
