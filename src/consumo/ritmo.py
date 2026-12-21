"""Protecciones para no saturar ni bloquear el servicio DINARDAP.

* Pausa mínima entre el inicio de dos consultas.
* Tope de consultas por minuto (ventana deslizante de 60 s).
* Reintento con espera creciente SOLO para fallos de red y HTTP 429/502/503/504
  (saturación o caída momentánea). Los SOAP Fault (13, 14...) no se reintentan: son del dato.
* El freno de emergencia (errores seguidos) vive en proceso.py, que ve el resultado final.
* Paralelo (RITMO_PARALELO_MAX, def. 1): hasta N consultas a la vez, pero la pausa y el tope por minuto
  son COMPARTIDOS (un solo turno para todos los hilos). Ante cualquier señal de saturación (reintento por
  red/429/5xx o error de servicio) baja a 1 consulta a la vez durante DEGRADAR_SEG y luego vuelve sola.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

from consumo.soap import ErrorConsulta

STATUS_REINTENTABLES = {429, 502, 503, 504}
PARALELO_MAXIMO = 3        # tope duro: más que esto no se permite desde el .env
DEGRADAR_SEG = 900.0       # tras una señal de saturación, 15 min con una consulta a la vez


@dataclass(frozen=True)
class Ritmo:
    pausa_seg: float = 0.3
    max_por_minuto: int = 120
    reintentos: int = 2
    espera_reintento_seg: tuple[float, ...] = (5.0, 20.0)
    freno_errores: int = 5
    espera_diferida_seg: float = 20.0   # mínimo desde el fallo antes de cada ronda de reintento (momentáneos)
    rondas_reintento: int = 3           # rondas al final de la ejecución para fallos momentáneos (1 = como antes)
    pausa_freno_seg: float = 60.0       # lote: primera pausa de desfogue tras un freno de servicio (se duplica)
    paralelo_max: int = 1               # consultas simultáneas en la cascada de miembros (1 = una a la vez)


class TransporteProtegido:
    """Envuelve un transporte y aplica pausa, tope por minuto y reintentos. Seguro entre hilos: el turno
    (pausa + tope por minuto) se reparte de a uno, así el ritmo total no cambia con varios hilos."""

    def __init__(self, interno, ritmo: Ritmo, al_esperar=None, al_degradar=None, reloj=time.monotonic,
                 dormir=time.sleep):
        self.interno, self.ritmo = interno, ritmo
        self.al_esperar = al_esperar or (lambda motivo, seg: None)
        self.al_degradar = al_degradar or (lambda texto: None)
        self.reloj, self.dormir = reloj, dormir
        self.inicios: deque[float] = deque()
        self.ultimo: float | None = None
        self.reintentos_hechos = 0
        self.espera_total = 0.0
        self._turnos = threading.Lock()      # un hilo a la vez calcula y espera su turno
        self._estado = threading.Lock()      # contadores y paralelo
        self._degradado_hasta: float | None = None
        self.degradaciones = 0

    # ----------------------------------------------------------------- paralelo adaptativo
    def paralelo(self) -> int:
        """Consultas simultáneas permitidas ahora: RITMO_PARALELO_MAX, o 1 mientras dure una degradación."""
        maximo = max(1, min(self.ritmo.paralelo_max, PARALELO_MAXIMO))
        with self._estado:
            if self._degradado_hasta is not None:
                if self.reloj() < self._degradado_hasta:
                    return 1
                self._degradado_hasta = None
                volver = True
            else:
                volver = False
        if volver and maximo > 1:
            self.al_degradar(f"Paralelo restablecido: hasta {maximo} consultas a la vez.")
        return maximo

    def degradar(self, motivo: str) -> None:
        """Señal de saturación: una consulta a la vez durante DEGRADAR_SEG (se renueva si se repite)."""
        if self.ritmo.paralelo_max <= 1:
            return
        with self._estado:
            nuevo = self._degradado_hasta is None
            self._degradado_hasta = self.reloj() + DEGRADAR_SEG
            if nuevo:
                self.degradaciones += 1
        if nuevo:
            self.al_degradar(f"Señal de saturación ({motivo}): se baja a 1 consulta a la vez por "
                             f"{DEGRADAR_SEG / 60:.0f} min.")

    def _esperar(self, seg: float, motivo: str) -> None:
        if seg <= 0:
            return
        with self._estado:
            self.espera_total += seg
        if seg >= 1:
            self.al_esperar(motivo, seg)
        self.dormir(seg)

    def _turno(self) -> None:
        with self._turnos:
            self._turno_sin_candado()

    def _turno_sin_candado(self) -> None:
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
            with self._estado:
                self.reintentos_hechos += 1
            self.degradar(motivo)
            self._esperar(espera, f"reintento {intento}/{self.ritmo.reintentos} tras {motivo}")
