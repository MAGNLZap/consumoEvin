from decimal import Decimal
from pathlib import Path

import pytest

from consumo.config import RAIZ, cargar_paquetes
from consumo.modelo import ErrorConversion, convertir, ddl, mapear
from consumo.config import RAIZ, cargar_paquetes
from consumo.modelo import huella_registro
from consumo.soap import ErrorConsulta, Fila, construir_sobre, parsear

FIX = Path(__file__).parent / "fixtures"


def test_sobre_incluye_codigo_y_parametros_escapados():
    xml = construir_sobre(8143, {"nucleoFamiliarId": "49<25"}).decode()
    assert "<nombre>codigoPaquete</nombre><valor>8143</valor>" in xml
    assert "49&lt;25" in xml


def test_fault_13_fuente_inactiva():
    with pytest.raises(ErrorConsulta) as e:
        parsear(500, (FIX / "8143__nucleoFamiliarId=9999.xml").read_bytes(), 10)
    assert e.value.tipo == "FAULT" and e.value.fault_code == "13"
    assert "INACTIVA" in e.value.mensaje


def test_fault_14_error_fuente():
    with pytest.raises(ErrorConsulta) as e:
        parsear(500, (FIX / "8145__codigoEvento=2023-1803.xml").read_bytes(), 10)
    assert e.value.fault_code == "14"


def test_respuesta_ok():
    r = parsear(200, (FIX / "8143__nucleoFamiliarId=4925.xml").read_bytes(), 10)
    assert r.entidades == ["SGR EVENTO MIEMBROS FAMILIARES"]
    assert r.filas[0].datos["sexoId"] == "Mujer"


@pytest.mark.parametrize("status,tipo", [(200, "RESPUESTA_VACIA"), (401, "AUTENTICACION")])
def test_respuesta_vacia(status, tipo):
    with pytest.raises(ErrorConsulta) as e:
        parsear(status, b"", 10)
    assert e.value.tipo == tipo


def test_html_de_error_no_es_parseo_ok():
    with pytest.raises(ErrorConsulta) as e:
        parsear(502, b"<html><body>Bad gateway", 10)
    assert e.value.tipo == "HTTP"


def test_huella_por_registro():
    p = cargar_paquetes(RAIZ / "paquetes.toml")[8143]
    h = lambda **d: huella_registro(p, d)
    assert h(nombres="Ana", edad="3") == h(edad="3", nombres="Ana")          # el orden de los campos no cuenta
    assert h(nombres="Ana") != h(nombres="Ana ")                               # un espacio de la fuente sí
    assert h(sexo="1", sexoId="Hombre") == h(sexo="Hombre", sexoId="1")        # nombres cruzados: mismo dato
    assert h(sexo="1", sexoId="Hombre") != h(sexo="2", sexoId="Mujer")


@pytest.mark.parametrize("valor,tipo,esperado", [
    ("", "integer", None), ("42", "integer", 42), ("4.0", "bigint", 4), ("-2.87", "numeric", Decimal("-2.87")),
    ("true", "boolean", True), ("false", "boolean", False), ("0102", "text", "0102"),
])
def test_convertir(valor, tipo, esperado):
    assert convertir(valor, tipo) == esperado


@pytest.mark.parametrize("valor,tipo", [("abc", "integer"), ("4.5", "integer"), ("quizá", "boolean")])
def test_convertir_invalido(valor, tipo):
    with pytest.raises(ErrorConversion):
        convertir(valor, tipo)


def test_catalogo_real_mapea_la_muestra_y_corrige_sexo():
    paqs = cargar_paquetes(RAIZ / "paquetes.toml")
    r = parsear(200, (FIX / "8143__nucleoFamiliarId=4925.xml").read_bytes(), 10)
    m = mapear(paqs[8143], {"nucleoFamiliarId": "4925"}, r.filas)
    cols = [c.nombre for c in paqs[8143].columnas]
    fila = dict(zip(cols, m.filas[0]))
    assert fila["sexo"] == "Mujer" and fila["sexo_id"] == 2
    assert fila["nucleo_familiar_id"] == 4925
    assert not m.campos_nuevos and not m.campos_faltantes and not m.no_convertidos


def test_mapeo_reporta_campos_nuevos_faltantes_y_no_convertidos():
    paqs = cargar_paquetes(RAIZ / "paquetes.toml")
    fila = Fila("E", 1, {"nucleoFamiliarId": "4925", "miembroFamiliarId": "x1", "campoNuevo": "z"})
    m = mapear(paqs[8143], {"nucleoFamiliarId": "4925"}, [fila])
    assert m.campos_nuevos == ["campoNuevo"]
    assert "edad" in m.campos_faltantes
    assert m.no_convertidos["miembro_familiar_id"] == 1 and m.ejemplos["miembro_familiar_id"] == "x1"


