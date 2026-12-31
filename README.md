# ConsumoEvin

Datos de la **Evaluación Inicial de Necesidades (EVIN)** que se levanta tras un evento adverso. La información pertenece a la **Secretaría Nacional de Gestión de Riesgos (SNGR)**, de ahí el prefijo `sngr` de las tablas, y se obtiene del **interoperador v2 de DINARDAP**.

El comando `consumo` consulta los paquetes y los guarda en un **data lake** PostgreSQL: una tabla de información por paquete (`sngrNN_<entidad>`), histórico **por registro** (nada se borra; vigente = `ended_at IS NULL`) y cascada entre paquetes. Después copia el contenido a N **réplicas**, cada una completa (todo el histórico) o vigente (solo lo más actualizado, para análisis).

| Documento | Para qué |
|---|---|
| [`docs/GUIA_COMANDOS.md`](docs/GUIA_COMANDOS.md) | **Guía básica: cómo correr los comandos principales** |
| `docs/diccionario_datos.html`, `docs/modelo_explicado.html` | Páginas públicas para quien consulta los datos: **solo lo vigente** |
| `docs/modelo_tecnico.html` | Modelo con el histórico por registro, para el equipo técnico (no se publica) |
| [`docs/DATOS.md`](docs/DATOS.md) | Qué son los datos, llaves, semántica y calidad de la fuente |
| [`docs/DICCIONARIO_DATOS.md`](docs/DICCIONARIO_DATOS.md) | Cada columna con tipo, origen y descripción (generado) |
| [`docs/REGLAS_CONSUMO.md`](docs/REGLAS_CONSUMO.md) | Cómo funciona el servicio DINARDAP |
| [`sql/001_tablas_sngr.sql`](sql/001_tablas_sngr.sql) | DDL con comentarios, para el data lake y cada réplica (generado) |
| [`paquetes.toml`](paquetes.toml) | Fuente única del modelo: paquetes, tablas, columnas, cascada |
| [`catalogos.toml`](catalogos.toml) | Catálogos explicativos de la fuente (código → categoría); solo documentación |
| [`CLAUDE.md`](CLAUDE.md) | Contexto y decisiones de diseño |

## Instalación

```bash
python -m venv .venv
.venv\Scripts\pip install -e .[dev]
copy .env.example .env            # credenciales DINARDAP y conexiones
```

El DBA ejecuta `sql/001_tablas_sngr.sql` en el data lake y en cada réplica.

## Configuración (`.env`)

| Variable | Qué es |
|---|---|
| `DINARDAP_URL`, `DINARDAP_USUARIO`, `DINARDAP_CLAVE` | Fuente de datos |
| `DATALAKE_DSN` | Conexión al data lake, la única base donde escribe el proceso |
| `REPLICAS` | Nombres de las réplicas, separados por coma (puede quedar vacío) |
| `REPLICA_<NOMBRE>` | Conexión de cada réplica (ej. `REPLICAS=srv02` → `REPLICA_SRV02=postgresql://...`) |
| `REPLICA_<NOMBRE>_TIPO` | `completa` (todo el histórico; por defecto) o `vigente` (solo lo más actualizado, una fila por registro) |
| `RITMO_*` | Protecciones anti-bloqueo (ver abajo) |
| `OMITIR_FALLIDOS_EJECUCIONES`, `OMITIR_FALLIDOS_DIAS` | Cuándo omitir consultas que fallan siempre (ver abajo; por defecto 2 y 7) |

El esquema por defecto es `public`. Si una base usa otro, se indica en su cadena de conexión: `...?options=-csearch_path%3Dmi_esquema`. Para generar su DDL: `consumo ddl --esquema mi_esquema`.

## Uso

```bash
consumo conexiones                          # prueba data lake y réplicas del .env: conexión, tablas, permisos (solo lectura)
consumo paquetes                            # catálogo, tablas y cascadas
consumo probar 8143 4925                    # SIN BD: estructura y perfil de campos; guarda el XML en muestras/
consumo explorar 8145 --desde 2026-01-01 --hasta 2026-01-31   # SIN BD: busca códigos de evento; logs/exploracion_8145.jsonl/.csv
consumo consultar 8145 2023-1803            # evento (8145) → núcleos (8144) → miembros de cada núcleo (8143) → réplicas
consumo consultar 8145 2023-1803 --sin-replica --limite-cascada 20
consumo lote codigos.txt                     # muchos eventos (uno por línea) en un solo proceso; relanzar retoma
consumo estado                              # filas, vigentes y claves por tabla
consumo replicar [--destino srv02]          # sincronizar réplicas (también repara huecos)
consumo verificar                           # ¿cada réplica tiene lo que le toca del data lake?
consumo ddl | consumo diccionario [--html]  # imprimir DDL / diccionario
```

Código de salida: `0` OK · `1` con errores parciales · `2` no se pudo ejecutar (útil para cron).

## Qué pasa en cada consulta

| Situación | Data lake | Consola y `logs/` |
|---|---|---|
| Registro nuevo | lo inserta con `version` 1 | ✔ nuevos |
| Registro que cambió | la versión vigente termina (`ended_at`) y se inserta la siguiente | ✔ modificados |
| Registro que ya no viene | termina (`ended_at`), y con un núcleo terminan sus miembros. Si llegan menos núcleos que `total_nucleos` de la cabecera, no se termina ninguno | ✔ ya no vienen |
| Id vacío, repetido con datos distintos, o vigente en otro evento/núcleo | nada de esa respuesta | ✖ error `DATOS` |
| Mismos datos (aunque en otro orden) | nada | ✔ SIN CAMBIOS |
| Sin filas, o error (fault, red, credenciales, formato) | nada: lo vigente sigue vigente | ✖ qué pasó + qué hacer; XML en `logs/errores/` |

