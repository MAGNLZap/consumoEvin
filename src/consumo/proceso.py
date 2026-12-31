"""Orquestación: consulta un paquete, guarda en su tabla (si cambió) y sigue la cascada.

La metadata del proceso (qué se consultó, resultado, tiempos, errores) va a consola + logs, no a la BD.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from consumo import repositorio as repo
from consumo.config import Config, Paquete
from consumo.consola import Consola
from consumo.modelo import mapear, nombre_tabla
from consumo.soap import ErrorConsulta, Respuesta, consultar, es_error_sngr, es_no_existe, explicar


class FrenoEmergencia(Exception):
    """Se detiene la ejecución para no insistir contra un servicio caído o unas credenciales malas.

    tipo: "AUTENTICACION" (no se reintenta nunca) o "SERVICIO" (un lote puede desfogar y seguir)."""

    def __init__(self, mensaje: str, tipo: str = "SERVICIO"):
        super().__init__(mensaje)
        self.tipo = tipo


# Errores que indican problema del servicio o del acceso (no del dato): cuentan para el freno.
TIPOS_DE_SERVICIO = {"RED", "HTTP", "RESPUESTA_VACIA", "PARSEO"}


def es_momentaneo(e: ErrorConsulta) -> bool:
    """Fallos que se resuelven solos al reintentar: fault 05, fault sin código (error interno de DINARDAP,
    p. ej. java.lang.ClassCastException), filas vacías (18-12-2026) y el fault 14 con el error interno de la
    SNGR o 404 (21-12-2026: ~47 % del 8143, el 98 % respondió bien al reintentar)."""
    return ((e.tipo == "FAULT" and e.fault_code in ("05", None)) or e.tipo == "INCOMPLETA"
            or es_error_sngr(e))


def _esperar_futuro(fut):
    """fut.result() en tramos cortos: así Ctrl+C se atiende enseguida también en Windows."""
    from concurrent.futures import TimeoutError as Agotado
    while True:
        try:
            return fut.result(timeout=0.5)
        except Agotado:
            continue


def clave_consulta(codigo: int, parametros: dict[str, str]) -> str:
    return f"{codigo}|" + "&".join(f"{k}={v}" for k, v in sorted(parametros.items()))


@dataclass
class Contadores:
    nuevas: int = 0
    sin_cambios: int = 0
    sin_tabla: int = 0
    sin_filas: int = 0       # la fuente respondió OK pero sin filas (nada que guardar)
    no_existe: int = 0       # la fuente respondió que el código no existe: definitivo, no es error ni se reintenta
    errores: int = 0
    recuperadas: int = 0     # fallos momentáneos que respondieron bien en el reintento diferido
    filas: int = 0
    errores_detalle: list[str] = field(default_factory=list)
    latencias_ms: list[int] = field(default_factory=list)

    @property
    def exitosas(self) -> int:
        return self.nuevas + self.sin_cambios + self.sin_tabla + self.sin_filas


def valores_cascada(c, parametros: dict[str, str], resp: Respuesta) -> tuple[list[str], list[str]]:
    """Valores (distintos, en orden de aparición) que alimentan al paquete hijo + campos disponibles."""
    if c.desde_parametro:
        v = parametros.get(c.desde_parametro)
        return ([v] if v else []), list(parametros)
    vistos: list[str] = []
    disponibles: list[str] = []
    for f in resp.filas:
        for k in f.datos:
            if k not in disponibles:
                disponibles.append(k)
        v = f.datos.get(c.desde_campo)
        if v not in (None, "") and v not in vistos:
            vistos.append(v)
    return vistos, disponibles


def relaciones(paquetes: dict[int, Paquete], p: Paquete) -> tuple[list[tuple[str, str]], tuple[str, str] | None]:
    """(hijos, padre) de un paquete según las cascadas por campo: un miembro depende de su núcleo. Cada uno es
    (tabla, columna). Las cascadas por parámetro no cuentan: el evento puede no tener cabecera en la fuente."""
    def dependencia(a: Paquete, c):
        """(tabla y columna del id en el padre, tabla y columna de la clave en el hijo) o None."""
        h = paquetes[c.paquete]
        col = next((x.nombre for x in a.columnas if x.campo == c.desde_campo), None)
        if a.tabla and h.tabla and col == a.id_natural:
            return (nombre_tabla(a), col), (nombre_tabla(h), h.columna_clave(c.parametro))
        return None

    hijos = [d[1] for c in p.cascada if c.desde_campo and (d := dependencia(p, c))]
    padres = [d[0] for a in paquetes.values() for c in a.cascada
              if c.paquete == p.codigo and c.desde_campo and (d := dependencia(a, c))]
    return hijos, padres[0] if padres else None


class Proceso:
    def __init__(self, cfg: Config, consola: Consola, transporte, canon, id_ejecucion: str,
                 cascada: bool, limite_cascada: int | None, freno_errores: int = 5,
                 omitir: dict | None = None, saltar: dict | None = None, reloj=time.monotonic,
                 sin_respuesta: set | None = None):
        self.freno_errores = freno_errores
        self.sin_respuesta = sin_respuesta or set()   # nunca respondieron y fallan 2+ días: sin rondas
        self.omitir = omitir or {}          # clave -> desde cuándo se vuelve a consultar (fallo persistente)
        self.omitidas: list[str] = []
        self.saltar = saltar or {}          # lote: clave -> None (respondió bien hace poco) | fault 13/14 reciente
        self.saltadas = 0
        self.reloj = reloj
        self.errores_seguidos = 0
        self.cfg, self.c, self.t, self.canon = cfg, consola, transporte, canon
        self.id_ejecucion = id_ejecucion
        self.cascada = cascada
        self.limite = limite_cascada
        self.cont = Contadores()
        self.visitadas: set[str] = set()
        self.n = 0
        self.avisados: set[tuple] = set()   # avisos de estructura: una vez por paquete y ejecución
        self.pendientes: list[tuple] = []   # (paquete, parametros, origen) con fallo momentáneo
        self.en_reintento = False
        self.espera_diferida_s = 0.0        # tiempo de espera del reintento diferido (no cuenta para el ritmo)
        self.reintentos_diferidos = 0

    def _evento(self, **datos) -> None:
        self.c.evento({"ejecucion": self.id_ejecucion, **datos})

    def _pedir(self, paquete: Paquete, parametros: dict[str, str]) -> tuple:
        """Solo la llamada a DINARDAP (sin BD, consola ni contadores): es lo único que corre en otros hilos."""
        inicio = datetime.now(timezone.utc)
        try:
            return inicio, consultar(self.t, paquete.codigo, parametros), None
        except ErrorConsulta as e:
            return inicio, None, e

    def _paralelo(self) -> int:
        if hasattr(self.t, "paralelo"):
            return self.t.paralelo()
        return max(1, min(getattr(self.cfg.ritmo, "paralelo_max", 1), 3))

    def ejecutar(self, paquete: Paquete, parametros: dict[str, str], origen: str | None = None,
                 nivel: int = 0, pedido: tuple | None = None) -> None:
        clave = clave_consulta(paquete.codigo, parametros)
        if clave in self.visitadas:
            self.c.tenue(f"· {clave} ya se consultó en esta ejecución; se omite.", nivel)
            return
        self.visitadas.add(clave)
        self.n += 1
        params_txt = ", ".join(f"{k}={v}" for k, v in parametros.items())
        self.c.info(f"[{self.n}] {paquete.codigo} {paquete.nombre} ({params_txt})", nivel)

        if pedido is None:   # secuencial: se consulta aquí; en paralelo ya llega la respuesta del hilo
            pedido = self._pedir(paquete, parametros)
        inicio, resp, error = pedido
        try:
            if error is not None:
                raise error
        except ErrorConsulta as e:
            if e.tipo in TIPOS_DE_SERVICIO and hasattr(self.t, "degradar"):
                self.t.degradar(f"{e.tipo} en {clave}")
            if self.en_reintento:  # el error ya se contó en una pasada anterior: se reemplaza, no se suma
                antes = len(self.cont.errores_detalle)
                self.cont.errores_detalle = [d for d in self.cont.errores_detalle if not d.startswith(clave + ":")]
                self.cont.errores -= antes - len(self.cont.errores_detalle)
            if es_no_existe(e):   # respuesta definitiva: se registra y no se reintenta
                self._no_existe(e, paquete, clave, origen, nivel)
                if self.cascada:
                    self._cascada(paquete, parametros, None, clave, nivel)
                return
            self._informar_error(e, paquete, clave, origen, nivel)
            if es_momentaneo(e) and clave in self.sin_respuesta:
                self.c.tenue("Nunca respondió y falla desde hace 2 o más días: falla persistente de la fuente. "
                             "No se reintenta en esta ejecución; se vuelve a intentar en la próxima corrida.", nivel + 2)
            elif es_momentaneo(e):
                self.pendientes.append((paquete, parametros, origen, self.reloj()))
                self.c.tenue("Fallo momentáneo: se vuelve a consultar al final de la ejecución.", nivel + 2)
            self._evaluar_freno(e, nivel)
            if self.cascada:  # las cascadas que solo dependen de la entrada pueden seguir
                self._cascada(paquete, parametros, None, clave, nivel)
            return

        self.errores_seguidos = 0
        self.cont.latencias_ms.append(resp.duracion_ms)
        if self.en_reintento:  # el error de la primera pasada queda resuelto
            antes = len(self.cont.errores_detalle)
            self.cont.errores_detalle = [d for d in self.cont.errores_detalle if not d.startswith(clave + ":")]
            if len(self.cont.errores_detalle) < antes:
                self.cont.errores -= 1
                self.cont.recuperadas += 1
        seg = resp.duracion_ms / 1000
        base = {"paquete": paquete.codigo, "clave": clave, "origen": origen, "filas": len(resp.filas),
                "duracion_ms": resp.duracion_ms, "bytes": len(resp.xml)}

        if not paquete.tabla:
            self.cont.sin_tabla += 1
            self.c.aviso(f"OK · {len(resp.filas)} filas en {seg:.1f}s, pero el paquete no tiene tabla definida "
                         "en paquetes.toml: no se guarda. Usar `consumo probar` para ver su estructura.", nivel + 1)
            self._evento(resultado="SIN_TABLA", **base)
        elif not resp.filas:
            self.cont.sin_filas += 1
            self.c.aviso(f"La fuente respondió SIN filas en {seg:.1f}s: no hay nada que guardar; "
                         "si existía una versión anterior, sigue siendo la vigente.", nivel + 1)
            self._evento(resultado="SIN_FILAS", **base)
        else:
            if not self._guardar(paquete, parametros, resp, clave, base, inicio, nivel):
                return

        if self.cascada:
            self._cascada(paquete, parametros, resp, clave, nivel)

    def _guardar(self, p: Paquete, parametros, resp: Respuesta, clave: str, base: dict, inicio, nivel) -> bool:
        if len(resp.entidades) > 1:
            self.c.aviso(f"La respuesta trae {len(resp.entidades)} entidades ({', '.join(resp.entidades)}); "
                         "todas se guardan en la misma tabla.", nivel + 1)
        m = mapear(p, parametros, resp.filas)
        self._avisos_estructura(p, m, nivel)
        try:
            r = repo.guardar(self.canon, p, parametros, m, inicio, *relaciones(self.cfg.paquetes, p))
        except repo.ErrorDatos as e:
            self.cont.errores += 1
            self.cont.errores_detalle.append(f"{clave}: DATOS")
            self.c.error(f"La respuesta no se guardó: {e}", nivel + 1)
            self.c.info("Qué hacer: es un problema de la información de la fuente; lo que estaba guardado sigue "
                        "igual. Informar el caso a la SNGR con estos ids.", nivel + 2)
            self._evento(resultado="ERROR", error_tipo="DATOS", error=str(e), **base)
            return False
        except repo.ErrorBD as e:
            self.cont.errores += 1
            self.cont.errores_detalle.append(f"{clave}: BD")
            self.c.error(f"No se pudo guardar en el data lake: {e}", nivel + 1)
            self.c.info("Qué hacer: revisar el mensaje de PostgreSQL; nada de esta consulta quedó guardado.", nivel + 2)
            self._evento(resultado="ERROR", error_tipo="BD", error=str(e), **base)
            return False

        seg = resp.duracion_ms / 1000
        tabla = nombre_tabla(p)
        if r.resultado == "NUEVA_VERSION":
            self.cont.nuevas += 1
            self.cont.filas += r.cambios["nuevos"] + r.cambios["modificados"]
            d = r.cambios
            det = (" · primera carga" if r.primera else f" · {d['nuevos']} nuevos, {d['modificados']} modificados, "
                   f"{d['terminados']} ya no vienen, {d['iguales']} iguales")
            self.c.ok(f"CAMBIOS GUARDADOS · {r.filas} registros → {tabla} en {seg:.1f}s{det}", nivel + 1)
        else:
            self.cont.sin_cambios += 1
            self.c.ok(f"SIN CAMBIOS · {r.filas} registros siguen iguales en {seg:.1f}s", nivel + 1)
        if r.repetidas:
            self.c.aviso(f"La fuente repitió {r.repetidas} registro(s) idénticos en la respuesta: se guarda uno solo.",
                         nivel + 1)
        if r.retenidos:
            self.c.aviso(f"{r.retenidos} registro(s) no vinieron, pero llegaron menos que el total que declara la "
                         "fuente: siguen vigentes hasta recibir la respuesta completa.", nivel + 1)
        self._evento(resultado=r.resultado, tabla=tabla, cambios=r.cambios,
                     repetidas=r.repetidas or None, retenidos=r.retenidos or None,
                     no_convertidos=dict(m.no_convertidos) or None, **base)
        return True

    def _avisos_estructura(self, p: Paquete, m, nivel: int) -> None:
        for col, n in m.no_convertidos.items():
            self.c.aviso(f"{n} valor(es) de '{col}' no se pudieron convertir y quedaron NULL "
                         f"(ej. '{m.ejemplos[col]}'); el valor original está en raw_data.", nivel + 1)
        if m.clave_distinta:
            self.c.aviso(f"{m.clave_distinta} fila(s) traen un valor de clave distinto al consultado; "
                         "se guarda el valor consultado (original en raw_data).", nivel + 1)
        for tipo, campos, texto in (
            ("nuevos", m.campos_nuevos, "campos que DINARDAP envía y no están en paquetes.toml (quedan solo en raw_data)"),
            ("faltantes", m.campos_faltantes, "campos de paquetes.toml que DINARDAP no envió (quedan NULL)"),
        ):
            if campos and (p.codigo, tipo) not in self.avisados:
                self.avisados.add((p.codigo, tipo))
                self.c.aviso(f"{p.codigo}: {texto}: {', '.join(campos)}", nivel + 1)

    def _cascada(self, paquete: Paquete, parametros: dict[str, str], resp: Respuesta | None,
                 clave: str, nivel: int) -> None:
        for c in paquete.cascada:
            hijo = self.cfg.paquete(c.paquete)
            origen = f"parámetro '{c.desde_parametro}'" if c.desde_parametro else f"campo '{c.desde_campo}'"
            if resp is None and c.desde_campo:
                self.c.aviso(f"Cascada → {hijo.codigo}: se omite porque depende del {origen} y "
                             f"{paquete.codigo} falló.", nivel + 1)
                continue
            valores, disponibles = valores_cascada(c, parametros, resp)
            if not valores:
                if c.desde_campo and c.desde_campo not in disponibles and resp.filas:
                    self.c.aviso(
                        f"Cascada → {hijo.codigo}: el {origen} no existe en la respuesta de {paquete.codigo}. "
                        f"Campos disponibles: {', '.join(disponibles)}. Ajustar paquetes.toml.", nivel + 1)
                else:
                    self.c.tenue(f"↳ cascada → {hijo.codigo}: sin valores en {origen}; nada que consultar.",
                                 nivel + 1)
                continue
            if c.desde_campo and self.omitir:   # solo en el abanico de hijos (p. ej. 8143 por núcleo)
                fuera = [v for v in valores if clave_consulta(hijo.codigo, {c.parametro: v}) in self.omitir]
                if fuera:
                    valores = [v for v in valores if v not in fuera]
                    self.omitidas += [clave_consulta(hijo.codigo, {c.parametro: v}) for v in fuera]
                    hasta = min(self.omitir[clave_consulta(hijo.codigo, {c.parametro: v})] for v in fuera)
                    self.c.aviso(f"Cascada → {hijo.codigo}: se omiten {len(fuera)} consulta(s) que fallaron con "
                                 f"fault 13/14 en sus últimas ejecuciones (se vuelven a consultar desde "
                                 f"{hasta:%Y-%m-%d}, o antes con --incluir-fallidos).", nivel + 1)
            if c.desde_campo and self.saltar:   # lote relanzado: lo respondido hace poco no se repite
                claves = {v: clave_consulta(hijo.codigo, {c.parametro: v}) for v in valores}
                ya = [v for v in valores if claves[v] in self.saltar]
                if ya:
                    valores = [v for v in valores if claves[v] not in self.saltar]
                    self.saltadas += len(ya)
                    con_fault = 0
                    for v in ya:
                        fault = self.saltar[claves[v]]
                        if fault is not None:   # sigue contando como error: el valor queda con su novedad
                            con_fault += 1
                            self.cont.errores += 1
                            self.cont.errores_detalle.append(f"{claves[v]}: FAULT {fault} (reciente, no se repitió)")
                    self.c.aviso(f"Cascada → {hijo.codigo}: {len(ya)} consulta(s) ya respondidas hace poco no se "
                                 f"repiten ({len(ya) - con_fault} guardadas en el data lake, {con_fault} con fault "
                                 f"13/14 que siguen contando como error).", nivel + 1)
            if self.limite is not None and len(valores) > self.limite:
                self.c.aviso(f"Cascada → {hijo.codigo}: {len(valores)} valores, se limitan a "
                             f"{self.limite} (--limite-cascada).", nivel + 1)
                valores = valores[: self.limite]
            n_par = self._paralelo() if (c.desde_campo and not hijo.cascada and len(valores) > 1) else 1
            self.c.info(f"↳ cascada → {hijo.codigo} {hijo.nombre}: {len(valores)} consulta(s) por "
                        f"{c.parametro} (desde {origen})"
                        + (f" · hasta {n_par} a la vez" if n_par > 1 else ""), nivel + 1)
            if n_par > 1:
                self._cascada_paralela(hijo, c.parametro, valores, clave, nivel + 1)
            else:
                for v in valores:
                    self.ejecutar(hijo, {c.parametro: v}, clave, nivel + 1)

    def _cascada_paralela(self, hijo: Paquete, parametro: str, valores: list[str], origen: str,
                          nivel: int) -> None:
        """Solo las llamadas a DINARDAP van en paralelo. Las respuestas se procesan aquí, en este hilo y EN EL
        ORDEN de los valores: guardar en la BD, contadores, freno, logs y consola quedan igual que en secuencia.
        Si algo detiene (freno, Ctrl+C, error), lo que estaba en vuelo se espera y se descarta sin guardar:
        el valor del lote queda pendiente y se rehace."""
        from concurrent.futures import ThreadPoolExecutor

        cola: deque = deque()   # (parametros, futuro | None): en orden; None = ya consultado en esta ejecución
        restantes = iter(valores)
        agotado = False
        ex = ThreadPoolExecutor(max_workers=3, thread_name_prefix="consumo")

        def rellenar() -> None:
            nonlocal agotado
            while not agotado and len(cola) < self._paralelo():
                v = next(restantes, None)
                if v is None:
                    agotado = True
                    return
                params = {parametro: v}
                ya = clave_consulta(hijo.codigo, params) in self.visitadas
                cola.append((params, None if ya else ex.submit(self._pedir, hijo, params)))

        try:
            rellenar()
            while cola:
                params, fut = cola.popleft()
                pedido = _esperar_futuro(fut) if fut is not None else None
                rellenar()   # se lanza la siguiente antes de guardar esta: el caño sigue lleno
                self.ejecutar(hijo, params, origen, nivel, pedido=pedido)
        finally:
            for _, fut in cola:
                if fut is not None:
                    fut.cancel()
            ex.shutdown(wait=True, cancel_futures=True)

    def reintentar_pendientes(self, espera_seg: float, dormir=None, rondas: int = 1) -> None:
        """Hasta `rondas` pasadas extra para los fallos momentáneos (05, INCOMPLETA, error de la SNGR). Cada
        ronda espera solo lo que falte para que CADA fallo lleve espera_seg: en una cascada grande ya pasó ese
        tiempo y no se espera nada. Lo que siga fallando tras la última ronda queda como error (y en el barrido)."""
        for ronda in range(1, max(1, rondas) + 1):
            if not self.pendientes:
                return
            pendientes, self.pendientes = self.pendientes, []
            self.c.titulo(f"Reintento {ronda}/{rondas}: {len(pendientes)} consulta(s) con fallo momentáneo")
            ultimo_fallo = max(t for *_, t in pendientes)
            espera = max(0.0, espera_seg - (self.reloj() - ultimo_fallo))
            if espera >= 0.5:
                self.c.info(f"Esperando {espera:.0f}s para que cada fallo cumpla {espera_seg:.0f}s antes de volver "
                            "a consultarlo (al mismo ritmo seguro)…", 1)
                (dormir or time.sleep)(espera)
                self.espera_diferida_s += espera
            else:
                self.c.info(f"Todos los fallos ya llevan más de {espera_seg:.0f}s: se reintentan sin esperar "
                            "(al mismo ritmo seguro).", 1)
            self.reintentos_diferidos += len(pendientes)
            antes = self.cont.recuperadas
            self.en_reintento = True
            try:
                for paquete, parametros, origen, _ in pendientes:
                    self.visitadas.discard(clave_consulta(paquete.codigo, parametros))
                    self.ejecutar(paquete, parametros, origen, nivel=1)
            finally:
                self.en_reintento = False
            self.c.info(f"Recuperadas en la ronda {ronda}: {self.cont.recuperadas - antes} de {len(pendientes)}"
                        + (f" · siguen fallando {len(self.pendientes)}" if self.pendientes else "") + ".", 1)
        if self.pendientes:
            self.c.aviso(f"{len(self.pendientes)} consulta(s) siguen fallando tras {rondas} ronda(s): quedan como "
                         "error y entran en el próximo `consumo barrido`.", 1)
            self.pendientes = []

    def _evaluar_freno(self, e: ErrorConsulta, nivel: int) -> None:
        if e.tipo == "AUTENTICACION":
            raise FrenoEmergencia(
                "DINARDAP rechazó las credenciales. Se detiene de inmediato: insistir con credenciales "
                "inválidas es lo que suele bloquear la cuenta. Revisar DINARDAP_USUARIO / DINARDAP_CLAVE.",
                tipo="AUTENTICACION")
        if e.tipo in TIPOS_DE_SERVICIO:
            self.errores_seguidos += 1
            if self.errores_seguidos >= self.freno_errores:
                raise FrenoEmergencia(
                    f"{self.errores_seguidos} errores de servicio seguidos (último: {e.tipo} {e.mensaje[:80]}). "
                    "Se detiene para no saturar ni arriesgar un bloqueo. Lo ya guardado queda; "
                    "volver a ejecutar más tarde: lo que no cambió no se duplica.")
            self.c.tenue(f"Errores de servicio seguidos: {self.errores_seguidos}/{self.freno_errores} "
                         "(al llegar al tope se detiene la ejecución).", nivel + 2)
        # FAULT (13, 14...) es un problema del dato consultado: no cuenta ni reinicia el contador.

    def _no_existe(self, e: ErrorConsulta, paquete: Paquete, clave: str, origen: str | None, nivel: int) -> None:
        self.errores_seguidos = 0   # el servicio respondió bien: la respuesta es "no existe"
        self.cont.no_existe += 1
        if self.en_reintento:
            self.cont.recuperadas += 1
        self.c.aviso(f"NO EXISTE en la fuente ({paquete.codigo}): respuesta definitiva, no se reintenta "
                     "(queda en logs).", nivel + 1)
        self._evento(resultado="NO_EXISTE", paquete=paquete.codigo, clave=clave, origen=origen, error_tipo=e.tipo,
                     fault_code=e.fault_code, error=e.mensaje, duracion_ms=e.duracion_ms)

    def _informar_error(self, e: ErrorConsulta, paquete: Paquete, clave: str, origen: str | None,
                        nivel: int) -> None:
        self.cont.errores += 1
        self.cont.errores_detalle.append(f"{clave}: {e.tipo} {e.fault_code or ''}".strip())
        que, accion = explicar(e)
        codigo = f" código {e.fault_code}" if e.fault_code else ""
        http = f" (HTTP {e.http_status})" if e.http_status else ""
        self.c.error(f"ERROR {e.tipo}{codigo}{http}: {e.mensaje}", nivel + 1)
        self.c.info(f"Qué pasó:   {que}", nivel + 2)
        self.c.info(f"Qué hacer:  {accion}", nivel + 2)
        ruta = self.c.guardar_xml_error(f"{paquete.codigo}", e.xml)
        if ruta:
            self.c.tenue(f"Respuesta cruda: {ruta}", nivel + 2)
        self.c.tenue("No se guardó nada en la BD para esta consulta; los datos vigentes no se tocan.", nivel + 2)
        self._evento(resultado="ERROR", paquete=paquete.codigo, clave=clave, origen=origen, error_tipo=e.tipo,
                     fault_code=e.fault_code, http_status=e.http_status, error=e.mensaje, duracion_ms=e.duracion_ms,
                     xml_error=str(ruta) if ruta else None)
