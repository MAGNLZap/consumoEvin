"""Línea de comandos `consumo`.

Códigos de salida: 0 = todo OK · 1 = terminó con errores parciales · 2 = no pudo ejecutarse.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from consumo import __version__, diccionario, fallidos
from consumo import barrido as br
from consumo import explorar as expl
from consumo import lote as lt
from consumo import espejo as esp
from consumo import repositorio as repo
from consumo.config import COMPLETA, RAIZ, VIGENTE, Config, ErrorConfig, Paquete, cargar_config
from consumo.consola import Consola
from consumo.modelo import ddl
from consumo.proceso import TIPOS_DE_SERVICIO, FrenoEmergencia, Proceso
from consumo.ritmo import TransporteProtegido
from consumo.soap import ErrorConsulta, TransporteHttp, TransporteSimulado, consultar, estructura_xml, explicar

OK, CON_ERRORES, FALLIDA = 0, 1, 2


def _parametros(paquete: Paquete, valores: list[str], pares: list[str]) -> dict[str, str]:
    params: dict[str, str] = {}
    for p in pares or []:
        if "=" not in p:
            raise ErrorConfig(f"--param debe ser nombre=valor (recibido: '{p}').")
        k, v = p.split("=", 1)
        params[k.strip()] = v.strip()
    libres = [n for n in paquete.parametros if n not in params]
    if len(valores) > len(libres):
        raise ErrorConfig(
            f"El paquete {paquete.codigo} recibe {len(paquete.parametros)} parámetro(s) "
            f"({', '.join(paquete.parametros)}) y se dieron {len(valores) + len(params)} valores.")
    params.update(zip(libres, valores))
    faltan = [n for n in paquete.parametros if n not in params]
    if faltan:
        raise ErrorConfig(
            f"Falta(n) parámetro(s) para {paquete.codigo} {paquete.nombre}: {', '.join(faltan)}.\n"
            f"Ejemplo: consumo consultar {paquete.codigo} " + " ".join(f"<{n}>" for n in paquete.parametros))
    return params


def _transporte(cfg: Config, c: Consola):
    if cfg.simulado_dir:
        c.aviso(f"MODO SIMULADO: las respuestas se leen de {cfg.simulado_dir} (no se llama a DINARDAP).")
        return TransporteSimulado(cfg.simulado_dir)
    r = cfg.ritmo
    par = (f" · hasta {r.paralelo_max} consultas a la vez en la cascada de miembros (baja a 1 ante saturación)"
           if r.paralelo_max > 1 else "")
    c.tenue(f"Ritmo seguro: pausa {r.pausa_seg}s entre consultas · máx {r.max_por_minuto}/min · "
            f"{r.reintentos} reintento(s) solo ante red/saturación · freno tras {r.freno_errores} errores de servicio "
            f"seguidos{par}.")
    return TransporteProtegido(
        TransporteHttp(cfg.url, cfg.usuario, cfg.clave, cfg.timeout, cfg.ca_bundle), r,
        al_esperar=lambda motivo, seg: c.aviso(f"Esperando {seg:.0f}s ({motivo})…", 1),
        al_degradar=lambda texto: c.aviso(texto, 1))


def _canon(cfg: Config, c: Consola):
    if not cfg.db_canon:
        raise repo.ErrorBD("Falta DATALAKE_DSN en .env (cadena de conexión del data lake).")
    conn = repo.conectar(cfg.db_canon, "data lake")
    repo.verificar_tablas(conn, "data lake", list(cfg.paquetes.values()))
    return conn


def _sincronizar_espejos(cfg: Config, c: Consola, canon, destinos: list[str], id_ejec: str | None,
                         reparar: bool = False) -> bool:
    if not destinos:
        c.tenue("Réplicas: no hay réplicas configuradas (REPLICAS).")
        return True
    c.titulo("Sincronización de réplicas" + (" con reparación (compara todas las columnas)" if reparar else ""))
    paquetes = list(cfg.paquetes.values())
    todo_ok = True
    for nombre in destinos:
        t0 = time.perf_counter()
        r = esp.sincronizar(canon, nombre, cfg.espejos[nombre], paquetes, reparar=reparar,
                            vigente=nombre in cfg.vigentes)
        c.evento({"ejecucion": id_ejec, "evento": "REPLICA", "destino": nombre, "tipo": cfg.tipo_replica(nombre),
                  "ok": r.ok, "cargas": r.cargas,
                  "filas": r.filas, "sobrantes": r.sobrantes, "reparadas": r.reparadas,
                  "retiradas": r.retiradas, "error": r.error})
        if r.ok:
            det = ", ".join(f"{t.split('.')[-1]} +{r.cargas[t]} cargas/{r.filas[t]} filas" for t in r.cargas)
            c.ok(f"{nombre} ({cfg.tipo_replica(nombre)}): {det} en {time.perf_counter() - t0:.1f}s", 1)
            for t, n in r.reparadas.items():
                if n:
                    c.info(f"{nombre}: {t} · {n} carga(s) distintas al data lake se volvieron a copiar", 2)
            for t, n in r.retiradas.items():
                if n:
                    c.info(f"{nombre}: {t} · {n} carga(s) sin nada vigente se retiraron (su historia sigue en el data lake)", 2)
            for t, n in r.sobrantes.items():
                if n:
                    c.aviso(f"{nombre}: {t} tiene {n} carga(s) que el data lake no tiene. Revisar manualmente.", 2)
        else:
            todo_ok = False
            c.error(f"{nombre}: no se pudo sincronizar: {r.error}", 1)
            c.info("Qué pasó:   la réplica quedó como estaba (la copia es atómica, no hay datos a medias).", 2)
            c.info(f"Qué hacer:  corregir la conexión/tablas y ejecutar: consumo replicar --destino {nombre}", 2)
    return todo_ok


# --------------------------------------------------------------------------- comandos

def cmd_paquetes(cfg: Config, c: Consola, a) -> int:
    c.titulo("Paquetes configurados (paquetes.toml)")
    for p in sorted(cfg.paquetes.values(), key=lambda x: x.codigo):
        destino = f"→ {p.tabla} ({len(p.columnas)} columnas)" if p.tabla else "→ sin tabla"
        c.info(f"{p.codigo}  {p.nombre}  parámetros: {', '.join(p.parametros)}  {destino}", 1)
        for k in p.cascada:
            origen = f"parámetro {k.desde_parametro}" if k.desde_parametro else f"campo {k.desde_campo}"
            c.tenue(f"↳ cascada → {k.paquete} ({k.parametro} ← {origen})", 2)
    return OK


def cmd_ddl(cfg: Config, c: Consola, a) -> int:
    try:
        sys.stdout.write(ddl(list(cfg.paquetes.values()), a.esquema))
    except ValueError as e:
        raise ErrorConfig(str(e)) from e
    return OK


def cmd_diccionario(cfg: Config, c: Consola, a) -> int:
    paqs = list(cfg.paquetes.values())
    cats = diccionario.cargar_catalogos(RAIZ / "catalogos.toml", paqs)
    sys.stdout.write(diccionario.html(paqs, cats) if a.html else diccionario.markdown(paqs, cats))
    return OK


def cmd_probar(cfg: Config, c: Consola, a) -> int:
    """Consulta sin BD: muestra estructura y datos, y guarda el XML en muestras/."""
    paq = cfg.paquete(a.paquete)
    params = _parametros(paq, a.valores, a.param)
    c.titulo(f"Prueba {paq.codigo} {paq.nombre} ({', '.join(f'{k}={v}' for k, v in params.items())}) — sin BD")
    t = _transporte(cfg, c)
    try:
        resp = consultar(t, paq.codigo, params)  # una sola consulta; igual pasa por el ritmo seguro
    except ErrorConsulta as e:
        que, accion = explicar(e)
        c.error(f"ERROR {e.tipo} {e.fault_code or ''}: {e.mensaje}", 1)
        c.info(f"Qué pasó:   {que}", 2)
        c.info(f"Qué hacer:  {accion}", 2)
        ruta = c.guardar_xml_error(str(paq.codigo), e.xml)
        if ruta:
            c.tenue(f"Respuesta cruda: {ruta}", 2)
        return CON_ERRORES

    cfg.dir_muestras.mkdir(parents=True, exist_ok=True)
    sufijo = "__".join(f"{k}={v}" for k, v in sorted(params.items()))
    ruta = cfg.dir_muestras / f"{paq.codigo}__{sufijo}__{datetime.now():%Y%m%d_%H%M%S}.xml"
    ruta.write_bytes(resp.xml)
    c.ok(f"HTTP {resp.http_status} en {resp.duracion_ms / 1000:.1f}s · {len(resp.filas)} filas · "
         f"{len(resp.xml):,} bytes · guardado en {ruta}", 1)

    c.info("Estructura del XML (ruta → apariciones):", 1)
    for r, n in estructura_xml(resp.xml):
        c.tenue(f"{n:>6}  {r}", 2)
    for ent in resp.entidades:
        filas = [f for f in resp.filas if f.entidad == ent]
        campos: list[str] = []
        for f in filas:
            campos += [k for k in f.datos if k not in campos]
        c.info(f"Entidad '{ent}': {len(filas)} filas, {len(campos)} campos", 1)
        for campo in campos:
            vals = [f.datos.get(campo) for f in filas]
            vacios = sum(1 for v in vals if v in (None, ""))
            distintos = len({v for v in vals if v not in (None, "")})
            ejemplo = next((v for v in vals if v not in (None, "")), "")
            c.tenue(f"{campo:<35} vacíos {vacios:>4}/{len(vals):<4} distintos {distintos:>4}  ej: {ejemplo[:60]}", 2)
        for f in filas[: a.filas]:
            c.tenue(json.dumps(f.datos, ensure_ascii=False), 2)
    return OK


def _fecha(texto: str) -> datetime:
    try:
        return datetime.strptime(texto, "%Y-%m-%d")
    except ValueError:
        raise argparse.ArgumentTypeError(f"fecha inválida '{texto}' (formato AAAA-MM-DD)") from None


def _mostrar_resumen(c: Consola, ruta, r: dict) -> None:
    c.titulo(f"Acumulado en {ruta}")
    if ruta.exists():
        csv = ruta.with_suffix(".csv")
        regs = expl.leer(ruta)
        for archivo, exportar, texto in (
                (csv, expl.exportar_csv, "Tabla para Excel (una fila por código)"),
                (expl.ruta_eventos(ruta), expl.exportar_eventos_csv, "Solo eventos encontrados, todos sus campos")):
            try:
                n = exportar(regs, archivo)
                c.tenue(f"{texto}: {archivo} ({n} filas)", 1)
            except PermissionError:
                c.aviso(f"No se pudo actualizar {archivo.name}: ciérralo en Excel y vuelve a ejecutar con --resumen.", 1)
    c.info(f"{r['codigos']} códigos distintos en {r['consultas']} consultas · "
           + " · ".join(f"{k.lower()}: {v}" for k, v in sorted(r["conteo"].items())), 1)
    if r["comparables"]:
        c.tenue(f"Código con forma de fecha: la fecha de ocurrencia coincide en {r['coinciden']} de "
                f"{r['comparables']} evento(s) hallados por fecha.", 1)

    for a in r["por_anio"]:
        rango = f" (del {a['minimo']:04d} al {a['maximo']:04d})" if a["probados"] else ""
        tasa = f" · {len(a['eventos']) / a['probados'] * 100:.1f} % de lo probado" if a["probados"] else ""
        c.info(f"{a['anio']}: {a['probados']} números probados{rango} · eventos: {len(a['eventos'])}{tasa}"
               + (f" · {a['pendientes']} con error, se reintentan" if a["pendientes"] else ""), 1)
        if a["tramos_completos"]:
            c.tenue("tramos completos: " + ", ".join(f"{x:04d}–{y:04d}" for x, y in a["tramos_completos"]), 2)
        for e in a["eventos"]:
            ritmo = ""
            if "dias" in e:
                ritmo = f"  +{e['dias']} d" if e["dias"] >= 0 else f"  {e['dias']} d ⚠ fecha anterior"
                if e.get("por_dia"):
                    ritmo += f", {e['por_dia']} códigos/día"
            c.ok(f"{e['codigo']}  {e['fecha'] or 's/f'}  id {e['id'] or ''}{ritmo}  · {e['tipo'] or ''} · {e['lugar']} · "
                 f"núcleos {e['nucleos'] or ''} · {(e['descripcion'] or '')[:60]}", 2)
        if a["pares"]:
            c.tenue(f"orden: el número crece con la fecha en {a['en_orden']} de {a['pares']} pares de eventos", 2)

    otros = [e for e in r["encontrados"] if not expl.numero(e["codigo"])]
    if not r["encontrados"]:
        c.tenue("Ningún evento encontrado todavía.", 1)
        return
    if not otros:
        return
    c.info(f"Eventos con códigos de otro formato ({len(otros)}):", 1)
    for e in otros:
        d = e.get("datos", {})
        lugar = " / ".join(x for x in (d.get("provincia"), d.get("canton")) if x)
        c.ok(f"{e['codigo']:<14} id {d.get('idEvento', ''):<5} {(d.get('fechaOcurrencia') or '')[:10]}  "
             f"{d.get('tipoEvento', '')} · {d.get('estadoEvento', '')} · {lugar} · núcleos {d.get('totalNucleos', '')} · "
             f"{(d.get('descripcion') or '')[:70]}", 2)


def cmd_explorar(cfg: Config, c: Consola, a) -> int:
    """Prueba códigos candidatos de un paquete (sin BD) y acumula las respuestas en logs/exploracion_<paq>.jsonl."""
    paq = cfg.paquete(a.paquete)
    if len(paq.parametros) != 1:
        raise ErrorConfig(f"explorar solo sirve para paquetes de un parámetro; {paq.codigo} tiene "
                          f"{len(paq.parametros)} ({', '.join(paq.parametros)}).")
    parametro = paq.parametros[0]
    ruta = expl.ruta_archivo(cfg.dir_logs, paq.codigo)
    if a.eventos:
        destino = expl.ruta_eventos(ruta)
        try:
            n = expl.exportar_eventos_csv(expl.leer(ruta), destino)
        except PermissionError:
            raise ErrorConfig(f"No se pudo escribir {destino}: ciérralo en Excel y vuelve a ejecutar.") from None
        c.ok(f"{n} evento(s) encontrados en todas las pruebas → {destino}", 0)
        c.tenue("Una fila por evento con todos los campos de la fuente (separador ';', abre directo en Excel). "
                "El 8145 no trae datos personales.", 1)
        return OK
    if a.resumen:
        _mostrar_resumen(c, ruta, expl.resumen(expl.leer(ruta)))
        return OK

    candidatos = [expl.Candidato(x.strip()) for x in a.codigos or [] if x.strip()]
    if a.serie:
        patron, inicio, fin = a.serie
        try:
            candidatos += expl.candidatos_por_serie(patron, int(inicio), int(fin), a.paso)
        except ValueError as e:
            raise ErrorConfig(str(e)) from e
    hoy = datetime.now().date()
    if a.anio or a.desde or a.hasta:
        if a.anio:
            desde, hasta = expl.rango_anio(a.anio, hoy)
            desde = max(desde, a.desde.date()) if a.desde else desde
            hasta = min(hasta, a.hasta.date()) if a.hasta else hasta
        else:
            if not (a.desde and a.hasta):
                raise ErrorConfig("Indicar --desde y --hasta juntos (o --anio).")
            desde, hasta = a.desde.date(), min(a.hasta.date(), hoy)
        try:
            candidatos += expl.candidatos_por_fechas(desde, hasta, a.formato)
        except ValueError as e:
            raise ErrorConfig(str(e)) from e
    if not candidatos:
        raise ErrorConfig("No hay códigos que probar: usar --anio, --desde/--hasta, --serie o --codigos.\n"
                          f"Ejemplo: consumo explorar {paq.codigo} --desde 2026-01-01 --hasta 2026-01-31")
    if a.max < 1:
        raise ErrorConfig("--max debe ser 1 o más.")

    pendientes = [x for x in candidatos if x.codigo not in expl.ya_resueltos(expl.leer(ruta))]
    c.titulo(f"Exploración {paq.codigo} {paq.nombre} · {len(candidatos)} candidato(s) · sin BD")
    c.info(f"Ya resueltos en {ruta.name}: {len(candidatos) - len(pendientes)} · por consultar: {len(pendientes)} · "
           f"tope de esta ejecución: {a.max}", 1)
    if a.desde or a.anio:
        c.tenue(f"Formato de código desde fecha: {a.formato}  (ej. {datetime(2023, 3, 18).strftime(a.formato)})", 1)
    if not pendientes:
        c.ok("Nada nuevo que consultar.", 1)
        _mostrar_resumen(c, ruta, expl.resumen(expl.leer(ruta)))
        return OK
    t = _transporte(cfg, c)

    def al_resultado(reg: dict) -> None:
        cod, res, ms = reg["codigo"], reg["resultado"], reg.get("duracion_ms") or 0
        if res == expl.EXISTE:
            d = reg["datos"]
            c.ok(f"{cod}  EXISTE  {(d.get('fechaOcurrencia') or '')[:10]} · {d.get('tipoEvento', '')} · "
                 f"{(d.get('descripcion') or '')[:60]}", 1)
        elif res == expl.NO_EXISTE:
            c.tenue(f"{cod}  no existe  ({ms / 1000:.1f}s)", 1)
        elif res == expl.SIN_FILAS:
            c.aviso(f"{cod}  respondió sin filas", 1)
        else:
            c.error(f"{cod}  {res}: {reg.get('error_tipo')} {reg.get('fault_code') or ''} {reg.get('mensaje', '')[:120]}", 1)

    t0 = time.perf_counter()
    try:
        r = expl.explorar(t, paq.codigo, parametro, candidatos, ruta, maximo=a.max,
                          errores_seguidos=a.errores_seguidos, al_resultado=al_resultado,
                          al_error_xml=lambda cod, xml: c.guardar_xml_error(f"{paq.codigo}_{cod}", xml))
    except KeyboardInterrupt:
        c.aviso("Interrumpido. Lo consultado ya quedó anotado; al relanzar se continúa donde quedó.")
        return FALLIDA
    dur = time.perf_counter() - t0
    c.titulo(f"Fin de la exploración: {r.consultados} consulta(s) en {dur:.0f}s")
    c.info(" · ".join(f"{k.lower()}: {v}" for k, v in sorted(r.por_resultado.items())) or "sin consultas", 1)
    if r.parada:
        c.error(f"FRENO: {r.parada}", 1)
        c.info("Qué hacer: revisar el mensaje; si es una caída de la fuente, relanzar más tarde (continúa donde quedó).", 2)
    if r.pendientes:
        c.aviso(f"Quedan {r.pendientes} código(s) sin consultar: relanzar el mismo comando para seguir.", 1)
    _mostrar_resumen(c, ruta, expl.resumen(expl.leer(ruta)))
    return FALLIDA if r.parada and r.por_resultado.get(expl.PARADA) else (CON_ERRORES if r.parada else OK)


def _omitir_fallidos(cfg: Config, sin_cascada: bool, incluir_fallidos: bool) -> dict:
    if sin_cascada or incluir_fallidos:
        return {}
    return fallidos.persistentes(cfg.dir_logs, cfg.omitir_fallidos_ejecuciones, cfg.omitir_fallidos_dias)


def _aviso_omitir(cfg: Config, c: Consola, omitir: dict) -> None:
    if omitir:
        c.tenue(f"{len(omitir)} consulta(s) fallaron con fault 13/14 en sus últimas {cfg.omitir_fallidos_ejecuciones} "
                f"ejecuciones: se omiten en las cascadas hasta {cfg.omitir_fallidos_dias} días después de su último intento "
                "(--incluir-fallidos para consultarlas igual).", 0)


def _correr(cfg: Config, c: Consola, t, canon, paq: Paquete, params: dict[str, str], *, sin_cascada: bool,
            limite_cascada: int | None, omitir: dict | None, mostrar_omitir: bool = True,
            errores_seguidos: int = 0, extra: dict | None = None, saltar: dict | None = None,
            sin_respuesta: set | None = None) -> dict:
    """Una ejecución de `consultar` (sin réplicas ni cierre): consulta + cascada + reintento diferido.

    Devuelve lo necesario para el resumen. La usan `consultar` (una vez) y `lote` (una vez por valor)."""
    extra = extra or {}
    id_ejec = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    c.titulo(f"Ejecución {id_ejec} · consultar {paq.codigo} · {datetime.now():%Y-%m-%d %H:%M:%S}")
    c.evento({"ejecucion": id_ejec, "evento": "INICIO", "paquete": paq.codigo, "parametros": params,
              "cascada": not sin_cascada, "limite_cascada": limite_cascada, "version_app": __version__, **extra})
    t0 = time.perf_counter()
    previo = (getattr(t, "reintentos_hechos", 0), getattr(t, "espera_total", 0))
    if mostrar_omitir:
        _aviso_omitir(cfg, c, omitir)
    p = Proceso(cfg, c, t, canon, id_ejec, cascada=not sin_cascada, limite_cascada=limite_cascada,
                freno_errores=cfg.ritmo.freno_errores, omitir=omitir, saltar=saltar,
                sin_respuesta=fallidos.sin_respuesta(cfg.dir_logs) if sin_respuesta is None else sin_respuesta)
    p.errores_seguidos = errores_seguidos   # en un lote, los errores de servicio seguidos cruzan de un valor al otro
    frenado = freno_tipo = None
    try:
        p.ejecutar(paq, params)
        p.reintentar_pendientes(cfg.ritmo.espera_diferida_seg, rondas=cfg.ritmo.rondas_reintento)
    except FrenoEmergencia as e:
        frenado, freno_tipo = str(e), e.tipo
        c.titulo("FRENO DE EMERGENCIA")
        c.error(frenado, 1)
    k = p.cont
    estado = ("DETENIDA" if frenado else
              "NO_EXISTE" if k.errores == 0 and k.no_existe and not k.exitosas else
              "OK" if k.errores == 0 else ("CON_ERRORES" if k.exitosas else "FALLIDA"))
    return {"id": id_ejec, "p": p, "estado": estado, "frenado": frenado, "freno_tipo": freno_tipo, "t0": t0,
            "previo": previo, "extra": extra}


def _resumir(c: Consola, t, r: dict, espejos_ok: bool | None) -> dict:
    """Imprime el resumen de una ejecución y escribe su evento FIN en logs/procesos_*.jsonl.

    espejos_ok=None: las réplicas no se sincronizan en esta ejecución (en un lote se sincronizan por tandas)."""
    p, k, id_ejec, estado, frenado = r["p"], r["p"].cont, r["id"], r["estado"], r["frenado"]
    dur = time.perf_counter() - r["t0"]
    c.titulo(f"Resumen {id_ejec}: {estado} en {dur:.0f}s")
    total = p.n   # llamadas reales a DINARDAP, incluidos los reintentos diferidos
    rd = f" (incl. {p.reintentos_diferidos} reintento(s) diferido(s), {k.recuperadas} recuperada(s))" \
        if p.reintentos_diferidos else ""
    c.info(f"consultas: {total}{rd} · con cambios: {k.nuevas} · sin cambios: {k.sin_cambios} · "
           f"sin filas: {k.sin_filas} · " + (f"no existe: {k.no_existe} · " if k.no_existe else "") +
           f"errores: {k.errores} · filas insertadas: {k.filas}", 1)
    if p.omitidas:
        c.aviso(f"omitidas por fallo persistente: {len(p.omitidas)} (no se consultaron; sus datos guardados, si los hay, "
                "siguen vigentes; detalle en logs/procesos_*.jsonl)", 1)
    if p.saltadas:
        c.info(f"no repetidas (ya respondidas hace poco): {p.saltadas}", 1)
    ritmo = {}
    activo = dur - p.espera_diferida_s   # el ritmo se mide sin la espera del reintento diferido
    if k.latencias_ms and activo > 0:
        lat = sorted(k.latencias_ms)
        ritmo = {"consultas_min": round(total / activo * 60, 1), "lat_media_ms": round(sum(lat) / len(lat)),
                 "lat_p95_ms": lat[min(len(lat) - 1, int(len(lat) * 0.95))], "lat_max_ms": lat[-1],
                 "reintentos": getattr(t, "reintentos_hechos", 0) - r["previo"][0],
                 "espera_s": round(getattr(t, "espera_total", 0) - r["previo"][1], 1)}
        c.info(f"ritmo: {ritmo['consultas_min']} consultas/min · latencia media {ritmo['lat_media_ms']} ms · "
               f"p95 {ritmo['lat_p95_ms']} ms · máx {ritmo['lat_max_ms']} ms · reintentos {ritmo['reintentos']} · "
               f"en pausas {ritmo['espera_s']}s", 1)
    if k.errores_detalle:
        c.error(f"Consultas con error ({len(k.errores_detalle)}):", 1)
        for d in k.errores_detalle:
            c.info(d, 2)
    if espejos_ok is False:
        c.aviso("Alguna réplica no se sincronizó (ver arriba).", 1)
    c.tenue(f"Log: {c.archivo_log}", 1)
    fin = {"ejecucion": id_ejec, "evento": "FIN", "estado": estado, "duracion_s": round(dur, 1),
           "nuevas": k.nuevas, "sin_cambios": k.sin_cambios, "sin_filas": k.sin_filas,
           "no_existe": k.no_existe, "errores": k.errores,
           "recuperadas": k.recuperadas, "consultas": total, "reintentos_diferidos": p.reintentos_diferidos,
           "espera_diferida_s": p.espera_diferida_s, "filas": k.filas,
           "replicas_ok": espejos_ok, "errores_detalle": k.errores_detalle, "freno": frenado,
           "omitidas": p.omitidas, "saltadas": p.saltadas, **ritmo, **r["extra"]}
    c.evento(fin)
    return fin


def cmd_consultar(cfg: Config, c: Consola, a) -> int:
    paq = cfg.paquete(a.paquete)
    params = _parametros(paq, a.valores, a.param)
    t = _transporte(cfg, c)
    canon = _canon(cfg, c)
    repo.tomar_candado(canon)
    omitir = _omitir_fallidos(cfg, a.sin_cascada, a.incluir_fallidos)
    r = _correr(cfg, c, t, canon, paq, params, sin_cascada=a.sin_cascada, limite_cascada=a.limite_cascada,
                omitir=omitir)
    espejos_ok = True
    if not a.sin_replica:
        espejos_ok = _sincronizar_espejos(cfg, c, canon, list(cfg.espejos), r["id"])
    _resumir(c, t, r, espejos_ok)
    canon.close()
    estado = r["estado"]
    if estado in ("FALLIDA", "DETENIDA"):
        return FALLIDA
    return OK if (estado in ("OK", "NO_EXISTE") and espejos_ok) else CON_ERRORES


def _hora(texto: str) -> str:
    try:
        lt.hora_limite(texto, datetime.now().astimezone())
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e
    return texto


def _novedades(c: Consola, avance: Path, valores: list[str]) -> tuple[Path, int | str]:
    try:
        return lt.exportar_novedades(avance, valores)
    except PermissionError:
        ruta = lt.ruta_novedades(avance)
        c.aviso(f"No se pudo escribir {ruta.name} (¿abierto en Excel?): cerrarlo y relanzar; el avance no se pierde.", 1)
        return ruta, "?"


def cmd_lote(cfg: Config, c: Consola, a) -> int:
    """Carga muchos valores (uno por línea en un .txt/.csv) en un solo proceso, retomando donde quedó."""
    paq = cfg.paquete(a.paquete)
    if len(paq.parametros) != 1:
        raise ErrorConfig(f"`lote` trabaja con paquetes de un solo parámetro; {paq.codigo} recibe "
                          f"{', '.join(paq.parametros)}.")
    parametro = paq.parametros[0]
    archivo = Path(a.archivo)
    try:
        valores = lt.leer_valores(archivo)
    except FileNotFoundError as e:
        raise ErrorConfig(str(e)) from e
    if not valores:
        raise ErrorConfig(f"{archivo} no tiene valores (uno por línea; se ignoran vacías, # y encabezados).")
    if a.max_codigos is not None and a.max_codigos < 1:
        raise ErrorConfig("--max-codigos debe ser 1 o más.")
    avance = lt.ruta_avance(cfg.dir_logs, archivo,
                            lt.jornada(datetime.now()) if a.diario else None)
    por_hacer = lt.pendientes(valores, lt.leer_avance(avance), a.reintentar_errores)
    hasta = lt.hora_limite(a.hasta, datetime.now().astimezone()) if a.hasta else None
    id_lote = "lote-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]

    c.titulo(f"Lote {id_lote} · {paq.codigo} {paq.nombre} · {archivo.name}")
    c.info(f"valores en el archivo: {len(valores)} · ya terminados: {len(valores) - len(por_hacer)} · "
           f"por hacer: {len(por_hacer)}", 1)
    c.info(f"avance: {avance}", 1)
    limites = [f"máx {a.max_codigos} valores" if a.max_codigos else "",
               f"hasta las {hasta:%H:%M} ({hasta:%Y-%m-%d})" if hasta else "",
               "réplicas: no" if a.sin_replica else f"réplicas cada {a.sincronizar_cada} valores y al final"]
    c.info(" · ".join(x for x in limites if x), 1)
    if not por_hacer:
        c.ok("Nada pendiente en este archivo (usar --reintentar-errores para repasar los que tuvieron errores).", 1)
        ruta_nov, n_nov = _novedades(c, avance, valores)
        c.info(f"novedades: {n_nov} valor(es) → {ruta_nov}", 1)
        return OK

    t = _transporte(cfg, c)
    canon = _canon(cfg, c)
    repo.tomar_candado(canon)
    # El lote no omite los fallos persistentes: en cada corrida se vuelve a intentar todo lo que falló
    # (como --incluir-fallidos). La lista de fallidos queda como registro en logs/ y en novedades.
    omitir = None
    # Al relanzar no se repite lo que ya respondió hace poco (p. ej. el evento grande que quedó a medias).
    saltar = {} if a.sin_cascada else fallidos.respondidas_recientes(
        cfg.dir_logs, a.saltar_horas, incluir_faults=not a.reintentar_errores)
    if saltar:
        c.info(f"{len(saltar)} consulta(s) de cascada respondidas en las últimas {a.saltar_horas:g} h no se repiten "
               f"(--saltar-horas 0 para repetirlas).", 1)
    sin_resp = fallidos.sin_respuesta(cfg.dir_logs)   # una vez por lote: leer logs por valor sería lento
    if sin_resp:
        c.info(f"{len(sin_resp)} consulta(s) nunca respondieron y fallan desde hace 2+ días: si vuelven a fallar, "
               "no se reintentan en rondas (se intentan una vez por corrida).", 1)
    c.evento({"ejecucion": id_lote, "evento": "LOTE_INICIO", "paquete": paq.codigo, "archivo": str(archivo),
              "valores": len(valores), "por_hacer": len(por_hacer), "max_codigos": a.max_codigos,
              "hasta": hasta.isoformat() if hasta else None, "reintentar_errores": a.reintentar_errores,
              "version_app": __version__})
    estado_lote = {"canon": canon, "errores_seguidos": 0}

    def reconectar():
        try:
            estado_lote["canon"].close()
        except Exception:   # noqa: BLE001 - la conexión ya estaba rota
            pass
        c.aviso("Se perdió la conexión con el data lake: reconectando…", 1)
        try:
            nueva = _canon(cfg, c)
            repo.tomar_candado(nueva)
        except repo.ErrorBD as e:
            raise lt.DetenerLote(f"No se pudo reconectar al data lake: {e}") from e
        estado_lote["canon"] = nueva
        c.ok("Reconectado al data lake.", 1)

    def procesar(valor: str) -> dict:
        if estado_lote["canon"].closed or estado_lote["canon"].broken:
            reconectar()
        r = _correr(cfg, c, t, estado_lote["canon"], paq, {parametro: valor}, sin_cascada=a.sin_cascada,
                    limite_cascada=a.limite_cascada, omitir=omitir, mostrar_omitir=False,
                    errores_seguidos=estado_lote["errores_seguidos"], extra={"lote": id_lote}, saltar=saltar,
                    sin_respuesta=sin_resp)
        fin = _resumir(c, t, r, espejos_ok=None)
        estado = r["estado"]
        # tras un freno, el lote desfoga y rehace el valor: el conteo de errores seguidos empieza de cero
        estado_lote["errores_seguidos"] = 0 if estado == "DETENIDA" else r["p"].errores_seguidos
        if any(d.endswith(": BD") for d in r["p"].cont.errores_detalle) and estado != "DETENIDA":
            estado = "BD"   # algo no se pudo guardar: queda pendiente y se rehace al relanzar
        servicio = sum(1 for d in fin["errores_detalle"]
                       if d.rsplit(": ", 1)[-1].split(" ")[0] in TIPOS_DE_SERVICIO)
        return {"estado": estado, "ejecucion": r["id"], "consultas": fin["consultas"], "nuevas": fin["nuevas"],
                "sin_cambios": fin["sin_cambios"], "sin_filas": fin["sin_filas"], "no_existe": fin["no_existe"],
                "errores": fin["errores"],
                "errores_servicio": servicio, "filas": fin["filas"], "errores_detalle": fin["errores_detalle"],
                "duracion_s": fin["duracion_s"], "freno": fin["freno"], "freno_tipo": r["freno_tipo"],
                "lote": id_lote}

    replicas = {"ok": True}

    def sincronizar():
        """Nunca detiene el lote: si falla, se avisa y la próxima tanda (o `consumo replicar`) completa la diferencia."""
        if a.sin_replica:
            return
        try:
            canon_actual = estado_lote["canon"]
            if canon_actual.closed or canon_actual.broken:
                reconectar()
            if not _sincronizar_espejos(cfg, c, estado_lote["canon"], list(cfg.espejos), id_lote):
                replicas["ok"] = False
        except (lt.DetenerLote, repo.ErrorBD, OSError) as e:
            replicas["ok"] = False
            c.error(f"Réplicas: no se pudieron sincronizar ahora ({e}). Se reintenta en la próxima tanda; "
                    "al final, si sigue fallando: consumo replicar.", 1)

    total_archivo = len(valores)
    hechos_antes = total_archivo - len(por_hacer)

    def al_avanzar(i: int, n: int, r: dict, faltan_s: float) -> None:
        marca = {"OK": "✔", "NO_EXISTE": "∅", "CON_ERRORES": "⚠", "FALLIDA": "✖", "DETENIDA": "✖",
                 "BD": "✖"}.get(r["estado"], "·")
        fin_aprox = datetime.now() + timedelta(seconds=faltan_s)
        c.titulo(f"{lt.barra(hechos_antes + i, total_archivo)} · {marca} {r['valor']} {r['estado']} · "
                 f"{r['consultas']} consultas · {r['duracion_s']:.0f}s · faltan ~{lt.duracion(faltan_s)} "
                 f"(fin ~{fin_aprox:%d/%m %H:%M})")

    def al_pausar(motivo: str, espera: float, n: int, maximo: int) -> None:
        reanuda = datetime.now() + timedelta(seconds=espera)
        c.titulo(f"Pausa de desfogue {n}/{maximo}: {lt.duracion(espera)} (sigue ~{reanuda:%H:%M:%S})")
        c.aviso(f"{motivo.strip()}", 1)
        c.info("DINARDAP parece caído o saturado: se espera y se sigue solo (Ctrl+C para parar; relanzar retoma).", 1)
        c.evento({"ejecucion": id_lote, "evento": "LOTE_PAUSA", "pausa": n, "espera_s": espera, "motivo": motivo})

    t0 = time.perf_counter()
    res = lt.ejecutar_lote(
        por_hacer, procesar, al_registrar=lambda reg: lt.registrar(avance, reg), al_sincronizar=sincronizar,
        al_avanzar=al_avanzar, al_pausar=al_pausar, total=total_archivo, max_valores=a.max_codigos, hasta=hasta,
        sincronizar_cada=a.sincronizar_cada, pausa_freno=cfg.ritmo.pausa_freno_seg)
    dur = time.perf_counter() - t0
    ruta_nov, n_nov = _novedades(c, avance, valores)
    quedan = len(lt.pendientes(valores, lt.leer_avance(avance)))

    c.titulo(f"Fin del lote {id_lote}: {res.motivo} · {res.procesados} valor(es) en {lt.duracion(dur)}")
    c.info(" · ".join(f"{k.lower()}: {v}" for k, v in sorted(res.por_estado.items())) or "ningún valor procesado", 1)
    c.info(f"consultas: {res.consultas} · filas insertadas: {res.filas}", 1)
    if res.pausas:
        c.aviso(f"pausas de desfogue por DINARDAP caído/saturado: {res.pausas} ({lt.duracion(res.pausa_s)})", 1)
    if res.detalle:
        (c.error if res.detenido else c.aviso)(res.detalle, 1)
    if res.con_problemas:
        c.aviso(f"{len(res.con_problemas)} valor(es) con errores en este lote: "
                f"{', '.join(res.con_problemas[:20])}{' …' if len(res.con_problemas) > 20 else ''}", 1)
    c.info(f"novedades (errores, fallidos, sin filas): {n_nov} valor(es) → {ruta_nov}", 1)
    if quedan:
        c.aviso(f"Quedan {quedan} valor(es) por hacer: relanzar el mismo comando para seguir donde quedó.", 1)
    else:
        c.ok("Todos los valores del archivo están terminados.", 1)
    if not replicas["ok"]:
        c.aviso("Alguna réplica no se sincronizó: ejecutar consumo replicar y luego consumo verificar.", 1)
    c.tenue(f"Log: {c.archivo_log}", 1)
    c.evento({"ejecucion": id_lote, "evento": "LOTE_FIN", "motivo": res.motivo, "detalle": res.detalle,
              "procesados": res.procesados, "por_estado": res.por_estado, "consultas": res.consultas,
              "filas": res.filas, "duracion_s": round(dur, 1), "quedan": quedan, "replicas_ok": replicas["ok"],
              "pausas": res.pausas, "pausa_s": res.pausa_s,
              "con_problemas": res.con_problemas})
    try:
        estado_lote["canon"].close()
    except Exception:   # noqa: BLE001
        pass
    if res.detenido or res.motivo == "INTERRUMPIDO":
        return FALLIDA
    return OK if (not res.con_problemas and replicas["ok"]) else CON_ERRORES


def cmd_espejo(cfg: Config, c: Consola, a) -> int:
    destinos = [a.destino] if a.destino else list(cfg.espejos)
    for d in destinos:
        if d not in cfg.espejos:
            raise ErrorConfig(f"La réplica '{d}' no está en REPLICAS ({', '.join(cfg.espejos) or 'vacío'}).")
    canon = _canon(cfg, c)
    repo.tomar_candado(canon)
    ok = _sincronizar_espejos(cfg, c, canon, destinos, None, reparar=a.reparar)
    canon.close()
    return OK if ok else CON_ERRORES


def cmd_verificar(cfg: Config, c: Consola, a) -> int:
    paquetes = list(cfg.paquetes.values())
    canon = _canon(cfg, c)
    # cada réplica se compara con lo que le toca del data lake: todo el histórico o solo lo vigente
    tipos = sorted({cfg.tipo_replica(n) for n in cfg.espejos} or {COMPLETA})
    refs = {t: esp.huella(canon, paquetes, t == VIGENTE) for t in tipos}
    completo_refs = {t: {p.tabla: esp.huella_cargas(canon, p, t == VIGENTE) for p in paquetes if p.tabla}
                     for t in tipos} if a.completo else {}
    c.titulo("Verificación de consistencia data lake ↔ réplicas")
    for tipo, ref in refs.items():
        for t, (filas, cargas, _) in ref.items():
            c.info(f"data lake {t}: {filas} filas{' vigentes' if tipo == VIGENTE else ''} · {cargas} cargas", 1)
    todo_ok = True
    for nombre, dsn in cfg.espejos.items():
        tipo = cfg.tipo_replica(nombre)
        ref, completo_ref = refs[tipo], completo_refs.get(tipo, {})
        try:
            conn = repo.conectar(dsn, nombre)
            esq = repo.verificar_tablas(conn, nombre, paquetes)
            c.tenue(f"{nombre}: esquema {esq} · tipo {tipo}", 1)
            h = esp.huella(conn, paquetes)
            conn.close()
        except repo.ErrorBD as e:
            todo_ok = False
            c.error(f"{nombre}: {e}", 1)
            continue
        dif = [t for t in ref if ref[t] != h.get(t)]
        columnas_distintas = {}
        if a.completo and not dif:   # mismas cargas: comparar todas las columnas de cada una
            try:
                conn = repo.conectar(dsn, nombre)
                for p in paquetes:
                    if p.tabla:
                        hc, he = completo_ref[p.tabla], esp.huella_cargas(conn, p)
                        n = sum(1 for k in hc.keys() | he.keys() if hc.get(k) != he.get(k))
                        if n:
                            columnas_distintas[p.tabla] = n
                conn.close()
            except repo.ErrorBD as e:
                todo_ok = False
                c.error(f"{nombre}: {e}", 1)
                continue
        if not dif and not columnas_distintas:
            c.ok(f"{nombre}: idéntica " + ("a lo vigente del data lake" if tipo == VIGENTE else "al data lake") + (" (todas las columnas)" if a.completo else ""), 1)
        elif not dif:
            todo_ok = False
            c.error(f"{nombre}: mismas cargas pero con columnas distintas: "
                    + ", ".join(f"{t} {n} carga(s)" for t, n in columnas_distintas.items()), 1)
            c.info(f"Qué hacer: consumo replicar --destino {nombre} --reparar", 2)
        else:
            todo_ok = False
            c.error(f"{nombre}: difiere en {', '.join(dif)}", 1)
            for t in dif:
                c.tenue(f"{t}: data lake={ref[t][:2]} réplica={h[t][:2]}", 2)
            c.info(f"Qué hacer: consumo replicar --destino {nombre}", 2)
    canon.close()
    return OK if todo_ok else CON_ERRORES


def cmd_conexiones(cfg: Config, c: Consola, a) -> int:
    """Prueba de conexión al data lake y a cada réplica del .env. Solo lectura: no escribe ni consulta DINARDAP."""
    import time
    paquetes = list(cfg.paquetes.values())
    bases = [("data lake", cfg.db_canon)] + [(f"réplica {n} ({cfg.tipo_replica(n)})", d) for n, d in cfg.espejos.items()]
    c.titulo("Prueba de conexión a las bases del .env (solo lectura)")
    if not cfg.db_canon:
        c.error("DATALAKE_DSN: no está definida en .env.", 1)
        c.info("Qué hacer: DATALAKE_DSN=postgresql://usuario:clave@host:5432/basedatos", 2)
        bases = bases[1:]
    if not cfg.espejos:
        c.tenue("REPLICAS: vacía (no hay réplicas configuradas).", 1)
    fallas = 0 if cfg.db_canon else 1
    for nombre, dsn in bases:
        c.info(f"{nombre} → {repo.destino_visible(dsn)}", 1)
        t0 = time.monotonic()
        try:
            conn = repo.conectar(dsn, nombre)
        except repo.ErrorBD as e:
            fallas += 1
            c.error(str(e), 2)
            c.info("Qué hacer: revisar host, puerto, base, usuario y clave en la cadena; que el servidor acepte "
                   "conexiones desde esta máquina (pg_hba.conf, firewall).", 3)
            continue
        c.ok(f"Conectado en {(time.monotonic() - t0) * 1000:.0f} ms", 2)
        try:
            for ch in repo.diagnosticar(conn, paquetes, replica=nombre != "data lake"):
                if ch.ok:
                    c.ok(ch.texto, 2)
                else:
                    fallas += 1
                    c.error(ch.texto, 2)
                    c.info(f"Qué hacer: {ch.que_hacer}", 3)
        finally:
            conn.close()
    if fallas:
        c.aviso(f"{fallas} problema(s) encontrado(s).", 1)
        return CON_ERRORES
    c.ok("Todas las bases listas.", 1)
    return OK


def _barrido_bd(cfg: Config, c: Consola, a, prioridad: list[str]) -> int:
    """Barrido desde el data lake (fuente de verdad): qué falta de cada evento de la lista. Solo lectura.
    Los logs, si existen, solo sirven para no repetir respuestas definitivas (no existe, sin datos, falla de
    la fuente); sin logs, lo que falta se vuelve a consultar: nunca se pierde información."""
    tablas = {p: cfg.paquetes[p].tabla for p in br.PAQUETES}
    canon = _canon(cfg, c)
    try:
        estado = br.leer_bd(canon, tablas, list(dict.fromkeys(prioridad)))
    finally:
        canon.close()
    consultas = br.leer_consultas(cfg.dir_logs) if Path(cfg.dir_logs).exists() else {}
    plan = br.planificar_bd(estado, list(dict.fromkeys(prioridad)), consultas, a.incluir_fuente)
    ev = plan.eventos

    c.titulo(f"Barrido desde el data lake · {len(ev)} evento(s) de {a.prioridad} · solo lectura")
    c.tenue(f"Logs para clasificar lo que falta: {len(consultas)} consultas registradas en esta máquina"
            + ("" if consultas else " (sin logs: todo lo que falta se vuelve a consultar)"), 1)
    m45 = Counter(e.motivo_cabecera for e in ev if not e.cabecera)
    m44 = Counter(e.motivo_nucleos for e in ev if not e.nucleos)
    m43 = sum((e.motivo_miembros for e in ev), Counter())

    def detalle(m: Counter) -> str:
        nombres = {"FALTA": "por consultar", "FUENTE": "falla de la fuente", "NO_EXISTE": "no existe",
                   "SIN_FILAS": "la fuente no tiene datos"}
        return " (" + " · ".join(f"{nombres[k]} {n}" for k, n in m.most_common()) + ")" if m else ""
    c.info(f"8145 cabecera: {sum(e.cabecera for e in ev)} cargadas · {sum(m45.values())} faltan{detalle(m45)}", 1)
    c.info(f"8144 núcleos: {sum(e.nucleos for e in ev)} núcleos vigentes en {sum(1 for e in ev if e.nucleos)} "
           f"evento(s) · {sum(m44.values())} evento(s) sin núcleos{detalle(m44)}", 1)
    c.info(f"8143 miembros: {sum(len(e.sin_miembros) for e in ev)} núcleo(s) sin miembros cargados{detalle(m43)}", 1)
    sit = Counter(e.situacion for e in ev)
    c.info("Eventos: " + " · ".join(f"{k.lower().replace('_', ' ')} {v}" for k, v in sit.most_common()), 1)

    marca = datetime.now().strftime("%Y%m%d-%H%M")
    rutas = br.escribir_bd(plan, Path(cfg.dir_logs) / "barrido", marca)
    total = sum(len(v) for v in plan.listas.values())
    c.titulo(f"Plan: {total} consulta(s)"
             + ("" if a.incluir_fuente else " (sin fallas conocidas de la fuente; --incluir-fuente las suma)"))
    if not total:
        c.ok("Nada que consultar: el data lake tiene todo lo que la fuente entrega para esta lista.", 1)
    pasos = [(8145, "--paquete 8145 --sin-cascada", "cabeceras que faltan"),
             (8144, f"--paquete 8144 --saltar-horas {a.saltar_horas:g}", "eventos sin núcleos (su cascada trae los miembros)"),
             (8143, "--paquete 8143", "núcleos sin miembros")]
    n = 0
    for paq, opciones, nota in pasos:
        if plan.listas[paq]:
            n += 1
            c.info(f"{n}) {paq}: {len(plan.listas[paq])} · {nota}", 1)
            c.info(f"consumo lote {rutas[str(paq)]} {opciones}", 2)
    c.info(f"Detalle por evento (Excel): {rutas['eventos']}", 1)
    c.tenue("Solo lectura: no consultó DINARDAP ni modificó la BD. Tras correr los lotes, repetir este barrido.", 1)
    c.evento({"evento": "BARRIDO_BD", "eventos": len(ev), "situaciones": dict(sit),
              "a_repetir": {str(p): len(v) for p, v in plan.listas.items()}, "incluir_fuente": a.incluir_fuente})
    return OK if not total else CON_ERRORES


def cmd_barrido(cfg: Config, c: Consola, a) -> int:
    """Con --prioridad: desde el data lake (ver _barrido_bd). Sin ella, o con --solo-logs: solo lee logs/."""
    if a.prioridad and not a.solo_logs:
        try:
            prioridad = br.leer_prioridad(Path(a.prioridad))
        except FileNotFoundError as e:
            raise ErrorConfig(str(e)) from e
        if not cfg.db_canon:
            raise ErrorConfig("El barrido con --prioridad lee el data lake: falta DATALAKE_DSN en el .env "
                              "(o usar --solo-logs).")
        return _barrido_bd(cfg, c, a, prioridad)
    desde =datetime.fromisoformat(a.desde).astimezone() if a.desde else None
    consultas = br.leer_consultas(cfg.dir_logs, desde)
    if not consultas:
        raise ErrorConfig(f"No hay consultas registradas en {cfg.dir_logs}/procesos_*.jsonl"
                          + (f" desde {a.desde}" if a.desde else "") + ".")
    prioridad = None
    if a.prioridad:
        try:
            prioridad = br.leer_prioridad(Path(a.prioridad))
        except FileNotFoundError as e:
            raise ErrorConfig(str(e)) from e
    eventos = br.agrupar(consultas)
    lotes = br.estado_lotes(cfg.dir_logs)
    # con --prioridad el plan es solo esa lista (decisión del usuario, 21-12-2026); --con-resto suma el resto
    plan = br.planificar(eventos, prioridad, a.incluir_fuente, solo_prioridad=bool(prioridad) and not a.con_resto)

    c.titulo(f"Barrido de errores · {len(consultas)} consultas distintas en logs · {len(eventos)} evento(s)")
    por_paq: dict = {}
    for k in consultas.values():
        por_paq.setdefault(k.paquete, Counter())[k.categoria] += 1
    c.info("Última respuesta de cada consulta (lo recuperado después cuenta como OK):", 1)
    for paq in sorted(por_paq, key=str):
        n = por_paq[paq]
        c.info(f"{paq}: " + " · ".join(f"{k.lower()} {n[k]}" for k in br.CATEGORIAS if n[k]), 2)
    recuperadas = sum(1 for k in consultas.values() if k.errores and k.categoria == "OK")
    c.tenue(f"{recuperadas} consulta(s) fallaron alguna vez y ya se recuperaron.", 2)

    sit = Counter(e.situacion() for e in eventos.values())
    c.info("Eventos: " + " · ".join(f"{k.lower().replace('_', ' ')} {v}" for k, v in sorted(sit.items())), 1)
    if br.EVENTO_DESCONOCIDO in eventos:
        c.tenue(f"'{br.EVENTO_DESCONOCIDO}': consultas sin evento conocido (p. ej. 8143 pedidos sueltos que nunca "
                "salieron de una cascada).", 2)
    if prioridad:
        en = [v for v in prioridad if v in eventos]
        sit = Counter(eventos[v].situacion() for v in en)
        c.info(f"Lista de prioridad: {len(prioridad)} evento(s) · completos {sit['COMPLETO']} · "
               f"por barrer {sit['POR_BARRER']} · solo falla de la fuente {sit['SOLO_FALLA_DE_FUENTE']} · "
               f"no existe {sit['NO_EXISTE']} · nunca consultados {len(plan.sin_consultar)}", 1)
    a_medias = [v for v, r in lotes.items() if r.get("estado") in lt.PENDIENTES]
    if a_medias:
        c.aviso(f"{len(a_medias)} valor(es) quedaron a medias en algún lote (DETENIDA/BD): relanzar ese lote "
                "los retoma; no hace falta barrerlos.", 1)

    marca = datetime.now().strftime("%Y%m%d-%H%M")
    rutas = br.escribir(plan, eventos, lotes, Path(cfg.dir_logs) / "barrido", marca, prioridad)
    total = sum(len(v) for v in plan.listas.values())
    c.titulo(f"Plan de barrido: {total} consulta(s) a repetir"
             + (" (incluye fallas de la fuente)" if a.incluir_fuente else " (sin fallas de la fuente: fault 13/14 y sin respuesta 2+ días; --incluir-fuente las suma)"))
    if not total:
        c.ok("Nada que barrer: todo lo consultado está capturado o falla por la fuente.", 1)
    pasos = {8145: "--paquete 8145 --sin-cascada",
             8144: f"--paquete 8144 --saltar-horas {a.saltar_horas:g}"
                   + (" --reintentar-errores" if a.incluir_fuente else ""),
             8143: "--paquete 8143"}
    nota = {8145: "solo la cabecera del evento (sus núcleos ya se pidieron aparte)",
            8144: "núcleos del evento y su cascada; no repite miembros ya respondidos en ese plazo",
            8143: "miembros de núcleos sueltos"}
    paso = 0
    for paq in br.PAQUETES:
        valores = plan.listas[paq]
        if not valores:
            continue
        paso += 1
        mot = Counter(plan.motivo[(paq, v)] for v in valores)
        c.info(f"{paso}) {paq}: {len(valores)} · " + ", ".join(f"{k.lower()} {n}" for k, n in mot.most_common())
               + f" — {nota[paq]}", 1)
        c.info(f"consumo lote {rutas[str(paq)]} {pasos[paq]}", 2)
    if plan.sin_consultar:
        c.info(f"Prioridad nunca consultada: {len(plan.sin_consultar)} evento(s) → "
               f"consumo lote {rutas['sin_consultar']}", 1)
    c.info(f"Detalle por evento (Excel): {rutas['eventos']}", 1)
    c.tenue("Este comando solo leyó logs/: no consultó DINARDAP ni tocó la BD. Tras correr los lotes, volver a "
            "ejecutar `consumo barrido` para ver lo que quedó.", 1)
    c.evento({"evento": "BARRIDO", "consultas": len(consultas), "eventos": len(eventos), "situaciones": dict(sit),
              "a_repetir": {str(p): len(v) for p, v in plan.listas.items()}, "incluir_fuente": a.incluir_fuente,
              "prioridad": len(prioridad or []), "archivos": {k: str(v) for k, v in rutas.items()}})
    return OK if not total else CON_ERRORES


def cmd_coherencia(cfg: Config, c: Consola, a) -> int:
    """SOLO LECTURA: columnas tipadas vs mapeo actual de raw_data; con --sql escribe la corrección."""
    from consumo import coherencia as coh
    paquetes = [p for p in cfg.paquetes.values() if p.tabla]
    if a.base in (None, "datalake"):
        conn, nombre = _canon(cfg, c), "data lake"
    else:
        if a.base not in cfg.espejos:
            raise ErrorConfig(f"--base: '{a.base}' no está en REPLICAS ({', '.join(cfg.espejos) or 'vacío'}).")
        conn, nombre = repo.conectar(cfg.espejos[a.base], a.base), f"réplica {a.base}"
        repo.verificar_tablas(conn, a.base, paquetes)
    c.titulo(f"Coherencia de columnas con raw_data · {nombre} · "
             + ("todas las filas" if a.todas else "filas con columnas NULL (--todas para revisar todo)"))
    revisiones = []
    try:
        for p in paquetes:
            r = coh.revisar(conn, p, a.todas)
            revisiones.append(r)
            if not r.diferencias:
                c.ok(f"{r.tabla}: {r.filas_revisadas} fila(s) revisadas, coherentes", 1)
                continue
            c.aviso(f"{r.tabla}: {len(r.diferencias)} valor(es) distintos al mapeo actual "
                    f"({r.filas_revisadas} fila(s) revisadas)", 1)
            for (col, antes, despues), n in r.formas.most_common(15):
                c.info(f"{col}: {antes} → {despues} · {n}", 2)
    finally:
        conn.close()
    total = sum(len(r.diferencias) for r in revisiones)
    if total and a.sql:
        ruta = Path(a.sql)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(coh.sql_correccion(paquetes, revisiones, f"{datetime.now():%Y-%m-%d %H:%M}"),
                        encoding="utf-8")
        c.info(f"SQL de corrección: {ruta} (revisarlo y ejecutarlo con psql SOLO en el data lake; "
               "luego `consumo replicar --reparar` y `consumo verificar --completo`)", 1)
    elif total:
        c.info("Para generar la corrección: consumo coherencia --sql logs/coherencia.sql", 1)
    c.tenue("Solo lectura: no se modificó nada.", 1)
    return OK if not total else CON_ERRORES


def cmd_calidad(cfg: Config, c: Consola, a) -> int:
    """SOLO LECTURA: indicadores de calidad (coherencia, integridad, volumen, cargas por día) de cada base.
    Escribe logs/calidad/calidad_<base>_<fecha>.md con solo conteos (apto para compartir como evidencia)."""
    from consumo import calidad as cal
    from consumo.proceso import relaciones
    paquetes = [p for p in cfg.paquetes.values() if p.tabla]
    if a.base == "todas":
        bases = ["datalake", *cfg.espejos]
    elif a.base in (None, "datalake"):
        bases = ["datalake"]
    elif a.base in cfg.espejos:
        bases = [a.base]
    else:
        raise ErrorConfig(f"--base: '{a.base}' no está en REPLICAS ({', '.join(cfg.espejos) or 'vacío'}).")
    problemas = 0
    for b in bases:
        if b == "datalake":
            conn, nombre = _canon(cfg, c), "data lake"
        else:
            conn, nombre = repo.conectar(cfg.espejos[b], b), f"réplica {b} ({cfg.tipo_replica(b)})"
            repo.verificar_tablas(conn, b, paquetes)
        c.titulo(f"Calidad · {nombre} · solo lectura")
        try:
            tablas = [cal.medir(conn, p, a.dias, relaciones(cfg.paquetes, p)[1], b in cfg.vigentes)
                      for p in paquetes]
        finally:
            conn.close()
        for t in tablas:
            marca = c.ok if not (t.diferencias or t.integridad) else c.aviso
            marca(f"{t.tabla}: coherencia {t.diferencias} diferencia(s) · integridad {t.integridad} problema(s) · "
                  f"{t.filas:,} filas ({t.vigentes:,} vigentes) en {t.claves:,} claves", 1)
            if t.ambiguas:
                c.tenue(f"{t.ambiguas} fila(s) con valores que no convierten: quedan NULL con el original en "
                        "raw_data (no es error)", 2)
            for d, filas, cargas, nuevas, sin in t.por_dia[-a.mostrar:]:
                c.tenue(f"{d}: {filas:,} filas · {cargas:,} consultas con novedades · {nuevas:,} versiones nuevas · "
                        f"{sin:,} sin convertir", 2)
            problemas += t.diferencias + t.integridad
        carpeta = Path(cfg.dir_logs) / "calidad"
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"calidad_{b}_{datetime.now():%Y%m%d_%H%M}.md"
        ruta.write_text(cal.informe(nombre, f"{datetime.now():%Y-%m-%d %H:%M}", a.dias, tablas), encoding="utf-8")
        c.info(f"Informe (solo conteos, se puede compartir): {ruta}", 1)
    if problemas:
        c.aviso("Hay diferencias de coherencia o de integridad: ver `consumo coherencia` y `consumo verificar`.", 0)
    return OK if not problemas else CON_ERRORES


def cmd_estado(cfg: Config, c: Consola, a) -> int:
    canon = _canon(cfg, c)
    c.titulo("Estado de las tablas en el data lake")
    for p, filas, claves, vigentes, ultima in repo.resumen_tablas(canon, list(cfg.paquetes.values())):
        cuando = f"última carga {ultima:%Y-%m-%d %H:%M}" if ultima else "vacía"
        c.info(f"{p.tabla:<30} {filas:>8} filas · {vigentes:>8} vigentes · {claves:>6} claves · {cuando}", 1)
    canon.close()
    return OK


# --------------------------------------------------------------------------- main

def construir_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="consumo", description="Consumo DINARDAP interoperador v2 → PostgreSQL")
    ap.add_argument("--version", action="version", version=f"consumo {__version__}")
    sub = ap.add_subparsers(dest="comando", required=True)

    sub.add_parser("paquetes", help="lista los paquetes configurados y sus tablas")
    s = sub.add_parser("ddl", help="imprime el DDL (tablas + comentarios) generado desde paquetes.toml")
    s.add_argument("--esquema", help="esquema destino; sin indicar, el de la sesión (normalmente public)")
    s = sub.add_parser("diccionario", help="imprime el diccionario de datos (Markdown, o HTML con --html)")
    s.add_argument("--html", action="store_true")

    for nombre, ayuda in (("probar", "consulta SIN BD: estructura, campos y muestra guardada en muestras/"),
                          ("consultar", "consulta, guarda versionado, cascada y sincroniza réplicas")):
        s = sub.add_parser(nombre, help=ayuda)
        s.add_argument("paquete", type=int, help="código de paquete (ej. 8144)")
        s.add_argument("valores", nargs="*", help="valores de los parámetros en el orden de paquetes.toml")
        s.add_argument("--param", action="append", metavar="NOMBRE=VALOR", help="parámetro explícito (repetible)")
        if nombre == "probar":
            s.add_argument("--filas", type=int, default=3, help="filas de ejemplo a imprimir (def. 3)")
        else:
            s.add_argument("--sin-cascada", action="store_true", help="no consultar paquetes dependientes")
            s.add_argument("--limite-cascada", type=int, help="máximo de consultas hijas por paso de cascada")
            s.add_argument("--sin-replica", action="store_true", help="no sincronizar réplicas al terminar")
            s.add_argument("--incluir-fallidos", action="store_true",
                           help="consultar también lo que falla siempre (fault 13/14); por defecto se omite unos días")

    s = sub.add_parser("explorar", help="SIN BD: prueba códigos candidatos (fechas o lista) y acumula las "
                                        "respuestas en logs/exploracion_<paquete>.jsonl")
    s.add_argument("paquete", type=int, help="código de paquete de un solo parámetro (ej. 8145)")
    s.add_argument("--anio", type=int, help="todas las fechas del año, sin pasar de hoy")
    s.add_argument("--desde", type=_fecha, help="primera fecha AAAA-MM-DD")
    s.add_argument("--hasta", type=_fecha, help="última fecha AAAA-MM-DD (no pasa de hoy)")
    s.add_argument("--formato", default=expl.FORMATO_DEFECTO,
                   help="cómo se arma el código desde la fecha (strftime; def. %%Y-%%d%%m → 2023-1803)")
    s.add_argument("--codigos", nargs="+", metavar="CODIGO", help="códigos exactos a probar")
    s.add_argument("--serie", nargs=3, metavar=("PATRON", "INICIO", "FIN"),
                   help="códigos correlativos, ej. --serie 2026-{:04d} 1 200 → 2026-0001 … 2026-0200")
    s.add_argument("--paso", type=int, default=1,
                   help="con --serie: probar 1 de cada N números (muestreo para ubicar tramos; def. 1 = todos)")
    s.add_argument("--max", type=int, default=expl.MAX_DEFECTO,
                   help=f"máximo de consultas en esta ejecución (def. {expl.MAX_DEFECTO}); relanzar continúa")
    s.add_argument("--errores-seguidos", type=int, default=expl.ERRORES_SEGUIDOS_DEFECTO,
                   help=f"fallas reales seguidas que detienen (def. {expl.ERRORES_SEGUIDOS_DEFECTO}); 'no existe' no cuenta")
    s.add_argument("--resumen", action="store_true", help="solo mostrar lo acumulado, sin consultar")
    s.add_argument("--eventos", action="store_true",
                   help="sin consultar: genera logs/exploracion_<paq>_eventos.csv con solo los eventos encontrados "
                        "y todos sus campos")

    s = sub.add_parser("lote", help="carga muchos valores de un archivo (uno por línea) en un solo proceso; "
                                    "relanzar retoma donde quedó")
    s.add_argument("archivo", help="archivo .txt o .csv con un valor por línea (primera columna)")
    s.add_argument("--paquete", type=int, default=8145, help="paquete de entrada (def. 8145, evento)")
    s.add_argument("--max-codigos", type=int, help="máximo de valores en esta ejecución")
    s.add_argument("--hasta", type=_hora, metavar="HH:MM", help="no empezar valores nuevos después de esta hora")
    s.add_argument("--diario", action="store_true",
                   help="avance por jornada (06:00 a 05:59): cada día recorre la lista completa de nuevo para "
                        "actualizarla; relanzar en la misma jornada retoma")
    s.add_argument("--reintentar-errores", action="store_true",
                   help="volver a pasar por los valores que terminaron con errores o fallidos")
    s.add_argument("--sincronizar-cada", type=int, default=lt.SINCRONIZAR_CADA,
                   help=f"valores entre sincronizaciones de réplicas (def. {lt.SINCRONIZAR_CADA}; además al final)")
    s.add_argument("--sin-cascada", action="store_true", help="no consultar paquetes dependientes")
    s.add_argument("--limite-cascada", type=int, help="máximo de consultas hijas por paso de cascada")
    s.add_argument("--sin-replica", action="store_true", help="no sincronizar réplicas")
    s.add_argument("--incluir-fallidos", action="store_true",
                   help="sin efecto: el lote siempre vuelve a intentar lo que falló (se acepta por compatibilidad)")
    s.add_argument("--saltar-horas", type=float, default=lt.SALTAR_HORAS,
                   help=f"no repetir consultas de cascada respondidas en las últimas N horas (def. {lt.SALTAR_HORAS:g};"
                        " 0 = repetir todo). Con --reintentar-errores, los fault 13/14 sí se repiten")

    s = sub.add_parser("replicar", help="sincroniza réplicas manualmente (reintento; también repara huecos)")
    s.add_argument("--destino", help="solo esta réplica (por defecto todas)")
    s.add_argument("--reparar", action="store_true",
                   help="además vuelve a copiar las cargas que la réplica tiene con alguna columna distinta "
                        "(p. ej. tras aplicar en el data lake una corrección de `consumo coherencia`)")

    sub.add_parser("conexiones", help="prueba la conexión, tablas y permisos del data lake y cada réplica (.env)")
    s = sub.add_parser("verificar", help="compara data lake vs réplicas")
    s.add_argument("--completo", action="store_true",
                   help="compara además todas las columnas de cada carga (más lento)")
    sub.add_parser("estado", help="filas, vigentes y claves por tabla")
    s = sub.add_parser("calidad", help="SOLO LECTURA: indicadores de calidad (coherencia, integridad, volumen, "
                                       "cargas por día); escribe un informe con solo conteos en logs/calidad/")
    s.add_argument("--base", help="'datalake' (def.), el nombre de una réplica o 'todas'")
    s.add_argument("--dias", type=int, default=30, help="días de historial de cargas en el informe (def. 30)")
    s.add_argument("--mostrar", type=int, default=7, help="días que se muestran en consola (def. 7)")
    s = sub.add_parser("coherencia", help="SOLO LECTURA: columnas tipadas vs raw_data según paquetes.toml; "
                                          "con --sql escribe el SQL de corrección (no lo ejecuta)")
    s.add_argument("--base", help="'datalake' (def.) o el nombre de una réplica de REPLICAS")
    s.add_argument("--todas", action="store_true", help="revisar todas las filas (más lento)")
    s.add_argument("--sql", metavar="ARCHIVO", help="escribir aquí el SQL de corrección")
    s = sub.add_parser("barrido", help="qué falta por evento y listas mínimas para `lote`: con --prioridad lee el "
                                       "data lake (solo lectura); sin ella, solo logs/. No consulta DINARDAP")
    s.add_argument("--prioridad", metavar="ARCHIVO",
                   help="códigos de evento (uno por línea): revisa en el DATA LAKE qué falta de cada uno "
                        "(solo lectura); los logs solo clasifican lo que falta")
    s.add_argument("--solo-logs", action="store_true",
                   help="con --prioridad, usar solo logs/ como antes (sin leer la BD)")
    s.add_argument("--con-resto", action="store_true",
                   help="con --prioridad, sumar después los demás eventos de los logs")
    s.add_argument("--incluir-fuente", action="store_true",
                   help="sumar también las fallas de la fuente: fault 13/14, otros faults y lo que nunca "
                        "respondió en 2+ días (suelen repetirse)")
    s.add_argument("--desde", metavar="AAAA-MM-DD", help="solo considerar respuestas desde esta fecha")
    s.add_argument("--saltar-horas", type=float, default=720,
                   help="plazo sugerido para no repetir miembros ya respondidos al barrer el 8144 (def. 720 = 30 días)")
    return ap


COMANDOS = {"paquetes": cmd_paquetes, "ddl": cmd_ddl, "diccionario": cmd_diccionario,"probar": cmd_probar, "explorar": cmd_explorar, "consultar": cmd_consultar, "lote": cmd_lote,
            "replicar": cmd_espejo, "conexiones": cmd_conexiones, "verificar": cmd_verificar, "estado": cmd_estado,
            "barrido": cmd_barrido, "coherencia": cmd_coherencia, "calidad": cmd_calidad}


def main(argv: list[str] | None = None) -> int:
    a = construir_parser().parse_args(argv)
    try:
        cfg = cargar_config()
    except ErrorConfig as e:
        print(f"✖ Configuración inválida: {e}")
        return FALLIDA
    c = Consola(cfg.dir_logs)
    c.log.info("comando: %s", vars(a))
    try:
        return COMANDOS[a.comando](cfg, c, a)
    except (ErrorConfig, repo.ErrorBD, ErrorConsulta) as e:
        c.error(str(e))
        return FALLIDA
    except KeyboardInterrupt:
        c.aviso("Interrumpido por el usuario. Las cargas ya confirmadas quedan guardadas; la que estaba en curso no.")
        return FALLIDA
