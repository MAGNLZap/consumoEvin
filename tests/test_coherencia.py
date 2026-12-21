"""Coordenadas, campos intercambiables (sexo/sexoId) y revisión de coherencia con raw_data."""

import os
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from consumo import coherencia as coh
from consumo import repositorio as repo
from consumo.config import RAIZ, cargar_paquetes
from consumo.modelo import ErrorConversion, asignar_intercambiables, convertir, ddl, mapear
from consumo.soap import Fila

PAQ = cargar_paquetes(RAIZ / "paquetes.toml")


# ------------------------------------------------------------------ coordenadas (formas vistas en producción)

@pytest.mark.parametrize("texto, esperado", [
    ("-0.6227", "-0.6227"), ("0,6227", "0.6227"), ("-78,1219", "-78.1219"), ("-1.23456°", "-1.23456"),
    ("- 78.1234567", "-78.1234567"), ("-1.1234567890123456,", "-1.1234567890123456"),
    ("0°37'21.75\"S", "-0.6227083"), ("78°07'19.1\"W", "-78.1219722"), ("78°07'19.1\"O", "-78.1219722"),
])
def test_coordenada(texto, esperado):
    assert convertir(texto, "coordenada") == Decimal(esperado)


@pytest.mark.parametrize("texto", ["-0-623456", "-.78.123456", "200.5", "NaN", "abc", "1°75'00\"S"])
def test_coordenada_ambigua_no_convierte(texto):
    with pytest.raises(ErrorConversion):
        convertir(texto, "coordenada")


@pytest.mark.parametrize("texto, esperado", [
    ("2850", "2850"), ("2850 msnm", "2850"), ("2850msnm.", "2850"), ("2.850 msnm", "2850"), ("850msnm", "850"),
    ("12,5", "12.5"),
])
def test_altitud(texto, esperado):
    assert convertir(texto, "altitud") == Decimal(esperado)


@pytest.mark.parametrize("texto", ["78°07'19.1", "9000", "2.850"])
def test_altitud_ambigua_no_convierte(texto):
    if texto == "2.850":   # sin 'msnm' el punto es decimal: 2.85 m es válido (no se adivina el punto de miles)
        assert convertir(texto, "altitud") == Decimal("2.850")
        return
    with pytest.raises(ErrorConversion):
        convertir(texto, "altitud")


def test_numeric_sigue_igual():
    assert convertir("-0.6227", "numeric") == Decimal("-0.6227")
    with pytest.raises(ErrorConversion):
        convertir("0,6227", "numeric")


# ------------------------------------------------------------------ sexo / sexoId según la forma del valor

@pytest.mark.parametrize("sexo, sexo_id_campo, esperado", [
    ("1", "Hombre", (1, "Hombre")),          # formato hasta el 19-12-2026 (nombres invertidos)
    ("Mujer", "2", (2, "Mujer")),            # formato desde el 20-12-2026
    ("", "2", (2, "")),                      # el id llegó en el otro campo y el texto vacío
    ("1", "", (1, "")),                      # formato viejo sin texto
    ("", "Hombre", (None, "Hombre")),
    ("", "", (None, "")),
])
def test_sexo_por_forma(sexo, sexo_id_campo, esperado):
    p = PAQ[8143]
    datos = {"nucleoFamiliarId": "9", "sexo": sexo, "sexoId": sexo_id_campo}
    m = mapear(p, {"nucleoFamiliarId": "9"}, [Fila("M", 1, datos)])
    cols = [c.nombre for c in p.columnas]
    fila = m.filas[0]
    assert (fila[cols.index("sexo_id")], fila[cols.index("sexo")] or "") == esperado
    assert m.no_convertidos.get("sexo_id", 0) == 0
    assert '"sexo": "' + sexo + '"' in m.origen[0]   # raw_data queda tal cual llegó


def test_intercambiables_no_toca_otros_campos():
    datos = {"sexo": "Hombre", "sexoId": "1", "edad": "30"}
    nuevos, n = asignar_intercambiables(PAQ[8143], datos)
    assert n == 1 and nuevos == {"sexo": "1", "sexoId": "Hombre", "edad": "30"} and datos["sexo"] == "Hombre"


def test_ddl_no_cambia_tipos():
    texto = ddl(list(PAQ.values()))
    assert "coord_latitud                            numeric" in texto
    assert "coordenada" not in texto.split("COMMENT ON")[0]


