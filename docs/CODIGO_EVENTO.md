# Código de evento: formato y validaciones de las listas para `lote`

El código de evento (`codigoEvento` en DINARDAP, `codigo_evento` en las tablas) es la entrada del 8145 y del 8144. Las listas que se pasan a `consumo lote` (carpeta `lotes/`) se arman a mano o desde hojas de cálculo, así que antes de usarlas se revisan con estas reglas.

## Cómo se construye el código

```
AAAA-SERIAL
```

| Parte | Regla | Ejemplo |
|---|---|---|
| `AAAA` | Año del evento, 4 dígitos | `2026` |
| `-` | Un guion, sin espacios alrededor | |
| `SERIAL` | Solo dígitos: correlativo anual que crece con la fecha del evento (ver `GUIA_COMANDOS.md`, `explorar`) | `17581` |

- Expresión regular: `^\d{4}-\d+$`.
- No lleva espacios, comillas, letras ni sufijos.
- En 2023 se observó un serial de 4 dígitos (`2023-1803`). En las listas de 2026, casi todos tienen 5 dígitos.

## Correcciones automáticas (no cambian el código, solo lo limpian)

| Caso | Ejemplo | Queda |
|---|---|---|
| Espacios al inicio, al final o dentro | `2026- 18550`, `2026-14575 `, `2026 - 18765` | `2026-18550`, `2026-14575`, `2026-18765` |
| Comillas (celdas copiadas desde Excel, a veces partidas en dos líneas) | `"2026-11887` + `"` | `2026-11887` |
| Líneas vacías o que solo tienen comillas | `"` | se eliminan |
| Duplicados | el mismo código repetido varias veces | se deja la primera aparición y se respeta el orden |

## Valores que se excluyen (no son códigos de evento)

Estos casos se apartan en un archivo `*_raros.csv` con su motivo y no se consultan:

| Motivo | Ejemplos de forma |
|---|---|
| Capacitación (`CAP`) | `CAP`, `CAP-<provincia>`, `CAP-2026-NNNN` |
| Simulacro (`SIM`) | `<siglas>-SIM-<siglas>-2026` |
| Registro de prueba | `prueba`, `PRUEBA-<nombre>` |
| Sin contenido (solo puntos o signos) | `.`, `..` |
| Texto pegado al final | `2026-NNNNNP`, `2026-NNNNNduplicado` |
| Año incompleto | `026-NNNNN` |
| Sin forma de código | cédulas u otros números sueltos, palabras sueltas |

## Casos dudosos: se conservan tal cual

Algunos códigos tienen la forma correcta pero se ven raros. **Decisión del usuario (21-12-2026): se dejan como están**, sin quitar ceros ni dígitos. Cualquier corrección se decide después de ver cómo responde DINARDAP.

| Código | Observación |
|---|---|
| `2026-00725`, `2026-00743`, `2026-08989` | Serial con ceros a la izquierda. Puede que la fuente no lo trate igual que `2026-725`, `2026-743` u `2026-8989`. También aparecen así en `lotes/1_limpio.txt`. |
| `2026-189470` | Serial de 6 dígitos, cuando los demás tienen 5. Podría ser `2026-18947` con un dígito de más. |

Si DINARDAP responde *no existe* para uno de estos, se revisa con quien entregó la lista antes de corregirlo.

## Resultado en `lotes/prioridad.txt` (21-12-2026)

| | Líneas |
|---|---|
| Original | 306 |
| Duplicados quitados | 72 |
| Final (códigos únicos, en el orden original) | 234 |
| Con espacios o comillas corregidos | 8 (1 con espacio dentro, 5 con espacio al final, 2 entre comillas) |
| Excluidos | 0 |
| Dudosos conservados | 4 (tabla anterior) |

Todos los códigos finales cumplen `^\d{4}-\d+$` y son del año 2026.
