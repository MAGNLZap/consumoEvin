"""Detección de consultas que fallan siempre (fault 13/14), leyendo solo los logs."""

import json
from datetime import datetime, timedelta, timezone

from consumo.fallidos import persistentes

T0 = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


def log(tmp_path, *eventos):
    with open(tmp_path / "procesos_202612.jsonl", "a", encoding="utf-8") as f:
        for ejec, dia, clave, resultado, fault in eventos:
            ev = {"ts": (T0 + timedelta(days=dia)).isoformat(), "ejecucion": ejec, "clave": clave, "resultado": resultado}
            if resultado == "ERROR":
                ev.update(error_tipo="FAULT", fault_code=fault)
            f.write(json.dumps(ev) + "\n")
        f.write("línea dañada\n" + json.dumps({"evento": "FIN", "ejecucion": "x"}) + "\n")


def test_dos_fallos_13_14_seguidos_se_omiten_hasta_el_plazo(tmp_path):
    log(tmp_path, ("e1", 0, "8143|nucleoFamiliarId=1", "ERROR", "13"), ("e1", 0, "8143|nucleoFamiliarId=2", "ERROR", "14"),
        ("e1", 0, "8143|nucleoFamiliarId=3", "ERROR", "13"))
    log(tmp_path, ("e2", 1, "8143|nucleoFamiliarId=1", "ERROR", "14"), ("e2", 1, "8143|nucleoFamiliarId=2", "SIN_CAMBIOS", None),
        ("e2", 1, "8143|nucleoFamiliarId=3", "ERROR", "05"))
    r = persistentes(tmp_path, 2, 7, ahora=T0 + timedelta(days=2))
    assert r == {"8143|nucleoFamiliarId=1": T0 + timedelta(days=8)}   # 2 se arregló; 3 tuvo un fallo momentáneo
    assert persistentes(tmp_path, 2, 7, ahora=T0 + timedelta(days=8, seconds=1)) == {}   # plazo cumplido


def test_un_solo_fallo_no_basta_y_cero_desactiva(tmp_path):
    log(tmp_path, ("e1", 0, "8143|nucleoFamiliarId=1", "ERROR", "13"))
    assert persistentes(tmp_path, 2, 7, ahora=T0) == {}
    log(tmp_path, ("e2", 1, "8143|nucleoFamiliarId=1", "ERROR", "13"))
    assert persistentes(tmp_path, 2, 7, ahora=T0 + timedelta(days=1)) != {}
    assert persistentes(tmp_path, 0, 7, ahora=T0) == {} and persistentes(tmp_path, 2, 0, ahora=T0) == {}


def test_el_resultado_del_reintento_diferido_manda(tmp_path):
    log(tmp_path, ("e1", 0, "k", "ERROR", "13"), ("e2", 1, "k", "ERROR", "13"), ("e2", 1, "k", "SIN_CAMBIOS", None))
    assert persistentes(tmp_path, 2, 7, ahora=T0 + timedelta(days=1)) == {}


def test_error_intermitente_de_la_sngr_y_no_existe_no_son_persistentes(tmp_path):
    from consumo.fallidos import respondidas_recientes
    sngr = '14:ERROR INESPERADO[{"title":"An error occurred","status":500}]'
    no_existe = "14:ERROR INESPERADO[01:LA FUENTE NO DEVOLVIÓ DATOS[ No existe evento ]]"
    with open(tmp_path / "procesos_202612.jsonl", "a", encoding="utf-8") as f:
        for ejec, dia in (("e1", 0), ("e2", 1)):
            for clave, msg in (("8143|nucleoFamiliarId=1", sngr), ("8143|nucleoFamiliarId=2", no_existe)):
                f.write(json.dumps({"ts": (T0 + timedelta(days=dia)).isoformat(), "ejecucion": ejec, "clave": clave,
                                    "origen": "8144|codigoEvento=X", "resultado": "ERROR", "error_tipo": "FAULT",
                                    "fault_code": "14", "error": msg}) + "\n")
    assert persistentes(tmp_path, 2, 7, ahora=T0 + timedelta(days=1)) == {}   # ninguno se omite 7 días
    r = respondidas_recientes(tmp_path, 48, ahora=T0 + timedelta(days=1, hours=1))
    assert r == {"8143|nucleoFamiliarId=2": None}   # «no existe» no se repite; el error de la SNGR sí


def test_sin_logs(tmp_path):
    assert persistentes(tmp_path / "no_existe", 2, 7) == {}
