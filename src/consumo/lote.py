"""Carga por lotes: muchos valores (p. ej. códigos de evento) en un solo proceso.

Cada valor se carga igual que con `consumo consultar` (misma cascada, mismos eventos en logs/procesos_*.jsonl).
Lo propio del lote:
- un solo proceso: el ritmo seguro (pausa, tope por minuto) rige para todo el lote, no se reinicia por valor;
- avance en logs/lote_<archivo>.jsonl (1 línea por valor terminado): relanzar retoma lo pendiente;
- novedades en logs/lote_<archivo>_novedades.csv (valores con error, fallidos o sin filas) para revisar después;
- los errores de la fuente (fault 13/14, HTTP 500 de la institución) se registran y el lote sigue: no frenan;
- frenos, contando solo errores de SERVICIO (red, HTTP, respuesta vacía, parseo: DINARDAP caído o saturado):
  credenciales rechazadas → se detiene siempre; errores de servicio seguidos o tasa alta → pausa (desfogue)
  creciente y sigue, rehaciendo el valor frenado; tras PAUSAS_SEGUIDAS pausas sin un valor limpio, se detiene.

Este módulo no toca la BD ni DINARDAP: recibe una función `procesar(valor) -> dict` (ver cli.cmd_lote).
"""

from __future__ import annotations

import csv
import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, time as hora, timedelta
from pathlib import Path

# Estados de un valor (los de `consultar`) + los que dejan el valor pendiente para la próxima vez.
HECHOS = {"OK", "CON_ERRORES", "FALLIDA", "NO_EXISTE"}   # NO_EXISTE: definitivo, no se repite
PENDIENTES = {"DETENIDA", "BD"}           # freno a mitad del valor o la BD falló: se rehace al relanzar
CON_PROBLEMAS = {"CON_ERRORES", "FALLIDA"}

SINCRONIZAR_CADA = 50          # valores entre sincronizaciones de réplicas
FALLIDOS_SEGUIDOS = 10         # valores seguidos fallidos por errores de servicio → DINARDAP parece caído
TASA_FALLAS = 0.8              # errores de servicio / consultas en la ventana → pausa (0 = desactivado)
VENTANA_VALORES = 20           # valores que mira la tasa de fallas
MIN_CONSULTAS_TASA = 100       # consultas mínimas en la ventana para juzgar la tasa
PAUSA_FRENO_SEG = 60           # primera pausa de desfogue; se duplica en cada pausa seguida
PAUSA_MAX_SEG = 900            # tope de una pausa (15 min)
SALTAR_HORAS = 12             # al relanzar, no repetir consultas de cascada respondidas en estas últimas horas
PAUSAS_SEGUIDAS = 5           # pausas seguidas sin un valor limpio → se detiene (≈ 31 min de desfogue en total)


def errores_de_servicio(r: dict) -> int:
    """Errores de servicio de un valor (si `procesar` no los informa aparte, se toman todos sus errores)."""
    return int(r.get("errores_servicio", r.get("errores")) or 0)


class DetenerLote(Exception):
    """Algo impide seguir (p. ej. no se pudo reconectar al data lake). Lo hecho queda registrado."""


# --------------------------------------------------------------------------- archivo de valores

def leer_valores(ruta: Path) -> list[str]:
    """Valores de un .txt (la línea entera) o .csv (primera columna; separador , ; o tabulador), tal cual vienen.

    Solo ignora líneas vacías, comentarios (#) y la primera línea si no tiene ningún dígito (encabezado, p. ej.
    "codigo"). Los valores raros (sin dígitos, con espacios internos, etc.) se envían igual: si la fuente los
    rechaza, el error queda en logs y en novedades. Quita repetidos sin cambiar el orden.
    """
    es_csv = ruta.suffix.lower() == ".csv"
    if not ruta.exists():
        raise FileNotFoundError(f"No existe el archivo de valores: {ruta}")
    crudo = ruta.read_bytes()
    if crudo[:2] in (b"\xff\xfe", b"\xfe\xff"):          # Excel "Texto Unicode" guarda en UTF-16
        texto = crudo.decode("utf-16", errors="replace")
    else:
        texto = crudo.decode("utf-8-sig", errors="replace")
    vistos: dict[str, None] = {}
    primera = True
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        valor = re.split(r"[;,\t]", linea, maxsplit=1)[0] if es_csv else linea
        valor = valor.strip().strip('"').strip()
        if primera:
            primera = False
            if not re.search(r"\d", valor):
                continue   # encabezado
        if valor:
            vistos.setdefault(valor, None)
    return list(vistos)


