import json
from datetime import date
from pathlib import Path

from consumo import explorar as ex
from consumo.soap import ErrorConsulta

FIX = Path(__file__).parent / "fixtures"
EXISTE_XML = (FIX / "8145_evento_ok.xml").read_bytes()          # 2023-1803, ocurrió el 2023-03-18
NO_EXISTE_XML = (FIX / "8145__codigoEvento=2023-1802.xml").read_bytes()
CAIDA_404_XML = (FIX / "8145__codigoEvento=2023-1803.xml").read_bytes()   # fault 14 con JSON 404
INACTIVA_XML = (FIX / "8143__nucleoFamiliarId=9999.xml").read_bytes()     # fault 13


class Falso:
    """Transporte que responde según el código; lo no listado = no existe."""

    def __init__(self, respuestas: dict[str, bytes] | None = None):
        self.respuestas = respuestas or {}
        self.pedidos: list[str] = []

    def enviar(self, paquete, parametros):
        cod = parametros["codigoEvento"]
        self.pedidos.append(cod)
        xml = self.respuestas.get(cod, NO_EXISTE_XML)
        if xml == "RED":
            raise ErrorConsulta("RED", "timeout")
        return (500 if b"Fault>" in xml else 200), xml


def _correr(tmp_path, transporte, candidatos, **kw):
    ruta = tmp_path / "exploracion_8145.jsonl"
    return ex.explorar(transporte, 8145, "codigoEvento", candidatos, ruta, **kw), ruta


def test_candidatos_por_fechas_formato_dia_mes():
    cs = ex.candidatos_por_fechas(date(2023, 3, 17), date(2023, 3, 19))
    assert [c.codigo for c in cs] == ["2023-1703", "2023-1803", "2023-1903"]
    assert cs[1].fecha == date(2023, 3, 18)


def test_candidatos_por_serie():
    assert [c.codigo for c in ex.candidatos_por_serie("2026-{:04d}", 1, 3)] == ["2026-0001", "2026-0002", "2026-0003"]
    assert [c.codigo for c in ex.candidatos_por_serie("2026-{}", 9, 10)] == ["2026-9", "2026-10"]
    assert [c.codigo for c in ex.candidatos_por_serie("2026-{:04d}", 2500, 2530, 10)] == \
        ["2026-2500", "2026-2510", "2026-2520", "2026-2530"]
    import pytest
    with pytest.raises(ValueError):
        ex.candidatos_por_serie("2026-0001", 1, 2)      # sin hueco
    with pytest.raises(ValueError):
        ex.candidatos_por_serie("2026-{:04d}", 5, 1)


def test_no_existe_se_anota_corto(tmp_path):
    _, ruta = _correr(tmp_path, Falso(), [ex.Candidato("2026-0001")])
    reg = json.loads(ruta.read_text(encoding="utf-8"))
    assert reg["resultado"] == "NO_EXISTE" and "mensaje" not in reg and "fecha_candidata" not in reg


def test_rango_anio_no_pasa_de_hoy():
    assert ex.rango_anio(2026, date(2026, 12, 19)) == (date(2026, 1, 1), date(2026, 12, 19))
    assert ex.rango_anio(2025, date(2026, 12, 19)) == (date(2025, 1, 1), date(2025, 12, 31))


def test_no_existe_se_distingue_de_caida_404():
    def err(xml):
        from consumo.soap import parsear
        try:
            parsear(500, xml, 1)
        except ErrorConsulta as e:
            return e
    assert ex.clasificar_error(err(NO_EXISTE_XML)) == ex.NO_EXISTE
    assert ex.clasificar_error(err(CAIDA_404_XML)) == ex.ERROR
    assert ex.clasificar_error(err(INACTIVA_XML)) == ex.PARADA
    assert ex.clasificar_error(ErrorConsulta("AUTENTICACION", "x")) == ex.PARADA


