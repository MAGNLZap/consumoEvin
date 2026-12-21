"""Indicadores de calidad de una base (data lake o réplica). SOLO LECTURA y solo conteos agregados.

Sirve de evidencia día a día (sin datos personales: se puede compartir):
  1. Coherencia   columnas tipadas = mapeo actual de raw_data (coherencia.revisar). Esperado: 0 diferencias.
  2. Por día      filas cargadas, cargas, versiones nuevas y filas sin convertir HOY (columna no texto en NULL
                  con valor en raw_data). Las versiones nuevas muestran p. ej. el pico del 20-12-2026 (cambio de
                  formato de la fuente) y que no se repite; sin convertir debe quedar en 0 o en lo ambiguo.
  3. Integridad   metadata completa, un solo content_hash por carga, versiones sin huecos. Esperado: 0.
  4. Volumen      claves, cargas, filas y filas vigentes (última versión de cada clave).
Todo se genera desde paquetes.toml: sirve para cualquier paquete nuevo sin tocar este módulo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import psycopg

from consumo.config import Paquete
from consumo.modelo import SQL_TIPO, columnas_clave, nombre_tabla

ENTEROS = {"integer", "bigint", "smallint"}


def _sin_convertir(p: Paquete) -> str:
    """Condición SQL: alguna columna no texto quedó NULL teniendo valor en raw_data.
    En un par intercambiable (sexo/sexoId) el valor puede venir en cualquiera de los dos campos: para una
    columna entera solo cuenta si alguno de los dos trae un número (si no, el NULL es correcto)."""
    par = {}
    for a, b in p.intercambiables:
        par[a], par[b] = b, a
    k = set(columnas_clave(p))
    conds = []
    for c in p.columnas:
        if c.parametro is not None or c.nombre in k or SQL_TIPO.get(c.tipo, c.tipo) == "text":
            continue
        if c.campo in par:
            campos = (c.campo, par[c.campo])
            if SQL_TIPO.get(c.tipo, c.tipo) in ENTEROS:
                hay = " OR ".join(f"raw_data->>'{x}' ~ '^\\s*-?\\d+\\s*$'" for x in campos)
            else:
                hay = " OR ".join(f"coalesce(btrim(raw_data->>'{x}'), '') <> ''" for x in campos)
            conds.append(f"({c.nombre} IS NULL AND ({hay}))")
        else:
            conds.append(f"({c.nombre} IS NULL AND coalesce(btrim(raw_data->>'{c.campo}'), '') <> '')")
    return " OR ".join(conds) or "false"


@dataclass
class Tabla:
    tabla: str
    diferencias: int = 0                 # coherencia: valores distintos al mapeo actual
    ambiguas: int = 0                    # filas revisadas sin diferencia: su valor no convierte (queda NULL)
    claves: int = 0
    cargas: int = 0
    filas: int = 0
    vigentes: int = 0
    sin_metadata: int = 0
    hash_cruzado: int = 0
    versiones_con_hueco: int = 0
    por_dia: list[tuple[date, int, int, int, int]] = field(default_factory=list)  # día, filas, cargas, nuevas, sin conv.

    @property
    def integridad(self) -> int:
        return self.sin_metadata + self.hash_cruzado + self.versiones_con_hueco


def medir(conn: psycopg.Connection, p: Paquete, dias: int) -> Tabla:
    from consumo import coherencia as coh
    t = nombre_tabla(p)
    k = ", ".join(columnas_clave(p))
    r = Tabla(t)
    rev = coh.revisar(conn, p)
    r.diferencias = len(rev.diferencias)
    r.ambiguas = rev.filas_revisadas - len({(d.clave, d.version, d.row_num) for d in rev.diferencias})
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        r.claves, r.cargas, r.filas, r.sin_metadata = conn.execute(
            f"SELECT count(DISTINCT ({k})), count(DISTINCT ({k}, version)), count(*), "
            f"count(*) FILTER (WHERE raw_data IS NULL OR content_hash IS NULL) FROM {t}").fetchone()
        r.vigentes = conn.execute(
            f"SELECT count(*) FROM {t} x JOIN (SELECT {k}, max(version) AS v FROM {t} GROUP BY {k}) u "
            f"USING ({k}) WHERE x.version = u.v").fetchone()[0]
        r.hash_cruzado = conn.execute(
            f"SELECT count(*) FROM (SELECT 1 FROM {t} GROUP BY {k}, version "
            f"HAVING count(DISTINCT content_hash) > 1) x").fetchone()[0]
        r.versiones_con_hueco = conn.execute(
            f"SELECT count(*) FROM (SELECT 1 FROM {t} GROUP BY {k} "
            f"HAVING count(DISTINCT version) <> max(version)) x").fetchone()[0]
        r.por_dia = [tuple(f) for f in conn.execute(
            f"SELECT created_at::date, count(*), count(DISTINCT ({k}, version)), "
            f"count(DISTINCT ({k}, version)) FILTER (WHERE version > 1), "
            f"count(*) FILTER (WHERE {_sin_convertir(p)}) "
            f"FROM {t} WHERE created_at >= current_date - %s::int GROUP BY 1 ORDER BY 1", (dias,))]
    return r


def informe(base: str, generado: str, dias: int, tablas: list[Tabla]) -> str:
    """Markdown con solo conteos agregados (sin claves ni valores): apto para compartir como evidencia."""
    L = [f"# Calidad del {base}", "", f"Generado: {generado} · `consumo calidad` · solo lectura, solo conteos.", "",
         "## 1. Coherencia columnas ↔ raw_data (esperado: 0 diferencias)", "",
         "| Tabla | Diferencias | Filas con valores que no convierten (NULL, original en raw_data) |",
         "|---|---:|---:|"]
    L += [f"| {t.tabla} | {t.diferencias} | {t.ambiguas} |" for t in tablas]
    L += ["", "## 2. Integridad de la metadata (esperado: 0)", "",
          "| Tabla | Sin raw_data / content_hash | Cargas con más de un hash | Claves con versiones faltantes |",
          "|---|---:|---:|---:|"]
    L += [f"| {t.tabla} | {t.sin_metadata} | {t.hash_cruzado} | {t.versiones_con_hueco} |" for t in tablas]
    L += ["", "## 3. Volumen", "", "| Tabla | Claves | Cargas (versiones) | Filas | Filas vigentes |",
          "|---|---:|---:|---:|---:|"]
    L += [f"| {t.tabla} | {t.claves:,} | {t.cargas:,} | {t.filas:,} | {t.vigentes:,} |" for t in tablas]
    L += ["", f"## 4. Cargas por día (últimos {dias} días)", "",
          "Versiones nuevas = la fuente cambió el contenido. Sin convertir = filas con una columna no texto en "
          "NULL teniendo valor en raw_data, medido hoy (tras la corrección debe quedar en 0 o en los valores "
          "ambiguos).", ""]
    for t in tablas:
        L += [f"**{t.tabla}**", "", "| Día | Filas | Cargas | Versiones nuevas | Filas sin convertir |",
              "|---|---:|---:|---:|---:|"]
        L += [f"| {d} | {f:,} | {c:,} | {n:,} | {s:,} |" for d, f, c, n, s in t.por_dia] or ["| — | 0 | 0 | 0 | 0 |"]
        L.append("")
    return "\n".join(L)
