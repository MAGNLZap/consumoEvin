"""Salida en consola (explicativa) + log a archivo. Todo lo que se imprime también queda en logs/."""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
_C = {"ok": "32", "error": "31", "aviso": "33", "titulo": "1;36", "tenue": "2"}


def _pintar(texto: str, tipo: str) -> str:
    return f"\033[{_C[tipo]}m{texto}\033[0m" if _COLOR and tipo in _C else texto


class Consola:
    def __init__(self, dir_logs: Path):
        for flujo in (sys.stdout, sys.stderr):
            try:
                flujo.reconfigure(encoding="utf-8", errors="replace")
            except AttributeError:
                pass
        if os.name == "nt":
            os.system("")  # habilita secuencias ANSI en la consola de Windows
        dir_logs.mkdir(parents=True, exist_ok=True)
        self.dir_logs = dir_logs
        self._turno = threading.RLock()   # con consultas en paralelo, una línea (o un evento) a la vez
        self.archivo_log = dir_logs / f"consumo_{datetime.now():%Y%m%d}.log"
        self.log = logging.getLogger("consumo")
        self.log.setLevel(logging.INFO)
        if not self.log.handlers:
            h = logging.FileHandler(self.archivo_log, encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
            self.log.addHandler(h)

    def _salida(self, texto: str, tipo: str, nivel: int, sangria: int) -> None:
        pref = "   " * sangria
        with self._turno:
            for linea in texto.splitlines() or [""]:
                print(pref + _pintar(linea, tipo))
                self.log.log(nivel, pref + linea)

    def titulo(self, t: str) -> None:
        with self._turno:
            print()
            self._salida(f"▶ {t}", "titulo", logging.INFO, 0)

    def info(self, t: str, s: int = 0) -> None:
        self._salida(t, "", logging.INFO, s)

    def tenue(self, t: str, s: int = 0) -> None:
        self._salida(t, "tenue", logging.INFO, s)

    def ok(self, t: str, s: int = 0) -> None:
        self._salida(f"✔ {t}", "ok", logging.INFO, s)

    def aviso(self, t: str, s: int = 0) -> None:
        self._salida(f"⚠ {t}", "aviso", logging.WARNING, s)

    def error(self, t: str, s: int = 0) -> None:
        self._salida(f"✖ {t}", "error", logging.ERROR, s)

    def evento(self, datos: dict) -> None:
        """Metadata del proceso en logs/procesos_AAAAMM.jsonl (1 línea JSON por evento) para análisis posterior."""
        ruta = self.dir_logs / f"procesos_{datetime.now():%Y%m}.jsonl"
        registro = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), **datos}
        with self._turno, ruta.open("a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")

    def guardar_xml_error(self, etiqueta: str, xml: bytes | None) -> Path | None:
        if not xml:
            return None
        d = self.dir_logs / "errores"
        d.mkdir(exist_ok=True)
        ruta = d / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{etiqueta}.xml"
        ruta.write_bytes(xml)
        return ruta
