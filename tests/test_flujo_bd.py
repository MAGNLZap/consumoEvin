"""Pruebas de punta a punta contra PostgreSQL real, con el catálogo real (paquetes.toml).

Requiere TEST_ADMIN_DSN (p. ej. postgresql://postgres@localhost:55432/postgres).
Crea/borra las BD consumo_test_canon y consumo_test_espejo. Nunca apuntar a un servidor con datos reales.
"""

import os
from pathlib import Path
from xml.sax.saxutils import escape

import psycopg
import pytest

from consumo import espejo as esp
from consumo import repositorio as repo
from consumo.config import RAIZ, Config, cargar_paquetes
from consumo.consola import Consola
from consumo.modelo import ddl
from consumo.proceso import Proceso

ADMIN = os.environ.get("TEST_ADMIN_DSN")
pytestmark = pytest.mark.skipif(not ADMIN, reason="TEST_ADMIN_DSN no definido")
FIX = Path(__file__).parent / "fixtures"
PAQ = cargar_paquetes(RAIZ / "paquetes.toml")
NUC, MIE, EVE = "sngr01_nucleo_familiar", "sngr02_miembro_familiar", "sngr03_evento"  # sin calificar


def dsn(bd: str) -> str:
    return ADMIN.rsplit("/", 1)[0] + "/" + bd


@pytest.fixture()
def canon():
    with psycopg.connect(ADMIN, autocommit=True) as a:
        for bd in ("consumo_test_canon", "consumo_test_espejo"):
            a.execute(f"DROP DATABASE IF EXISTS {bd} WITH (FORCE)")
            a.execute(f"CREATE DATABASE {bd}")
    for bd in ("consumo_test_canon", "consumo_test_espejo"):
        with psycopg.connect(dsn(bd), autocommit=True) as c:
            c.execute(ddl(list(PAQ.values())))
    conn = repo.conectar(dsn("consumo_test_canon"), "canon")
    yield conn
    conn.close()


def xml_miembros(nucleo: str, personas: list[tuple[str, str, str]]) -> bytes:
    """personas = [(miembroFamiliarId, nombres, edad)]"""
    fx = "".join(
        "<fila><columnas>" + "".join(f"<columna><campo>{k}</campo><valor>{escape(v)}</valor></columna>" for k, v in (
            ("miembroFamiliarId", m), ("nucleoFamiliarId", nucleo), ("nombres", n), ("edad", e),
            ("sexo", "1"), ("sexoId", "Hombre"))) + "</columnas></fila>"
        for m, n, e in personas)
    return ('<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
            '<ns2:consultarResponse xmlns:ns2="http://interoperabilidad.dinardap.gob.ec/interoperador/">'
            f"<paquete><entidades><entidad><nombre>M</nombre><filas>{fx}</filas></entidad>"
            "</entidades></paquete></ns2:consultarResponse></soap:Body></soap:Envelope>").encode()


class Fake:
    """Transporte en memoria. Por defecto lee los fixtures; `respuestas` permite sobreescribir."""

    def __init__(self):
        self.respuestas = {}
        self.llamadas = []

    def enviar(self, paquete, params):
        v = next(iter(params.values()))
        self.llamadas.append((paquete, v))
        if (paquete, v) in self.respuestas:
            return self.respuestas[(paquete, v)]
        xml = (FIX / f"{paquete}__{next(iter(params))}={v}.xml").read_bytes()
        return (500 if b"Fault>" in xml else 200), xml


def correr(conn, tmp_path, fake, codigo, params, cascada=True):
    cfg = Config(url="", usuario="", clave="", timeout=1, ca_bundle=None, db_canon=None, espejos={},
                 dir_logs=tmp_path, dir_muestras=tmp_path, simulado_dir=None, paquetes=PAQ)
    p = Proceso(cfg, Consola(tmp_path), fake, conn, "test", cascada=cascada, limite_cascada=None)
    p.ejecutar(PAQ[codigo], params)
    return p.cont


def q(conn, sql):
    return conn.execute(sql).fetchall()


