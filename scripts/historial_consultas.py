"""Historial en logs/ de las consultas de una lista (solo lectura: no consulta DINARDAP ni la BD).

Para decidir si un error que se repite es intermitente o persistente de la fuente: por cada valor de la lista
cuenta intentos, días y horas distintos, si alguna vez respondió bien, el `status` del error de la SNGR y si el
evento tiene núcleos cargados (cascada 8144 respondida).

    python scripts/historial_consultas.py logs/barrido/barrido_..._8145.txt --paquete 8145

Imprime solo conteos agregados y escribe el detalle en logs/historial_<lista>.csv (no compartirlo).
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EXITOSAS = {"NUEVA_VERSION", "SIN_CAMBIOS", "SIN_FILAS"}
PARAM = {"8145": "codigoEvento", "8144": "codigoEvento", "8143": "nucleoFamiliarId"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("lista")
    ap.add_argument("--paquete", required=True, choices=sorted(PARAM))
    ap.add_argument("--logs", default=str(RAIZ / "logs"))
    a = ap.parse_args()
    logs = Path(a.logs)
    valores = [v.strip() for v in Path(a.lista).read_text(encoding="utf-8-sig").splitlines()
               if v.strip() and not v.startswith("#")]
    claves = {f"{a.paquete}|{PARAM[a.paquete]}={v}": v for v in valores}

    h = defaultdict(lambda: {"intentos": 0, "ok": 0, "dias": set(), "horas": set(), "status": Counter(),
                             "ultimo": "", "primero": ""})
    con_nucleos = set()
    for f in sorted(logs.glob("procesos_*.jsonl")):
        with open(f, encoding="utf-8") as fh:
            for linea in fh:
                try:
                    ev = json.loads(linea)
                except ValueError:
                    continue
                c = ev.get("clave")
                if not c:
                    continue
                if a.paquete == "8145" and c.startswith("8144|") and ev.get("resultado") in EXITOSAS:
                    con_nucleos.add(c.split("=", 1)[1])
                if c not in claves:
                    continue
                r, ts = h[c], ev.get("ts", "")
                r["intentos"] += 1
                r["dias"].add(ts[:10])
                r["horas"].add(ts[11:13])
                r["primero"] = r["primero"] or ts
                r["ultimo"] = ts
                if ev.get("resultado") in EXITOSAS:
                    r["ok"] += 1
                else:
                    m = re.search(r'"status"\s*:\s*(\d+)', ev.get("error") or "")
                    r["status"][m.group(1) if m else (ev.get("fault_code") or ev.get("error_tipo") or "?")] += 1

    grupos = Counter()
    filas = []
    for c, v in claves.items():
        r = h.get(c)
        if not r:
            grupo = "sin registros en logs"
        elif r["ok"]:
            grupo = "alguna vez respondió bien (intermitente)"
        elif len(r["dias"]) >= 2:
            grupo = "nunca respondió, falla en 2+ días (persistente)"
        else:
            grupo = "nunca respondió, un solo día"
        grupos[grupo] += 1
        filas.append({"valor": v, "grupo": grupo, "intentos": r["intentos"] if r else 0, "ok": r["ok"] if r else 0,
                      "dias": len(r["dias"]) if r else 0, "horas_distintas": len(r["horas"]) if r else 0,
                      "status": " ".join(f"{k}x{n}" for k, n in r["status"].most_common()) if r else "",
                      "primero": r["primero"] if r else "", "ultimo": r["ultimo"] if r else "",
                      "tiene_nucleos": (v in con_nucleos) if a.paquete == "8145" else ""})

    print(f"{len(claves)} valor(es) de la lista · paquete {a.paquete}")
    for g, n in grupos.most_common():
        print(f"   {g}: {n}")
    con = [f for f in filas if f["intentos"]]
    if con:
        intentos = sorted(f["intentos"] for f in con)
        print(f"   intentos por valor: mín {intentos[0]} · mediana {intentos[len(intentos) // 2]} · máx {intentos[-1]}")
        st = Counter()
        for f in con:
            for parte in f["status"].split():
                k, n = parte.rsplit("x", 1)
                st[k] += int(n)
        print("   errores por status/código: " + ", ".join(f"{k}: {n}" for k, n in st.most_common()))
    if a.paquete == "8145":
        print(f"   eventos con núcleos cargados (8144 respondido): {sum(1 for f in filas if f['tiene_nucleos'])}"
              f" de {len(filas)}")
    salida = logs / f"historial_{Path(a.lista).stem}.csv"
    with open(salida, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]) if filas else ["valor"], delimiter=";")
        w.writeheader()
        w.writerows(filas)
    print(f"   detalle por valor: {salida} (contiene códigos: no compartir)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
