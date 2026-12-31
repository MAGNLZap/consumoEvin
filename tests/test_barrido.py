"""Barrido: última respuesta por consulta, agrupación por evento y listas mínimas a repetir (solo logs)."""

import itertools
import json
from datetime import datetime, timedelta, timezone

from consumo import barrido as br
from consumo.cli import main

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
E1, E2, E3 = "8145|codigoEvento=2026-1", "8145|codigoEvento=2026-2", "8145|codigoEvento=2026-3"
N1, N2, N3 = "8144|codigoEvento=2026-1", "8144|codigoEvento=2026-2", "8144|codigoEvento=2026-3"


def m(i):
    return f"8143|nucleoFamiliarId={i}"


MINUTO = itertools.count()


def log(d, *eventos):
    with open(d / "procesos_202612.jsonl", "a", encoding="utf-8") as f:
        for clave, origen, resultado, tipo, fault in eventos:
            ev = {"ts": (T0 + timedelta(minutes=next(MINUTO))).isoformat(),
                  "ejecucion": "e", "clave": clave, "origen": origen, "resultado": resultado}
            if resultado == "ERROR":
                ev.update(error_tipo=tipo, fault_code=fault)
            f.write(json.dumps(ev) + "\n")
        f.write("línea dañada\n" + json.dumps({"evento": "FIN", "ejecucion": "e"}) + "\n")


def escenario(d):
    log(d,
        # evento 1: cabecera cae por red; núcleos OK; un miembro momentáneo, otro 13, otro OK
        (E1, None, "ERROR", "RED", None), (N1, None, "NUEVA_VERSION", None, None),
        (m(1), N1, "NUEVA_VERSION", None, None), (m(2), N1, "ERROR", "FAULT", "05"),
        (m(3), N1, "ERROR", "FAULT", "13"), (m(4), N1, "ERROR", "BD", None),
        # evento 2: núcleos caen por HTTP → sus miembros previos no se listan aparte
        (E2, None, "SIN_CAMBIOS", None, None), (N2, None, "ERROR", "HTTP", None),
        (m(20), N2, "ERROR", "INCOMPLETA", None),
        # evento 3: falló y luego se recuperó (relanzar) → completo
        (E3, None, "SIN_CAMBIOS", None, None), (N3, None, "SIN_CAMBIOS", None, None),
        (m(30), N3, "ERROR", "PARSEO", None))
    log(d, (m(30), N3, "SIN_FILAS", None, None),
        (m(2), None, "ERROR", "FAULT", "05"))   # barrido directo sin origen: sigue siendo del evento 1


