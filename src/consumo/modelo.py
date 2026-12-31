"""Modelo físico: columnas de metadata, conversión de tipos y DDL (generado desde paquetes.toml)."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from consumo.config import Paquete
from consumo.normalizar import json_canonico
from consumo.soap import Fila

# (columna, tipo SQL, comentario) — metadata del proceso, igual en todas las tablas.
METADATA = [
    ("version", "integer NOT NULL",
     "Versión del registro (1, 2, 3...). Aumenta solo si cambia el contenido de ese registro."),
    ("created_at", "timestamptz NOT NULL",
     "Fecha y hora en que se guardó esta versión del registro (inicio de vigencia)."),
    ("ended_at", "timestamptz",
     "Fin de vigencia: el registro cambió o la fuente dejó de enviarlo. NULL = vigente."),
    ("content_hash", "char(64) NOT NULL",
     "SHA-256 del contenido de este registro (JSON con claves ordenadas; no depende del orden de la respuesta "
     "ni del cruce sexo/sexoId)."),
    ("raw_data", "jsonb NOT NULL",
     "Fila tal cual llegó de DINARDAP (campo -> valor en texto, nombres originales). "
     "Respaldo de la conversión de tipos y registro de campos no mapeados."),
]
NOMBRES_METADATA = [m[0] for m in METADATA]

SQL_TIPO = {"text": "text", "integer": "integer", "bigint": "bigint", "numeric": "numeric",
            "boolean": "boolean", "date": "date", "timestamp": "timestamp", "timestamptz": "timestamptz",
            "coordenada": "numeric", "altitud": "numeric"}
VERDAD = {"true": True, "t": True, "1": True, "si": True, "sí": True, "s": True,
          "false": False, "f": False, "0": False, "no": False, "n": False}


class ErrorConversion(ValueError):
    pass


# Grados-minutos-segundos: 0°37'21.75"S, 78°07'19.1"W (O = oeste). Sin espacios (se quitan antes).
_GMS = re.compile(r"^(\d{1,3})°(\d{1,2})['’′](\d{1,2}(?:\.\d+)?)?(?:\"|''|”|″)?([NSEWO])?$")


def _coordenada(v: str) -> Decimal:
    """Latitud/longitud en grados decimales. Acepta (decisión del usuario, 21-12-2026, tras ver los valores
    reales): coma decimal, espacios, '°' o ',' al final, y grados-minutos-segundos con hemisferio
    (S/W/O = negativo). Lo ambiguo ('-0-623', '-.78.123') o fuera de ±180 no convierte."""
    t = v.strip().upper().replace(" ", "")
    m = _GMS.match(t)
    if m:
        g, mi, s, h = m.groups()
        d = Decimal(g) + Decimal(mi) / 60 + Decimal(s or "0") / 3600
        if Decimal(mi) >= 60 or Decimal(s or "0") >= 60:
            raise ErrorConversion
        d = (-d if h in ("S", "W", "O") else d).quantize(Decimal("0.0000001"))
    else:
        t = t.rstrip("°").rstrip(",")
        if t.count(",") == 1 and "." not in t:
            t = t.replace(",", ".")
        d = Decimal(t)
    if not d.is_finite() or abs(d) > 180:
        raise ErrorConversion
    return d


def _altitud(v: str) -> Decimal:
    """Altitud en metros. Acepta 'msnm' al final ('2850 msnm', '2850msnm.') y, solo junto a 'msnm', el punto
    de miles ('2.850 msnm' = 2850 m). Coma decimal como en coordenadas. Fuera de -500..7000 m no convierte."""
    t = v.strip().lower().replace(" ", "")
    con_msnm = re.search(r"m\.?s\.?n\.?m\.?$", t) is not None
    t = re.sub(r"m\.?s\.?n\.?m\.?$", "", t)
    if con_msnm and re.fullmatch(r"\d{1,2}\.\d{3}", t):
        t = t.replace(".", "")
    elif t.count(",") == 1 and "." not in t:
        t = t.replace(",", ".")
    d = Decimal(t)
    if not d.is_finite() or not -500 <= d <= 7000:
        raise ErrorConversion
    return d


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
        if tipo == "coordenada":
            return _coordenada(v)
        if tipo == "altitud":
            return _altitud(v)
    except (InvalidOperation, KeyError, ValueError, ErrorConversion):
        raise ErrorConversion(f"'{valor}' no es {tipo}") from None
    raise ErrorConversion(f"tipo desconocido {tipo}")


@dataclass
class Mapeo:
    filas: list[tuple] = field(default_factory=list)       # valores tipados por columna, en orden de paquete.columnas
    origen: list[str] = field(default_factory=list)        # raw_data (json) por fila
    huellas: list[str] = field(default_factory=list)       # content_hash por fila
    no_convertidos: Counter = field(default_factory=Counter)   # columna -> cantidad de valores puestos en NULL
    ejemplos: dict[str, str] = field(default_factory=dict)     # columna -> primer valor que no convirtió
    campos_nuevos: list[str] = field(default_factory=list)     # campos que llegaron y no están mapeados
    campos_faltantes: list[str] = field(default_factory=list)  # campos mapeados que no llegaron
    clave_distinta: int = 0                                     # filas cuyo valor de clave difiere del parámetro
    intercambiadas: int = 0                                     # filas con un par de campos cruzado (ver intercambiables)


def _convierte(valor: str | None, tipo: str) -> bool:
    try:
        convertir(valor, tipo)
        return True
    except ErrorConversion:
        return False


def asignar_intercambiables(paquete: Paquete, datos: dict) -> tuple[dict, int]:
    """Para cada par de `intercambiables`, si los valores solo convierten a sus columnas con los nombres
    cruzados, se cruzan (p. ej. 'sexo'='Hombre' y 'sexoId'='1' → sexo_id=1, sexo='Hombre').
    No cambia ningún valor: solo decide a qué columna va cada uno. raw_data guarda la fila tal cual llegó."""
    if not paquete.intercambiables:
        return datos, 0
    tipo = {c.campo: c.tipo for c in paquete.columnas if c.parametro is None}

    def lleno(v) -> bool:
        return v is not None and str(v).strip() != ""

    def tipados(ta, tb, va, vb) -> int:   # valores no vacíos que quedan en columnas no-texto
        return sum(t != "text" and lleno(v) for t, v in ((ta, va), (tb, vb)))

    cruzados = 0
    for a, b in paquete.intercambiables:
        va, vb = datos.get(a), datos.get(b)
        normal = _convierte(va, tipo[a]) and _convierte(vb, tipo[b])
        cruz = _convierte(va, tipo[b]) and _convierte(vb, tipo[a])
        # si los dos sirven (p. ej. uno vacío), gana el que deja el id en la columna numérica
        if cruz and (not normal or tipados(tipo[a], tipo[b], vb, va) > tipados(tipo[a], tipo[b], va, vb)):
            datos = {**datos, a: vb, b: va}
            cruzados += 1
    return datos, cruzados


def huella_registro(paquete: Paquete, datos: dict) -> str:
    """content_hash de un registro: SHA-256 de su JSON canónico con los pares intercambiables ya ordenados.
    Así, ni el orden de la respuesta ni un cruce de nombres de la fuente (sexo/sexoId) cuentan como cambio."""
    return hashlib.sha256(json_canonico(asignar_intercambiables(paquete, datos)[0]).encode("utf-8")).hexdigest()


def origen_columna(p: Paquete, c) -> str:
    """De dónde sale el valor de una columna (para COMMENT ON y el diccionario)."""
    if c.parametro:
        return f"parámetro de entrada {c.parametro}"
    for a, b in p.intercambiables:
        if c.campo in (a, b):
            otro = b if c.campo == a else a
            return (f"campo DINARDAP '{c.campo}', o '{otro}' cuando la fuente los envía cruzados: se asigna "
                    "según la forma del valor")
    return f"campo DINARDAP '{c.campo}'"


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
        datos, cruzados = asignar_intercambiables(paquete, f.datos)
        m.intercambiadas += bool(cruzados)
        for c in paquete.columnas:
            if c.parametro is not None:
                bruto = parametros[c.parametro]
            else:
                bruto = datos.get(c.campo)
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
        m.huellas.append(huella_registro(paquete, f.datos))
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
        "-- Histórico por registro: PK = id del registro + version; vigente = ended_at IS NULL.",
        "-- Metadata en: version, created_at, ended_at, content_hash, raw_data.",
        "-- =====================================================================",
    ]
    if esquema and esquema != "public":  # public es compartido: no se crea ni se comenta
        salida += [f"CREATE SCHEMA IF NOT EXISTS {esquema};"]
    for p in sorted(paquetes, key=lambda x: x.tabla or ""):
        if not p.tabla:
            salida += ["", f"-- Paquete {p.codigo} {p.nombre}: sin tabla. {p.descripcion}"]
            continue
        t = nombre_tabla(p, esquema)
        defs = [f"    {c.nombre:<40} {SQL_TIPO[c.tipo]}" + (" NOT NULL" if c.nombre in p.llave else "")
                for c in p.columnas]
        defs += [f"    {n:<40} {tipo}" for n, tipo, _ in METADATA]
        pk = ", ".join(p.llave + ["version"])
        defs.append(f"    CONSTRAINT pk_{p.tabla} PRIMARY KEY ({pk})")
        defs.append(f"    CONSTRAINT ck_{p.tabla}_vigencia CHECK (version >= 1 AND ended_at >= created_at)")
        salida += [
            "",
            "-- ---------------------------------------------------------------------",
            f"-- Paquete {p.codigo} {p.nombre}",
            f"CREATE TABLE IF NOT EXISTS {t} (",
            ",\n".join(defs),
            ");",
            "-- un solo vigente por id de la fuente",
            f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{p.tabla}_vigente ON {t} ({p.id_natural}) WHERE ended_at IS NULL;",
            f"COMMENT ON TABLE {t} IS {_lit(p.descripcion)};",
        ]
        for c in p.columnas:
            origen = origen_columna(p, c)
            salida.append(f"COMMENT ON COLUMN {t}.{c.nombre} IS {_lit(f'{c.comentario} [{origen}]')};")
        for n, _, com in METADATA:
            salida.append(f"COMMENT ON COLUMN {t}.{n} IS {_lit('METADATA DEL PROCESO. ' + com)};")
    return "\n".join(salida) + "\n"
