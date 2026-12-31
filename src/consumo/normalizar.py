"""Forma canónica (JSON con claves ordenadas) del contenido de un registro, para calcular su huella.

No se toca el valor de ningún campo: un espacio extra en la fuente ES un cambio en la fuente. La huella
(content_hash) se calcula por registro en modelo.huella_registro.
"""

from __future__ import annotations

import json


def json_canonico(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