def test_encuentra_evento_y_verifica_fecha(tmp_path):
    t = Falso({"2023-1803": EXISTE_XML})
    r, ruta = _correr(tmp_path, t, ex.candidatos_por_fechas(date(2023, 3, 17), date(2023, 3, 19)))
    assert r.consultados == 3 and r.por_resultado == {"NO_EXISTE": 2, "EXISTE": 1} and not r.parada
    regs = [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines()]
    hallado = next(x for x in regs if x["resultado"] == "EXISTE")
    assert hallado["fecha_coincide"] is True and hallado["datos"]["idEvento"] == "102"
    s = ex.resumen(regs)
    assert s["coinciden"] == 1 and s["comparables"] == 1 and len(s["encontrados"]) == 1


def test_reanuda_sin_repetir_y_respeta_max(tmp_path):
    cands = ex.candidatos_por_fechas(date(2026, 1, 1), date(2026, 1, 10))
    t = Falso()
    r1, ruta = _correr(tmp_path, t, cands, maximo=4)
    assert r1.consultados == 4 and r1.pendientes == 6
    r2, _ = _correr(tmp_path, t, cands, maximo=50)
    assert r2.omitidos == 4 and r2.consultados == 6
    assert len(t.pedidos) == len(set(t.pedidos)) == 10      # nunca se repite un código


def test_muchos_no_existe_no_frenan(tmp_path):
    r, _ = _correr(tmp_path, Falso(), ex.candidatos_por_fechas(date(2026, 1, 1), date(2026, 1, 31)))
    assert r.consultados == 31 and r.parada is None


def test_fault_13_detiene_de_inmediato(tmp_path):
    t = Falso({"2026-0102": INACTIVA_XML})               # 2026-02-01 en formato día-mes
    r, _ = _correr(tmp_path, t, ex.candidatos_por_fechas(date(2026, 1, 31), date(2026, 2, 5)))
    assert r.consultados == 2 and r.parada and r.pendientes == 4


def test_fallas_seguidas_frenan_y_se_reintentan_al_relanzar(tmp_path):
    cands = ex.candidatos_por_fechas(date(2026, 1, 1), date(2026, 1, 5))
    t = Falso({c.codigo: CAIDA_404_XML for c in cands[:3]})
    r, ruta = _correr(tmp_path, t, cands, errores_seguidos=3)
    assert r.consultados == 3 and r.parada and r.por_resultado == {"ERROR": 3}
    t.respuestas = {}                                     # la fuente se recuperó
    r2, _ = _correr(tmp_path, t, cands)
    assert r2.consultados == 5 and r2.omitidos == 0      # los ERROR no son definitivos: se vuelven a consultar


def test_codigos_manuales_sin_duplicados(tmp_path):
    t = Falso()
    r, _ = _correr(tmp_path, t, [ex.Candidato("2026-0101-1"), ex.Candidato("2026-0101-1")])
    assert r.consultados == 1 and t.pedidos == ["2026-0101-1"]


def test_csv_una_fila_por_codigo_con_campos_del_evento(tmp_path):
    t = Falso({"2023-1803": EXISTE_XML})
    _, ruta = _correr(tmp_path, t, ex.candidatos_por_fechas(date(2023, 3, 17), date(2023, 3, 18)))
    csv = tmp_path / "x.csv"
    assert ex.exportar_csv(ex.leer(ruta), csv) == 2
    lineas = csv.read_text(encoding="utf-8-sig").splitlines()
    assert lineas[0].startswith("codigo;resultado;")
    fila = dict(zip(lineas[0].split(";"), lineas[2].split(";")))
    assert fila["codigo"] == "2023-1803" and fila["idEvento"] == "102" and fila["fecha_coincide"] == "sí"
    assert fila["tipoEvento"] == "Sismo"


def test_resumen_toma_el_resultado_definitivo(tmp_path):
    regs = [{"codigo": "A", "resultado": "ERROR"}, {"codigo": "A", "resultado": "NO_EXISTE"},
            {"codigo": "B", "resultado": "NO_EXISTE"}, {"codigo": "B", "resultado": "ERROR"}]
    s = ex.resumen(regs)
    assert s["codigos"] == 2 and s["conteo"] == {"NO_EXISTE": 2}
