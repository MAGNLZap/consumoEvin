"""Sincronización canónica -> espejos (N destinos) y verificación, sin tablas de control.

Una carga se identifica por (columnas clave, version). Se comparan los conjuntos de cargas de la
canónica y del espejo, y se copian las que faltan (COPY canónica -> COPY espejo, byte a byte).
Como compara conjuntos completos, cada sincronización también repara huecos.
Cada espejo se actualiza en UNA transacción: o queda todo copiado o nada.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import psycopg

from consumo.config import Paquete
from consumo.modelo import columnas_clave, columnas_tabla, nombre_tabla

LOTE = 200  # cargas por sentencia COPY


@dataclass
class ResultadoSync:
    destino: str
    ok: bool
    cargas: dict[str, int] = field(default_factory=dict)   # tabla -> cargas copiadas
    filas: dict[str, int] = field(default_factory=dict)    # tabla -> filas copiadas
    sobrantes: dict[str, int] = field(default_factory=dict)  # tabla -> cargas que el espejo tiene y la canónica no
    error: str | None = None


def _cargas(conn: psycopg.Connection, p: Paquete) -> dict[tuple, str]:
    k = ", ".join(columnas_clave(p))
    return {tuple(r[:-1]): r[-1] for r in conn.execute(
        f"SELECT DISTINCT {k}, version, content_hash FROM {nombre_tabla(p)}")}


def sincronizar(canon: psycopg.Connection, destino: str, dsn: str, paquetes: list[Paquete]) -> ResultadoSync:
    res = ResultadoSync(destino=destino, ok=False)
    try:
        with psycopg.connect(dsn, connect_timeout=15, application_name="consumo-replica", autocommit=True) as esp:
            with esp.transaction():
                for p in paquetes:
                    if not p.tabla:
                        continue
                    t, cols, kcols = nombre_tabla(p), columnas_tabla(p), columnas_clave(p)
                    en_canon, en_espejo = _cargas(canon, p), _cargas(esp, p)
                    faltan = sorted(set(en_canon) - set(en_espejo), key=str)
                    res.sobrantes[t] = len(set(en_espejo) - set(en_canon))
                    res.cargas[t] = len(faltan)
                    res.filas[t] = 0
                    tupla = f"({', '.join(kcols + ['version'])})"
                    for i in range(0, len(faltan), LOTE):
                        lote = faltan[i:i + LOTE]
                        marcas = ", ".join("(" + ", ".join(["%s"] * len(lote[0])) + ")" for _ in lote)
                        params = [v for carga in lote for v in carga]
                        sel = psycopg.ClientCursor(canon).mogrify(
                            f"SELECT {', '.join(cols)} FROM {t} WHERE {tupla} IN ({marcas})", params)
                        with canon.cursor() as cc, esp.cursor() as ce:
                            with cc.copy(f"COPY ({sel}) TO STDOUT") as origen, \
                                 ce.copy(f"COPY {t} ({', '.join(cols)}) FROM STDIN") as dest:
                                for bloque in origen:
                                    dest.write(bloque)
                            res.filas[t] += ce.rowcount if ce.rowcount and ce.rowcount > 0 else 0
        res.ok = True
    except psycopg.Error as e:
        res.error = str(e).strip()
    return res


def huella(conn: psycopg.Connection, paquetes: list[Paquete]) -> dict[str, tuple]:
    """Por tabla: (filas, cargas, md5 de clave|versión|hash de todas las cargas).

    El orden del md5 usa COLLATE "C" (byte a byte): así no depende de la intercalación de cada servidor.
    Sin eso, un data lake en es_EC/en_US y una réplica en otra intercalación ordenan distinto claves de texto
    como '2026-18017' y '2026-18017R' y la huella difiere aunque los datos sean idénticos."""
    salida = {}
    for p in paquetes:
        if not p.tabla:
            continue
        e = ("(" + " || '|' || ".join(f"{c}::text" for c in columnas_clave(p))
             + " || '|' || version || '|' || content_hash) COLLATE \"C\"")
        salida[nombre_tabla(p)] = tuple(conn.execute(
            f"""SELECT count(*), count(DISTINCT ({', '.join(columnas_clave(p))}, version)),
                       md5(coalesce(string_agg(DISTINCT {e}, ',' ORDER BY {e}), ''))
                FROM {nombre_tabla(p)}""").fetchone())
    return salida