def test_versionado_sin_cambios_y_cambios(canon, tmp_path):
    f = Fake()
    f.respuestas[(8143, "1")] = (200, xml_miembros("1", [("11", "Ana", "30"), ("12", "Beto", "5")]))
    k = correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    assert (k.nuevas, k.sin_cambios) == (1, 0)

    # mismas filas en otro orden -> sin cambios, no se inserta nada
    f.respuestas[(8143, "1")] = (200, xml_miembros("1", [("12", "Beto", "5"), ("11", "Ana", "30")]))
    k = correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    assert (k.nuevas, k.sin_cambios) == (0, 1)
    assert q(canon, f"SELECT count(*) FROM {MIE}") == [(2,)]

    # cambia una edad -> solo ese miembro pasa a v2; su v1 termina cuando empieza la v2; el otro no se toca
    f.respuestas[(8143, "1")] = (200, xml_miembros("1", [("11", "Ana", "31"), ("12", "Beto", "5")]))
    correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    assert estado(canon, MIE, "miembro_familiar_id", "edad") == [(11, 1, 30, False), (11, 2, 31, True), (12, 1, 5, True)]
    assert q(canon, f"SELECT a.ended_at = b.created_at FROM {MIE} a JOIN {MIE} b USING (miembro_familiar_id) "
                    "WHERE a.version = 1 AND b.version = 2") == [(True,)]


def estado(conn, tabla, ident, col="1"):
    """[(id, versión, valor, vigente)]"""
    return q(conn, f"SELECT {ident}, version, {col}, ended_at IS NULL FROM {tabla} ORDER BY 1, 2")


def xml_nucleos(ids, danio="Afectada"):
    fx = "".join(f"<fila><columnas><columna><campo>nucleoFamiliarId</campo><valor>{i}</valor></columna><columna><campo>"
                 f"edificacionNivelDanio</campo><valor>{danio}</valor></columna></columnas></fila>" for i in ids)
    return xml_miembros("0", []).replace(b"<filas></filas>", f"<filas>{fx}</filas>".encode())


def evento_con(f, nucleos):
    """El evento 'E' no tiene cabecera en la fuente; cada núcleo n tiene un miembro n*10."""
    f.respuestas[(8145, "E")] = (500, (FIX / "8145__codigoEvento=2023-1803.xml").read_bytes())
    f.respuestas[(8144, "E")] = (200, xml_nucleos(nucleos))
    for n in nucleos:
        f.respuestas[(8143, str(n))] = (200, xml_miembros(str(n), [(str(n * 10), "Ana", "30")]))


def test_nucleo_que_sale_termina_con_sus_miembros_y_puede_volver(canon, tmp_path):
    f = Fake()
    evento_con(f, [1, 2])
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    evento_con(f, [2, 3])                                   # sale el 1, entra el 3
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    assert estado(canon, NUC, "nucleo_familiar_id") == [(1, 1, 1, False), (2, 1, 1, True), (3, 1, 1, True)]
    assert estado(canon, MIE, "miembro_familiar_id") == [(10, 1, 1, False), (20, 1, 1, True), (30, 1, 1, True)]

    # consultar directo los miembros del núcleo que salió no los revive
    evento_con(f, [1])
    k = correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    assert k.errores == 1 and "DATOS" in k.errores_detalle[0]
    assert estado(canon, MIE, "miembro_familiar_id")[0] == (10, 1, 1, False)

    evento_con(f, [1, 2, 3])                                # vuelve el 1: versión 2 suya y de su miembro
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    assert estado(canon, NUC, "nucleo_familiar_id")[:2] == [(1, 1, 1, False), (1, 2, 1, True)]
    assert estado(canon, MIE, "miembro_familiar_id")[:2] == [(10, 1, 1, False), (10, 2, 1, True)]
    from consumo import calidad as cal
    from consumo.proceso import relaciones
    for p in PAQ.values():
        assert cal.medir(canon, p, 30, relaciones(PAQ, p)[1]).integridad == 0


def test_respuesta_incompleta_o_vacia_no_termina_nada(canon, tmp_path):
    f = Fake()
    evento_con(f, [1, 2])
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    canon.execute(f"INSERT INTO {EVE} (codigo_evento, total_nucleos, version, created_at, content_hash, raw_data) "
                  "VALUES ('E', 2, 1, now(), 'h', '{}')")
    evento_con(f, [2])                                      # la fuente declara 2 y llega 1
    k = correr(canon, tmp_path, f, 8144, {"codigoEvento": "E"})
    assert k.sin_cambios == 2 and all(v for *_, v in estado(canon, NUC, "nucleo_familiar_id"))
    assert '"retenidos": 1' in next(tmp_path.glob("procesos_*.jsonl")).read_text(encoding="utf-8")
    f.respuestas[(8144, "E")] = (200, xml_nucleos([]))      # sin filas
    correr(canon, tmp_path, f, 8144, {"codigoEvento": "E"})
    assert [v for *_, v in estado(canon, NUC, "nucleo_familiar_id")] == [True, True]


