"""Barrido de errores: qué quedó sin capturar y qué vale la pena volver a consultar. Solo lee logs/.

Lee todos los logs/procesos_*.jsonl y se queda con la ÚLTIMA respuesta de cada consulta (clave): así lo que
falló y luego se recuperó (reintento diferido, relanzar el lote, un barrido anterior) cuenta como capturado.
Agrupa por evento siguiendo el `origen` de la cascada (8143 → 8144 → evento).

Clasifica la última respuesta de cada consulta:
  OK          guardada, sin cambios o sin filas: ya está en el data lake (no se repite)
  BD          la fuente respondió pero no se pudo guardar          → barrer primero
  SERVICIO    red, HTTP, respuesta vacía o ilegible (DINARDAP)     → barrer
  MOMENTANEO  fault 05 / sin código, fault 14 '404 Not Found' o con JSON
              de error de la SNGR, filas vacías (INCOMPLETA)       → barrer
  SIN_RESPUESTA momentáneo que NUNCA respondió bien y falla en 2+ días: falla persistente
              de la fuente (p. ej. cabeceras 8145 con HTTP 500)   → solo con --incluir-fuente
  FUENTE      fault 13/14: falla de la institución, suele repetirse → solo con --incluir-fuente
  OTRO        otros faults / credenciales                          → solo con --incluir-fuente
  NO_EXISTE   fault 14 '01: no devolvió datos / no existe'         → respuesta definitiva: nunca se repite

Arma listas por paquete para `consumo lote --paquete N` con lo mínimo a repetir:
  8145: solo la cabecera (con --sin-cascada: los núcleos se pidieron aunque la cabecera fallara);
  8144: núcleos del evento (su cascada trae los miembros; los ya respondidos se saltan con --saltar-horas);
  8143: miembros de núcleos sueltos, salvo los de eventos que ya van en la lista 8144.

No toca la BD ni DINARDAP.
"""

from __future__ import annotations

import csv
import json
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from consumo import lote as lt
from consumo.fallidos import es_sin_respuesta

EXITOSAS = {"NUEVA_VERSION", "SIN_CAMBIOS", "SIN_FILAS", "SIN_TABLA"}
SERVICIO = {"RED", "HTTP", "RESPUESTA_VACIA", "PARSEO"}
CATEGORIAS = ("OK", "BD", "SERVICIO", "MOMENTANEO", "SIN_RESPUESTA", "FUENTE", "OTRO", "NO_EXISTE")
RECUPERABLES = ("BD", "SERVICIO", "MOMENTANEO")
PAQUETES = (8145, 8144, 8143)
EVENTO_DESCONOCIDO = "?"


