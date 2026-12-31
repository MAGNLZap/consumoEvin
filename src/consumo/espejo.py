"""Sincronización canónica -> espejos (N destinos) y verificación, sin tablas de control.

Una carga es el conjunto de registros (todas sus versiones) de una misma consulta: las filas con la misma clave.
Se compara la huella de cada carga y las que faltan o difieren se copian completas (borrar + COPY canónica ->
COPY espejo, byte a byte): así llegan también los fines de vigencia (ended_at) y se reparan huecos.
Cada espejo se actualiza en UNA transacción: o queda todo copiado o nada.

Una réplica puede ser completa (idéntica a la canónica) o vigente (solo las filas con ended_at IS NULL, para
análisis). En la vigente se compara contra lo vigente de la canónica: la carga que cambió se reemplaza y la que
ya no tiene nada vigente se retira. Solo se retiran cargas que la canónica conoce: si no las conoce (p. ej. una
conexión equivocada), se avisa y no se borran.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import psycopg

from consumo.config import Paquete
from consumo.modelo import columnas_clave, columnas_tabla, nombre_tabla

LOTE = 200  # cargas por sentencia COPY


@dataclass
class ResultadoSync:
    destino: str
    ok: bool
    cargas: dict[str, int] = field(default_factory=dict)   # tabla -> cargas copiadas (nuevas o con cambios)
    filas: dict[str, int] = field(default_factory=dict)    # tabla -> filas copiadas
    sobrantes: dict[str, int] = field(default_factory=dict)  # tabla -> cargas que el espejo tiene y la canónica no
    reparadas: dict[str, int] = field(default_factory=dict)  # tabla -> cargas que existían distintas y se recopiaron
    retiradas: dict[str, int] = field(default_factory=dict)  # tabla -> cargas sin nada vigente quitadas (réplica vigente)
    error: str | None = None


def _huellas(conn: psycopg.Connection, p: Paquete, columnas: list[str], solo_vigentes: bool) -> dict[tuple, str]:
    """clave -> md5 de esas columnas en todas las filas de la carga. Con zona horaria y formato de fecha fijos
    para que el texto no dependa de la configuración de cada servidor."""
    k = ", ".join(columnas_clave(p))
    orden = f"{p.registro}, version" if p.registro else "version"
    with conn.transaction():
        conn.execute("SET LOCAL TimeZone TO 'UTC'")
        conn.execute("SET LOCAL DateStyle TO 'ISO, YMD'")
        conn.execute("SET LOCAL extra_float_digits TO 3")
        return {tuple(r[:-1]): r[-1] for r in conn.execute(
            f"SELECT {k}, md5(string_agg(md5(ROW({', '.join(columnas)})::text), '' ORDER BY {orden})) "
            f"FROM {nombre_tabla(p)}{' WHERE ended_at IS NULL' if solo_vigentes else ''} GROUP BY {k}")}


def _cargas(conn: psycopg.Connection, p: Paquete, solo_vigentes: bool = False) -> dict[tuple, str]:
    """Huella rápida: identidad, contenido y vigencia (sin las columnas tipadas)."""
    return _huellas(conn, p, p.llave + ["version", "created_at", "ended_at", "content_hash"], solo_vigentes)


def huella_cargas(conn: psycopg.Connection, p: Paquete, solo_vigentes: bool = False) -> dict[tuple, str]:
    """Huella de TODAS las columnas. A diferencia de content_hash (solo el contenido de la fuente), detecta
    columnas tipadas distintas, p. ej. tras aplicar en el data lake una corrección de `consumo coherencia`."""
    return _huellas(conn, p, columnas_tabla(p), solo_vigentes)


def sincronizar(canon: psycopg.Connection, destino: str, dsn: str, paquetes: list[Paquete],
                reparar: bool = False, vigente: bool = False) -> ResultadoSync:
    """Copia al espejo las cargas que le faltan o que cambiaron. Con `reparar`, además compara todas las
    columnas de cada carga y vuelve a copiar las que el espejo tiene distintas: así una corrección aplicada en
    el data lake llega a las réplicas. Con `vigente`, la réplica queda solo con las filas vigentes. El data
    lake nunca se modifica."""
    res = ResultadoSync(destino=destino, ok=False)
    try:
        with psycopg.connect(dsn, connect_timeout=15, application_name="consumo-replica", autocommit=True) as esp:
            with esp.transaction():
                for p in paquetes:
                    if not p.tabla:
                        continue
                    t, cols, kcols = nombre_tabla(p), columnas_tabla(p), columnas_clave(p)
                    en_canon, en_espejo = _cargas(canon, p, vigente), _cargas(esp, p)
                    copiar = {c for c, h in en_canon.items() if en_espejo.get(c) != h}
                    sobran = set(en_espejo) - set(en_canon)
                    retirar = set()
                    if vigente and sobran:   # claves que el data lake conoce, pero ya sin nada vigente
                        retirar = sobran & {tuple(r) for r in canon.execute(
                            f"SELECT DISTINCT {', '.join(kcols)} FROM {t}")}
                    res.retiradas[t] = len(retirar)
                    res.sobrantes[t] = len(sobran - retirar)
                    res.reparadas[t] = 0
                    tupla = f"({', '.join(kcols)})"
                    if reparar:
                        h_canon, h_espejo = huella_cargas(canon, p, vigente), huella_cargas(esp, p)
                        distintas = {c for c, h in h_canon.items() if c in h_espejo and h_espejo[c] != h} - copiar
                        res.reparadas[t] = len(distintas)
                        copiar |= distintas
                    faltan = sorted(copiar, key=str)
                    reemplazar = [c for c in faltan if c in en_espejo] + sorted(retirar, key=str)
                    for i in range(0, len(reemplazar), LOTE):
                        lote = reemplazar[i:i + LOTE]
                        marcas = ", ".join("(" + ", ".join(["%s"] * len(lote[0])) + ")" for _ in lote)
                        esp.execute(f"DELETE FROM {t} WHERE {tupla} IN ({marcas})", [v for carga in lote for v in carga])
                    res.cargas[t] = len(faltan)
                    res.filas[t] = 0
                    for i in range(0, len(faltan), LOTE):
                        lote = faltan[i:i + LOTE]
                        marcas = ", ".join("(" + ", ".join(["%s"] * len(lote[0])) + ")" for _ in lote)
                        params = [v for carga in lote for v in carga]
                        sel = psycopg.ClientCursor(canon).mogrify(
                            f"SELECT {', '.join(cols)} FROM {t} WHERE {tupla} IN ({marcas})"
                            + (" AND ended_at IS NULL" if vigente else ""), params)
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


def huella(conn: psycopg.Connection, paquetes: list[Paquete], solo_vigentes: bool = False) -> dict[str, tuple]:
    """Por tabla: (filas, cargas, md5 de la huella rápida de todas las cargas). Se ordena en Python: no depende de
    la intercalación (collation) de cada servidor."""
    salida = {}
    for p in paquetes:
        if not p.tabla:
            continue
        cargas = _cargas(conn, p, solo_vigentes)
        texto = "\n".join(sorted("|".join(map(str, c)) + "|" + h for c, h in cargas.items()))
        filas = conn.execute(f"SELECT count(*) FROM {nombre_tabla(p)}"
                             + (" WHERE ended_at IS NULL" if solo_vigentes else "")).fetchone()[0]
        salida[nombre_tabla(p)] = (filas, len(cargas), hashlib.md5(texto.encode("utf-8")).hexdigest())
    return salida