def test_ids_repetidos_o_ajenos_no_se_cargan(canon, tmp_path):
    f = Fake()
    igual = ("11", "Ana", "30")
    f.respuestas[(8143, "1")] = (200, xml_miembros("1", [igual, igual]))          # idénticas: una sola y aviso
    correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    assert estado(canon, MIE, "miembro_familiar_id") == [(11, 1, 1, True)]
    for nucleo, personas in (("1", [igual, ("11", "Ana", "31")]),                 # mismo id, datos distintos
                             ("1", [igual, ("x", "Eva", "2")]),                   # id que no es válido
                             ("2", [igual])):                                     # vigente en otro núcleo
        f.respuestas[(8143, nucleo)] = (200, xml_miembros(nucleo, personas))
        k = correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": nucleo})
        assert (k.nuevas, k.errores) == (0, 1)
    assert estado(canon, MIE, "miembro_familiar_id") == [(11, 1, 1, True)]


def test_cruce_de_sexo_no_es_cambio(canon, tmp_path):
    f = Fake()
    x = xml_miembros("1", [("11", "Ana", "30")])
    f.respuestas[(8143, "1")] = (200, x)
    correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    f.respuestas[(8143, "1")] = (200, x.replace(b"<campo>sexo<", b"<campo>T<").replace(b"<campo>sexoId<", b"<campo>sexo<")
                                 .replace(b"<campo>T<", b"<campo>sexoId<"))
    k = correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "1"})
    assert k.sin_cambios == 1 and q(canon, f"SELECT count(*), min(sexo_id), min(sexo) FROM {MIE}") == [(1, 1, "Hombre")]


def test_estructura_anterior_se_rechaza(canon):
    canon.execute(f"ALTER TABLE {NUC} DROP COLUMN ended_at CASCADE")
    with pytest.raises(repo.ErrorBD, match="002_version_por_registro"):
        repo.verificar_tablas(canon, "x", list(PAQ.values()))


def test_replica_recibe_cambios_y_fines_de_vigencia(canon, tmp_path):
    paqs, d, f = list(PAQ.values()), dsn("consumo_test_espejo"), Fake()
    evento_con(f, [1, 2])
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    assert esp.sincronizar(canon, "e1", d, paqs).ok
    evento_con(f, [2])
    f.respuestas[(8143, "2")] = (200, xml_miembros("2", [("20", "Ana", "31")]))
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    with repo.conectar(d, "e1") as e:
        assert esp.huella(e, paqs) != esp.huella(canon, paqs)
        r = esp.sincronizar(canon, "e1", d, paqs)
        assert r.ok and r.cargas == {NUC: 1, MIE: 2, EVE: 0}
        assert esp.huella(e, paqs) == esp.huella(canon, paqs)
        assert estado(e, MIE, "miembro_familiar_id", "edad") == [(10, 1, 30, False), (20, 1, 30, False), (20, 2, 31, True)]


