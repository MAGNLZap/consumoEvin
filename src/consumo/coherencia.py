"""Coherencia de las columnas tipadas con raw_data. SOLO LECTURA.

Cada fila guarda la respuesta tal cual en raw_data y, además, sus columnas tipadas (sexo_id, coord_latitud...).
Las columnas deben ser exactamente lo que da el mapeo ACTUAL de paquetes.toml aplicado a raw_data. Cuando
el mapeo mejora (p. ej. sexo/sexoId cruzados, coordenadas con coma) las filas ya cargadas quedan con el
valor anterior, y volver a consultar no las corrige: el contenido no cambió, sale SIN CAMBIOS.

Este módulo encuentra esas diferencias y escribe un SQL de corrección para que el usuario lo revise y
ejecute SOLO en el data lake; luego `consumo replicar --reparar` lo lleva a las réplicas.
El SQL solo cambia columnas tipadas; nunca raw_data, version, created_at, ended_at ni content_hash, y solo
donde la columna aún tiene el valor anterior (repetirlo no hace nada).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

import psycopg

from consumo.config import Paquete
from consumo.modelo import SQL_TIPO, ErrorConversion, asignar_intercambiables, columnas_clave, convertir, nombre_tabla


@dataclass
class Diferencia:
    clave: str
    registro: str            # id del registro dentro de la consulta ('' si la consulta es un solo registro)
    version: int
    columna: str
    anterior: str | None     # valor actual en la tabla (como texto de PostgreSQL)
    nuevo: str | None        # valor que da el mapeo actual (texto listo para castear)


@dataclass
class Revision:
    tabla: str
    filas_revisadas: int = 0
    diferencias: list[Diferencia] = field(default_factory=list)
    formas: Counter = field(default_factory=Counter)   # (columna, forma anterior, forma nueva) -> filas


def forma(v: str | None) -> str:
    """Forma de un valor sin exponer datos: dígitos como #, recortado."""
    return "NULL" if v is None else re.sub(r"\d", "#", v)[:24]


def texto_sql(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


def _iguales(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return a == b


def revisar(conn: psycopg.Connection, p: Paquete, todas: bool = False) -> Revision:
    """Compara cada fila con su mapeo desde raw_data. Por defecto solo mira las filas con alguna columna
    NULL cuyo campo sí trae valor (las únicas que un mapeo mejorado puede cambiar); `todas` revisa todo."""
    t = nombre_tabla(p)
    rev = Revision(t)
    kcols = columnas_clave(p)
    if len(kcols) != 1:
        raise ValueError(f"{t}: la revisión de coherencia espera una sola columna clave.")
    k = kcols[0]
    cols = [c for c in p.columnas if c.parametro is None and c.nombre != k]
    if not cols:
        return rev
    filtro = ""
    if not todas:
        conds = [f"({c.nombre} IS NULL AND coalesce(btrim(raw_data->>'{c.campo}'), '') <> '')" for c in cols]
        par = {x for pr in p.intercambiables for x in pr}   # un par cruzado puede dejar NULL con su campo vacío
        conds += [f"{c.nombre} IS NULL" for c in cols if c.campo in par]
        filtro = "WHERE " + " OR ".join(conds)
    sel = ", ".join(f"{c.nombre}, {c.nombre}::text" for c in cols)
    reg = f"{p.registro}::text" if p.registro else "''"
    sql = f"SELECT {k}::text, {reg}, version, raw_data, {sel} FROM {t} {filtro}"
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        with conn.cursor(name="consumo_coherencia") as cur:
            cur.itersize = 5000
            cur.execute(sql)
            for fila in cur:
                rev.filas_revisadas += 1
                clave, registro, version, raw = fila[0], fila[1], fila[2], fila[3]
                datos = raw if isinstance(raw, dict) else json.loads(raw)
                datos, _ = asignar_intercambiables(p, datos)
                for i, c in enumerate(cols):
                    actual, actual_txt = fila[4 + 2 * i], fila[5 + 2 * i]
                    try:
                        nuevo = convertir(datos.get(c.campo), c.tipo)
                    except ErrorConversion:
                        nuevo = None
                    if not _iguales(actual, nuevo):
                        d = Diferencia(clave, registro, version, c.nombre, actual_txt, texto_sql(nuevo))
                        rev.diferencias.append(d)
                        rev.formas[(c.nombre, forma(d.anterior), forma(d.nuevo))] += 1
    return rev


def _copy(v: str | None) -> str:
    if v is None:
        return r"\N"
    return v.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def sql_correccion(paquetes: list[Paquete], revisiones: list[Revision], generado: str) -> str:
    """Un solo script psql, en una transacción: carga las diferencias en una tabla temporal y actualiza
    cada columna solo donde todavía tiene el valor anterior."""
    por_tabla = {r.tabla: r for r in revisiones if r.diferencias}
    total = sum(len(r.diferencias) for r in por_tabla.values())
    L = [f"-- Corrección de coherencia: columnas tipadas = mapeo actual de paquetes.toml aplicado a raw_data.",
         f"-- Generado por `consumo coherencia --sql` el {generado}. {total} valor(es) en "
         f"{len(por_tabla)} tabla(s).",
         "-- Solo cambia columnas tipadas; NO toca raw_data, version, created_at, ended_at ni content_hash.",
         "-- Cada valor se cambia solo si la columna todavía tiene el valor anterior: repetirlo no hace nada.",
         "-- Ejecutar con psql SOLO en el data lake:",
         "--     psql \"<cadena de conexión>\" -f este_archivo.sql",
         "-- Después: `consumo coherencia` debe informar 0 diferencias; luego `consumo replicar --reparar`",
         "-- lleva la corrección a las réplicas y `consumo verificar --completo` lo comprueba.",
         "-- Contiene valores de las tablas (claves y datos corregidos): no compartir.",
         "\\set ON_ERROR_STOP on", "BEGIN;",
         "CREATE TEMP TABLE _coherencia (tabla text, clave text, registro text, version integer, "
         "columna text, anterior text, nuevo text) ON COMMIT DROP;",
         "COPY _coherencia FROM stdin;"]
    for r in por_tabla.values():
        for d in r.diferencias:
            L.append("\t".join([r.tabla, _copy(d.clave), _copy(d.registro), str(d.version), d.columna,
                                _copy(d.anterior), _copy(d.nuevo)]))
    L.append("\\.")
    tipos = {nombre_tabla(p): ({c.nombre: SQL_TIPO[c.tipo] for c in p.columnas}, columnas_clave(p)[0], p.registro)
             for p in paquetes if p.tabla}
    for tabla, r in por_tabla.items():
        tipo_col, k, reg = tipos[tabla]
        n = Counter(d.columna for d in r.diferencias)
        for col in sorted(n):
            L += [f"-- {tabla}.{col}: se esperan {n[col]} fila(s)",
                  f"UPDATE {tabla} t SET {col} = f.nuevo::{tipo_col[col]} FROM _coherencia f "
                  f"WHERE f.tabla = '{tabla}' AND f.columna = '{col}' AND t.{k} = f.clave::{tipo_col[k]} "
                  f"AND t.version = f.version " + (f"AND t.{reg} = f.registro::{tipo_col[reg]} " if reg else "")
                  + f"AND t.{col}::text IS NOT DISTINCT FROM f.anterior;"]
    L += ["COMMIT;", ""]
    return "\n".join(L)