def test_categorias():
    assert br.categoria({"resultado": "SIN_FILAS"}) == "OK"
    assert br.categoria({"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "14"}) == "FUENTE"
    assert br.categoria({"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": None}) == "MOMENTANEO"
    assert br.categoria({"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "99"}) == "OTRO"
    assert br.categoria({"resultado": "ERROR", "error_tipo": "HTTP"}) == "SERVICIO"
    no_existe = {"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "14",
                 "error": "01:LA FUENTE NO DEVOLVIÓ DATOS [No existe evento con el código ingresado.]"}
    assert br.categoria(no_existe) == "NO_EXISTE"
    caida = {"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "14", "error": '{"status":"404 Not Found"}'}
    assert br.categoria(caida) == "MOMENTANEO"
    sngr = {"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "14",
            "error": '14:ERROR INESPERADO[{"type":"https:\\/\\/tools.ietf.org\\/html\\/rfc7231#section-6.6.1",'
                     '"title":"An error occurred","status":500}]'}
    assert br.categoria(sngr) == "MOMENTANEO"
    cxf = {"resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "14",
           "error": "14:ERROR INESPERADO[org.apache.cxf.jaxrs.client.ClientWebApplicationException]"}
    assert br.categoria(cxf) == "FUENTE"
    assert br.planificar({"x": br.Evento("x", [br.Consulta("8145|codigoEvento=x", 8145, "x", no_existe)])},
                         incluir_fuente=True).listas[8145] == []


def test_ultima_respuesta_manda_y_agrupa_por_evento(tmp_path):
    escenario(tmp_path)
    cs = br.leer_consultas(tmp_path)
    assert cs[m(30)].categoria == "OK" and cs[m(30)].errores == 1
    assert cs[m(2)].intentos == 2 and cs[m(2)].origen == N1
    ev = br.agrupar(cs)
    assert set(ev) == {"2026-1", "2026-2", "2026-3"}
    assert ev["2026-3"].situacion() == "COMPLETO"
    assert ev["2026-1"].situacion() == "POR_BARRER"


def test_plan_minimo_y_prioridad(tmp_path):
    escenario(tmp_path)
    ev = br.agrupar(br.leer_consultas(tmp_path))
    p = br.planificar(ev, prioridad=["2026-2", "2026-9"])
    assert p.listas[8145] == ["2026-1"]
    assert p.listas[8144] == ["2026-2"]
    assert p.listas[8143] == ["4", "2"]            # BD primero; el 13 no; el 20 va con el 8144 de su evento
    assert p.orden_eventos[0] == "2026-2" and p.sin_consultar == ["2026-9"]
    con_fuente = br.planificar(ev, incluir_fuente=True)
    assert "3" in con_fuente.listas[8143]


def test_comando_solo_lee_logs_y_escribe_listas(tmp_path, monkeypatch, capsys):
    escenario(tmp_path)
    (tmp_path / "prio.txt").write_text("codigo\n2026-2\n", encoding="utf-8")
    monkeypatch.setenv("DIR_LOGS", str(tmp_path))
    monkeypatch.setenv("DATALAKE_DSN", "")
    # con --prioridad el plan es solo la lista: el evento 2026-2 tiene su 8144 pendiente
    assert main(["barrido", "--prioridad", str(tmp_path / "prio.txt"), "--solo-logs"]) == 1   # hay pendientes
    solo = {p.name.split("_", 2)[-1] for p in (tmp_path / "barrido").iterdir()}
    assert solo == {"8144.txt", "eventos.csv"}
    for p in (tmp_path / "barrido").iterdir():
        p.unlink()
    assert main(["barrido", "--prioridad", str(tmp_path / "prio.txt"), "--solo-logs", "--con-resto"]) == 1
    archivos = {p.name.split("_", 2)[-1] for p in (tmp_path / "barrido").iterdir()}
    assert archivos == {"8145.txt", "8144.txt", "8143.txt", "eventos.csv"}
    lista = next((tmp_path / "barrido").glob("*_8143.txt")).read_text(encoding="utf-8").split()
    assert lista == ["4", "2"]
    salida = capsys.readouterr().out
    assert "--paquete 8144 --saltar-horas 720" in salida and "--sin-cascada" in salida


def test_nunca_respondio_en_2_dias_es_falla_de_la_fuente(tmp_path):
    # 21-12-2026: 134 cabeceras 8145 con HTTP 500 de la SNGR, 0 recuperadas en 274 intentos y varios días
    from consumo.fallidos import sin_respuesta
    sngr = '14:ERROR INESPERADO[{"title":"An error occurred","status":500}]'
    with open(tmp_path / "procesos_202612.jsonl", "a", encoding="utf-8") as f:
        for dia, clave, res in ((0, E1, "ERROR"), (1, E1, "ERROR"),            # 2 días sin respuesta
                                (0, E2, "ERROR"), (0, E2, "ERROR"),            # un solo día: sigue momentáneo
                                (0, E3, "SIN_CAMBIOS"), (1, E3, "ERROR")):     # alguna vez OK: intermitente
            ev = {"ts": (T0 + timedelta(days=dia)).isoformat(), "ejecucion": f"e{dia}", "clave": clave,
                  "resultado": res}
            if res == "ERROR":
                ev.update(error_tipo="FAULT", fault_code="14", error=sngr)
            f.write(json.dumps(ev) + "\n")
    cons = br.leer_consultas(tmp_path)
    assert {k: cons[k].categoria for k in (E1, E2, E3)} == {E1: "SIN_RESPUESTA", E2: "MOMENTANEO", E3: "MOMENTANEO"}
    assert sin_respuesta(tmp_path) == {E1}
    ev = br.agrupar(cons)
    plan = br.planificar(ev)
    assert plan.listas[8145] == ["2026-2", "2026-3"] or sorted(plan.listas[8145]) == ["2026-2", "2026-3"]
    assert ev["2026-1"].situacion() == "SOLO_FALLA_DE_FUENTE"
    assert "2026-1" in br.planificar(ev, incluir_fuente=True).listas[8145]


def test_solo_prioridad_limita_el_plan(tmp_path):
    escenario(tmp_path)
    ev = br.agrupar(br.leer_consultas(tmp_path))
    todo = br.planificar(ev, ["2026-2"])
    solo = br.planificar(ev, ["2026-2"], solo_prioridad=True)
    assert "2026-1" in todo.listas[8145] and solo.listas[8145] == []
    assert solo.listas[8144] == ["2026-2"] and set(solo.orden_eventos) == set(todo.orden_eventos)


# ------------------------------------------------------------------ barrido desde el data lake

def test_barrido_bd(tmp_path):
    import os
    import psycopg
    import pytest
    from consumo import repositorio as repo
    from consumo.config import RAIZ, cargar_paquetes
    from consumo.modelo import ddl
    admin = os.environ.get("TEST_ADMIN_DSN")
    if not admin:
        pytest.skip("TEST_ADMIN_DSN no definido")
    paq = cargar_paquetes(RAIZ / "paquetes.toml")
    with psycopg.connect(admin, autocommit=True) as a:
        a.execute("DROP DATABASE IF EXISTS consumo_test_barrido WITH (FORCE)")
        a.execute("CREATE DATABASE consumo_test_barrido")
    dsn = admin.rsplit("/", 1)[0] + "/consumo_test_barrido"
    meta = "now(), 'h', '{}'"
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(ddl(list(paq.values())))
        # A: completo · B: sin cabecera (falla de la fuente en logs), núcleo 21 sin miembros (sin logs)
        # C: nada en la BD (nunca consultado) · D: cabecera, sin núcleos y la fuente respondió sin filas
        for cod in ("A", "D"):
            c.execute(f"INSERT INTO sngr03_evento (codigo_evento, version, created_at, content_hash, raw_data) "
                      f"VALUES (%s, 1, {meta})", (cod,))
        for cod, nucleo, fin in (("A", 10, None), ("B", 99, "2100-01-01"), ("B", 20, None), ("B", 21, None)):
            c.execute(f"INSERT INTO sngr01_nucleo_familiar (codigo_evento, nucleo_familiar_id, version, ended_at, "
                      f"created_at, content_hash, raw_data) VALUES (%s, %s, 1, %s, {meta})", (cod, nucleo, fin))
        for nucleo, miembro, fin in ((10, 1, None), (20, 2, None), (21, 3, "2100-01-01")):   # 21: solo uno terminado
            c.execute(f"INSERT INTO sngr02_miembro_familiar (nucleo_familiar_id, miembro_familiar_id, version, ended_at, "
                      f"created_at, content_hash, raw_data) VALUES (%s, %s, 1, %s, {meta})", (nucleo, miembro, fin))
    sngr = '14:ERROR INESPERADO[{"title":"An error occurred","status":500}]'
    with open(tmp_path / "procesos_202612.jsonl", "w", encoding="utf-8") as f:
        for dia in (0, 1):
            f.write(json.dumps({"ts": (T0 + timedelta(days=dia)).isoformat(), "clave": "8145|codigoEvento=B",
                                "resultado": "ERROR", "error_tipo": "FAULT", "fault_code": "14", "error": sngr}) + "\n")
        f.write(json.dumps({"ts": T0.isoformat(), "clave": "8144|codigoEvento=D", "resultado": "SIN_FILAS"}) + "\n")
    conn = repo.conectar(dsn, "prueba")
    tablas = {p: paq[p].tabla for p in br.PAQUETES}
    lista = ["A", "B", "C", "D"]
    estado = br.leer_bd(conn, tablas, lista)
    conn.close()
    assert (estado["B"].nucleos, estado["B"].sin_miembros) == (2, ["21"])   # solo lo vigente (no el 99)
    plan = br.planificar_bd(estado, lista, br.leer_consultas(tmp_path))
    assert plan.listas == {8145: ["C"], 8144: ["C"], 8143: ["21"]}
    assert {e.codigo: e.situacion for e in plan.eventos} == {
        "A": "COMPLETO", "B": "POR_BARRER", "C": "SIN_DATOS", "D": "COMPLETO"}
    sin_logs = br.planificar_bd(br.leer_bd(repo.conectar(dsn, "p"), tablas, lista), lista, {})
    assert sin_logs.listas == {8145: ["B", "C"], 8144: ["C", "D"], 8143: ["21"]}   # sin logs: se consulta todo
    plan_fuente = br.planificar_bd(br.leer_bd(repo.conectar(dsn, "p"), tablas, lista), lista,
                                   br.leer_consultas(tmp_path), incluir_fuente=True)
    assert plan_fuente.listas[8145] == ["B", "C"]
    with psycopg.connect(dsn, autocommit=True) as c:   # la cabecera declara 5 núcleos y A solo tiene 1: a medias
        c.execute("UPDATE sngr03_evento SET total_nucleos = 5 WHERE codigo_evento = 'A'")
    medias = br.planificar_bd(br.leer_bd(repo.conectar(dsn, "p"), tablas, lista), lista, br.leer_consultas(tmp_path))
    assert "A" in medias.listas[8144] and medias.eventos[0].situacion == "POR_BARRER"