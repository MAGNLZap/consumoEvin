"""Exploración de códigos de un paquete de un solo parámetro (pensado para la cabecera de eventos EVIN, 8145).

La fuente no tiene un servicio que liste los eventos: solo responde a un código exacto. Este módulo prueba
códigos candidatos (fechas convertidas a un formato, o una lista manual), clasifica cada respuesta y la
acumula en logs/exploracion_<paquete>.jsonl para analizar después cómo se construyen los códigos.

* No usa la base de datos ni toca la lógica de carga.
* Usa el mismo transporte protegido (pausa, tope por minuto, reintentos de red) que el proceso.
* Reanudable: lo que ya tiene respuesta definitiva en el JSONL no se vuelve a consultar.
* "No existe" es una respuesta válida, no un error: no cuenta para el freno.
* Freno propio: fault 13 o credenciales → parada inmediata; N fallas reales seguidas → parada.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from consumo.soap import ErrorConsulta, consultar

EXISTE, NO_EXISTE, SIN_FILAS, ERROR, PARADA = "EXISTE", "NO_EXISTE", "SIN_FILAS", "ERROR", "PARADA"
DEFINITIVOS = {EXISTE, NO_EXISTE, SIN_FILAS}   # no se vuelven a consultar
FORMATO_DEFECTO = "%Y-%d%m"                    # hipótesis: 2023-1803 ↔ ocurrió el 2023-03-18
MAX_DEFECTO = 50
ERRORES_SEGUIDOS_DEFECTO = 3


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").upper()


def es_no_existe(err: ErrorConsulta) -> bool:
    """Fault 14 que envuelve '01:LA FUENTE NO DEVOLVIÓ DATOS[ ... No existe evento con el código ingresado.]'.

    Distinto del fault 14 con JSON '404 Not Found', que es una caída de la fuente y sí es error."""
    if err.tipo != "FAULT":
        return False
    m = _sin_tildes(err.mensaje or "")
    return "NO EXISTE" in m or "NO DEVOLVIO DATOS" in m


def clasificar_error(err: ErrorConsulta) -> str:
    if es_no_existe(err):
        return NO_EXISTE
    if err.tipo in ("AUTENTICACION", "RESPUESTA_VACIA") or (err.tipo == "FAULT" and err.fault_code == "13"):
        return PARADA
    return ERROR


@dataclass
class Candidato:
    codigo: str
    fecha: date | None = None   # la fecha de la que salió el código (None si se dio a mano)


def candidatos_por_fechas(desde: date, hasta: date, formato: str = FORMATO_DEFECTO) -> list[Candidato]:
    if hasta < desde:
        raise ValueError(f"--hasta ({hasta}) es anterior a --desde ({desde}).")
    dias = (hasta - desde).days + 1
    return [Candidato((desde + timedelta(d)).strftime(formato), desde + timedelta(d)) for d in range(dias)]


def candidatos_por_serie(patron: str, inicio: int, fin: int, paso: int = 1) -> list[Candidato]:
    """Códigos correlativos: patron con un hueco numérico, ej. '2026-{:04d}' → 2026-0001, 2026-0002…

    Con paso > 1 se muestrea (1 de cada `paso`) para ubicar tramos con eventos usando pocas consultas."""
    if fin < inicio:
        raise ValueError(f"--serie: el fin ({fin}) es menor que el inicio ({inicio}).")
    if paso < 1:
        raise ValueError("--paso debe ser 1 o más.")
    try:
        prueba = patron.format(inicio)
    except (IndexError, KeyError, ValueError) as e:
        raise ValueError(f"--serie: patrón inválido '{patron}' (usar un hueco como {{:04d}} o {{}}): {e}") from None
    if prueba == patron:
        raise ValueError(f"--serie: el patrón '{patron}' no tiene hueco para el número (ej. 2026-{{:04d}}).")
    return [Candidato(patron.format(n)) for n in range(inicio, fin + 1, paso)]


def rango_anio(anio: int, hoy: date) -> tuple[date, date]:
    """Todo el año, sin pasar de hoy (no hay eventos futuros)."""
    return date(anio, 1, 1), min(date(anio, 12, 31), hoy)


def _fecha_iso(valor: str | None) -> str | None:
    """'2023-03-18T00:00:00+00:00' → '2023-03-18' (la fuente guarda solo la fecha, a medianoche UTC)."""
    return valor[:10] if valor and len(valor) >= 10 else None


# --------------------------------------------------------------------------- archivo acumulativo

def ruta_archivo(dir_logs: Path, paquete: int) -> Path:
    return Path(dir_logs) / f"exploracion_{paquete}.jsonl"


def leer(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    registros = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea:
            try:
                registros.append(json.loads(linea))
            except json.JSONDecodeError:
                continue   # línea cortada por un corte de luz/Ctrl+C: se ignora
    return registros


def ya_resueltos(registros: list[dict]) -> set[str]:
    return {r["codigo"] for r in registros if r.get("codigo") and r.get("resultado") in DEFINITIVOS}


def _anotar(ruta: Path, registro: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")


# --------------------------------------------------------------------------- ejecución

@dataclass
class Resultado:
    consultados: int = 0
    omitidos: int = 0                      # ya resueltos en ejecuciones anteriores
    pendientes: int = 0                    # quedaron sin consultar por el tope --max o por el freno
    por_resultado: dict[str, int] = field(default_factory=dict)
    encontrados: list[dict] = field(default_factory=list)
    parada: str | None = None


def explorar(transporte, paquete: int, parametro: str, candidatos: list[Candidato], ruta: Path, *,
             maximo: int = MAX_DEFECTO, errores_seguidos: int = ERRORES_SEGUIDOS_DEFECTO,
             al_resultado=None, al_error_xml=None, reloj=datetime.now) -> Resultado:
    """Consulta los candidatos que no estén resueltos, de a uno, y anota cada respuesta en `ruta`."""
    al_resultado = al_resultado or (lambda registro: None)
    al_error_xml = al_error_xml or (lambda codigo, xml: None)
    hechos = ya_resueltos(leer(ruta))
    res = Resultado()
    cola: list[Candidato] = []
    en_cola: set[str] = set()
    for c in candidatos:
        if c.codigo in hechos:
            res.omitidos += 1
        elif c.codigo not in en_cola:
            cola.append(c)
            en_cola.add(c.codigo)

    seguidos = 0
    for i, c in enumerate(cola):
        if res.consultados >= maximo:
            res.pendientes = len(cola) - i
            break
        t0 = time.perf_counter()
        registro: dict = {"ts": reloj().astimezone().isoformat(timespec="seconds"), "paquete": paquete,
                          "codigo": c.codigo}
        if c.fecha:
            registro["fecha_candidata"] = c.fecha.isoformat()
        try:
            resp = consultar(transporte, paquete, {parametro: c.codigo})
            registro["duracion_ms"] = resp.duracion_ms
            if resp.filas:
                datos = resp.filas[0].datos
                registro.update(resultado=EXISTE, filas=len(resp.filas), datos=datos)
                f_oc = _fecha_iso(datos.get("fechaOcurrencia"))
                if c.fecha and f_oc:
                    registro["fecha_coincide"] = f_oc == c.fecha.isoformat()
                res.encontrados.append(registro)
            else:
                registro["resultado"] = SIN_FILAS
            seguidos = 0
        except ErrorConsulta as e:
            tipo = clasificar_error(e)
            registro.update(resultado=tipo, duracion_ms=e.duracion_ms)
            if tipo == NO_EXISTE:
                seguidos = 0                  # registro corto: el mensaje es siempre el mismo
            else:
                registro.update(error_tipo=e.tipo, fault_code=e.fault_code, mensaje=e.mensaje)
                al_error_xml(c.codigo, e.xml)
                seguidos += 1
        registro.setdefault("duracion_ms", int((time.perf_counter() - t0) * 1000))
        _anotar(ruta, registro)
        res.consultados += 1
        res.por_resultado[registro["resultado"]] = res.por_resultado.get(registro["resultado"], 0) + 1
        al_resultado(registro)

        if registro["resultado"] == PARADA:
            res.parada = f"{registro.get('error_tipo')} {registro.get('fault_code') or ''}: {registro.get('mensaje')}"
        elif seguidos >= errores_seguidos:
            res.parada = f"{seguidos} fallas reales seguidas (la última: {registro.get('mensaje')})"
        if res.parada:
            res.pendientes = len(cola) - i - 1
            break
    return res


# --------------------------------------------------------------------------- análisis del archivo

_CODIGO_NUM = re.compile(r"^(\d{4})-(\d{1,5})$")


def numero(codigo: str) -> tuple[int, int] | None:
    """'2026-0201' → (2026, 201); None si el código no es AAAA-número (sufijos, letras…)."""
    m = _CODIGO_NUM.match(codigo or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def tramos(numeros: list[int]) -> list[tuple[int, int]]:
    """Números ordenados → tramos consecutivos [(desde, hasta), …]."""
    res: list[tuple[int, int]] = []
    for n in numeros:
        if res and n == res[-1][1] + 1:
            res[-1] = (res[-1][0], n)
        else:
            res.append((n, n))
    return res


def ultimo_por_codigo(registros: list[dict]) -> dict[str, dict]:
    """Un registro por código: el último definitivo (existe/no existe); si no hay, el último intento.

    Tolera todas las versiones del archivo (registros con o sin mensaje/fecha_candidata) y salta líneas sin código."""
    ultimo: dict[str, dict] = {}
    for r in registros:
        if not r.get("codigo") or not r.get("resultado"):
            continue
        previo = ultimo.get(r["codigo"])
        if previo is None or previo.get("resultado") not in DEFINITIVOS or r.get("resultado") in DEFINITIVOS:
            ultimo[r["codigo"]] = r
    return ultimo


COLUMNAS_CSV = ["codigo", "resultado", "fecha_candidata", "fecha_coincide", "ts", "duracion_ms", "fault_code",
                "mensaje", "idEvento", "codigoEvento", "fechaOcurrencia", "tipoEvento", "estadoEvento",
                "provincia", "canton", "parroquia", "totalNucleos", "descripcion", "anio", "numero"]


def exportar_csv(registros: list[dict], ruta: Path) -> int:
    """Tabla para abrir en Excel: una fila por código (separador ';' y UTF-8 con BOM, como espera Excel en español).

    Se regenera completa desde el JSONL, que es el que manda."""
    import csv
    filas = sorted(ultimo_por_codigo(registros).values(),
                   key=lambda r: (numero(r["codigo"]) or (9999, 0), r["codigo"]))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(COLUMNAS_CSV)
        for r in filas:
            d = r.get("datos") or {}
            an = numero(r["codigo"])
            fila = []
            for k in COLUMNAS_CSV:
                if k in ("anio", "numero"):
                    v = (an[0] if k == "anio" else an[1]) if an else None
                else:
                    v = r.get(k) if k in r else d.get(k)
                fila.append({True: "sí", False: "no", None: ""}.get(v, v) if isinstance(v, (bool, type(None))) else v)
            w.writerow(fila)
    return len(filas)


def ruta_eventos(ruta_jsonl: Path) -> Path:
    return ruta_jsonl.with_name(ruta_jsonl.stem + "_eventos.csv")


def exportar_eventos_csv(registros: list[dict], ruta: Path) -> int:
    """Solo los eventos encontrados (de todas las pruebas), con todos los campos que entregó la fuente.

    Una fila por evento, ordenada por año y número de código. Las columnas de la fuente van en el orden en que
    llegaron (unión de todos los eventos, por si alguno trae campos distintos). Para compartir y analizar aparte."""
    import csv
    eventos = sorted((r for r in ultimo_por_codigo(registros).values() if r["resultado"] == EXISTE),
                     key=lambda r: (numero(r["codigo"]) or (9999, 0), r["codigo"]))
    campos: list[str] = []
    for r in eventos:
        campos += [k for k in (r.get("datos") or {}) if k not in campos]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["anio", "numero", "codigo_consultado", "consultado_el", *campos])
        for r in eventos:
            an = numero(r["codigo"])
            d = r.get("datos") or {}
            w.writerow([an[0] if an else "", an[1] if an else "", r["codigo"], r.get("ts", ""),
                        *[d.get(k) if d.get(k) is not None else "" for k in campos]])
    return len(eventos)


def resumen(registros: list[dict]) -> dict:
    """Vista de todo lo acumulado: último resultado por código, eventos encontrados y chequeo de la hipótesis."""
    ultimo = ultimo_por_codigo(registros)
    conteo: dict[str, int] = {}
    for r in ultimo.values():
        conteo[r["resultado"]] = conteo.get(r["resultado"], 0) + 1
    encontrados = sorted((r for r in ultimo.values() if r["resultado"] == EXISTE),
                         key=lambda r: (r.get("datos", {}).get("fechaOcurrencia") or "", r["codigo"]))
    con_fecha = [r for r in encontrados if "fecha_coincide" in r]
    return {"codigos": len(ultimo), "consultas": len(registros), "conteo": conteo, "encontrados": encontrados,
            "coinciden": sum(1 for r in con_fecha if r["fecha_coincide"]), "comparables": len(con_fecha),
            "por_anio": analisis_por_anio(ultimo)}


def _fecha_de(r: dict) -> date | None:
    f = _fecha_iso((r.get("datos") or {}).get("fechaOcurrencia"))
    try:
        return date.fromisoformat(f) if f else None
    except ValueError:
        return None


def analisis_por_anio(ultimo: dict[str, dict]) -> list[dict]:
    """Por año del código: cobertura probada, eventos ordenados por número, ritmo entre eventos y orden por fecha.

    Sirve para estimar en qué tramo de números cae una fecha (el código es un correlativo anual)."""
    anios: dict[int, dict] = {}
    for r in ultimo.values():
        an = numero(r["codigo"])
        if not an:
            continue
        a = anios.setdefault(an[0], {"anio": an[0], "probados": [], "pendientes": 0, "eventos": []})
        if r["resultado"] in DEFINITIVOS:
            a["probados"].append(an[1])
        else:
            a["pendientes"] += 1
        if r["resultado"] == EXISTE:
            d = r.get("datos") or {}
            a["eventos"].append({"codigo": r["codigo"], "numero": an[1], "fecha": _fecha_de(r),
                                 "id": d.get("idEvento"), "tipo": d.get("tipoEvento"),
                                 "lugar": " / ".join(x for x in (d.get("provincia"), d.get("canton")) if x),
                                 "nucleos": d.get("totalNucleos"), "descripcion": d.get("descripcion")})
    salida = []
    for a in sorted(anios.values(), key=lambda x: x["anio"]):
        nums = sorted(set(a["probados"]))
        evs = sorted(a["eventos"], key=lambda e: e["numero"])
        en_orden = pares = 0
        for previo, e in zip(evs, evs[1:]):
            if previo["fecha"] and e["fecha"]:
                pares += 1
                dias = (e["fecha"] - previo["fecha"]).days
                en_orden += dias >= 0
                e["dias"] = dias
                e["por_dia"] = round((e["numero"] - previo["numero"]) / dias, 1) if dias > 0 else None
        salida.append({"anio": a["anio"], "probados": len(nums), "pendientes": a["pendientes"],
                       "minimo": nums[0] if nums else None, "maximo": nums[-1] if nums else None,
                       "tramos_completos": [t for t in tramos(nums) if t[1] - t[0] + 1 >= 20],
                       "eventos": evs, "en_orden": en_orden, "pares": pares})
    return salida