def test_replica_vigente_solo_tiene_lo_actual(canon, tmp_path):
    """Una fila por registro: lo que cambia se reemplaza, lo que termina se retira y puede volver."""
    paqs, d, f = list(PAQ.values()), dsn("consumo_test_espejo"), Fake()
    evento_con(f, [1, 2])
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    assert esp.sincronizar(canon, "e1", d, paqs).ok                       # era completa
    evento_con(f, [2])                                                    # sale el 1 y cambia el miembro 20
    f.respuestas[(8143, "2")] = (200, xml_miembros("2", [("20", "Ana", "31")]))
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    assert esp.sincronizar(canon, "e1", d, paqs).ok
    lago = q(canon, f"SELECT md5(string_agg(t::text, '' ORDER BY t::text)) FROM {MIE} t")
    with repo.conectar(d, "e1") as e:
        assert q(e, f"SELECT count(*) FROM {MIE}") == [(3,)]
        r = esp.sincronizar(canon, "e1", d, paqs, vigente=True)           # pasa a vigente
        assert r.ok and r.cargas == {NUC: 1, MIE: 1, EVE: 0} and r.retiradas == {NUC: 0, MIE: 1, EVE: 0}
        assert estado(e, NUC, "nucleo_familiar_id") == [(2, 1, 1, True)]
        assert estado(e, MIE, "miembro_familiar_id", "edad") == [(20, 2, 31, True)]
        assert esp.huella(e, paqs) == esp.huella(canon, paqs, solo_vigentes=True) != esp.huella(canon, paqs)
        assert all(esp.huella_cargas(e, p) == esp.huella_cargas(canon, p, True) for p in paqs)
        r = esp.sincronizar(canon, "e1", d, paqs, reparar=True, vigente=True)     # repetir no hace nada
        assert r.ok and not sum(r.cargas.values()) + sum(r.retiradas.values()) + sum(r.reparadas.values())

        # calidad: que la versión empiece en 2 es correcto en una vigente; una fila terminada no
        from consumo import calidad as cal
        assert cal.medir(e, PAQ[8143], 30, solo_vigentes=True).integridad == 0
        assert cal.medir(e, PAQ[8143], 30).versiones_mal == 1

        evento_con(f, [1, 2])                                             # vuelve el 1
        correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
        assert esp.sincronizar(canon, "e1", d, paqs, vigente=True).ok
        assert esp.huella(e, paqs) == esp.huella(canon, paqs, solo_vigentes=True)
        assert estado(e, MIE, "miembro_familiar_id")[0] == (10, 2, 1, True)

        assert esp.sincronizar(canon, "e1", d, paqs).ok                   # y puede volver a ser completa
        assert esp.huella(e, paqs) == esp.huella(canon, paqs)
    assert lago != q(canon, f"SELECT md5(string_agg(t::text, '' ORDER BY t::text)) FROM {MIE} t")  # por la última carga


def test_replica_vigente_no_borra_lo_que_el_data_lake_no_conoce(canon, tmp_path):
    """Si DATALAKE_DSN apunta por error a una base vacía, la réplica vigente no se vacía: avisa y no toca nada."""
    paqs, d, f = list(PAQ.values()), dsn("consumo_test_espejo"), Fake()
    evento_con(f, [1, 2])
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
    assert esp.sincronizar(canon, "e1", d, paqs, vigente=True).ok
    canon.execute(f"TRUNCATE {NUC}, {MIE}, {EVE}")
    r = esp.sincronizar(canon, "e1", d, paqs, vigente=True)
    assert r.ok and r.sobrantes == {NUC: 1, MIE: 2, EVE: 0} and sum(r.retiradas.values()) == 0
    with repo.conectar(d, "e1") as e:
        assert q(e, f"SELECT count(*) FROM {MIE}") == [(2,)]


def test_comandos_con_replica_completa_y_vigente(canon, tmp_path, monkeypatch, capsys):
    """Punta a punta con el .env: replicar, verificar --completo, calidad y conexiones con un tipo por réplica."""
    from consumo import cli
    with psycopg.connect(ADMIN, autocommit=True) as a:
        a.execute("DROP DATABASE IF EXISTS consumo_test_copia WITH (FORCE)")
        a.execute("CREATE DATABASE consumo_test_copia")
    try:
        with psycopg.connect(dsn("consumo_test_copia"), autocommit=True) as c:
            c.execute(ddl(list(PAQ.values())))
        f = Fake()
        evento_con(f, [1, 2])
        correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
        evento_con(f, [2])
        correr(canon, tmp_path, f, 8145, {"codigoEvento": "E"})
        monkeypatch.chdir(tmp_path)
        for k, v in {"DATALAKE_DSN": dsn("consumo_test_canon"), "REPLICAS": "copia,analisis",
                     "REPLICA_COPIA": dsn("consumo_test_copia"), "REPLICA_COPIA_TIPO": "",
                     "REPLICA_ANALISIS": dsn("consumo_test_espejo"), "REPLICA_ANALISIS_TIPO": " Vigente ",
                     "DIR_LOGS": str(tmp_path)}.items():
            monkeypatch.setenv(k, v)
        assert cli.main(["verificar"]) == cli.CON_ERRORES
        for comando in (["replicar"], ["verificar", "--completo"], ["calidad", "--base", "todas"], ["conexiones"]):
            assert cli.main(comando) == cli.OK, comando
        salida = capsys.readouterr().out
        assert "copia: idéntica al data lake" in salida and "analisis: idéntica a lo vigente del data lake" in salida
        with psycopg.connect(dsn("consumo_test_copia")) as x, psycopg.connect(dsn("consumo_test_espejo")) as y:
            assert (q(x, f"SELECT count(*) FROM {NUC}"), q(y, f"SELECT count(*) FROM {NUC}")) == ([(2,)], [(1,)])
        monkeypatch.setenv("REPLICA_ANALISIS_TIPO", "actual")
        assert cli.main(["conexiones"]) == cli.FALLIDA
        assert "REPLICA_ANALISIS_TIPO" in capsys.readouterr().out
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as a:
            a.execute("DROP DATABASE IF EXISTS consumo_test_copia WITH (FORCE)")