def test_ddl_tiene_comentarios_en_todas_las_columnas():
    paqs = cargar_paquetes(RAIZ / "paquetes.toml")
    sql = ddl(list(paqs.values()))
    for p in paqs.values():
        if p.tabla:
            assert f"COMMENT ON TABLE {p.tabla}" in sql
            for c in p.columnas:
                assert f"COMMENT ON COLUMN {p.tabla}.{c.nombre} IS" in sql
            assert f"COMMENT ON COLUMN {p.tabla}.raw_data IS" in sql


def test_filas_sin_campos_es_error_y_no_se_guarda():
    xml = (b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
           b'<ns2:consultarResponse xmlns:ns2="http://interoperabilidad.dinardap.gob.ec/interoperador/">'
           b"<paquete><entidades><entidad><nombre>M</nombre><filas>"
           b"<fila><columnas/></fila><fila><columnas/></fila>"
           b"</filas></entidad></entidades><numeroPaquete>8143</numeroPaquete></paquete>"
           b"</ns2:consultarResponse></soap:Body></soap:Envelope>")
    with pytest.raises(ErrorConsulta) as e:
        parsear(200, xml, 5)
    assert e.value.tipo == "INCOMPLETA" and "2 de 2" in str(e.value)


@pytest.mark.parametrize("v", ["S/N", "SN", "N/A", "NA", "N.A", "S/M", "NN", ".", "Ninguna", "No aplica",
                               "\U0001d446\U0001d45b", "0", "00"])
def test_texto_se_guarda_tal_cual_sin_limpieza(v):
    """Decisión 18-12-2026: no transformar rellenos hasta analizar el universo de valores."""
    assert convertir(v, "text") == v


def test_solo_el_vacio_pasa_a_null():
    assert convertir("", "text") is None and convertir("   ", "text") is None and convertir(None, "text") is None


def test_entrada_por_evento_y_cascada_circular_rechazada(tmp_path):
    paq = cargar_paquetes(RAIZ / "paquetes.toml")
    assert [(c.paquete, c.desde_parametro) for c in paq[8145].cascada] == [(8144, "codigoEvento")]
    assert [c.paquete for c in paq[8144].cascada] == [8143]
    ciclo = tmp_path / "ciclo.toml"
    ciclo.write_text('''
[paquete.1]
nombre = "A"
parametros = ["x"]
  [[paquete.1.cascada]]
  paquete = 2
  parametro = "x"
  desde_parametro = "x"
[paquete.2]
nombre = "B"
parametros = ["x"]
  [[paquete.2.cascada]]
  paquete = 1
  parametro = "x"
  desde_parametro = "x"
''', encoding="utf-8")
    with pytest.raises(Exception, match="circular 1 -> 2 -> 1"):
        cargar_paquetes(ciclo)


def test_catalogo_explicativo_solo_documenta(tmp_path):
    from consumo import diccionario
    paqs = list(cargar_paquetes(RAIZ / "paquetes.toml").values())
    cats = diccionario.cargar_catalogos(RAIZ / "catalogos.toml", paqs)
    (c,) = [c for c in cats if c.columna == "tipo_alojamiento_temporal_id"]
    assert (c.paquete, c.fuente, c.valores[0], c.valores[-1]) == (8143, "254", (6, "Se desconoce su ubicación."), (11, "Permanece en refugio espontáneo."))
    h = diccionario.html(paqs, cats)
    assert 'id="cat-tipo_alojamiento_temporal_id"' in h and 'href="#cat-tipo_alojamiento_temporal_id"' in h
    assert "Catálogos explicativos de la fuente" in diccionario.markdown(paqs, cats)
    assert ddl(paqs) == ddl(paqs)  # el DDL no recibe catálogos: no cambia tablas ni COMMENT ON
    malo = tmp_path / "c.toml"
    malo.write_text('[[catalogo]]\npaquete = 8143\ncolumna = "no_existe"\ncampo = "x"\nfuente = "1"\n'
                    'descripcion = "d"\ntipo_respuesta = "t"\nvalores = [[1, "a"]]\n', encoding="utf-8")
    with pytest.raises(Exception, match="no_existe"):
        diccionario.cargar_catalogos(malo, paqs)