# --------------------------------------------------------------------------- avance

CORTE_JORNADA_H = 6   # una jornada va de 06:00 a 05:59 del día siguiente (la ventana 15:00–02:00 es una sola)


def jornada(ahora: datetime) -> str:
    """AAAAMMDD de la jornada: antes de las 06:00 cuenta como el día anterior."""
    return (ahora - timedelta(hours=CORTE_JORNADA_H)).strftime("%Y%m%d")


def ruta_avance(dir_logs: Path, archivo: Path, dia: str | None = None) -> Path:
    """Avance del lote por nombre de archivo. Con `dia` (--diario), uno por jornada: cada día la lista se
    recorre completa de nuevo (actualización diaria) y relanzar en la misma jornada retoma."""
    nombre = re.sub(r"[^\w.-]", "_", archivo.stem) or "lote"
    return Path(dir_logs) / (f"lote_{nombre}_{dia}.jsonl" if dia else f"lote_{nombre}.jsonl")


def ruta_novedades(avance: Path) -> Path:
    return avance.with_name(avance.stem + "_novedades.csv")


def leer_avance(ruta: Path) -> dict[str, dict]:
    """Último registro de cada valor (la última línea manda). Líneas dañadas se ignoran."""
    ultimo: dict[str, dict] = {}
    if not ruta.exists():
        return ultimo
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(linea)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("valor") and r.get("estado"):
            ultimo[str(r["valor"])] = r
    return ultimo


def pendientes(valores: list[str], avance: dict[str, dict], reintentar_errores: bool = False) -> list[str]:
    """Valores por hacer: los nunca terminados y, con reintentar_errores, también los que terminaron con problemas."""
    rehacer = HECHOS - (CON_PROBLEMAS if reintentar_errores else set())
    return [v for v in valores if avance.get(v, {}).get("estado") not in rehacer]


def registrar(ruta: Path, registro: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fila = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), **registro}
    with ruta.open("a", encoding="utf-8") as f:
        f.write(json.dumps(fila, ensure_ascii=False, default=str) + "\n")


def novedad(r: dict) -> str:
    """Texto corto de lo que hay que revisar en un valor; vacío si no hay nada."""
    partes = []
    if r.get("estado") == "FALLIDA":
        partes.append("ninguna consulta respondió bien")
    elif r.get("estado") == "CON_ERRORES":
        partes.append(f"{r.get('errores', 0)} consulta(s) con error")
    elif r.get("estado") in PENDIENTES:
        partes.append("quedó a medias: se rehace al relanzar")
    elif r.get("estado") == "NO_EXISTE":
        partes.append("no existe en la fuente (definitivo)")
    if r.get("sin_filas"):
        partes.append(f"{r['sin_filas']} consulta(s) sin filas")
    return "; ".join(partes)


def exportar_novedades(avance: Path, valores: list[str] | None = None) -> tuple[Path, int]:
    """CSV (Excel: ; y UTF-8 con BOM) con los valores que tienen algo que revisar, en el orden del archivo."""
    ultimo = leer_avance(avance)
    orden = valores or list(ultimo)
    ruta = ruta_novedades(avance)
    filas = 0
    with ruta.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["valor", "estado", "novedad", "consultas", "errores", "sin_filas", "filas_insertadas",
                    "detalle_errores", "ejecucion", "fecha"])
        for v in orden:
            r = ultimo.get(v)
            if not r or not novedad(r):
                continue
            filas += 1
            w.writerow([v, r.get("estado"), novedad(r), r.get("consultas"), r.get("errores"), r.get("sin_filas"),
                        r.get("filas"), " | ".join(r.get("errores_detalle") or []), r.get("ejecucion"), r.get("ts")])
    return ruta, filas