def _normal(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").upper()


def categoria(ev: dict) -> str:
    if ev.get("resultado") in EXITOSAS:
        return "OK"
    if ev.get("resultado") == "NO_EXISTE":   # desde 21-12-2026 el proceso lo registra así
        return "NO_EXISTE"
    tipo, fault = ev.get("error_tipo"), str(ev.get("fault_code") or "")
    msg = _normal(str(ev.get("error") or ""))
    if tipo == "FAULT" and ("NO EXISTE" in msg or "NO DEVOLVIO DATOS" in msg):
        return "NO_EXISTE"   # fault 14 '01: la fuente no devolvió datos / no existe': respuesta definitiva
    if tipo == "BD":
        return "BD"
    if tipo in SERVICIO:
        return "SERVICIO"
    if tipo == "INCOMPLETA" or (tipo == "FAULT" and (fault in ("", "05") or "404" in msg or '"TITLE"' in msg)):
        # fault 14 con '404 Not Found' o con el JSON de error de la SNGR ("title":"An error occurred"): en producción
        # (19–21/12/2026) el 98 % respondió bien al primer reintento; no es una falla persistente del dato
        return "MOMENTANEO"
    if tipo == "FAULT" and fault in ("13", "14"):
        return "FUENTE"
    return "OTRO"


def partes_clave(clave: str) -> tuple[int | None, str]:
    """'8143|nucleoFamiliarId=12' → (8143, '12'). Paquetes de un parámetro; si no, (código, '')."""
    cod, _, params = clave.partition("|")
    try:
        codigo = int(cod)
    except ValueError:
        return None, ""
    if "&" in params or "=" not in params:
        return codigo, ""
    return codigo, params.split("=", 1)[1]


@dataclass
class Consulta:
    clave: str
    paquete: int | None
    valor: str
    ultima: dict                 # último evento con resultado (la última línea manda)
    origen: str | None = None    # primer origen conocido (los barridos directos no traen origen)
    intentos: int = 0
    errores: int = 0             # intentos con error (aunque luego se haya recuperado)
    ok_alguna_vez: bool = False
    dias_momentaneo: set = field(default_factory=set)   # días con fallo momentáneo

    @property
    def categoria(self) -> str:
        cat = categoria(self.ultima)
        if cat == "MOMENTANEO" and es_sin_respuesta(self.ok_alguna_vez, self.dias_momentaneo):
            return "SIN_RESPUESTA"
        return cat


@dataclass
class Evento:
    codigo: str
    consultas: list[Consulta] = field(default_factory=list)

    def conteo(self) -> Counter:
        return Counter(c.categoria for c in self.consultas)

    def pendientes(self, cats) -> list[Consulta]:
        return [c for c in self.consultas if c.categoria in cats]

    def situacion(self) -> str:
        n = self.conteo()
        if any(n[k] for k in RECUPERABLES):
            return "POR_BARRER"
        if n["FUENTE"] or n["OTRO"] or n["SIN_RESPUESTA"]:
            return "SOLO_FALLA_DE_FUENTE"
        if n["NO_EXISTE"] and not n["OK"]:
            return "NO_EXISTE"
        return "COMPLETO"


def leer_consultas(dir_logs: Path, desde: datetime | None = None) -> dict[str, Consulta]:
    """Última respuesta de cada clave en todos los logs/procesos_*.jsonl (en orden cronológico)."""
    out: dict[str, Consulta] = {}
    for archivo in sorted(Path(dir_logs).glob("procesos_*.jsonl")):
        for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(linea)
                if not isinstance(ev, dict) or ev.get("evento") or not ev.get("clave") or not ev.get("resultado"):
                    continue
                if desde is not None and datetime.fromisoformat(ev["ts"]) < desde:
                    continue
            except (ValueError, KeyError, TypeError):
                continue
            clave = ev["clave"]
            c = out.get(clave)
            if c is None:
                paq, valor = partes_clave(clave)
                c = out[clave] = Consulta(clave, paq, valor, ev)
            c.ultima = ev
            c.intentos += 1
            c.errores += ev["resultado"] == "ERROR"
            cat = categoria(ev)
            if cat in ("OK", "NO_EXISTE"):
                c.ok_alguna_vez = True
            elif cat == "MOMENTANEO":
                c.dias_momentaneo.add(str(ev.get("ts", ""))[:10])
            if c.origen is None and ev.get("origen"):
                c.origen = ev["origen"]
    return out


def evento_de(c: Consulta, consultas: dict[str, Consulta], _prof: int = 0) -> str:
    """Código de evento al que pertenece la consulta, subiendo por el origen de la cascada."""
    if c.paquete in (8145, 8144) and c.valor:
        return c.valor
    if c.origen and _prof < 5:
        padre = consultas.get(c.origen)
        if padre is not None:
            return evento_de(padre, consultas, _prof + 1)
        paq, valor = partes_clave(c.origen)
        if paq in (8145, 8144) and valor:
            return valor
    return EVENTO_DESCONOCIDO


def agrupar(consultas: dict[str, Consulta]) -> dict[str, Evento]:
    eventos: dict[str, Evento] = {}
    for c in consultas.values():
        cod = evento_de(c, consultas)
        eventos.setdefault(cod, Evento(cod)).consultas.append(c)
    return eventos


def estado_lotes(dir_logs: Path) -> dict[str, dict]:
    """Último estado de cada valor en los avances de lote (logs/lote_*.jsonl): {valor: registro}."""
    ultimo: dict[str, dict] = {}
    for ruta in sorted(Path(dir_logs).glob("lote_*.jsonl")):
        for valor, r in lt.leer_avance(ruta).items():
            previo = ultimo.get(valor)
            if previo is None or str(r.get("ts", "")) >= str(previo.get("ts", "")):
                ultimo[valor] = {**r, "archivo": ruta.name}
    return ultimo


@dataclass
class Plan:
    listas: dict[int, list[str]]                 # paquete → valores a repetir, en orden de prioridad
    motivo: dict[tuple[int, str], str]           # (paquete, valor) → categoría
    orden_eventos: list[str]                     # prioridad primero, luego el resto
    sin_consultar: list[str]                     # de la lista de prioridad, nunca consultados


def planificar(eventos: dict[str, Evento], prioridad: list[str] | None = None,
               incluir_fuente: bool = False, solo_prioridad: bool = False) -> Plan:
    cats = set(RECUPERABLES) | ({"SIN_RESPUESTA", "FUENTE", "OTRO"} if incluir_fuente else set())
    prioridad = prioridad or []
    pos = {v: i for i, v in enumerate(prioridad)}
    # 1º la lista de prioridad (en su orden); 2º eventos con errores de BD; 3º más pendientes; 4º código
    orden = sorted(eventos, key=lambda e: (pos.get(e, len(pos)), -eventos[e].conteo()["BD"],
                                           -len(eventos[e].pendientes(cats)), e == EVENTO_DESCONOCIDO, e))
    listas: dict[int, list[str]] = {p: [] for p in PAQUETES}
    motivo: dict[tuple[int, str], str] = {}
    for cod in orden:
        if solo_prioridad and cod not in pos:   # el plan solo con la lista; el CSV sigue mostrando todos
            continue
        pend = sorted(eventos[cod].pendientes(cats), key=lambda c: CATEGORIAS.index(c.categoria))  # BD primero
        con_8144 = any(c.paquete == 8144 for c in pend)
        for paq in PAQUETES:
            for c in pend:
                if c.paquete != paq or not c.valor:
                    continue
                if paq == 8143 and con_8144:
                    continue   # la cascada del 8144 del evento ya vuelve a pedir sus miembros
                if (paq, c.valor) not in motivo:
                    motivo[(paq, c.valor)] = c.categoria
                    listas[paq].append(c.valor)
    sin = [v for v in prioridad if v not in eventos]
    return Plan(listas, motivo, orden, sin)


def leer_prioridad(ruta: Path) -> list[str]:
    return lt.leer_valores(ruta)


def escribir(plan: Plan, eventos: dict[str, Evento], lotes: dict[str, dict], carpeta: Path,
             marca: str, prioridad: list[str] | None = None) -> dict[str, Path]:
    """Archivos del barrido: una lista por paquete (para `consumo lote`) + eventos.csv para revisar."""
    carpeta.mkdir(parents=True, exist_ok=True)
    rutas: dict[str, Path] = {}
    for paq, valores in plan.listas.items():
        if valores:
            # nombre único: el avance del lote se guarda por nombre de archivo y cada barrido empieza de cero
            r = carpeta / f"barrido_{marca}_{paq}.txt"
            r.write_text("".join(v + "\n" for v in valores), encoding="utf-8")
            rutas[str(paq)] = r
    if plan.sin_consultar:
        r = carpeta / f"barrido_{marca}_sin_consultar.txt"
        r.write_text("".join(v + "\n" for v in plan.sin_consultar), encoding="utf-8")
        rutas["sin_consultar"] = r
    prio = set(prioridad or [])
    r = carpeta / f"barrido_{marca}_eventos.csv"
    with r.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["codigo_evento", "prioridad", "situacion", "estado_en_lote", "consultas", *CATEGORIAS,
                    "8145", "8144", "8143_pendientes", "recuperadas", "ultima_consulta"])
        for cod in plan.orden_eventos:
            e = eventos[cod]
            n = e.conteo()
            por = {p: [c for c in e.consultas if c.paquete == p] for p in PAQUETES}

            def cat(p):
                return por[p][0].categoria if por[p] else ""
            w.writerow([cod, "sí" if cod in prio else "", e.situacion(), lotes.get(cod, {}).get("estado", ""),
                        len(e.consultas), *(n[k] for k in CATEGORIAS), cat(8145), cat(8144),
                        sum(1 for c in por[8143] if c.categoria != "OK"),
                        sum(1 for c in e.consultas if c.errores and c.categoria == "OK"),
                        max((str(c.ultima.get("ts", "")) for c in e.consultas), default="")])
        for cod in plan.sin_consultar:
            w.writerow([cod, "sí", "SIN_CONSULTAR", lotes.get(cod, {}).get("estado", ""), 0,
                        *(0 for _ in CATEGORIAS), "", "", 0, 0, ""])
    rutas["eventos"] = r
    return rutas


