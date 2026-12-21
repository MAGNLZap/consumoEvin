"""Consultas que fallan siempre en la fuente (fault 13 «fuente inactiva» / 14 «error inesperado»).

Se detectan leyendo logs/procesos_AAAAMM.jsonl (no la BD). Una consulta se omite en las cascadas si falló
con 13/14 en cada una de sus últimas N ejecuciones y la última de ellas fue hace menos de D días.
Pasado el plazo se vuelve a consultar sola; si se arregló en la fuente, sale de la lista.
Omitir no toca los datos: lo ya guardado sigue vigente. Solo se hacen menos consultas a DINARDAP.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

FAULTS_PERSISTENTES = {"13", "14"}
MESES_A_LEER = 3   # archivos mensuales más recientes: cubren de sobra el plazo en días


def _persistente(ev: dict) -> bool:
    """Fault 13/14 que sí es falla de la fuente: NO el «no existe» ni el error intermitente de la SNGR
    (fault 14 con JSON / 404), que se reintentan (ver barrido.categoria)."""
    from consumo.barrido import categoria
    return ev.get("resultado") == "ERROR" and ev.get("error_tipo") == "FAULT" \
        and str(ev.get("fault_code")) in FAULTS_PERSISTENTES and categoria(ev) == "FUENTE"


def persistentes(dir_logs: Path, ejecuciones: int = 2, dias: float = 7,
                 ahora: datetime | None = None) -> dict[str, datetime]:
    """{clave de consulta: fecha desde la que se vuelve a consultar}. Vacío si ejecuciones o dias es 0."""
    if ejecuciones <= 0 or dias <= 0:
        return {}
    # clave -> {ejecucion: (ts, persistente)}; la última línea de una ejecución manda (p. ej. el reintento diferido)
    historia: dict[str, dict[str, tuple[datetime, bool]]] = {}
    for archivo in sorted(Path(dir_logs).glob("procesos_*.jsonl"))[-MESES_A_LEER:]:
        for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(linea)
                if ev.get("evento") or not ev.get("clave") or not ev.get("resultado"):
                    continue
                ts = datetime.fromisoformat(ev["ts"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue   # línea dañada o de otro formato: se ignora
            historia.setdefault(ev["clave"], {})[ev.get("ejecucion", "")] = (ts, _persistente(ev))

    ahora = ahora or datetime.now().astimezone()
    plazo = timedelta(days=dias)
    omitir: dict[str, datetime] = {}
    for clave, por_ejec in historia.items():
        ultimas = sorted(por_ejec.values())[-ejecuciones:]
        if len(ultimas) == ejecuciones and all(p for _, p in ultimas):
            hasta = ultimas[-1][0] + plazo
            if ahora < hasta:
                omitir[clave] = hasta
    return omitir


EXITOSAS = {"NUEVA_VERSION", "SIN_CAMBIOS", "SIN_FILAS", "NO_EXISTE"}   # NO_EXISTE: respuesta definitiva
DIAS_SIN_RESPUESTA = 2   # días distintos fallando, sin ninguna respuesta buena, para dejar de usar rondas


def es_sin_respuesta(ok_alguna_vez: bool, dias_con_error: set) -> bool:
    """Regla única (barrido y proceso): un fallo «momentáneo» que NUNCA respondió bien y falló en 2+ días
    distintos no es intermitencia sino falla persistente de la fuente (21-12-2026: 134 cabeceras 8145 con
    HTTP 500 de la SNGR, 0 recuperadas en 274 intentos)."""
    return not ok_alguna_vez and len(dias_con_error) >= DIAS_SIN_RESPUESTA


def sin_respuesta(dir_logs: Path) -> set[str]:
    """Claves de consultas que nunca respondieron bien y fallaron en 2+ días: el proceso las consulta una vez
    por corrida (si la fuente se arregla, se toman) pero sin rondas de reintento, que no las recuperan."""
    from consumo.barrido import categoria
    ok: set[str] = set()
    dias: dict[str, set] = {}
    for archivo in sorted(Path(dir_logs).glob("procesos_*.jsonl"))[-MESES_A_LEER:]:
        for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(linea)
                if ev.get("evento") or not ev.get("clave") or not ev.get("resultado"):
                    continue
            except (ValueError, TypeError, AttributeError):
                continue
            cat = categoria(ev)
            if cat in ("OK", "NO_EXISTE"):
                ok.add(ev["clave"])
            elif cat == "MOMENTANEO":
                dias.setdefault(ev["clave"], set()).add(str(ev.get("ts", ""))[:10])
    return {k for k, d in dias.items() if es_sin_respuesta(k in ok, d)}


def respondidas_recientes(dir_logs: Path, horas: float, incluir_faults: bool = True,
                          ahora: datetime | None = None) -> dict[str, str | None]:
    """Consultas hijas de una cascada (con `origen`) cuya ÚLTIMA respuesta fue hace menos de `horas`:
    {clave: None si respondió bien (guardada, sin cambios o sin filas) | código de fault 13/14}.

    La usa `lote` para no repetir, al relanzar, lo que ya se consultó hace poco (p. ej. el evento grande que
    estaba a medias): lo bien respondido ya está en el data lake, y un fault 13/14 de hace minutos se repetiría.
    Errores de servicio y fallos momentáneos no entran: se vuelven a consultar siempre."""
    if horas <= 0:
        return {}
    ahora = ahora or datetime.now().astimezone()
    desde = ahora - timedelta(hours=horas)
    ultima: dict[str, tuple[datetime, dict]] = {}
    for archivo in sorted(Path(dir_logs).glob("procesos_*.jsonl"))[-2:]:
        for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(linea)
                if ev.get("evento") or not ev.get("clave") or not ev.get("resultado") or not ev.get("origen"):
                    continue
                ts = datetime.fromisoformat(ev["ts"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            previo = ultima.get(ev["clave"])
            if previo is None or ts >= previo[0]:
                ultima[ev["clave"]] = (ts, ev)
    out: dict[str, str | None] = {}
    for clave, (ts, ev) in ultima.items():
        if ts < desde:
            continue
        from consumo.barrido import categoria
        if ev["resultado"] in EXITOSAS or categoria(ev) == "NO_EXISTE":   # logs previos: «no existe» como ERROR
            out[clave] = None
        elif incluir_faults and _persistente(ev):
            out[clave] = str(ev.get("fault_code"))
    return out