def test_error_no_toca_la_bd_y_queda_en_logs(canon, tmp_path):
    f = Fake()
    correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "4925"})
    antes = q(canon, f"SELECT count(*) FROM {MIE}")
    f.respuestas[(8143, "4925")] = (500, (FIX / "8143__nucleoFamiliarId=9999.xml").read_bytes())
    k = correr(canon, tmp_path, f, 8143, {"nucleoFamiliarId": "4925"})
    assert k.errores == 1
    assert q(canon, f"SELECT count(*) FROM {MIE}") == antes
    assert list((tmp_path / "errores").glob("*.xml"))
    log = next(tmp_path.glob("procesos_*.jsonl")).read_text(encoding="utf-8")
    assert '"resultado": "ERROR"' in log and '"fault_code": "13"' in log


def test_cascada_real_8145_8144_8143(canon, tmp_path):
    f = Fake()
    k = correr(canon, tmp_path, f, 8145, {"codigoEvento": "2023-1803"})
    assert f.llamadas == [(8145, "2023-1803"), (8144, "2023-1803"), (8143, "4903"), (8143, "4925"), (8143, "9999")]
    assert (k.nuevas, k.errores) == (3, 2)  # 8144 + 2 núcleos OK; 8145 (fault 14) y 9999 (fault 13) fallan
    assert q(canon, f"SELECT codigo_evento, count(*) FROM {NUC} GROUP BY 1") == [("2023-1803", 3)]
    assert q(canon, f"SELECT nucleo_familiar_id, count(*) FROM {MIE} GROUP BY 1 ORDER BY 1") == [(4903, 6), (4925, 2)]
    # sexo corregido respecto de la fuente
    assert q(canon, f"SELECT DISTINCT sexo_id, sexo FROM {MIE} ORDER BY 1") == [(1, "Hombre"), (2, "Mujer")]

    # segunda corrida idéntica: nada nuevo
    k = correr(canon, tmp_path, f, 8145, {"codigoEvento": "2023-1803"})
    assert (k.nuevas, k.sin_cambios) == (0, 3)

    # sin cascada: solo el padre
    f.llamadas.clear()
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "2023-1803"}, cascada=False)
    assert f.llamadas == [(8145, "2023-1803")]

    # entrar por 8144 sigue funcionando: núcleos y miembros, sin volver al evento; nada cambió
    f.llamadas.clear()
    k = correr(canon, tmp_path, f, 8144, {"codigoEvento": "2023-1803"})
    assert f.llamadas == [(8144, "2023-1803"), (8143, "4903"), (8143, "4925"), (8143, "9999")]
    assert (k.nuevas, k.sin_cambios) == (0, 3)


def test_padre_con_error_sigue_cascada_por_parametro(canon, tmp_path):
    f = Fake()
    f.respuestas[(8145, "EV")] = (500, (FIX / "8145__codigoEvento=2023-1803.xml").read_bytes())
    f.respuestas[(8144, "EV")] = (500, (FIX / "8143__nucleoFamiliarId=9999.xml").read_bytes())
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "EV"})
    assert f.llamadas == [(8145, "EV"), (8144, "EV")]  # el evento falla y los núcleos se consultan igual


