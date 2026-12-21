"""Protecciones anti-bloqueo: pausa, tope por minuto, reintentos y freno de emergencia (sin BD, reloj simulado)."""

import dataclasses
import json

import pytest

from consumo.config import RAIZ, Config, cargar_paquetes
from consumo.consola import Consola
from consumo.proceso import FrenoEmergencia, Proceso
from consumo.ritmo import Ritmo, TransporteProtegido
from consumo.soap import ErrorConsulta


class Reloj:
    def __init__(self):
        self.t = 1000.0
        self.dormido = []

    def ahora(self):
        return self.t

    def dormir(self, s):
        self.dormido.append(round(s, 3))
        self.t += s


class Guion:
    """Transporte que responde según una lista de resultados (tupla status/xml o excepción)."""

    def __init__(self, resultados, reloj, dura=0.2):
        self.resultados, self.reloj, self.dura = list(resultados), reloj, dura
        self.inicios = []

    def enviar(self, paquete, params):
        self.inicios.append(self.reloj.t)
        self.reloj.t += self.dura
        r = self.resultados.pop(0) if len(self.resultados) > 1 else self.resultados[0]
        if isinstance(r, Exception):
            raise r
        return r


OK = (200, b"<ok/>")
FAULT = (500, b"<Fault/>")


def proteger(guion, reloj, **kw):
    return TransporteProtegido(guion, Ritmo(**kw), reloj=reloj.ahora, dormir=reloj.dormir)


def test_pausa_minima_entre_inicios():
    r = Reloj()
    g = Guion([OK], r, dura=0.05)
    t = proteger(g, r, pausa_seg=0.3)
    for _ in range(4):
        t.enviar(8143, {"x": "1"})
    difs = [b - a for a, b in zip(g.inicios, g.inicios[1:])]
    assert all(d >= 0.3 - 1e-9 for d in difs)


def test_tope_por_minuto():
    r = Reloj()
    g = Guion([OK], r, dura=0.0)
    t = proteger(g, r, pausa_seg=0.1, max_por_minuto=10)
    for _ in range(25):
        t.enviar(8143, {"x": "1"})
    for i in range(len(g.inicios)):
        ventana = [x for x in g.inicios if g.inicios[i] <= x < g.inicios[i] + 60]
        assert len(ventana) <= 10


def test_reintenta_saturacion_y_luego_responde():
    r = Reloj()
    g = Guion([(503, b""), (503, b""), OK], r)
    t = proteger(g, r, reintentos=2)
    assert t.enviar(8143, {"x": "1"}) == OK
    assert len(g.inicios) == 3 and t.reintentos_hechos == 2
    assert 5.0 in r.dormido and 20.0 in r.dormido


def test_no_reintenta_fault_del_dato():
    r = Reloj()
    g = Guion([FAULT], r)
    t = proteger(g, r)
    assert t.enviar(8143, {"x": "1"}) == FAULT
    assert len(g.inicios) == 1


def test_red_agota_reintentos_y_propaga():
    r = Reloj()
    g = Guion([ErrorConsulta("RED", "timeout")], r)
    t = proteger(g, r, reintentos=2)
    with pytest.raises(ErrorConsulta):
        t.enviar(8143, {"x": "1"})
    assert len(g.inicios) == 3


def test_no_reintenta_autenticacion():
    r = Reloj()
    g = Guion([ErrorConsulta("AUTENTICACION", "401")], r)
    with pytest.raises(ErrorConsulta):
        proteger(g, r).enviar(8143, {"x": "1"})
    assert len(g.inicios) == 1


# ---------------------------------------------------------------- freno de emergencia (proceso)

PAQ = cargar_paquetes(RAIZ / "paquetes.toml")


def proceso(tmp_path, transporte, freno=3):
    cfg = Config(url="", usuario="", clave="", timeout=1, ca_bundle=None, db_canon=None, espejos={},
                 dir_logs=tmp_path, dir_muestras=tmp_path, simulado_dir=None, paquetes=PAQ)
    return Proceso(cfg, Consola(tmp_path), transporte, None, "t", cascada=False, limite_cascada=None,
                   freno_errores=freno)


class Siempre:
    def __init__(self, err):
        self.err, self.n = err, 0

    def enviar(self, paquete, params):
        self.n += 1
        raise self.err


def test_freno_tras_errores_de_servicio_seguidos(tmp_path):
    t = Siempre(ErrorConsulta("RED", "conexión rechazada"))
    p = proceso(tmp_path, t, freno=3)
    p.ejecutar(PAQ[8143], {"nucleoFamiliarId": "1"})
    p.ejecutar(PAQ[8143], {"nucleoFamiliarId": "2"})
    with pytest.raises(FrenoEmergencia):
        p.ejecutar(PAQ[8143], {"nucleoFamiliarId": "3"})
    assert t.n == 3


def test_faults_del_dato_no_activan_freno(tmp_path):
    xml = (RAIZ / "tests" / "fixtures" / "8143__nucleoFamiliarId=9999.xml").read_bytes()

    class Fault13:
        def enviar(self, paquete, params):
            return 500, xml

    p = proceso(tmp_path, Fault13(), freno=2)
    for i in range(6):
        p.ejecutar(PAQ[8143], {"nucleoFamiliarId": str(i)})
    assert p.cont.errores == 6


