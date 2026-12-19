"""Línea de comandos `consumo`.

Códigos de salida: 0 = todo OK · 1 = terminó con errores parciales · 2 = no pudo ejecutarse.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from datetime import datetime

from consumo import __version__, diccionario, fallidos
from consumo import explorar as expl
from consumo import espejo as esp
from consumo import repositorio as repo
from consumo.config import RAIZ, Config, ErrorConfig, Paquete, cargar_config
from consumo.consola import Consola
from consumo.modelo import ddl
from consumo.proceso import FrenoEmergencia, Proceso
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
    c.tenue(f"Ritmo seguro: pausa {r.pausa_seg}s entre consultas · máx {r.max_por_minuto}/min · "
            f"{r.reintentos} reintento(s) solo ante red/saturación · freno tras {r.freno_errores} errores de servicio seguidos.")
    return TransporteProtegido(
        TransporteHttp(cfg.url, cfg.usuario, cfg.clave, cfg.timeout, cfg.ca_bundle), r,
        al_esperar=lambda motivo, seg: c.aviso(f"Esperando {seg:.0f}s ({motivo})…", 1))


def _canon(cfg: Config, c: Consola):
    if not cfg.db_canon:
        raise repo.ErrorBD("Falta DATALAKE_DSN en .env (cadena de conexión del data lake).")
    conn = repo.conectar(cfg.db_canon, "data lake")
    repo.verificar_tablas(conn, "data lake", list(cfg.paquetes.values()))
    return conn


def _sincronizar_espejos(cfg: Config, c: Consola, canon, destinos: list[str], id_ejec: str | None) -> bool:
    if not destinos:
        c.tenue("Réplicas: no hay réplicas configuradas (REPLICAS).")
        return True
    c.titulo("Sincronización de réplicas")
    paquetes = list(cfg.paquetes.values())
    todo_ok = True
    for nombre in destinos:
        t0 = time.perf_counter()
        r = esp.sincronizar(canon, nombre, cfg.espejos[nombre], paquetes)
        c.evento({"ejecucion": id_ejec, "evento": "REPLICA", "destino": nombre, "ok": r.ok, "cargas": r.cargas,
                  "filas": r.filas, "sobrantes": r.sobrantes, "error": r.error})
        if r.ok:
            det = ", ".join(f"{t.split('.')[-1]} +{r.cargas[t]} cargas/{r.filas[t]} filas" for t in r.cargas)
            c.ok(f"{nombre}: {det} en {time.perf_counter() - t0:.1f}s", 1)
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


def cmd_consultar(cfg: Config, c: Consola, a) -> int:
    paq = cfg.paquete(a.paquete)
    params = _parametros(paq, a.valores, a.param)
    t = _transporte(cfg, c)
    canon = _canon(cfg, c)
    repo.tomar_candado(canon)
    id_ejec = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    c.titulo(f"Ejecución {id_ejec} · consultar {paq.codigo} · {datetime.now():%Y-%m-%d %H:%M:%S}")
    c.evento({"ejecucion": id_ejec, "evento": "INICIO", "paquete": paq.codigo, "parametros": params,
              "cascada": not a.sin_cascada, "limite_cascada": a.limite_cascada, "version_app": __version__})

    t0 = time.perf_counter()
    omitir = {}
    if not a.sin_cascada and not a.incluir_fallidos:
        omitir = fallidos.persistentes(cfg.dir_logs, cfg.omitir_fallidos_ejecuciones, cfg.omitir_fallidos_dias)
        if omitir:
            c.tenue(f"{len(omitir)} consulta(s) fallaron con fault 13/14 en sus últimas {cfg.omitir_fallidos_ejecuciones} "
                    f"ejecuciones: se omiten en las cascadas hasta {cfg.omitir_fallidos_dias} días después de su último intento "
                    "(--incluir-fallidos para consultarlas igual).", 0)
    p = Proceso(cfg, c, t, canon, id_ejec, cascada=not a.sin_cascada, limite_cascada=a.limite_cascada,
                freno_errores=cfg.ritmo.freno_errores, omitir=omitir)
    frenado = None
    try:
        p.ejecutar(paq, params)
        p.reintentar_pendientes(cfg.ritmo.espera_diferida_seg)
    except FrenoEmergencia as e:
        frenado = str(e)
        c.titulo("FRENO DE EMERGENCIA")
        c.error(frenado, 1)
    k = p.cont
    estado = ("DETENIDA" if frenado else
              "OK" if k.errores == 0 else ("CON_ERRORES" if k.exitosas else "FALLIDA"))

    espejos_ok = True
    if not a.sin_replica:
        espejos_ok = _sincronizar_espejos(cfg, c, canon, list(cfg.espejos), id_ejec)

    dur = time.perf_counter() - t0
    c.titulo(f"Resumen {id_ejec}: {estado} en {dur:.0f}s")
    total = p.n   # llamadas reales a DINARDAP, incluidos los reintentos diferidos
    rd = f" (incl. {p.reintentos_diferidos} reintento(s) diferido(s), {k.recuperadas} recuperada(s))" \
        if p.reintentos_diferidos else ""
    c.info(f"consultas: {total}{rd} · nuevas versiones: {k.nuevas} · sin cambios: {k.sin_cambios} · "
           f"sin filas: {k.sin_filas} · "
           f"errores: {k.errores} · filas insertadas: {k.filas}", 1)
    if p.omitidas:
        c.aviso(f"omitidas por fallo persistente: {len(p.omitidas)} (no se consultaron; sus datos guardados, si los hay, "
                "siguen vigentes; detalle en logs/procesos_*.jsonl)", 1)
    ritmo = {}
    activo = dur - p.espera_diferida_s   # el ritmo se mide sin la espera del reintento diferido
    if k.latencias_ms and activo > 0:
        lat = sorted(k.latencias_ms)
        ritmo = {"consultas_min": round(total / activo * 60, 1), "lat_media_ms": round(sum(lat) / len(lat)),
                 "lat_p95_ms": lat[min(len(lat) - 1, int(len(lat) * 0.95))], "lat_max_ms": lat[-1],
                 "reintentos": getattr(t, "reintentos_hechos", 0), "espera_s": round(getattr(t, "espera_total", 0), 1)}
        c.info(f"ritmo: {ritmo['consultas_min']} consultas/min · latencia media {ritmo['lat_media_ms']} ms · "
               f"p95 {ritmo['lat_p95_ms']} ms · máx {ritmo['lat_max_ms']} ms · reintentos {ritmo['reintentos']} · "
               f"en pausas {ritmo['espera_s']}s", 1)
    if k.errores_detalle:
        c.error(f"Consultas con error ({len(k.errores_detalle)}):", 1)
        for d in k.errores_detalle:
            c.info(d, 2)
    if not espejos_ok:
        c.aviso("Alguna réplica no se sincronizó (ver arriba).", 1)
    c.tenue(f"Log: {c.archivo_log}", 1)
    c.evento({"ejecucion": id_ejec, "evento": "FIN", "estado": estado, "duracion_s": round(dur, 1),
              "nuevas": k.nuevas, "sin_cambios": k.sin_cambios, "sin_filas": k.sin_filas, "errores": k.errores,
              "recuperadas": k.recuperadas, "consultas": total, "reintentos_diferidos": p.reintentos_diferidos,
              "espera_diferida_s": p.espera_diferida_s, "filas": k.filas,
              "replicas_ok": espejos_ok, "errores_detalle": k.errores_detalle, "freno": frenado,
              "omitidas": p.omitidas, **ritmo})
    canon.close()
    if estado in ("FALLIDA", "DETENIDA"):
        return FALLIDA
    return OK if (estado == "OK" and espejos_ok) else CON_ERRORES


def cmd_espejo(cfg: Config, c: Consola, a) -> int:
    destinos = [a.destino] if a.destino else list(cfg.espejos)
    for d in destinos:
        if d not in cfg.espejos:
            raise ErrorConfig(f"La réplica '{d}' no está en REPLICAS ({', '.join(cfg.espejos) or 'vacío'}).")
    canon = _canon(cfg, c)
    repo.tomar_candado(canon)
    ok = _sincronizar_espejos(cfg, c, canon, destinos, None)
    canon.close()
    return OK if ok else CON_ERRORES


def cmd_verificar(cfg: Config, c: Consola, a) -> int:
    paquetes = list(cfg.paquetes.values())
    canon = _canon(cfg, c)
    ref = esp.huella(canon, paquetes)
    c.titulo("Verificación de consistencia data lake ↔ réplicas")
    for t, (filas, cargas, _) in ref.items():
        c.info(f"data lake {t}: {filas} filas · {cargas} cargas", 1)
    todo_ok = True
    for nombre, dsn in cfg.espejos.items():
        try:
            conn = repo.conectar(dsn, nombre)
            esq = repo.verificar_tablas(conn, nombre, paquetes)
            c.tenue(f"{nombre}: esquema {esq}", 1)
            h = esp.huella(conn, paquetes)
            conn.close()
        except repo.ErrorBD as e:
            todo_ok = False
            c.error(f"{nombre}: {e}", 1)
            continue
        dif = [t for t in ref if ref[t] != h.get(t)]
        if not dif:
            c.ok(f"{nombre}: idéntica al data lake", 1)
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
    bases = [("data lake", cfg.db_canon)] + [(f"réplica {n}", d) for n, d in cfg.espejos.items()]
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
            for ch in repo.diagnosticar(conn, paquetes):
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


def cmd_estado(cfg: Config, c: Consola, a) -> int:
    canon = _canon(cfg, c)
    c.titulo("Estado de las tablas en el data lake")
    for p, filas, claves, cargas, ultima in repo.resumen_tablas(canon, list(cfg.paquetes.values())):
        cuando = f"última carga {ultima:%Y-%m-%d %H:%M}" if ultima else "vacía"
        c.info(f"{p.tabla:<30} {filas:>8} filas · {claves:>6} claves · {cargas:>6} versiones · {cuando}", 1)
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

    s = sub.add_parser("replicar", help="sincroniza réplicas manualmente (reintento; también repara huecos)")
    s.add_argument("--destino", help="solo esta réplica (por defecto todas)")

    sub.add_parser("conexiones", help="prueba la conexión, tablas y permisos del data lake y cada réplica (.env)")
    sub.add_parser("verificar", help="compara data lake vs réplicas")
    sub.add_parser("estado", help="filas, claves y versiones por tabla")
    return ap


COMANDOS = {"paquetes": cmd_paquetes, "ddl": cmd_ddl, "diccionario": cmd_diccionario,"probar": cmd_probar, "explorar": cmd_explorar, "consultar": cmd_consultar,
            "replicar": cmd_espejo, "conexiones": cmd_conexiones, "verificar": cmd_verificar, "estado": cmd_estado}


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