# ------------------------------------------------------------------ revisión de coherencia contra PostgreSQL

ADMIN = os.environ.get("TEST_ADMIN_DSN")
PSQL = shutil.which("psql") or next((str(p) for p in [Path(r"C:\Tools\pgsql\18\bin\psql.exe")] if p.exists()), None)


@pytest.fixture()
def bd():
    if not ADMIN:
        pytest.skip("TEST_ADMIN_DSN no definido")
    nombre = "consumo_test_coherencia"
    with psycopg.connect(ADMIN, autocommit=True) as a:
        a.execute(f"DROP DATABASE IF EXISTS {nombre} WITH (FORCE)")
        a.execute(f"CREATE DATABASE {nombre}")
    destino = ADMIN.rsplit("/", 1)[0] + "/" + nombre
    with psycopg.connect(destino, autocommit=True) as c:
        c.execute(ddl(list(PAQ.values())))
        ins = ("INSERT INTO sngr02_miembro_familiar (nucleo_familiar_id, miembro_familiar_id, sexo_id, sexo, "
               "version, created_at, row_num, content_hash, raw_data) VALUES (%s, %s, %s, %s, 1, now(), %s, %s, %s)")
        # cargado con el mapeo viejo: 19-12 correcto; 20-12 en adelante, sexo_id NULL y el id en la columna texto
        c.execute(ins, (1, 11, 1, "Hombre", 1, "h1", '{"sexo": "1", "sexoId": "Hombre", "miembroFamiliarId": "11"}'))
        c.execute(ins, (2, 21, None, "2", 1, "h2", '{"sexo": "Mujer", "sexoId": "2", "miembroFamiliarId": "21"}'))
        c.execute(ins, (2, 22, None, "1", 2, "h2", '{"sexo": "Hombre", "sexoId": "1", "miembroFamiliarId": "22"}'))
        c.execute("INSERT INTO sngr03_evento (codigo_evento, coord_latitud, coord_longitud, version, created_at, "
                  "row_num, content_hash, raw_data) VALUES ('E 1', NULL, -78.5, 1, now(), 1, 'h3', "
                  "'{\"coordLatitud\": \"0,6227\", \"coordLongitud\": \"-78.5\"}')")
    conn = repo.conectar(destino, "prueba")
    yield conn, destino
    conn.close()


def _estado(conn):
    return conn.execute("SELECT nucleo_familiar_id, row_num, sexo_id, sexo, raw_data::text, content_hash, version "
                        "FROM sngr02_miembro_familiar ORDER BY 1, 2").fetchall()


def test_coherencia_detecta_y_corrige_sin_tocar_metadata(bd, tmp_path):
    conn, destino = bd
    paquetes = [p for p in PAQ.values() if p.tabla]
    revs = [coh.revisar(conn, p) for p in paquetes]
    por = {r.tabla: r for r in revs}
    assert sorted((d.clave, d.columna, d.anterior, d.nuevo) for d in por["sngr02_miembro_familiar"].diferencias) == [
        ("2", "sexo", "1", "Hombre"), ("2", "sexo", "2", "Mujer"), ("2", "sexo_id", None, "1"),
        ("2", "sexo_id", None, "2")]
    assert [(d.columna, d.nuevo) for d in por["sngr03_evento"].diferencias] == [("coord_latitud", "0.6227")]
    if not PSQL:
        pytest.skip("psql no disponible para aplicar el SQL")
    antes = _estado(conn)
    sql = tmp_path / "correccion.sql"
    sql.write_text(coh.sql_correccion(paquetes, revs, "prueba"), encoding="utf-8")
    for _ in range(2):   # repetirlo no hace nada
        subprocess.run([PSQL, destino, "-q", "-f", str(sql)], check=True, capture_output=True)
    despues = _estado(conn)
    assert [r[4:] for r in antes] == [r[4:] for r in despues]          # raw_data, content_hash, version intactos
    assert [r[2:4] for r in despues] == [(1, "Hombre"), (2, "Mujer"), (1, "Hombre")]
    assert all(not coh.revisar(conn, p).diferencias for p in paquetes)
    assert all(not coh.revisar(conn, p, todas=True).diferencias for p in paquetes)