# --------------------------------------------------------------------------- horario

def hora_limite(texto: str, ahora: datetime) -> datetime:
    """HH:MM → próximo instante con esa hora (hoy si aún no pasó, si no mañana)."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", texto.strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValueError(f"Hora inválida '{texto}': usar HH:MM (ej. 06:00).")
    limite = datetime.combine(ahora.date(), hora(int(m[1]), int(m[2])), tzinfo=ahora.tzinfo)
    return limite if limite > ahora else limite + timedelta(days=1)


def barra(hechos: int, total: int, ancho: int = 20) -> str:
    """Barra de avance en texto plano (funciona igual en cmd, PowerShell y en el log)."""
    llenos = round(ancho * hechos / total) if total else ancho
    pct = (100 * hechos / total) if total else 100
    return f"[{'█' * llenos}{'░' * (ancho - llenos)}] {hechos}/{total} ({pct:.0f} %)"


def duracion(seg: float) -> str:
    seg = int(max(0, seg))
    h, resto = divmod(seg, 3600)
    m, s = divmod(resto, 60)
    return f"{h} h {m:02d} min" if h else (f"{m} min {s:02d} s" if m else f"{s} s")


# --------------------------------------------------------------------------- bucle

@dataclass
class ResumenLote:
    total: int                      # valores del archivo
    pendientes: int                 # por hacer al empezar
    procesados: int = 0
    por_estado: dict[str, int] = field(default_factory=dict)
    consultas: int = 0
    filas: int = 0
    motivo: str = "COMPLETO"   # COMPLETO | MAX_VALORES | HORA_LIMITE | FRENO | FUENTE | TASA | BD | ERROR | INTERRUMPIDO
    detalle: str = ""
    con_problemas: list[str] = field(default_factory=list)
    pausas: int = 0
    pausa_s: float = 0.0

    @property
    def detenido(self) -> bool:
        return self.motivo in {"FRENO", "FUENTE", "TASA", "BD", "ERROR"}


def ejecutar_lote(valores: list[str], procesar, *, al_registrar, al_sincronizar, al_avanzar=None,
                  total: int | None = None, max_valores: int | None = None, hasta: datetime | None = None,
                  sincronizar_cada: int = SINCRONIZAR_CADA, fallidos_seguidos: int = FALLIDOS_SEGUIDOS,
                  tasa_fallas: float = TASA_FALLAS, ventana: int = VENTANA_VALORES,
                  min_consultas_tasa: int = MIN_CONSULTAS_TASA, pausa_freno: float = PAUSA_FRENO_SEG,
                  pausas_seguidas: int = PAUSAS_SEGUIDAS, al_pausar=None, dormir=None,
                  ahora=None, reloj=None) -> ResumenLote:
    """Procesa los valores en orden. `procesar(valor)` devuelve un dict con al menos `estado`, `consultas`,
    `errores` y `filas` (y `errores_servicio`, `freno_tipo`); puede lanzar DetenerLote.
    Ctrl+C detiene tras sincronizar lo hecho."""
    ahora = ahora or (lambda: datetime.now().astimezone())
    reloj = reloj or time.monotonic
    dormir = dormir or time.sleep
    res = ResumenLote(total=total if total is not None else len(valores), pendientes=len(valores))
    reciente: deque[tuple[int, int]] = deque(maxlen=max(1, ventana))
    seguidos = 0
    pausas = 0          # pausas seguidas sin un valor limpio de errores de servicio
    sin_sincronizar = 0
    inicio = reloj()

    def sincronizar():
        nonlocal sin_sincronizar
        if sin_sincronizar:
            al_sincronizar()
            sin_sincronizar = 0

    def pausar(motivo: str) -> bool:
        """Desfogue creciente. False si ya se agotaron las pausas seguidas (hay que detenerse)."""
        nonlocal pausas
        if pausas >= pausas_seguidas:
            return False
        pausas += 1
        espera = min(pausa_freno * 2 ** (pausas - 1), PAUSA_MAX_SEG)
        sincronizar()   # lo hecho queda en las réplicas antes de esperar
        if al_pausar:
            al_pausar(motivo, espera, pausas, pausas_seguidas)
        dormir(espera)
        res.pausas += 1
        res.pausa_s += espera
        return True

    try:
        i = 0
        while i < len(valores):
            valor = valores[i]
            if max_valores is not None and res.procesados >= max_valores:
                res.motivo, res.detalle = "MAX_VALORES", f"se alcanzó --max-codigos {max_valores}"
                break
            if hasta is not None and ahora() >= hasta:
                res.motivo, res.detalle = "HORA_LIMITE", f"se alcanzó --hasta {hasta:%H:%M}"
                break
            try:
                r = procesar(valor)
            except DetenerLote as e:
                res.motivo, res.detalle = "BD", str(e)
                break
            except Exception as e:   # noqa: BLE001 - fallo inesperado: se detiene ordenado, el valor queda pendiente
                res.motivo, res.detalle = "ERROR", f"{valor}: error inesperado {type(e).__name__}: {e}"
                break
            r = {"valor": valor, **r}
            al_registrar(r)
            sin_sincronizar += 1
            estado = r.get("estado", "?")
            servicio = errores_de_servicio(r)
            if estado == "DETENIDA" and r.get("freno_tipo") != "AUTENTICACION":
                # DINARDAP caído o saturado: desfogar y rehacer el mismo valor (lo ya guardado sale SIN CAMBIOS)
                if pausar(f"freno de servicio en {valor}: {r.get('freno') or ''}"):
                    continue
            res.procesados += 1
            i += 1
            res.por_estado[estado] = res.por_estado.get(estado, 0) + 1
            res.consultas += int(r.get("consultas") or 0)
            res.filas += int(r.get("filas") or 0)
            if estado in CON_PROBLEMAS:
                res.con_problemas.append(valor)
            if al_avanzar:
                transcurrido = reloj() - inicio
                restantes = len(valores) - i
                if max_valores is not None:
                    restantes = min(restantes, max_valores - res.procesados)
                al_avanzar(i, len(valores), r, transcurrido / res.procesados * restantes)

            if estado == "DETENIDA":
                res.motivo = "FRENO"
                res.detalle = r.get("freno") or "freno de emergencia del proceso"
                if r.get("freno_tipo") != "AUTENTICACION":
                    res.detalle += f" Ya se hicieron {pausas} pausa(s) seguidas de desfogue sin mejora."
                break
            if estado == "BD":
                res.motivo = "BD"
                res.detalle = (f"{valor}: no se pudo guardar en el data lake (ver el error arriba). Se detiene: "
                               "en producción no se sigue con la BD fallando. El valor queda pendiente.")
                break
            # los errores de la fuente (fault 13/14...) no cuentan: solo los de servicio
            seguidos = seguidos + 1 if (estado == "FALLIDA" and servicio) else 0
            if fallidos_seguidos and seguidos >= fallidos_seguidos:
                res.motivo = "FUENTE"
                res.detalle = (f"{seguidos} valores seguidos fallidos por errores de servicio: DINARDAP parece "
                               "caído. Relanzar más tarde; lo hecho queda.")
                break
            if servicio == 0:
                pausas = 0
            reciente.append((servicio, int(r.get("consultas") or 0)))
            err, cons = sum(e for e, _ in reciente), sum(c for _, c in reciente)
            if tasa_fallas and cons >= min_consultas_tasa and err / cons >= tasa_fallas:
                texto = (f"{err} de {cons} consultas con error de servicio en los últimos {len(reciente)} valores "
                         f"({err / cons:.0%} ≥ {tasa_fallas:.0%})")
                reciente.clear()
                if not pausar(texto):
                    res.motivo = "TASA"
                    res.detalle = (f"{texto} tras {pausas} pausa(s) seguidas de desfogue: se detiene para no "
                                   "insistir. Relanzar más tarde; lo hecho queda.")
                    break
            if sincronizar_cada and sin_sincronizar >= sincronizar_cada:
                sincronizar()
    except KeyboardInterrupt:
        res.motivo, res.detalle = "INTERRUMPIDO", "Ctrl+C: el valor en curso queda pendiente y se rehace al relanzar"
    sincronizar()
    return res