# ------------------------------------------------------------------ barrido desde el data lake (fuente de verdad)

@dataclass
class EstadoEvento:
    """Lo que el data lake tiene de un evento y qué falta consultar. `motivo_*`: por qué falta (si se sabe)."""
    codigo: str
    cabecera: bool = False
    nucleos: int = 0
    sin_miembros: list[str] = field(default_factory=list)   # núcleos vigentes sin ninguna fila en miembros
    motivo_cabecera: str = ""      # "" si está | FALTA | FUENTE | NO_EXISTE | SIN_FILAS
    motivo_nucleos: str = ""
    motivo_miembros: Counter = field(default_factory=Counter)
    repetir_miembros: list[str] = field(default_factory=list)

    @property
    def situacion(self) -> str:
        motivos = [self.motivo_cabecera, self.motivo_nucleos, *self.motivo_miembros.elements()]
        if "FALTA" in motivos:
            return "POR_BARRER" if self.cabecera or self.nucleos else "SIN_DATOS"
        if self.motivo_cabecera == "NO_EXISTE" and self.motivo_nucleos in ("NO_EXISTE", "SIN_FILAS"):
            return "NO_EXISTE"
        if "FUENTE" in motivos:
            return "SOLO_FALLA_DE_FUENTE"
        return "COMPLETO"


