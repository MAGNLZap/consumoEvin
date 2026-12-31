"""Escritura en la BD canónica: solo tablas de información (sngrNN_*) con columnas de metadata.

Toda la lógica de control (¿cambió?, versión, atomicidad, una ejecución a la vez) vive aquí, en Python.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.conninfo import conninfo_to_dict

from consumo.config import Paquete
from consumo.modelo import SQL_TIPO, Mapeo, columnas_clave, columnas_tabla, convertir, nombre_tabla
from consumo.normalizar import json_canonico

# Candado de sesión: una sola ejecución de consumo a la vez contra la canónica (no crea objetos en la BD).
CANDADO_GLOBAL = 0x45564E01


class ErrorBD(Exception):
    pass


class ErrorDatos(Exception):
    """La respuesta no se puede guardar sin romper la identidad de los registros: no se guarda nada de ella."""


@dataclass
class Resultado:
    resultado: str           # NUEVA_VERSION (algo cambió) | SIN_CAMBIOS
    filas: int               # registros distintos de la respuesta
    cambios: dict            # {"nuevos","modificados","terminados","iguales"} respecto de lo vigente
    primera: bool = False    # primera carga de esta consulta
    repetidas: int = 0       # filas idénticas repetidas en la respuesta (se guarda una)
    retenidos: int = 0       # no vinieron, pero siguen vigentes: llegaron menos que el total declarado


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
    viejas = [p.tabla for p in paquetes if p.tabla and "ended_at" not in _columnas(conn, esquema, p.tabla)]
    if viejas:
        raise ErrorBD(f"En la BD '{nombre}' estas tablas tienen la estructura anterior (sin ended_at): "
                      f"{', '.join(viejas)}. Aplicar sql/002_version_por_registro.sql antes de seguir.")
    return esquema


def _columnas(conn: psycopg.Connection, esquema: str, tabla: str) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s",
        (esquema, tabla))}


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


def diagnosticar(conn: psycopg.Connection, paquetes: list[Paquete], replica: bool = False) -> list[Chequeo]:
    """Pruebas de solo lectura: servidor, esquema, tablas, columnas y permisos. El data lake necesita UPDATE
    (ended_at); una réplica necesita DELETE (la carga que cambió se borra y se vuelve a copiar)."""
    necesarios = ("SELECT", "INSERT", "DELETE" if replica else "UPDATE")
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
        reales = _columnas(conn, esquema, p.tabla)
        esperadas = set(columnas_tabla(p))
        faltan, sobran = sorted(esperadas - reales), sorted(reales - esperadas)
        permisos = {priv: conn.execute("SELECT has_table_privilege(%s, %s)", (t, priv)).fetchone()[0]
                    for priv in necesarios}
        sin = [k for k, v in permisos.items() if not v]
        if faltan:
            salida.append(Chequeo(False, f"{p.tabla}: faltan columnas {', '.join(faltan)}",
                                  "La tabla es de una versión anterior del modelo: aplicar el ALTER correspondiente."))
        elif sin:
            salida.append(Chequeo(False, f"{p.tabla}: el usuario {usuario} no tiene permiso {' ni '.join(sin)}",
                                  f"GRANT {', '.join(necesarios)} ON {t} TO {usuario};"))
        else:
            extra = f" · columnas extra no usadas: {', '.join(sobran)}" if sobran else ""
            salida.append(Chequeo(True, f"{p.tabla}: existe, {len(reales)} columnas, permisos {necesarios[0]}, {necesarios[1]} y {necesarios[2]}{extra}"))
    return salida


def tomar_candado(conn: psycopg.Connection) -> None:
    ok = conn.execute("SELECT pg_try_advisory_lock(%s)", (CANDADO_GLOBAL,)).fetchone()[0]
    conn.commit()
    if not ok:
        raise ErrorBD("Hay otra ejecución de consumo en curso contra el data lake. Esperar a que termine.")


def _valores_clave(p: Paquete, parametros: dict[str, str]) -> list:
    tipos = {c.nombre: c.tipo for c in p.columnas}
    return [convertir(parametros[par], tipos[col]) for par, col in p.clave]


def _sin_repetidos(p: Paquete, m: Mapeo) -> tuple[dict, int]:
    """{id del registro: posición en la respuesta} y cuántas filas idénticas se ignoraron. Un id vacío o repetido
    con datos distintos no se puede guardar sin inventar cuál vale: se rechaza la respuesta completa."""
    i_id = [c.nombre for c in p.columnas].index(p.id_natural)
    vistos: dict = {}
    repetidas = 0
    for i, fila in enumerate(m.filas):
        ident = fila[i_id]
        if ident is None:
            raise ErrorDatos(f"La fila {i + 1} de la respuesta no trae un '{p.id_natural}' válido.")
        if ident not in vistos:
            vistos[ident] = i
        elif m.huellas[vistos[ident]] == m.huellas[i]:
            repetidas += 1
        else:
            raise ErrorDatos(f"La respuesta trae dos veces {p.id_natural}={ident} con datos distintos.")
    return vistos, repetidas


def guardar(conn: psycopg.Connection, p: Paquete, parametros: dict[str, str], m: Mapeo, fecha: datetime,
            hijos: Sequence[tuple[str, str]] = (), padre: tuple[str, str] | None = None) -> Resultado:
    """Compara la respuesta con lo vigente de la misma consulta, registro por registro, en una transacción:
      * nuevo      -> se inserta
      * igual      -> no se toca (el orden de la respuesta no importa)
      * cambió     -> la versión vigente termina (ended_at) y se inserta la siguiente
      * no vino    -> termina, salvo que lleguen menos registros que el total que declara la fuente (total_en)
    Lo guardado nunca se borra ni se reescribe: solo se pone ended_at.

    hijos: (tabla, columna) cuyos registros vigentes terminan junto con el registro del que dependen.
    padre: (tabla, columna) de donde sale la clave de esta consulta; si solo existe terminado, no se guarda."""
    t, kcols, idc = nombre_tabla(p), columnas_clave(p), p.id_natural
    kvals = _valores_clave(p, parametros)
    filtro = " AND ".join(f"{c} = %s" for c in kcols)
    tipo_id = SQL_TIPO[next(c.tipo for c in p.columnas if c.nombre == idc)]
    if not m.filas:
        raise ErrorDatos("La respuesta no trae registros.")
    llegaron, repetidas = _sin_repetidos(p, m)
    try:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                         (t + "|" + json_canonico([str(v) for v in kvals]),))
            previos, ultima = {}, None   # id -> (última versión, content_hash vigente | None si terminó)
            for ident, version, h, creado, fin in conn.execute(
                    f"SELECT DISTINCT ON ({idc}) {idc}, version, content_hash, created_at, ended_at FROM {t} "
                    f"WHERE {filtro} ORDER BY {idc}, version DESC", kvals):
                previos[ident] = (version, h if fin is None else None)
                ultima = max(x for x in (ultima, creado, fin) if x is not None)
            if ultima and ultima > fecha:   # relojes de equipos distintos: la vigencia nunca retrocede
                fecha = ultima

            if p.registro:
                ajeno = conn.execute(
                    f"SELECT {idc}, {', '.join(kcols)} FROM {t} WHERE ended_at IS NULL AND {idc} = ANY(%s::{tipo_id}[]) "
                    f"AND NOT ({filtro}) LIMIT 1", [list(llegaron), *kvals]).fetchone()
                if ajeno:
                    raise ErrorDatos(f"{idc}={ajeno[0]} ya está vigente con {', '.join(kcols)}="
                                     f"{', '.join(str(x) for x in ajeno[1:])}: un registro no puede estar en dos.")
            if padre and not conn.execute(
                    f"SELECT bool_or(ended_at IS NULL) IS NOT FALSE FROM {padre[0]} WHERE {padre[1]} = %s",
                    kvals[:1]).fetchone()[0]:
                raise ErrorDatos(f"{padre[1]}={kvals[0]} ya no está vigente en {padre[0]}: no se cargan sus registros.")

            nuevos = [i for i in llegaron if i not in previos or previos[i][1] is None]
            cambiados = [i for i in llegaron if i in previos and previos[i][1] is not None
                         and previos[i][1] != m.huellas[llegaron[i]]]
            faltan = [i for i, (_, h) in previos.items() if h is not None and i not in llegaron]
            retenidos = 0
            if faltan and p.total_en:
                total = conn.execute(f"SELECT max({p.total_en[1]}) FROM {p.total_en[0]} "
                                     f"WHERE {filtro} AND ended_at IS NULL", kvals).fetchone()[0]
                if total is not None and len(llegaron) < total:
                    retenidos, faltan = len(faltan), []

            for tabla, col in hijos if faltan else ():
                conn.execute(f"UPDATE {tabla} SET ended_at = greatest(%s, created_at) "
                             f"WHERE ended_at IS NULL AND {col} = ANY(%s::{tipo_id}[])", (fecha, faltan))
            if cambiados or faltan:
                conn.execute(f"UPDATE {t} SET ended_at = %s WHERE {filtro} AND ended_at IS NULL "
                             f"AND {idc} = ANY(%s::{tipo_id}[])", [fecha, *kvals, cambiados + faltan])
            if nuevos or cambiados:
                cols = [c.nombre for c in p.columnas] + ["version", "created_at", "content_hash", "raw_data"]
                with conn.cursor() as cur, cur.copy(f"COPY {t} ({', '.join(cols)}) FROM STDIN") as cp:
                    for ident in nuevos + cambiados:
                        i = llegaron[ident]
                        cp.write_row([*m.filas[i], previos.get(ident, (0,))[0] + 1, fecha, m.huellas[i], m.origen[i]])
            cambios = {"nuevos": len(nuevos), "modificados": len(cambiados), "terminados": len(faltan),
                       "iguales": len(llegaron) - len(nuevos) - len(cambiados)}
            hubo = bool(nuevos or cambiados or faltan)
            return Resultado("NUEVA_VERSION" if hubo else "SIN_CAMBIOS", len(llegaron), cambios,
                             primera=not previos, repetidas=repetidas, retenidos=retenidos)
    except psycopg.Error as e:
        raise ErrorBD(f"Error al guardar en {t}: {str(e).strip()}") from e


def resumen_tablas(conn: psycopg.Connection, paquetes: list[Paquete]) -> list[tuple]:
    salida = []
    for p in paquetes:
        if not p.tabla:
            continue
        kcols = ", ".join(columnas_clave(p))
        fila = conn.execute(
            f"""SELECT count(*), count(DISTINCT ({kcols})), count(*) FILTER (WHERE ended_at IS NULL),
                       max(created_at)
                FROM {nombre_tabla(p)}""").fetchone()
        salida.append((p, *fila))
    conn.rollback()
    return salida