def test_espejo_copia_repara_y_verifica(canon, tmp_path):
    paqs = list(PAQ.values())
    correr(canon, tmp_path, Fake(), 8144, {"codigoEvento": "2023-1803"})
    d = dsn("consumo_test_espejo")

    r = esp.sincronizar(canon, "e1", d, paqs)
    assert r.ok and r.cargas == {NUC: 1, MIE: 2, EVE: 0} and r.filas == {NUC: 3, MIE: 8, EVE: 0}
    r = esp.sincronizar(canon, "e1", d, paqs)
    assert r.ok and sum(r.cargas.values()) == 0

    with repo.conectar(d, "e1") as e:
        assert esp.huella(e, paqs) == esp.huella(canon, paqs)
        # dañar el espejo: borrar una carga -> la siguiente sincronización la repone
        e.execute(f"DELETE FROM {MIE} WHERE nucleo_familiar_id = 4903")
        assert esp.huella(e, paqs) != esp.huella(canon, paqs)
        r = esp.sincronizar(canon, "e1", d, paqs)
        assert r.cargas[MIE] == 1
        assert esp.huella(e, paqs) == esp.huella(canon, paqs)
        # el contenido copiado es idéntico, incluido jsonb y numeric
        a = q(canon, f"SELECT md5(string_agg(t::text, '' ORDER BY nucleo_familiar_id, version)) FROM {NUC} t")
        b = q(e, f"SELECT md5(string_agg(t::text, '' ORDER BY nucleo_familiar_id, version)) FROM {NUC} t")
        assert a == b


def test_esquema_personalizado_por_cadena_de_conexion(canon, tmp_path):
    """Canónica en esquema 'sngr_datos' (por options=-csearch_path en la cadena); espejo en public."""
    paqs = list(PAQ.values())
    canon.execute(ddl(paqs, "sngr_datos"))
    dsn_esq = dsn("consumo_test_canon") + "?options=-csearch_path%3Dsngr_datos"
    with repo.conectar(dsn_esq, "canon-esquema") as c2:
        assert repo.verificar_tablas(c2, "canon-esquema", paqs) == "sngr_datos"
        correr(c2, tmp_path, Fake(), 8143, {"nucleoFamiliarId": "4925"}, cascada=False)
        r = esp.sincronizar(c2, "e1", dsn("consumo_test_espejo"), paqs)
        assert r.ok and r.cargas[MIE] == 1
    assert q(canon, "SELECT count(*) FROM sngr_datos.sngr02_miembro_familiar") == [(2,)]
    assert q(canon, "SELECT count(*) FROM public.sngr02_miembro_familiar") == [(0,)]
    with repo.conectar(dsn("consumo_test_espejo"), "e1") as e:
        assert q(e, "SELECT count(*) FROM public.sngr02_miembro_familiar") == [(2,)]


def test_esquema_inexistente_o_sin_tablas_se_explica(canon):
    paqs = list(PAQ.values())
    with repo.conectar(dsn("consumo_test_canon") + "?options=-csearch_path%3Dno_existe", "x") as c2:
        with pytest.raises(repo.ErrorBD, match="search_path"):
            repo.verificar_tablas(c2, "x", paqs)
    canon.execute("CREATE SCHEMA vacio")
    with repo.conectar(dsn("consumo_test_canon") + "?options=-csearch_path%3Dvacio", "x") as c2:
        with pytest.raises(repo.ErrorBD, match="faltan tablas"):
            repo.verificar_tablas(c2, "x", paqs)


def test_espejo_caido_no_afecta_canon(canon):
    r = esp.sincronizar(canon, "malo", "postgresql://x@127.0.0.1:1/nada", list(PAQ.values()))
    assert not r.ok and r.error


def test_comentarios_en_bd(canon):
    sin = q(canon, """SELECT c.relname, a.attname
                      FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                      JOIN pg_namespace n ON n.oid = c.relnamespace
                      WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
                        AND col_description(c.oid, a.attnum) IS NULL""")
    assert sin == []
    assert q(canon, f"SELECT obj_description('{MIE}'::regclass) IS NOT NULL") == [(True,)]


# ---------------------------------------------------------------- prueba de conexiones

def test_diagnostico_bases_listas(canon):
    chequeos = repo.diagnosticar(canon, list(PAQ.values()))
    assert all(ch.ok for ch in chequeos), [ch.texto for ch in chequeos if not ch.ok]
    assert any("Esquema de trabajo: public" in ch.texto for ch in chequeos)