## Ritmo seguro (para no bloquear DINARDAP)

No se conocen los límites del servicio y no se prueban a la fuerza. Por defecto:

| Protección | Valor | Variable |
|---|---|---|
| Pausa entre consultas | 0.3 s | `RITMO_PAUSA_SEG` (mín. 0.1) |
| Tope por minuto | 120 | `RITMO_MAX_POR_MIN` (máx. 300) |
| Reintentos (solo red y HTTP 429/502/503/504; espera 5 s y 20 s) | 2 | `RITMO_REINTENTOS` |
| Freno: errores de servicio seguidos que detienen la ejecución | 5 | `RITMO_FRENO_ERRORES` |
| Credenciales rechazadas | detiene al primer intento | — |
| Reintento diferido: fallos momentáneos (fault 05, filas sin campos) se vuelven a consultar **una vez** al final, cuando cada uno lleva 60 s desde que falló (solo se espera lo que falte) | 60 s | `RITMO_ESPERA_DIFERIDA_SEG` (mín. 10) |
| Fallos persistentes (`consultar`): en las cascadas se omite lo que falló con fault 13/14 en sus **2** últimas ejecuciones, durante **7** días desde su último intento (luego se vuelve a consultar solo). `lote` nunca omite | 2 · 7 días | `OMITIR_FALLIDOS_EJECUCIONES`, `OMITIR_FALLIDOS_DIAS` (0 desactiva); `--incluir-fallidos` |
| Paralelo: consultas de miembros (8143) simultáneas; pausa y tope por minuto compartidos; ante saturación baja a 1 por 15 min. BD, logs y avance siguen en un solo hilo | 1 | `RITMO_PARALELO_MAX` (1 a 3) |
| `lote`: tras un freno de servicio, pausa de desfogue y sigue (se duplica en cada pausa seguida, tope 15 min; 5 pausas sin mejora → se detiene). Los errores de la fuente (fault 13/14, HTTP 500 de la institución) no frenan el lote | 60 s | `RITMO_PAUSA_FRENO_SEG` (mín. 10) |

Los faults 13/14 de un id concreto no se reintentan ni activan el freno (son del dato); si se repiten, se omiten unos días (menos carga para DINARDAP: en el evento 2023-1803 eran 86 consultas de ≈3 s cada una). Omitir no toca los datos guardados. Una respuesta con filas sin campos es error `INCOMPLETA`: no se guarda. El resumen de cada ejecución muestra consultas/min, latencia media, p95 y máximo; con eso se afinan los valores.

Toda la metadata de proceso queda en `logs/procesos_AAAAMM.jsonl` (una línea JSON por consulta y por ejecución).

## Cambiar el modelo

1. Editar `paquetes.toml` (columnas, tipos, comentarios, cascada).
2. `python scripts/generar_docs.py` (regenera DDL y diccionario).
3. Aplicar el SQL. `CREATE TABLE IF NOT EXISTS` no modifica tablas existentes: un cambio de columnas necesita su `ALTER`. Una base con la estructura anterior (`row_num`) se pasa con `sql/002_version_por_registro.sql`.

## Pruebas

```bash
pytest                                                              # unitarias
TEST_ADMIN_DSN=postgresql://postgres@localhost:55432/postgres pytest    # + flujo con PostgreSQL desechable
SIMULADO_DIR=tests/fixtures consumo consultar 8145 2023-1803        # CLI sin DINARDAP
```

## Seguridad

`.env`, `muestras/` y `logs/` están en `.gitignore`: contienen credenciales o datos personales (LOPDP). Los fixtures de `tests/` tienen estructura real y datos personales ficticios.

## Llevar el proyecto a otro equipo

**1. Empaquetar sin datos sensibles** (en el equipo actual):

```bash
python scripts/empaquetar.py            # crea ../ConsumoEvin_codigo_AAAAMMDD.zip
```

Excluye `.env` (credenciales), `logs/` y `muestras/` (datos personales), `.venv/` (no es portable) y cachés. Si se arma un `.rar` a mano, excluir lo mismo.

**2. Instalar** (en el equipo nuevo; Python ≥ 3.11):

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -e .[dev]
copy .env.example .env                  # completar credenciales DINARDAP, DATALAKE_DSN y réplicas
.\.venv\Scripts\consumo conexiones      # solo lectura: comprueba bases, tablas y permisos
.\.venv\Scripts\python -m pytest        # unitarias (sin base)
```

**3. Qué tener en cuenta**

- Las tablas **ya existen** en el data lake y en las réplicas: no hace falta ejecutar el SQL de nuevo (si se ejecuta, `CREATE TABLE IF NOT EXISTS` no toca nada).
- Lo ya cargado no se duplica: volver a consultar un evento solo agrega versiones si la fuente cambió.
- `certs/dinardap_ca.pem` viaja con el código (es público); sin él, la conexión TLS a DINARDAP falla.
- Sin `logs/`, el equipo nuevo no conoce los fallos persistentes: las primeras 2 ejecuciones vuelven a consultar los núcleos que fallan siempre y después los omite como aquí. Es seguro, solo tarda unos minutos más.
- Que **no** corran dos equipos a la vez contra el mismo data lake no es obligatorio (hay un candado de ejecución), pero es lo recomendable mientras se trabaja.
- En Windows usar PowerShell (`.\.venv\Scripts\consumo ...`). En Linux/servidor: `.venv/bin/consumo ...`.
