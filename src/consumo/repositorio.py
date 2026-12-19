"""Escritura en la BD canónica: solo tablas de información (sngrNN_*) con columnas de metadata.

Toda la lógica de control (¿cambió?, versión, atomicidad, una ejecución a la vez) vive aquí, en Python.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.conninfo import conninfo_to_dict

from consumo.config import Paquete
from consumo.modelo import Mapeo, columnas_clave, columnas_tabla, convertir, nombre_tabla
from consumo.normalizar import json_canonico

# Candado de sesión: una sola ejecución de consumo a la vez contra la canónica (no crea objetos en la BD).
CANDADO_GLOBAL = 0x45564E01


class ErrorBD(Exception):
    pass


@dataclass
class Resultado:
    resultado: str           # NUEVA_VERSION | SIN_CAMBIOS
    version: int
    filas: int
    cambios: dict | None     # {"agregadas","eliminadas","iguales"} vs versión anterior (calculado al vuelo)


def conectar(dsn: str, nombre: str) -> psycopg.Connection:
    try:
        # autocommit: cada `with conn.transaction()` es una transacción real (no un savepoint).
        return psycopg.connect(dsn, connect_timeout=15, application_name="consumo", autocommit=True)
    except psycopg.Error as e:
        motivo = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        motivo = motivo.removeprefix("connection failed: ")
        raise ErrorBD(f"No se pudo conectar a la BD '{nombre}': {motivo}") from e


def esquema_actual(conn: psycopg.Connection) -> str | None:
    """Esquema donde se resuelven las tablas: el primero existente del search_path de la conexión."""
    return conn.execute("SELECT current_schema()").fetchone()[0]


def verificar_tablas(conn: psycopg.Connection, nombre: str, paquetes: list[Paquete]) -> str:
    esquema = esquema_actual(conn)
    ruta = conn.execute("SHOW search_path").fetchone()[0]
    if esquema is None:
        raise ErrorBD(f"En la BD '{nombre}' ningún esquema del search_path ({ruta}) existe. Revisar "
                      "options=-csearch_path%3D<esquema> en la cadena de conexión o crear el esquema.")
    faltan = [p.tabla for p in paquetes if p.tabla and
              conn.execute("SELECT to_regclass(%s)", (f"{esquema}.{p.tabla}",)).fetchone()[0] is None]
    if faltan:
        raise ErrorBD(f"En la BD '{nombre}', esquema '{esquema}' (search_path: {ruta}), faltan tablas: "
                      f"{', '.join(faltan)}. Ejecutar el DDL para ese esquema (consumo ddl --esquema {esquema}) "
                      "o apuntar la cadena de conexión al esquema correcto con ?options=-csearch_path%3D<esquema>.")
    return esquema


def destino_visible(dsn: str) -> str:
    """usuario@host:puerto/bd de una cadena de conexión, sin la clave (para mostrar en consola)."""
    try:
        d = conninfo_to_dict(dsn)
    except psycopg.Error:
        return "(cadena de conexión con formato inválido)"
    return f"{d.get('user', '?')}@{d.get('host', 'localhost')}:{d.get('port', 5432)}/{d.get('dbname', '?')}"


@dataclass
class Chequeo:
    ok: bool
    texto: str
    que_hacer: str = ""


def diagnosticar(conn: psycopg.Connection, paquetes: list[Paquete]) -> list[Chequeo]:
    """Pruebas de solo lectura: servidor, esquema, tablas, columnas y permisos SELECT/INSERT."""
    salida = []
    version = conn.execute("SHOW server_version").fetchone()[0]
    bd, usuario = conn.execute("SELECT current_database(), current_user").fetchone()
    salida.append(Chequeo(True, f"PostgreSQL {version} · base {bd} · usuario {usuario}"))
    esquema = esquema_actual(conn)
    ruta = conn.execute("SHOW search_path").fetchone()[0]
    if esquema is None:
        salida.append(Chequeo(False, f"Ningún esquema del search_path existe ({ruta})",
                              "Crear el esquema o corregir options=-csearch_path%3D<esquema> en la cadena."))
        return salida
    salida.append(Chequeo(True, f"Esquema de trabajo: {esquema}"))
    for p in paquetes:
        if not p.tabla:
            continue
        t = f"{esquema}.{p.tabla}"
        if conn.execute("SELECT to_regclass(%s)", (t,)).fetchone()[0] is None:
            salida.append(Chequeo(False, f"{p.tabla}: no existe",
                                  "Ejecutar sql/001_tablas_sngr.sql en esta base "
                                  f"(o consumo ddl --esquema {esquema} si no es public)."))
            continue
        reales = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s",
            (esquema, p.tabla))}
        esperadas = set(columnas_tabla(p))
        faltan, sobran = sorted(esperadas - reales), sorted(reales - esperadas)
        permisos = {priv: conn.execute("SELECT has_table_privilege(%s, %s)", (t, priv)).fetchone()[0]
                    for priv in ("SELECT", "INSERT")}
        sin = [k for k, v in permisos.items() if not v]
        if faltan:
            salida.append(Chequeo(False, f"{p.tabla}: faltan columnas {', '.join(faltan)}",
                                  "La tabla es de una versión anterior del modelo: aplicar el ALTER correspondiente."))
        elif sin:
            salida.append(Chequeo(False, f"{p.tabla}: el usuario {usuario} no tiene permiso {' ni '.join(sin)}",
                                  f"GRANT SELECT, INSERT ON {t} TO {usuario};"))
        else:
            extra = f" · columnas extra no usadas: {', '.join(sobran)}" if sobran else ""
            salida.append(Chequeo(True, f"{p.tabla}: existe, {len(reales)} columnas, permisos SELECT e INSERT{extra}"))
    return salida


def tomar_candado(conn: psycopg.Connection) -> None:
    ok = conn.execute("SELECT pg_try_advisory_lock(%s)", (CANDADO_GLOBAL,)).fetchone()[0]
    conn.commit()
    if not ok:
        raise ErrorBD("Hay otra ejecución de consumo en curso contra el data lake. Esperar a que termine.")


def _valores_clave(p: Paquete, parametros: dict[str, str]) -> list:
    tipos = {c.nombre: c.tipo for c in p.columnas}
    return [convertir(parametros[par], tipos[col]) for par, col in p.clave]


def guardar(conn: psycopg.Connection, p: Paquete, parametros: dict[str, str], hash_datos: str,
            m: Mapeo, fecha: datetime) -> Resultado:
    """Inserta una versión nueva solo si el hash cambió. Todo en una transacción."""
    t = nombre_tabla(p)
    kcols = columnas_clave(p)
    kvals = _valores_clave(p, parametros)
    filtro = " AND ".join(f"{c} = %s" for c in kcols)
    try:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                         (t + "|" + json_canonico([str(v) for v in kvals]),))
            ultimo = conn.execute(
                f"SELECT version, content_hash FROM {t} WHERE {filtro} "
                "ORDER BY version DESC LIMIT 1", kvals).fetchone()
            if ultimo and ultimo[1] == hash_datos:
                return Resultado("SIN_CAMBIOS", ultimo[0], len(m.filas), None)

            version = ultimo[0] + 1 if ultimo else 1
            cambios = None
            if ultimo:
                previas = [json_canonico(r[0]) for r in conn.execute(
                    f"SELECT raw_data FROM {t} WHERE {filtro} AND version = %s",
                    [*kvals, ultimo[0]])]
                nuevas = [json_canonico(json.loads(o)) for o in m.origen]
                a, n = Counter(previas), Counter(nuevas)
                cambios = {"agregadas": sum((n - a).values()), "eliminadas": sum((a - n).values()),
                           "iguales": sum((a & n).values())}
            cols = columnas_tabla(p)
            with conn.cursor() as cur, cur.copy(f"COPY {t} ({', '.join(cols)}) FROM STDIN") as cp:
                for i, (fila, origen) in enumerate(zip(m.filas, m.origen), start=1):
                    cp.write_row([*fila, version, fecha, i, hash_datos, origen])
            return Resultado("NUEVA_VERSION", version, len(m.filas), cambios)
    except psycopg.Error as e:
        raise ErrorBD(f"Error al guardar en {t}: {str(e).strip()}") from e


def resumen_tablas(conn: psycopg.Connection, paquetes: list[Paquete]) -> list[tuple]:
    salida = []
    for p in paquetes:
        if not p.tabla:
            continue
        kcols = ", ".join(columnas_clave(p))
        fila = conn.execute(
            f"""SELECT count(*), count(DISTINCT ({kcols})), count(DISTINCT ({kcols}, version)),
                       max(created_at)
                FROM {nombre_tabla(p)}""").fetchone()
        salida.append((p, *fila))
    conn.rollback()
    return salida
