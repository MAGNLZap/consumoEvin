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
