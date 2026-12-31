"""Indicadores de calidad de una base (data lake o réplica). SOLO LECTURA y solo conteos agregados.

Sirve de evidencia día a día (sin datos personales: se puede compartir):
  1. Coherencia   columnas tipadas = mapeo actual de raw_data (coherencia.revisar). Esperado: 0 diferencias.
  2. Por día      filas cargadas, consultas que trajeron algo, versiones nuevas y filas sin convertir HOY (columna no texto en NULL
                  con valor en raw_data). Las versiones nuevas muestran p. ej. el pico del 20-12-2026 (cambio de
                  formato de la fuente) y que no se repite; sin convertir debe quedar en 0 o en lo ambiguo.
  3. Integridad   metadata completa; versiones 1..n seguidas, con vigencias que no se cruzan y solo la última
                  vigente; ningún registro vigente que dependa de otro que ya terminó o no existe; y, si la fuente
                  declara el total (total_en), que los vigentes no sean menos. Esperado: 0.
  4. Volumen      claves de consulta, registros, filas y filas vigentes.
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
    registros: int = 0
    filas: int = 0
    vigentes: int = 0
    sin_metadata: int = 0
    solo_vigentes: bool = False          # réplica vigente: no hay histórico que revisar
    versiones_mal: int = 0               # saltos, vigencias cruzadas, copia idéntica seguida o vigente que no es la última
    sin_padre: int = 0                   # vigentes cuyo registro padre no está vigente (miembro sin núcleo)
    incompletas: int = 0                 # claves con menos vigentes que el total declarado por la fuente
    por_dia: list[tuple[date, int, int, int, int]] = field(default_factory=list)  # día, filas, cargas, nuevas, sin conv.

    @property
    def integridad(self) -> int:
        return self.sin_metadata + self.versiones_mal + self.sin_padre + self.incompletas


def medir(conn: psycopg.Connection, p: Paquete, dias: int, padre: tuple[str, str] | None = None,
          solo_vigentes: bool = False) -> Tabla:
    """padre: (tabla, columna) de la que depende la clave de este paquete (proceso.relaciones).
    solo_vigentes: en una réplica vigente la versión puede empezar en 2; lo incorrecto es tener filas terminadas."""
    from consumo import coherencia as coh
    t = nombre_tabla(p)
    k = ", ".join(columnas_clave(p))
    r = Tabla(t, solo_vigentes=solo_vigentes)
    rev = coh.revisar(conn, p)
    r.diferencias = len(rev.diferencias)
    r.ambiguas = rev.filas_revisadas - len({(d.clave, d.registro, d.version) for d in rev.diferencias})
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        llave = ", ".join(p.llave)
        r.claves, r.registros, r.filas, r.vigentes, r.sin_metadata = conn.execute(
            f"SELECT count(DISTINCT ({k})), count(DISTINCT ({llave})), count(*), "
            f"count(*) FILTER (WHERE ended_at IS NULL), "
            f"count(*) FILTER (WHERE raw_data IS NULL OR content_hash IS NULL) FROM {t}").fetchone()
        r.versiones_mal = r.filas - r.vigentes if solo_vigentes else conn.execute(
            f"""SELECT count(*) FROM (
                  SELECT version, content_hash, created_at, ended_at, row_number() OVER w AS n,
                         lag(content_hash) OVER w AS h_ant, lag(ended_at) OVER w AS fin_ant,
                         lead(version) OVER w AS sigue
                  FROM {t} WINDOW w AS (PARTITION BY {llave} ORDER BY version)) x
                WHERE version <> n OR (ended_at IS NULL AND sigue IS NOT NULL)
                   OR (n > 1 AND (fin_ant > created_at OR (h_ant = content_hash AND fin_ant = created_at)))"""
        ).fetchone()[0]
        if padre:
            r.sin_padre = conn.execute(
                f"SELECT count(*) FROM {t} x WHERE ended_at IS NULL AND NOT EXISTS (SELECT 1 FROM {padre[0]} y "
                f"WHERE y.{padre[1]} = x.{columnas_clave(p)[0]} AND y.ended_at IS NULL)").fetchone()[0]
        if p.total_en:
            r.incompletas = conn.execute(
                f"SELECT count(*) FROM {p.total_en[0]} e LEFT JOIN (SELECT {k}, count(*) AS n FROM {t} "
                f"WHERE ended_at IS NULL GROUP BY {k}) x USING ({k}) "
                f"WHERE e.ended_at IS NULL AND coalesce(x.n, 0) < e.{p.total_en[1]}").fetchone()[0]
        r.por_dia = [tuple(f) for f in conn.execute(
            f"SELECT created_at::date, count(*), count(DISTINCT ({k}, created_at)), "
            f"count(*) FILTER (WHERE version > 1), "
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
          "| Tabla | Sin raw_data / content_hash | Versiones o vigencias incorrectas | Vigentes sin su registro padre | "
          "Claves con menos vigentes que el total de la fuente |",
          "|---|---:|---:|---:|---:|"]
    L += [f"| {t.tabla} | {t.sin_metadata} | {t.versiones_mal} | {t.sin_padre} | {t.incompletas} |" for t in tablas]
    L += ["", "## 3. Volumen", "", "| Tabla | Claves de consulta | Registros | Filas (todas las versiones) | Filas vigentes |",
          "|---|---:|---:|---:|---:|"]
    L += [f"| {t.tabla} | {t.claves:,} | {t.registros:,} | {t.filas:,} | {t.vigentes:,} |" for t in tablas]
    L += ["", f"## 4. Cargas por día (últimos {dias} días)", "",
          "Versiones nuevas = registros que la fuente cambió. Sin convertir = filas con una columna no texto en "
          "NULL teniendo valor en raw_data, medido hoy (tras la corrección debe quedar en 0 o en los valores "
          "ambiguos).", ""]
    for t in tablas:
        L += [f"**{t.tabla}**", "", "| Día | Filas | Consultas con novedades | Versiones nuevas | Filas sin convertir |",
              "|---|---:|---:|---:|---:|"]
        L += [f"| {d} | {f:,} | {c:,} | {n:,} | {s:,} |" for d, f, c, n, s in t.por_dia] or ["| — | 0 | 0 | 0 | 0 |"]
        L.append("")
    return "\n".join(L)
