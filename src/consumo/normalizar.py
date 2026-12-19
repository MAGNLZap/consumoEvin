"""Huella (hash) del contenido de una respuesta.

Criterio:
  * Cada fila se representa como JSON canónico (claves ordenadas) junto con su entidad.
  * El hash ignora el ORDEN de las filas (la fuente puede devolverlas en otro orden sin que el dato
    cambie) pero respeta duplicados (multiconjunto).
  * No se toca el valor de ningún campo: un espacio extra en la fuente ES un cambio en la fuente.
  * Metadatos del sobre (timeStamp, etc.) no participan: solo filas.
"""

from __future__ import annotations

import hashlib
import json

from consumo.soap import Fila


def json_canonico(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash_fila(f: Fila) -> str:
    return hashlib.sha256(json_canonico([f.entidad, f.datos]).encode("utf-8")).hexdigest()


def hash_volcado(filas: list[Fila], entidades: list[str]) -> str:
    huellas = sorted(_hash_fila(f) for f in filas)
    base = json_canonico({"entidades": sorted(entidades), "filas": huellas})
    return hashlib.sha256(base.encode("utf-8")).hexdigest()