def test_credenciales_invalidas_detienen_de_inmediato(tmp_path):
    t = Siempre(ErrorConsulta("AUTENTICACION", "401"))
    with pytest.raises(FrenoEmergencia):
        proceso(tmp_path, t, freno=5).ejecutar(PAQ[8143], {"nucleoFamiliarId": "1"})
    assert t.n == 1


# ---------------------------------------------------------------- reintento diferido (fallos momentáneos)

F05 = (500, b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body><soap:Fault>'
            b"<faultcode>soap:Server</faultcode><faultstring></faultstring><detail>"
            b'<ns2:consultarFault xmlns:ns2="http://interoperabilidad.dinardap.gob.ec/interoperador/">'
            b"<faultCode>05</faultCode><faultMessageUser>05:ERROR NO DETERMINADO</faultMessageUser>"
            b"</ns2:consultarFault></detail></soap:Fault></soap:Body></soap:Envelope>")
RESP_OK = (200, (RAIZ / "tests" / "fixtures" / "8144__codigoEvento=2023-1803.xml").read_bytes())
F14 = (500, (RAIZ / "tests" / "fixtures" / "8145__codigoEvento=2023-1803.xml").read_bytes())


# Paquete sin tabla: el proceso no toca la BD (estos tests corren sin PostgreSQL).
SIN_TABLA = dataclasses.replace(PAQ[8145], tabla=None, columnas=[], clave=())


class Secuencia:
    def __init__(self, *resp):
        self.resp, self.n = list(resp), 0

    def enviar(self, paquete, params):
        self.n += 1
        return self.resp.pop(0) if len(self.resp) > 1 else self.resp[0]


def test_fault_05_se_recupera_en_reintento_diferido(tmp_path):
    t, esperas, reloj = Secuencia(F05, RESP_OK), [], [100.0]
    p = proceso(tmp_path, t)
    p.reloj = lambda: reloj[0]
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})     # falla en t=100
    assert p.cont.errores == 1 and len(p.pendientes) == 1
    reloj[0] = 110.0                                   # la cascada siguió 10 s más
    p.reintentar_pendientes(60, dormir=esperas.append)
    assert esperas == [50] and t.n == 2                # solo lo que falta para cumplir 60 s desde el fallo
    assert p.cont.errores == 0 and p.cont.recuperadas == 1 and p.cont.errores_detalle == []


def test_fault_05_persistente_se_reintenta_una_sola_vez_y_cuenta_un_error(tmp_path):
    t = Secuencia(F05)
    p = proceso(tmp_path, t)
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    p.reintentar_pendientes(60, dormir=lambda s: None)
    p.reintentar_pendientes(60, dormir=lambda s: None)   # no queda nada pendiente
    assert t.n == 2 and p.cont.errores == 1 and len(p.cont.errores_detalle) == 1 and p.cont.recuperadas == 0


def fault14(mensaje: str) -> tuple[int, bytes]:
    return (500, ('<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body><soap:Fault>'
                  "<faultcode>soap:Server</faultcode><faultstring></faultstring><detail>"
                  '<ns2:consultarFault xmlns:ns2="http://interoperabilidad.dinardap.gob.ec/interoperador/">'
                  f"<faultCode>14</faultCode><faultString>{mensaje}</faultString>"
                  f"<faultMessageUser>{mensaje}</faultMessageUser>"
                  "</ns2:consultarFault></detail></soap:Fault></soap:Body></soap:Envelope>").encode())


F14_SNGR = fault14('14:ERROR INESPERADO[{"type":"https://tools.ietf.org/html/rfc7231#section-6.6.1",'
                   '"title":"An error occurred","status":500}]')
F14_NO_EXISTE = fault14("14:ERROR INESPERADO[01:LA FUENTE NO DEVOLVIÓ DATOS[ Mensaje de la fuente "
                        "&quot;No existe evento con el código ingresado.&quot;]]")
F14_OTRO = fault14("14:ERROR INESPERADO[org.apache.cxf.jaxrs.client.ClientWebApplicationException]")


def test_error_de_la_sngr_se_reintenta_en_varias_rondas(tmp_path):
    # decisión del usuario (21-12-2026): el fault 14 de la SNGR (JSON / 404) es intermitente y se reintenta
    for fixture in (F14, F14_SNGR):
        t = Secuencia(fixture, fixture, RESP_OK)
        p = proceso(tmp_path, t)
        p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
        p.reintentar_pendientes(20, dormir=lambda s: None, rondas=3)
        assert t.n == 3 and p.cont.errores == 0 and p.cont.recuperadas == 1 and p.pendientes == []


def test_tras_la_ultima_ronda_queda_un_solo_error(tmp_path):
    t = Secuencia(F14_SNGR)
    p = proceso(tmp_path, t)
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    p.reintentar_pendientes(20, dormir=lambda s: None, rondas=3)
    assert t.n == 4 and p.cont.errores == 1 and len(p.cont.errores_detalle) == 1 and p.pendientes == []


