"""Análisis AGREGADO de logs/ para rediseñar el lote: dónde se va el tiempo, qué responde la fuente, qué se
recupera y qué consultas se repiten sin necesidad. Solo lee archivos; no consulta DINARDAP ni la BD.

La salida NO contiene códigos de evento, ids de núcleo ni datos de personas: solo conteos, tiempos y textos de
error con los números enmascarados (#). Se puede compartir.

    python scripts/analizar_logs.py                 # usa logs/ y escribe logs/analisis_logs.md
    python scripts/analizar_logs.py D:\\otra\\logs
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))
from consumo.barrido import categoria  # noqa: E402


def mascara(texto: str, largo: int = 110) -> str:
    t = re.sub(r"\d+", "#", str(texto or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:largo]


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f} %" if b else "—"


def cuantil(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * q))] if xs else 0


def hm(seg: float) -> str:
    seg = int(seg)
    return f"{seg // 3600} h {seg % 3600 // 60:02d} min" if seg >= 3600 else f"{seg // 60} min {seg % 60:02d} s"


def tabla(enc: list[str], filas) -> list[str]:
    out = ["| " + " | ".join(enc) + " |", "|" + "---|" * len(enc)]
    out += ["| " + " | ".join(str(x) for x in f) + " |" for f in filas]
    return out


def main(dir_logs: Path) -> str:
    consultas: list[dict] = []
    fines: list[dict] = []
    pausas: list[dict] = []
    lotes_fin: list[dict] = []
    for archivo in sorted(dir_logs.glob("procesos_*.jsonl")):
        for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(linea)
                ev["_ts"] = datetime.fromisoformat(ev["ts"])
            except (ValueError, KeyError, TypeError):
                continue
            if ev.get("clave") and ev.get("resultado") and not ev.get("evento"):
                ev["_cat"] = categoria(ev)
                consultas.append(ev)
            elif ev.get("evento") == "FIN":
                fines.append(ev)
            elif ev.get("evento") == "LOTE_PAUSA":
                pausas.append(ev)
            elif ev.get("evento") == "LOTE_FIN":
                lotes_fin.append(ev)

    L = [f"# Análisis de logs ({datetime.now():%Y-%m-%d %H:%M})", ""]
    if not consultas:
        return "\n".join(L + [f"Sin consultas en {dir_logs}/procesos_*.jsonl"])
    t0, t1 = min(c["_ts"] for c in consultas), max(c["_ts"] for c in consultas)
    claves = {c["clave"] for c in consultas}
    L += [f"Periodo: {t0:%Y-%m-%d %H:%M} → {t1:%Y-%m-%d %H:%M} · consultas registradas: {len(consultas)} · "
          f"consultas distintas: {len(claves)} · ejecuciones: {len(fines)}", ""]

    # 1. qué responde la fuente
    L += ["## 1. Respuestas por paquete y categoría", ""]
    por = Counter((c.get("paquete") or c["clave"].split("|")[0], c["_cat"]) for c in consultas)
    paqs = sorted({p for p, _ in por}, key=str)
    cats = ["OK", "NO_EXISTE", "MOMENTANEO", "SERVICIO", "FUENTE", "OTRO", "BD"]
    L += tabla(["paquete", "total", *cats],
               [[p, sum(por[(p, k)] for k in cats), *(por[(p, k)] for k in cats)] for p in paqs])
    res = Counter((c.get("paquete"), c["resultado"]) for c in consultas if c["resultado"] != "ERROR")
    L += ["", "Respuestas sin error: " + " · ".join(f"{p} {r}: {n}" for (p, r), n in sorted(res.items(), key=str)), ""]

    L += ["## 2. Errores: tipo, código y mensaje (números enmascarados)", ""]
    err = Counter((c.get("paquete"), c["_cat"], c.get("error_tipo"), c.get("fault_code"), c.get("http_status"),
                   mascara(c.get("error"))) for c in consultas if c["resultado"] == "ERROR")
    L += tabla(["paquete", "categoría", "tipo", "fault", "http", "mensaje", "veces"],
               [[*k[:5], k[5].replace("|", "/"), n] for k, n in err.most_common(40)])
    L.append("")

    # 3. recuperación: ¿cuánto tarda y cuántos intentos?
    L += ["## 3. Recuperación de errores (por consulta distinta)", ""]
    historia: dict[str, list[dict]] = defaultdict(list)
    for c in sorted(consultas, key=lambda c: c["_ts"]):
        historia[c["clave"]].append(c)
    rec = defaultdict(lambda: {"n": 0, "recuperadas": 0, "seg": [], "intentos": []})
    for hs in historia.values():
        primero = next((h for h in hs if h["resultado"] == "ERROR"), None)
        if primero is None:
            continue
        r = rec[primero["_cat"]]
        r["n"] += 1
        i = hs.index(primero)
        ok = next((h for h in hs[i + 1:] if h["_cat"] == "OK"), None)
        if ok:
            r["recuperadas"] += 1
            r["seg"].append((ok["_ts"] - primero["_ts"]).total_seconds())
            r["intentos"].append(hs[i + 1:].index(ok) + 1)
    L += tabla(["primer error", "consultas", "se recuperaron", "%", "tiempo hasta OK p50", "p90",
                "reintentos hasta OK p50", "p90"],
               [[k, v["n"], v["recuperadas"], pct(v["recuperadas"], v["n"]),
                 hm(cuantil(v["seg"], .5)) if v["seg"] else "—", hm(cuantil(v["seg"], .9)) if v["seg"] else "—",
                 cuantil(v["intentos"], .5) if v["intentos"] else "—",
                 cuantil(v["intentos"], .9) if v["intentos"] else "—"]
                for k, v in sorted(rec.items())])
    ultima = Counter(hs[-1]["_cat"] for hs in historia.values())
    L += ["", "Estado final de cada consulta distinta: " + " · ".join(f"{k} {n}" for k, n in ultima.most_common()), ""]

    # 4. repeticiones: consultas que no aportaban
    L += ["## 4. Consultas repetidas (lo que se podría ahorrar)", ""]
    veces = Counter(len(hs) for hs in historia.values())
    L.append("Veces que se consultó la misma clave: " + " · ".join(f"{k}×: {n}" for k, n in sorted(veces.items())))
    rep = Counter()
    for hs in historia.values():
        for prev, h in zip(hs, hs[1:]):
            if prev["_cat"] == "OK" and h["resultado"] in ("SIN_CAMBIOS", "SIN_FILAS"):
                rep["repetida tras OK y salió igual (sin cambios / sin filas)"] += 1
            elif prev["_cat"] == "OK" and h["resultado"] == "NUEVA_VERSION":
                rep["repetida tras OK y trajo cambios (NUEVA_VERSION)"] += 1
            elif prev["_cat"] == "NO_EXISTE":
                rep["repetida tras NO_EXISTE"] += 1
            elif prev["_cat"] == "FUENTE":
                rep[f"repetida tras fault 13/14 → {h['_cat']}"] += 1
    L += [f"- {k}: {n} ({pct(n, len(consultas))} de todas las consultas)" for k, n in rep.most_common()] + [""]

    # 5. tiempo
    L += ["## 5. Dónde se va el tiempo", ""]
    dur = sum(f.get("duracion_s") or 0 for f in fines)
    n_cons = sum(f.get("consultas") or 0 for f in fines)
    dif = sum(f.get("espera_diferida_s") or 0 for f in fines)
    esp = sum(f.get("espera_s") or 0 for f in fines)
    pau = sum(p.get("espera_s") or 0 for p in pausas)
    vel = [f["consultas_min"] for f in fines if f.get("consultas_min") and (f.get("consultas") or 0) >= 20]
    lat = [f["lat_media_ms"] for f in fines if f.get("lat_media_ms")]
    p95 = [f["lat_p95_ms"] for f in fines if f.get("lat_p95_ms")]
    L += [f"- Ejecuciones (valores): {len(fines)} · tiempo total {hm(dur)} · consultas {n_cons} · "
          f"promedio {n_cons / dur * 60:.1f} consultas/min" if dur else "- Sin eventos FIN",
          f"- Ritmo por ejecución (≥ 20 consultas): mediana {statistics.median(vel):.1f}/min · p10 "
          f"{cuantil(vel, .1):.1f} · p90 {cuantil(vel, .9):.1f}" if vel else "- Ritmo: sin datos",
          f"- Latencia media de DINARDAP: mediana {statistics.median(lat):.0f} ms · p95 típico "
          f"{statistics.median(p95):.0f} ms" if lat else "- Latencia: sin datos",
          f"- Esperas del ritmo (pausa entre consultas + tope por minuto + reintentos de red): {hm(esp)} "
          f"({pct(esp, dur)})",
          f"- Esperas del reintento diferido (60 s): {hm(dif)} ({pct(dif, dur)}) en "
          f"{sum(1 for f in fines if f.get('espera_diferida_s'))} ejecuciones",
          f"- Pausas de desfogue del lote: {len(pausas)} · {hm(pau)}",
          f"- Ejecuciones por estado: " + " · ".join(f"{k} {n}" for k, n in
                                                      Counter(f.get("estado") for f in fines).most_common())]
    por_hora = Counter(c["_ts"].strftime("%H") for c in consultas)
    err_hora = Counter(c["_ts"].strftime("%H") for c in consultas if c["_cat"] in ("SERVICIO", "MOMENTANEO"))
    f14_hora = Counter(c["_ts"].strftime("%H") for c in consultas if c["_cat"] == "FUENTE")
    L += ["", "Errores por hora del día (para elegir horario):", ""]
    L += tabla(["hora", "consultas", "momentáneo+servicio", "%", "fault 13/14", "%"],
               [[h, por_hora[h], err_hora[h], pct(err_hora[h], por_hora[h]), f14_hora[h],
                 pct(f14_hora[h], por_hora[h])] for h in sorted(por_hora)])
    tam = defaultdict(list)
    for c in consultas:
        if c.get("paquete") == 8143 and c.get("origen") and c["_cat"] == "OK":
            tam[c["origen"]].append(1)
    if tam:
        n = sorted(len(v) for v in tam.values())
        L += ["", f"Núcleos por evento (8143 bien respondidos por 8144 de origen): mediana {cuantil(n, .5)} · "
                  f"p90 {cuantil(n, .9)} · máx {n[-1]} · eventos {len(n)}"]
    if lotes_fin:
        L += ["", "Lotes terminados: " + " · ".join(f"{l.get('motivo')} ({l.get('procesados')} valores, "
                                                   f"{hm(l.get('duracion_s') or 0)})" for l in lotes_fin[-10:])]

    # 6. pistas para el rediseño
    L += ["", "## 6. Pistas para el rediseño", ""]
    ritmos = Counter()
    for log in sorted(dir_logs.glob("consumo_*.log")):
        for linea in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if "Ritmo seguro:" in linea:
                ritmos[linea.split("Ritmo seguro:", 1)[1].strip()[:200]] += 1
    L += ["Configuración de ritmo usada (consumo_*.log):"] + \
         [f"- {n}× {r}" for r, n in ritmos.most_common(5)] + ([""] if ritmos else ["- sin líneas", ""])

    rfc = Counter()
    for c in consultas:
        m = str(c.get("error") or "")
        if c["_cat"] == "FUENTE" and "title" in m:
            st = re.search(r'"status"\s*:\s*(\d+)', m)
            ti = re.search(r'"title"\s*:\s*"([^"]{0,60})', m)
            sec = re.search(r"rfc\d+#section-([\d.]+)", m.replace("\\/", "/"))
            rfc[(c.get("paquete"), st[1] if st else "?", ti[1] if ti else "?", sec[1] if sec else "?")] += 1
    if rfc:
        L += ["Fault 14 con error JSON de la fuente (status HTTP interno de la SNGR):", ""]
        L += tabla(["paquete", "status", "title", "sección RFC", "veces"], [[*k, n] for k, n in rfc.most_common(10)])
        L.append("")

    # ¿la tasa de fault 13/14 sube con la velocidad? (por ejecución, según su ritmo)
    tramos = [(0, 100), (100, 150), (150, 200), (200, 300), (300, 10 ** 6)]
    agg = {t: [0, 0, 0] for t in tramos}   # ejecuciones, consultas, fault 13/14
    for f in fines:
        v, n = f.get("consultas_min"), f.get("consultas") or 0
        if not v or n < 20:
            continue
        t = next(t for t in tramos if t[0] <= v < t[1])
        f14 = sum(1 for d in f.get("errores_detalle") or [] if re.search(r": FAULT 1[34]\b", d))
        agg[t][0] += 1
        agg[t][1] += n
        agg[t][2] += f14
    L += ["Fault 13/14 según la velocidad de la ejecución (¿la fuente falla más cuando vamos más rápido?):", ""]
    L += tabla(["consultas/min", "ejecuciones", "consultas", "fault 13/14 al cierre", "%"],
               [[f"{a}–{b if b < 10 ** 6 else '∞'}", *agg[(a, b)], pct(agg[(a, b)][2], agg[(a, b)][1])]
                for a, b in tramos if agg[(a, b)][0]])
    lat_f = [c["duracion_ms"] for c in consultas if c["_cat"] == "FUENTE" and c.get("duracion_ms")]
    lat_o = [c["duracion_ms"] for c in consultas if c["_cat"] == "OK" and c.get("duracion_ms")]
    if lat_f and lat_o:
        L += ["", f"Duración de la respuesta: OK p50 {cuantil(lat_o, .5)} ms / p90 {cuantil(lat_o, .9)} ms · "
                  f"fault 13/14 p50 {cuantil(lat_f, .5)} ms / p90 {cuantil(lat_f, .9)} ms"]

    # cambios reales al repetir: ¿cambian filas enteras o la fuente devuelve algo distinto cada vez?
    camb = Counter()
    for hs in historia.values():
        for prev, h in zip(hs, hs[1:]):
            if prev["_cat"] == "OK" and h["resultado"] == "NUEVA_VERSION" and isinstance(h.get("cambios"), dict):
                d = h["cambios"]
                tipo = ("todas las filas distintas" if not d.get("iguales") else
                        "solo agregó filas" if not d.get("eliminadas") else
                        "solo quitó filas" if not d.get("agregadas") else "cambió parte de las filas")
                camb[(h.get("paquete"), tipo)] += 1
    if camb:
        L += ["", "Nuevas versiones al repetir una consulta ya respondida:", ""]
        L += tabla(["paquete", "tipo de cambio", "veces"], [[*k, n] for k, n in camb.most_common()])
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    d = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "logs"
    texto = main(d)
    salida = d / "analisis_logs.md"
    salida.write_text(texto, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(texto)
    print(f"(guardado en {salida})")