def test_corregir_solo_el_data_lake_y_reparar_las_replicas(bd, tmp_path):
    from consumo import espejo as esp
    conn, destino = bd
    if not PSQL:
        pytest.skip("psql no disponible para aplicar el SQL")
    paquetes = [p for p in PAQ.values() if p.tabla]
    replica = ADMIN.rsplit("/", 1)[0] + "/consumo_test_coherencia_rep"
    with psycopg.connect(ADMIN, autocommit=True) as a:
        a.execute("DROP DATABASE IF EXISTS consumo_test_coherencia_rep WITH (FORCE)")
        a.execute("CREATE DATABASE consumo_test_coherencia_rep")
    with psycopg.connect(replica, autocommit=True) as r:
        r.execute(ddl(list(PAQ.values())))
    assert esp.sincronizar(conn, "rep", replica, paquetes).ok             # réplica idéntica (con el error)

    sql = tmp_path / "correccion.sql"
    sql.write_text(coh.sql_correccion(paquetes, [coh.revisar(conn, p) for p in paquetes], "prueba"), encoding="utf-8")
    subprocess.run([PSQL, destino, "-q", "-f", str(sql)], check=True, capture_output=True)   # solo el data lake

    with psycopg.connect(replica, autocommit=True) as r:
        miembros = next(p for p in paquetes if p.tabla == "sngr02_miembro_familiar")
        # verificar/replicar normales no lo ven: mismas (clave, versión, content_hash)
        assert esp.huella(conn, paquetes) == esp.huella(r, paquetes)
        assert esp.huella_cargas(conn, miembros) != esp.huella_cargas(r, miembros)
        normal = esp.sincronizar(conn, "rep", replica, paquetes)
        assert normal.ok and sum(normal.cargas.values()) == 0
        assert esp.huella_cargas(conn, miembros) != esp.huella_cargas(r, miembros)

        res = esp.sincronizar(conn, "rep", replica, paquetes, reparar=True)
        assert res.ok and res.reparadas == {"sngr01_nucleo_familiar": 0, "sngr02_miembro_familiar": 1,
                                            "sngr03_evento": 1}
        for p in paquetes:
            assert esp.huella_cargas(conn, p) == esp.huella_cargas(r, p)
        assert r.execute("SELECT sexo_id, sexo FROM sngr02_miembro_familiar WHERE nucleo_familiar_id = 2 "
                         "ORDER BY row_num").fetchall() == [(2, "Mujer"), (1, "Hombre")]
        again = esp.sincronizar(conn, "rep", replica, paquetes, reparar=True)   # repetir no hace nada
        assert again.ok and sum(again.reparadas.values()) == 0 and sum(again.cargas.values()) == 0


def test_calidad_indicadores(bd, tmp_path):
    from consumo import calidad as cal
    conn, destino = bd
    paquetes = {p.tabla: p for p in PAQ.values() if p.tabla}
    m = cal.medir(conn, paquetes["sngr02_miembro_familiar"], 30)
    # fila 1 (formato viejo, bien): no cuenta; filas 2 y 3 (formato nuevo sin corregir): sexo_id NULL con id
    assert (m.diferencias, m.integridad, m.filas, m.claves, m.cargas, m.vigentes) == (4, 0, 3, 2, 2, 3)
    assert [(f[1], f[4]) for f in m.por_dia] == [(3, 2)]
    e = cal.medir(conn, paquetes["sngr03_evento"], 30)
    assert (e.diferencias, e.por_dia[0][4]) == (1, 1)
    # tras corregir en el data lake: 0 diferencias y 0 sin convertir
    if not PSQL:
        pytest.skip("psql no disponible")
    sql = tmp_path / "c.sql"
    lista = list(paquetes.values())
    sql.write_text(coh.sql_correccion(lista, [coh.revisar(conn, p) for p in lista], "x"), encoding="utf-8")
    subprocess.run([PSQL, destino, "-q", "-f", str(sql)], check=True, capture_output=True)
    m = cal.medir(conn, paquetes["sngr02_miembro_familiar"], 30)
    assert (m.diferencias, m.ambiguas, m.por_dia[0][4]) == (0, 0, 0)
    texto = cal.informe("data lake", "hoy", 30, [m])
    assert "| sngr02_miembro_familiar | 0 | 0 |" in texto and "Hombre" not in texto