def test_no_existe_no_es_error_ni_se_reintenta(tmp_path):
    t = Secuencia(F14_NO_EXISTE)
    p = proceso(tmp_path, t)
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    p.reintentar_pendientes(20, dormir=lambda s: 1 / 0, rondas=3)   # no debe esperar
    assert t.n == 1 and p.cont.errores == 0 and p.cont.no_existe == 1 and p.pendientes == []
    eventos = [json.loads(x) for x in next(tmp_path.glob("procesos_*.jsonl"))
               .read_text(encoding="utf-8").splitlines()]
    assert [e["resultado"] for e in eventos if e.get("clave")] == ["NO_EXISTE"]


def test_otro_fault_14_no_se_reintenta(tmp_path):
    t = Secuencia(F14_OTRO)
    p = proceso(tmp_path, t)
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    p.reintentar_pendientes(20, dormir=lambda s: 1 / 0, rondas=3)   # no debe esperar
    assert t.n == 1 and p.cont.errores == 1 and p.pendientes == []


def test_fault_sin_codigo_se_reintenta(tmp_path):
    sin_codigo = (500, b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>'
                       b"<soap:Fault><faultcode>soap:Server</faultcode><faultstring>java.lang.String cannot be "
                       b"cast to ec.gob.dinardap.interoperabilidad.interoperador.Paquete</faultstring>"
                       b"</soap:Fault></soap:Body></soap:Envelope>")
    t = Secuencia(sin_codigo, RESP_OK)
    p = proceso(tmp_path, t)
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    p.reintentar_pendientes(60, dormir=lambda s: None)
    assert t.n == 2 and p.cont.recuperadas == 1 and p.cont.errores == 0


def test_reintento_diferido_no_espera_si_el_fallo_ya_cumplio_el_plazo(tmp_path):
    t, reloj = Secuencia(F05, RESP_OK), [100.0]
    p = proceso(tmp_path, t)
    p.reloj = lambda: reloj[0]
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    reloj[0] = 175.0                                     # ya pasaron 75 s desde el fallo
    p.reintentar_pendientes(60, dormir=lambda s: 1 / 0)  # no debe esperar
    assert t.n == 2 and p.cont.recuperadas == 1 and p.espera_diferida_s == 0


def test_la_espera_la_define_el_fallo_mas_reciente(tmp_path):
    t, esperas, reloj = Secuencia(F05, F05, RESP_OK), [], [100.0]
    p = proceso(tmp_path, t)
    p.reloj = lambda: reloj[0]
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})     # falla en t=100
    reloj[0] = 150.0
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-2"})     # falla en t=150
    reloj[0] = 160.0
    p.reintentar_pendientes(60, dormir=esperas.append)
    assert esperas == [50]                             # X-2 necesita 50 s más; X-1 ya cumplió


def test_error_registra_su_duracion(tmp_path):
    import json
    p = proceso(tmp_path, Secuencia(F14))
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    ev = [json.loads(x) for f in tmp_path.glob("procesos_*.jsonl") for x in f.read_text(encoding="utf-8").splitlines()]
    (err,) = [e for e in ev if e.get("resultado") == "ERROR"]
    assert isinstance(err["duracion_ms"], int) and err["duracion_ms"] >= 0


class Registro(Secuencia):
    def __init__(self, *r):
        super().__init__(*r)
        self.llamadas = []

    def enviar(self, paquete, params):
        self.llamadas.append((paquete, *params.values()))
        return super().enviar(paquete, params)


def test_cascada_omite_fallidos_persistentes(tmp_path):
    from datetime import datetime
    t = Registro(RESP_OK, F14)
    nucleos = dataclasses.replace(PAQ[8144], tabla=None)   # sin BD; la cascada a 8143 sigue igual
    p = proceso(tmp_path, t)
    p.cascada = True
    p.omitir = {"8143|nucleoFamiliarId=4925": datetime(2099, 1, 1)}
    p.ejecutar(nucleos, {"codigoEvento": "X-1"})
    assert t.llamadas == [(8144, "X-1"), (8143, "4903"), (8143, "9999")]
    assert p.omitidas == ["8143|nucleoFamiliarId=4925"]


def test_consulta_directa_no_se_omite(tmp_path):
    from datetime import datetime
    t = Registro(F14)
    p = proceso(tmp_path, t)
    p.omitir = {"8143|nucleoFamiliarId=4925": datetime(2099, 1, 1)}
    p.ejecutar(PAQ[8143], {"nucleoFamiliarId": "4925"})   # pedida a mano: se consulta igual
    assert t.llamadas == [(8143, "4925")] and p.omitidas == []


def test_sin_respuesta_se_intenta_una_vez_sin_rondas(tmp_path):
    t = Secuencia(F14_SNGR)
    p = proceso(tmp_path, t)
    p.sin_respuesta = {"8145|codigoEvento=X-1"}
    p.ejecutar(SIN_TABLA, {"codigoEvento": "X-1"})
    p.reintentar_pendientes(20, dormir=lambda s: 1 / 0, rondas=3)   # no debe esperar
    assert t.n == 1 and p.cont.errores == 1 and p.pendientes == []
