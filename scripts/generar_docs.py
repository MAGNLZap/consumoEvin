"""Regenera los artefactos derivados de paquetes.toml: DDL y diccionario de datos
(el diccionario suma los catálogos explicativos de catalogos.toml; el DDL no los usa).

Uso:  python scripts/generar_docs.py
"""
from pathlib import Path

from consumo import diccionario
from consumo.config import RAIZ, cargar_paquetes
from consumo.modelo import ddl

paqs = list(cargar_paquetes(RAIZ / "paquetes.toml").values())
cats = diccionario.cargar_catalogos(RAIZ / "catalogos.toml", paqs)
salidas = {
    RAIZ / "sql" / "001_tablas_sngr.sql": ddl(paqs),
    RAIZ / "docs" / "DICCIONARIO_DATOS.md": diccionario.markdown(paqs, cats),
    RAIZ / "docs" / "diccionario_datos.html": diccionario.html(paqs, cats),
}
for ruta, texto in salidas.items():
    Path(ruta).write_text(texto, encoding="utf-8", newline="\n")
    print(f"generado {ruta.relative_to(RAIZ)} ({len(texto):,} caracteres)")
