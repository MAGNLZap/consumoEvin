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
    return ev.get("resultado") == "ERROR" and ev.get("error_tipo") == "FAULT" \
        and str(ev.get("fault_code")) in FAULTS_PERSISTENTES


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
    omitir = {}
    for clave, por_ejec in historia.items():
        ultimas = sorted(por_ejec.values())[-ejecuciones:]
        if len(ultimas) == ejecuciones and all(p for _, p in ultimas):
            hasta = ultimas[-1][0] + plazo
            if ahora < hasta:
                omitir[clave] = hasta
    return omitir
