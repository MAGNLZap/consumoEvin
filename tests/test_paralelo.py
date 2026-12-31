"""Consultas de miembros en paralelo: mismo resultado que en secuencia, BD solo desde el hilo principal,
ritmo compartido, retroceso a 1 ante saturación y freno sin hilos colgados (sin PostgreSQL)."""

import dataclasses
import re
import threading
import time

import pytest

from consumo import repositorio as repo
from consumo.config import RAIZ, Config, cargar_paquetes
from consumo.consola import Consola
from consumo.proceso import FrenoEmergencia, Proceso
from consumo.ritmo import Ritmo, TransporteProtegido
from consumo.soap import ErrorConsulta

PAQ = cargar_paquetes(RAIZ / "paquetes.toml")
FIX = RAIZ / "tests" / "fixtures"
XML_8143 = (FIX / "8143__nucleoFamiliarId=4903.xml").read_bytes()
XML_F14 = (FIX / "8143__nucleoFamiliarId=9999.xml").read_bytes()


def xml_nucleos(ids):
    """Respuesta 8144 con la estructura real del fixture y un núcleo por id."""
    base = (FIX / "8144__codigoEvento=2023-1803.xml").read_text(encoding="utf-8")
    fila = re.search(r"<fila>.*?</fila>", base, re.S).group(0)
    filas = "".join(re.sub(r"(nucleoFamiliarId</campo><valor>)\d+", rf"\g<1>{i}", fila) for i in ids)
    return re.sub(r"<filas>.*</filas>", f"<filas>{filas}</filas>", base, flags=re.S).encode("utf-8")


class Fuente:
    """DINARDAP simulado y seguro entre hilos: mide cuántas consultas hay en vuelo a la vez."""

    def __init__(self, ids, falla=lambda i: None, dura=0.02):
        self.nucleos = xml_nucleos(ids)
        self.falla, self.dura = falla, dura
        self.lock = threading.Lock()
        self.en_vuelo = self.max_en_vuelo = 0
        self.llamadas = []

    def enviar(self, paquete, params):
        with self.lock:
            self.en_vuelo += 1
            self.max_en_vuelo = max(self.max_en_vuelo, self.en_vuelo)
            self.llamadas.append((paquete, *params.values()))
        try:
            time.sleep(self.dura)
            if paquete == 8144:
                return 200, self.nucleos
            r = self.falla(params["nucleoFamiliarId"])
            if isinstance(r, Exception):
                raise r
            return r or (200, XML_8143)
        finally:
            with self.lock:
                self.en_vuelo -= 1


@pytest.fixture()
def bd(monkeypatch):
    """Data lake en memoria; registra el hilo de cada escritura."""
    guardado, hilos = [], set()

    def guardar(conn, p, parametros, m, inicio, hijos=(), padre=None):
        hilos.add(threading.current_thread().name)
        guardado.append((p.codigo, *parametros.values()))
        return repo.Resultado("NUEVA_VERSION", len(m.filas),
                              {"nuevos": len(m.filas), "modificados": 0, "terminados": 0, "iguales": 0}, primera=True)

    monkeypatch.setattr(repo, "guardar", guardar)
    return guardado, hilos


def proceso(tmp_path, t, paralelo, freno=5):
    cfg = Config(url="", usuario="", clave="", timeout=1, ca_bundle=None, db_canon=None, espejos={},
                 dir_logs=tmp_path, dir_muestras=tmp_path, simulado_dir=None, paquetes=PAQ,
                 ritmo=Ritmo(paralelo_max=paralelo))
    return Proceso(cfg, Consola(tmp_path), t, None, "t", cascada=True, limite_cascada=None, freno_errores=freno)


def correr(tmp_path, paralelo, ids, falla=lambda i: None, carpeta="x"):
    d = tmp_path / carpeta
    d.mkdir()
    fuente = Fuente(ids, falla)
    p = proceso(d, fuente, paralelo)
    p.ejecutar(PAQ[8144], {"codigoEvento": "2026-00001"})
    eventos = [ln for f in d.glob("procesos_*.jsonl") for ln in f.read_text(encoding="utf-8").splitlines()]
    return p, fuente, eventos


def resumen(p):
    k = p.cont
    return (k.nuevas, k.sin_cambios, k.sin_filas, k.errores, k.filas, k.errores_detalle, p.n)


def test_paralelo_da_el_mismo_resultado_que_en_secuencia_y_guarda_solo_desde_el_hilo_principal(tmp_path, bd):
    guardado, hilos = bd
    ids = [str(1000 + i) for i in range(40)]
    falla = lambda i: (500, XML_F14) if int(i) % 7 == 0 else None   # algunos fault 14 de la fuente
    p1, f1, ev1 = correr(tmp_path, 1, ids, falla, "uno")
    seq = list(guardado)
    guardado.clear()
    p3, f3, ev3 = correr(tmp_path, 3, ids, falla, "tres")

    assert f1.max_en_vuelo == 1 and 2 <= f3.max_en_vuelo <= 3     # de verdad hubo paralelo, y nunca más de 3
    assert guardado == seq and len(seq) == 1 + 40 - 6                # mismas escrituras, en el mismo orden
    assert resumen(p3) == resumen(p1) and p3.cont.errores == 6
    assert hilos == {threading.main_thread().name}                   # la BD solo desde el hilo principal

    def claves(ev):
        import json
        return [(e.get("clave"), e.get("resultado")) for e in map(json.loads, ev) if e.get("resultado")]
    assert claves(ev3) == claves(ev1)                                # logs idénticos y en el mismo orden
    assert sorted(f3.llamadas) == sorted(f1.llamadas)                # ni una consulta de más ni de menos


