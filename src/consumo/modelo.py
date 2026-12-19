"""Modelo físico: columnas de metadata, conversión de tipos y DDL (generado desde paquetes.toml)."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from consumo.config import Paquete
from consumo.soap import Fila

# (columna, tipo SQL, comentario) — metadata del proceso, igual en todas las tablas.
METADATA = [
    ("version", "integer NOT NULL",
     "Versión de la carga para la clave de consulta (1, 2, 3...). Se crea una versión nueva solo si el "
     "contenido devuelto por DINARDAP cambió. La vigente es la mayor."),
    ("created_at", "timestamptz NOT NULL",
     "Fecha y hora en que se guardó esta versión. Igual para todas las filas de la misma versión."),
    ("row_num", "integer NOT NULL",
     "Posición de la fila dentro de la respuesta DINARDAP (1..n)."),
    ("content_hash", "char(64) NOT NULL",
     "SHA-256 del contenido completo de la respuesta (independiente del orden de las filas). "
     "Igual en todas las filas de la versión; si la siguiente consulta da el mismo hash no se inserta nada."),
    ("raw_data", "jsonb NOT NULL",
     "Fila tal cual llegó de DINARDAP (campo -> valor en texto, nombres originales). "
     "Respaldo de la conversión de tipos y registro de campos no mapeados."),
]
NOMBRES_METADATA = [m[0] for m in METADATA]

SQL_TIPO = {"text": "text", "integer": "integer", "bigint": "bigint", "numeric": "numeric",
            "boolean": "boolean", "date": "date", "timestamp": "timestamp", "timestamptz": "timestamptz"}
VERDAD = {"true": True, "t": True, "1": True, "si": True, "sí": True, "s": True,
          "false": False, "f": False, "0": False, "no": False, "n": False}


class ErrorConversion(ValueError):
    pass


def convertir(valor: str | None, tipo: str):
    """Sin transformaciones de contenido: el texto se guarda tal cual llega (S/N, N/A... incluidos).
    Solo el vacío pasa a NULL. Cualquier limpieza se decide después de analizar el universo de valores."""
    if valor is None:
        return None
    v = valor.strip()
    if v == "":
        return None
    try:
        if tipo == "text":
            return valor
        if tipo in ("integer", "bigint"):
            d = Decimal(v)
            if d != d.to_integral_value():
                raise ErrorConversion
            return int(d)
        if tipo == "numeric":
            return Decimal(v)
        if tipo == "boolean":
            return VERDAD[v.lower()]
        if tipo == "date":
            return date.fromisoformat(v[:10])
        if tipo in ("timestamp", "timestamptz"):
            return datetime.fromisoformat(v)
    except (InvalidOperation, KeyError, ValueError, ErrorConversion):
        raise ErrorConversion(f"'{valor}' no es {tipo}") from None
    raise ErrorConversion(f"tipo desconocido {tipo}")


@dataclass
class Mapeo:
    filas: list[tuple] = field(default_factory=list)       # valores tipados por columna, en orden de paquete.columnas
    origen: list[str] = field(default_factory=list)        # raw_data (json) por fila
    no_convertidos: Counter = field(default_factory=Counter)   # columna -> cantidad de valores puestos en NULL
    ejemplos: dict[str, str] = field(default_factory=dict)     # columna -> primer valor que no convirtió
    campos_nuevos: list[str] = field(default_factory=list)     # campos que llegaron y no están mapeados
    campos_faltantes: list[str] = field(default_factory=list)  # campos mapeados que no llegaron
    clave_distinta: int = 0                                     # filas cuyo valor de clave difiere del parámetro

def mapear(paquete: Paquete, parametros: dict[str, str], filas: list[Fila]) -> Mapeo:
    m = Mapeo()
    mapeados = {c.campo for c in paquete.columnas if c.parametro is None}
    llegados: list[str] = []
    for f in filas:
        llegados += [k for k in f.datos if k not in llegados]
    m.campos_nuevos = [k for k in llegados if k not in mapeados]
    m.campos_faltantes = [c for c in mapeados if filas and c not in llegados]
    cols_clave = {col: par for par, col in paquete.clave}

    for f in filas:
        valores = []
        for c in paquete.columnas:
            if c.parametro is not None:
                bruto = parametros[c.parametro]
            else:
                bruto = f.datos.get(c.campo)
                if c.nombre in cols_clave and bruto not in (None, "") and bruto != parametros[cols_clave[c.nombre]]:
                    m.clave_distinta += 1
                if c.nombre in cols_clave:   # la clave siempre es el valor consultado
                    bruto = parametros[cols_clave[c.nombre]]
            try:
                valores.append(convertir(bruto, c.tipo))
            except ErrorConversion:
                valores.append(None)
                m.no_convertidos[c.nombre] += 1
                m.ejemplos.setdefault(c.nombre, bruto)
        m.filas.append(tuple(valores))
        m.origen.append(json.dumps(f.datos, ensure_ascii=False))
    return m


def nombre_tabla(p: Paquete, esquema: str | None = None) -> str:
    """Sin esquema: nombre sin calificar, que PostgreSQL resuelve con el search_path de la conexión
    (configurable en la cadena: ?options=-csearch_path%3Dmi_esquema). Con esquema: calificado (DDL)."""
    return f"{esquema}.{p.tabla}" if esquema else p.tabla


def columnas_tabla(p: Paquete) -> list[str]:
    return [c.nombre for c in p.columnas] + NOMBRES_METADATA


def columnas_clave(p: Paquete) -> list[str]:
    return [col for _, col in p.clave]


def _lit(texto: str) -> str:
    return "'" + texto.replace("'", "''") + "'"


def ddl(paquetes: list[Paquete], esquema: str | None = None) -> str:
    """Sin esquema: nombres sin calificar (se crean en el esquema de la sesión, normalmente public).
    Con esquema: CREATE SCHEMA + nombres calificados."""
    if esquema is not None and not re.match(r"^[a-z_][a-z0-9_]*$", esquema):
        raise ValueError(f"Esquema inválido: '{esquema}' (minúsculas, números y _).")
    salida = [
        "-- =====================================================================",
        "-- SNGR · Evaluación Inicial de Necesidades (EVIN): tablas de información sngrNN_<entidad>.",
        "-- GENERADO desde paquetes.toml: no editar a mano.",
        "-- Ejecutar en el data lake y en cada réplica. PostgreSQL >= 12.",
        "-- Histórico append-only; metadata en: version, created_at, row_num, content_hash, raw_data.",
        "-- =====================================================================",
    ]
    if esquema and esquema != "public":  # public es compartido: no se crea ni se comenta
        salida += [f"CREATE SCHEMA IF NOT EXISTS {esquema};"]
    for p in sorted(paquetes, key=lambda x: x.tabla or ""):
        if not p.tabla:
            salida += ["", f"-- Paquete {p.codigo} {p.nombre}: sin tabla. {p.descripcion}"]
            continue
        t = nombre_tabla(p, esquema)
        defs = [f"    {c.nombre:<40} {SQL_TIPO[c.tipo]}" + (" NOT NULL" if c.nombre in columnas_clave(p) else "")
                for c in p.columnas]
        defs += [f"    {n:<40} {tipo}" for n, tipo, _ in METADATA]
        pk = ", ".join(columnas_clave(p) + ["version", "row_num"])
        defs.append(f"    CONSTRAINT pk_{p.tabla} PRIMARY KEY ({pk})")
        salida += [
            "",
            "-- ---------------------------------------------------------------------",
            f"-- Paquete {p.codigo} {p.nombre}",
            f"CREATE TABLE IF NOT EXISTS {t} (",
            ",\n".join(defs),
            ");",
            f"COMMENT ON TABLE {t} IS {_lit(p.descripcion)};",
        ]
        for c in p.columnas:
            origen = f"parámetro de entrada {c.parametro}" if c.parametro else f"campo DINARDAP '{c.campo}'"
            salida.append(f"COMMENT ON COLUMN {t}.{c.nombre} IS {_lit(f'{c.comentario} [{origen}]')};")
        for n, _, com in METADATA:
            salida.append(f"COMMENT ON COLUMN {t}.{n} IS {_lit('METADATA DEL PROCESO. ' + com)};")
    return "\n".join(salida) + "\n"