def leer_bd(conn, tablas: dict[int, str], codigos: list[str]) -> dict[str, EstadoEvento]:
    """Solo lectura. Por evento: ¿hay cabecera (8145)?, núcleos de la versión vigente del evento (8144, clave
    codigo_evento) y cuáles no tienen ninguna fila en miembros (8143, clave nucleo_familiar_id)."""
    t45, t44, t43 = tablas[8145], tablas[8144], tablas[8143]
    out = {cod: EstadoEvento(cod) for cod in codigos}
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        for (cod,) in conn.execute(f"SELECT DISTINCT codigo_evento FROM {t45} WHERE codigo_evento = ANY(%s)",
                                   (codigos,)):
            out[cod].cabecera = True
        filas = conn.execute(
            f"""WITH v AS (SELECT codigo_evento, max(version) AS version FROM {t44}
                           WHERE codigo_evento = ANY(%s) GROUP BY codigo_evento),
                     n AS (SELECT DISTINCT t.codigo_evento, t.nucleo_familiar_id FROM {t44} t
                           JOIN v ON v.codigo_evento = t.codigo_evento AND v.version = t.version
                           WHERE t.nucleo_familiar_id IS NOT NULL)
                SELECT n.codigo_evento, n.nucleo_familiar_id::text,
                       EXISTS (SELECT 1 FROM {t43} m WHERE m.nucleo_familiar_id = n.nucleo_familiar_id)
                FROM n ORDER BY 1, 2""", (codigos,)).fetchall()
    for cod, nucleo, con_miembros in filas:
        e = out[cod]
        e.nucleos += 1
        if not con_miembros:
            e.sin_miembros.append(nucleo)
    return out