def test_saturacion_baja_a_una_consulta_a_la_vez(tmp_path, bd):
    ids = [str(2000 + i) for i in range(30)]
    estado = {"saturado": False, "despues": []}

    class Medida(Fuente):
        def enviar(self, paquete, params):
            if estado["saturado"]:
                with self.lock:
                    estado["despues"].append(self.en_vuelo)
            if params.get("nucleoFamiliarId") == "2005" and not estado["saturado"]:
                estado["saturado"] = True
                return 503, b""    # el transporte reintenta y baja el paralelo
            return super().enviar(paquete, params)

    fuente = Medida(ids)
    avisos = []
    t = TransporteProtegido(fuente, Ritmo(pausa_seg=0.0, paralelo_max=3, espera_reintento_seg=(0.0,)),
                            al_degradar=avisos.append)
    p = proceso(tmp_path, t, 3)
    p.ejecutar(PAQ[8144], {"codigoEvento": "2026-00002"})
    assert t.paralelo() == 1 and t.degradaciones == 1 and "saturación" in avisos[0]
    assert p.cont.errores == 0 and p.cont.nuevas == 31                # el 503 se recuperó: nada se perdió
    # tras la señal, lo que llega ya va de a una (como mucho las que estaban en vuelo al momento de bajar)
    assert max(estado["despues"][6:]) == 0


def test_freno_en_paralelo_detiene_sin_guardar_lo_que_estaba_en_vuelo_ni_dejar_hilos(tmp_path, bd):
    guardado, _ = bd
    ids = [str(3000 + i) for i in range(50)]
    fuente = Fuente(ids, falla=lambda i: ErrorConsulta("RED", "conexión rechazada"))
    p = proceso(tmp_path, fuente, 3, freno=3)
    with pytest.raises(FrenoEmergencia):
        p.ejecutar(PAQ[8144], {"codigoEvento": "2026-00003"})
    assert guardado == [(8144, "2026-00003")]                         # solo los núcleos, que respondieron bien
    assert len(fuente.llamadas) <= 1 + 3 + 3                           # se corta enseguida: no sigue consultando
    time.sleep(0.1)
    assert not [h for h in threading.enumerate() if h.name.startswith("consumo")]


def test_ritmo_compartido_entre_hilos():
    reloj = {"t": 0.0}
    lock = threading.Lock()
    inicios = []

    class Interno:
        def enviar(self, paquete, params):
            with lock:
                inicios.append(reloj["t"])
            return 200, b"<ok/>"

    def dormir(s):
        reloj["t"] += s

    t = TransporteProtegido(Interno(), Ritmo(pausa_seg=0.5, max_por_minuto=10, paralelo_max=3),
                            reloj=lambda: reloj["t"], dormir=dormir)
    hilos = [threading.Thread(target=lambda: [t.enviar(8143, {"x": "1"}) for _ in range(10)]) for _ in range(3)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    inicios.sort()
    assert len(inicios) == 30
    assert all(b - a >= 0.5 - 1e-9 for a, b in zip(inicios, inicios[1:]))           # pausa entre todas
    assert all(len([x for x in inicios if a <= x < a + 60]) <= 10 for a in inicios)  # tope por minuto global


def test_paralelo_restablece_tras_la_degradacion():
    reloj = {"t": 0.0}
    avisos = []
    t = TransporteProtegido(object(), Ritmo(paralelo_max=3), al_degradar=avisos.append, reloj=lambda: reloj["t"])
    assert t.paralelo() == 3
    t.degradar("HTTP 503")
    t.degradar("HTTP 503")             # se renueva, no se cuenta dos veces
    assert t.paralelo() == 1 and t.degradaciones == 1
    reloj["t"] += 901
    assert t.paralelo() == 3 and len(avisos) == 2 and "restablecido" in avisos[1]
    uno = TransporteProtegido(object(), Ritmo(paralelo_max=1))
    uno.degradar("x")
    assert uno.paralelo() == 1 and uno.degradaciones == 0              # con 1 no hay nada que bajar


def test_config_limita_el_paralelo(monkeypatch):
    from consumo import config
    for malo in ("0", "4"):
        with pytest.raises(config.ErrorConfig):
            config._ritmo(lambda k, d, malo=malo: malo if k == "RITMO_PARALELO_MAX" else d)
    assert config._ritmo(lambda k, d: "3" if k == "RITMO_PARALELO_MAX" else d).paralelo_max == 3
