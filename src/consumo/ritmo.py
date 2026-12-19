"""Protecciones para no saturar ni bloquear el servicio DINARDAP.

* Pausa mínima entre el inicio de dos consultas.
* Tope de consultas por minuto (ventana deslizante de 60 s).
* Reintento con espera creciente SOLO para fallos de red y HTTP 429/502/503/504
  (saturación o caída momentánea). Los SOAP Fault (13, 14...) no se reintentan: son del dato.
* El freno de emergencia (errores seguidos) vive en proceso.py, que ve el resultado final.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

from consumo.soap import ErrorConsulta

STATUS_REINTENTABLES = {429, 502, 503, 504}


@dataclass(frozen=True)
class Ritmo:
    pausa_seg: float = 0.3
    max_por_minuto: int = 120
    reintentos: int = 2
    espera_reintento_seg: tuple[float, ...] = (5.0, 20.0)
    freno_errores: int = 5
    espera_diferida_seg: float = 60.0   # antes de la única pasada extra para fallos momentáneos (05, INCOMPLETA)
    pausa_freno_seg: float = 60.0       # lote: primera pausa de desfogue tras un freno de servicio (se duplica)


class TransporteProtegido:
    """Envuelve un transporte y aplica pausa, tope por minuto y reintentos."""

    def __init__(self, interno, ritmo: Ritmo, al_esperar=None, reloj=time.monotonic, dormir=time.sleep):
        self.interno, self.ritmo = interno, ritmo
        self.al_esperar = al_esperar or (lambda motivo, seg: None)
        self.reloj, self.dormir = reloj, dormir
        self.inicios: deque[float] = deque()
        self.ultimo: float | None = None
        self.reintentos_hechos = 0
        self.espera_total = 0.0

    def _esperar(self, seg: float, motivo: str) -> None:
        if seg <= 0:
            return
        self.espera_total += seg
        if seg >= 1:
            self.al_esperar(motivo, seg)
        self.dormir(seg)

    def _turno(self) -> None:
        ahora = self.reloj()
        if self.ultimo is not None:
            self._esperar(self.ultimo + self.ritmo.pausa_seg - ahora, "pausa")
        ahora = self.reloj()
        while self.inicios and ahora - self.inicios[0] >= 60:
            self.inicios.popleft()
        if len(self.inicios) >= self.ritmo.max_por_minuto:
            self._esperar(60 - (ahora - self.inicios[0]), f"tope de {self.ritmo.max_por_minuto} consultas/min")
            ahora = self.reloj()
            while self.inicios and ahora - self.inicios[0] >= 60:
                self.inicios.popleft()
        self.ultimo = self.reloj()
        self.inicios.append(self.ultimo)

    def enviar(self, codigo_paquete: int, parametros: dict[str, str]) -> tuple[int, bytes]:
        intento = 0
        while True:
            self._turno()
            try:
                status, xml = self.interno.enviar(codigo_paquete, parametros)
                if status not in STATUS_REINTENTABLES or intento >= self.ritmo.reintentos:
                    return status, xml
                motivo = f"HTTP {status}"
            except ErrorConsulta as e:
                if e.tipo != "RED" or intento >= self.ritmo.reintentos:
                    raise
                motivo = f"red: {e.mensaje[:80]}"
            espera = self.ritmo.espera_reintento_seg[min(intento, len(self.ritmo.espera_reintento_seg) - 1)]
            intento += 1
            self.reintentos_hechos += 1
            self._esperar(espera, f"reintento {intento}/{self.ritmo.reintentos} tras {motivo}")
