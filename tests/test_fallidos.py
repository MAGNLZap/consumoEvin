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


def test_sin_logs(tmp_path):
    assert persistentes(tmp_path / "no_existe", 2, 7) == {}
