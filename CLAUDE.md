# ConsumoEvin

**Dominio:** Evaluación Inicial de Necesidades (**EVIN**) tras eventos adversos. La información es de la **Secretaría Nacional de Gestión de Riesgos (SNGR)**, de ahí el prefijo `sngr` de las tablas. Se obtiene por SOAP del **interoperador v2 de DINARDAP**.

CLI en Python (`consumo`) que consulta los paquetes y los guarda en un **data lake** PostgreSQL como histórico append-only, con cascada entre paquetes y copia a N **réplicas** idénticas. Corre local o en un servidor vía SSH/cron.

Antes de tocar datos o modelo, leer **`docs/DATOS.md`** (qué es cada paquete, cómo se relacionan, calidad de la fuente).

## Decisiones del usuario (no revertir sin preguntar)

- **"EVIN" es un concepto de negocio, no un identificador técnico.** Va en la documentación y en los comentarios, no en nombres de código, comandos, variables ni esquemas. El paquete y el comando se llaman `consumo` y las variables son genéricas, para poder sumar más servicios. No inventar nombres a partir de la carpeta.
- **Terminología:** *data lake* = base principal donde escribe el proceso (`DATALAKE_DSN`). *Réplicas* = copias idénticas (`REPLICAS`, `REPLICA_<NOMBRE>`). No usar "canónica" ni "espejo" en textos visibles.
- **La BD solo contiene tablas de información**, una por paquete: `sngrNN_<entidad>` (NN = orden en que se incorporó): `sngr01_nucleo_familiar` (8144), `sngr02_miembro_familiar` (8143), `sngr03_evento` (8145, cabecera y padre lógico por `codigo_evento`). Nada de tablas de control, ejecución, auditoría o sincronización.
- **Sin esquema en la documentación ni en el DDL por defecto:** los nombres van sin calificar y se crean en `public`. El esquema solo se configura por conexión (`?options=-csearch_path%3D<esquema>`), y el código valida con `current_schema()`. `consumo ddl --esquema X` genera el DDL calificado para otro esquema.
- La metadata del proceso va **como columnas en inglés** al final de cada tabla: `version`, `created_at`, `row_num`, `content_hash`, `raw_data`. Llave primaria = columna(s) clave + `version` + `row_num`.
- **Sin transformaciones de contenido**: los valores se guardan tal cual llegan (S/N, N/A, 0... incluidos); solo el vacío pasa a NULL y lo que no convierte al tipo queda NULL con el original en `raw_data`. Cualquier limpieza se decide **después** de analizar el universo de valores de cada campo, con el usuario.
- **Append-only**: una consulta inserta una versión nueva (todas sus filas) solo si `content_hash` cambió; si no, no inserta nada. Nunca UPDATE ni DELETE.
- **Errores de consulta no van a la BD**: consola explicativa (qué pasó / qué hacer) + `logs/` (log de texto, `procesos_AAAAMM.jsonl` con la metadata de cada consulta, `errores/*.xml`).
- **Réplicas idénticas** al data lake (accesos seguros; reciben datos personales). Se sincronizan al final de `consultar` (salvo `--sin-replica`) o con `consumo replicar`.
- Toda tabla y columna lleva `COMMENT ON`. El usuario ejecuta el DDL él mismo: entregar SQL, no ejecutarlo en sus servidores.
- Python garantiza la consistencia (transacción por carga, advisory locks, comparación de conjuntos en las réplicas).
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
| `normalizar.py` | `content_hash`: SHA-256 de las filas, independiente del orden |
| `modelo.py` | Metadata, conversión de tipos (lo que no convierte → NULL + aviso; original en `raw_data`), DDL |
| `repositorio.py` | Guardar versión si cambió (COPY, lock por clave), candado global de ejecución |
| `ritmo.py` | Transporte protegido: pausa, tope/min, reintentos de red/saturación |
| `fallidos.py` | Lee `logs/procesos_*.jsonl`: consultas con fault 13/14 persistente que `consultar` omite unos días, y consultas de cascada respondidas hace poco que `lote` no repite al relanzar (`--saltar-horas`, def. 12) |
| `proceso.py` | Orquestación + cascada + freno de emergencia + eventos JSONL |
| `espejo.py` | Réplicas: sync por diferencia de conjuntos (clave, version) con COPY; huella para verificar |
| `explorar.py` | Sin BD: prueba códigos candidatos de un paquete de un parámetro (8145), distingue "no existe" de falla, acumula en `logs/exploracion_<paq>.jsonl` + `.csv` |
| `diccionario.py` | Diccionario Markdown/HTML con diagrama |
| `lote.py` | Sin BD: lectura del archivo de valores, avance en `logs/lote_<archivo>.jsonl` (retomar), novedades CSV, frenos del lote (fallidos seguidos, tasa de fallas, BD), barra de avance. `cli.cmd_lote` reutiliza la misma ejecución que `consultar` (`_correr`/`_resumir`) con un solo transporte y un solo candado |
| `barrido.py` | Sin BD ni DINARDAP: última respuesta de cada consulta en `logs/procesos_*.jsonl`, agrupada por evento (origen de la cascada); clasifica BD/servicio/momentáneo/fuente y escribe en `logs/barrido/` listas mínimas por paquete para `lote` + `eventos.csv` |
| `cli.py` | Comandos: `conexiones paquetes ddl diccionario probar explorar consultar lote barrido replicar verificar estado` |

## Comandos

```bash
.venv\Scripts\consumo conexiones                  # prueba las BD del .env (solo lectura)
.venv\Scripts\consumo probar 8143 4925            # sin BD: estructura y perfil, guarda XML en muestras/
.venv\Scripts\consumo consultar 8145 2023-1803    # flujo completo: evento → núcleos → miembros
.venv\Scripts\consumo lote codigos.txt            # muchos eventos; avance en logs/lote_*.jsonl, relanzar retoma
.venv\Scripts\consumo barrido [--prioridad f.txt] # solo logs: qué falta por evento y listas mínimas para lote
$env:SIMULADO_DIR="tests/fixtures"                # modo sin DINARDAP
```

Tests: `pytest` (unitarios). Con PostgreSQL desechable: `TEST_ADMIN_DSN=postgresql://postgres@localhost:55432/postgres pytest` (crea/borra `consumo_test_*`). En esta PC hay binarios PG 18 en `C:\Tools\pgsql\18\bin` para levantar un clúster temporal (no hay servidor local permanente).

## Entorno y seguridad

- Windows, Python 3.14, venv en `.venv`. El Bash de Git falla en esta PC: usar PowerShell. En PowerShell 5, `>` escribe UTF-16: generar archivos desde Python.
- DINARDAP no envía el certificado intermedio de Sectigo: se usa `certs/dinardap_ca.pem` (público) por defecto.
- `.env` (credenciales), `muestras/` y `logs/` tienen datos personales: nunca imprimirlos en documentos, páginas ni commits. Los ejemplos van ficticios; `tests/fixtures` tiene estructura real con datos personales ficticios.