def test_diagnostico_detecta_tabla_faltante_y_permisos(canon):
    canon.execute(f"DROP TABLE {MIE}")
    canon.execute("DROP ROLE IF EXISTS consumo_test_lector")
    canon.execute("CREATE ROLE consumo_test_lector LOGIN")
    canon.execute(f"GRANT SELECT ON {NUC} TO consumo_test_lector")
    try:
        with repo.conectar(dsn("consumo_test_canon").replace("postgres@", "consumo_test_lector@"), "x") as c2:
            malos = {ch.texto: ch.que_hacer for ch in repo.diagnosticar(c2, list(PAQ.values())) if not ch.ok}
        assert any("no existe" in t for t in malos)
        permiso = next(q for t, q in malos.items() if "permiso INSERT" in t)
        assert permiso.startswith("GRANT SELECT, INSERT, UPDATE ON public.sngr01_nucleo_familiar")
    finally:
        canon.execute(f"REVOKE ALL ON {NUC} FROM consumo_test_lector")
        canon.execute("DROP ROLE consumo_test_lector")


def test_comando_conexiones(canon, tmp_path, monkeypatch, capsys):
    from consumo import cli
    monkeypatch.chdir(tmp_path)
    for k, v in {"DATALAKE_DSN": dsn("consumo_test_canon"), "REPLICAS": "srv02,srv03",
                 "REPLICA_SRV02": dsn("consumo_test_espejo"),
                 "REPLICA_SRV03": "postgresql://nadie:secreta@127.0.0.1:1/nada",
                 "DIR_LOGS": str(tmp_path)}.items():
        monkeypatch.setenv(k, v)
    assert cli.main(["conexiones"]) == cli.CON_ERRORES
    salida = capsys.readouterr().out
    assert "réplica srv02" in salida and "No se pudo conectar" in salida
    assert "secreta" not in salida          # la clave nunca se muestra
    monkeypatch.setenv("REPLICAS", "srv02")
    assert cli.main(["conexiones"]) == cli.OK


def test_evento_8145_se_guarda_y_cuadra_con_nucleos(canon, tmp_path):
    """8145 = cabecera del evento (respuesta real, sin datos personales). total_nucleos cuadra con sngr01."""
    f = Fake()
    f.respuestas[(8145, "2023-1803")] = (200, (FIX / "8145_evento_ok.xml").read_bytes())
    k = correr(canon, tmp_path, f, 8145, {"codigoEvento": "2023-1803"})   # 8145 -> 8144 -> 8143 (x3)
    assert k.errores == 1   # solo el fault 13 del núcleo 9999
    assert q(canon, "SELECT codigo_evento, codigo_evento_fuente, evento_id, tipo_evento, total_nucleos, "
                    "(fecha_ocurrencia AT TIME ZONE 'UTC')::date::text, version FROM sngr03_evento") == \
        [("2023-1803", "2023-1803", 102, "Sismo", 1089, "2023-03-18", 1)]
    # control de completitud: el fixture 8144 es reducido (3 núcleos); en la fuente real son 1089
    assert q(canon, "SELECT e.total_nucleos, count(n.*) FROM sngr03_evento e "
                    "JOIN sngr01_nucleo_familiar n USING (codigo_evento) GROUP BY 1") == [(1089, 3)]
    # repetir -> sin cambios en el evento
    k = correr(canon, tmp_path, f, 8145, {"codigoEvento": "2023-1803"}, cascada=False)
    assert (k.nuevas, k.sin_cambios) == (0, 1)


def test_sql_de_enlace_del_diccionario_funciona(canon, tmp_path):
    """La consulta de ejemplo publicada en el diccionario se ejecuta y une evento -> núcleos -> personas."""
    from consumo.diccionario import ENLACE_SQL, ENLACE_SQL_VIGENTE
    f = Fake()
    f.respuestas[(8145, "2023-1803")] = (200, (FIX / "8145_evento_ok.xml").read_bytes())
    correr(canon, tmp_path, f, 8145, {"codigoEvento": "2023-1803"})
    assert "ended_at" not in ENLACE_SQL_VIGENTE and q(canon, ENLACE_SQL_VIGENTE) == q(canon, ENLACE_SQL)
    (fila,) = q(canon, ENLACE_SQL)
    assert fila[:4] == ("2023-1803", "Sismo", 1089, 3) and fila[4] > 0