def _motivo(consultas: dict[str, Consulta], clave: str, incluir_fuente: bool) -> str:
    """Por qué falta algo que no está en la BD, según la última respuesta en logs (si hay logs).
    Sin registro → FALTA (se consulta). Una respuesta buena sin filas → SIN_FILAS (la fuente no tiene datos)."""
    c = consultas.get(clave)
    if c is None:
        return "FALTA"
    cat = c.categoria
    if cat == "NO_EXISTE":
        return "NO_EXISTE"
    if cat == "OK":
        # SIN_FILAS: respondió sin datos. Otra respuesta buena pero sin filas en la BD → se vuelve a consultar
        return "SIN_FILAS" if c.ultima.get("resultado") == "SIN_FILAS" else "FALTA"
    if cat in ("SIN_RESPUESTA", "FUENTE", "OTRO") and not incluir_fuente:
        return "FUENTE"
    return "FALTA"


@dataclass
class PlanBD:
    eventos: list[EstadoEvento]
    listas: dict[int, list[str]]


def planificar_bd(estado: dict[str, EstadoEvento], prioridad: list[str], consultas: dict[str, Consulta],
                  incluir_fuente: bool = False) -> PlanBD:
    listas: dict[int, list[str]] = {p: [] for p in PAQUETES}
    eventos = []
    for cod in prioridad:
        e = estado[cod]
        if not e.cabecera:
            e.motivo_cabecera = _motivo(consultas, f"8145|codigoEvento={cod}", incluir_fuente)
        if not e.nucleos:
            e.motivo_nucleos = _motivo(consultas, f"8144|codigoEvento={cod}", incluir_fuente)
        for n in e.sin_miembros:
            m = _motivo(consultas, f"8143|nucleoFamiliarId={n}", incluir_fuente)
            e.motivo_miembros[m] += 1
            if m == "FALTA":
                e.repetir_miembros.append(n)
        if e.motivo_cabecera == "FALTA":
            listas[8145].append(cod)
        if e.motivo_nucleos == "FALTA":
            listas[8144].append(cod)      # su cascada trae los miembros
        listas[8143].extend(e.repetir_miembros)
        eventos.append(e)
    return PlanBD(eventos, listas)


def escribir_bd(plan: PlanBD, carpeta: Path, marca: str) -> dict[str, Path]:
    carpeta.mkdir(parents=True, exist_ok=True)
    rutas: dict[str, Path] = {}
    for paq, valores in plan.listas.items():
        if valores:
            r = carpeta / f"barrido_{marca}_{paq}.txt"
            r.write_text("".join(v + "\n" for v in valores), encoding="utf-8")
            rutas[str(paq)] = r
    r = carpeta / f"barrido_{marca}_eventos.csv"
    with r.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["codigo_evento", "situacion", "cabecera_8145", "nucleos_8144", "nucleos_sin_miembros",
                    "miembros_a_repetir", "miembros_sin_filas_en_fuente", "miembros_falla_fuente"])
        for e in plan.eventos:
            w.writerow([e.codigo, e.situacion, "sí" if e.cabecera else e.motivo_cabecera.lower(),
                        e.nucleos if e.nucleos else e.motivo_nucleos.lower(), len(e.sin_miembros),
                        len(e.repetir_miembros), e.motivo_miembros["SIN_FILAS"] + e.motivo_miembros["NO_EXISTE"],
                        e.motivo_miembros["FUENTE"]])
    rutas["eventos"] = r
    return rutas
