"""Carga por lotes: lectura del archivo, avance/reanudación, frenos y el comando `consumo lote` de punta a punta
con transporte simulado (fixtures) y un data lake en memoria (sin PostgreSQL)."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from consumo import cli
from consumo import lote as lt
from consumo import repositorio as repo
from consumo.config import RAIZ, Config, cargar_paquetes
from consumo.consola import Consola

FIX = Path(__file__).parent / "fixtures"
PAQ = cargar_paquetes(RAIZ / "paquetes.toml")
TZ = timezone(timedelta(hours=-5))


# --------------------------------------------------------------------------- archivo de valores

def test_leer_valores_txt_csv_encabezado_repetidos(tmp_path):
    f = tmp_path / "c.csv"
    f.write_text('codigo;nucleos\n# comentario\n2026-18575;1\n\n"2026-09400";0\n2026-18575;1\n 2026-01600 ,24\n',
                 encoding="utf-8-sig")
    assert lt.leer_valores(f) == ["2026-18575", "2026-09400", "2026-01600"]


def test_leer_valores_txt_pasa_todo_tal_cual(tmp_path):
    f = tmp_path / "c.txt"
    f.write_text("Código de Evento\n2026-19626\nCAP-ESMERALDAS\n2026 - 18765\n.\nPRUEBA, uno\n2026-19626\n",
                 encoding="utf-8")
    assert lt.leer_valores(f) == ["2026-19626", "CAP-ESMERALDAS", "2026 - 18765", ".", "PRUEBA, uno"]
    g = tmp_path / "d.txt"
    g.write_text("reultilizar\n2026-1\n", encoding="utf-8")   # sin encabezado con dígitos: la 1.ª sin dígitos se toma
    assert lt.leer_valores(g) == ["2026-1"]                      # como encabezado (documentado)


def test_leer_valores_utf16_de_excel(tmp_path):
    f = tmp_path / "c.txt"
    f.write_bytes("codigo\r\n2026-18575\r\n2026-09400\r\n".encode("utf-16"))
    assert lt.leer_valores(f) == ["2026-18575", "2026-09400"]


def test_leer_valores_archivo_inexistente(tmp_path):
    with pytest.raises(FileNotFoundError):
        lt.leer_valores(tmp_path / "no.txt")


# --------------------------------------------------------------------------- avance

def test_avance_ultima_linea_manda_y_tolera_lineas_danadas(tmp_path):
    ruta = lt.ruta_avance(tmp_path, Path("mis códigos.txt"))
    assert ruta.name == "lote_mis_códigos.jsonl"
    lt.registrar(ruta, {"valor": "A", "estado": "CON_ERRORES"})
    with ruta.open("a", encoding="utf-8") as f:
        f.write("{dañada\n")
    lt.registrar(ruta, {"valor": "A", "estado": "OK"})
    lt.registrar(ruta, {"valor": "B", "estado": "DETENIDA"})
    av = lt.leer_avance(ruta)
    assert av["A"]["estado"] == "OK" and av["B"]["estado"] == "DETENIDA"


def test_pendientes_retoma_y_reintentar_errores():
    av = {"A": {"estado": "OK"}, "B": {"estado": "CON_ERRORES"}, "C": {"estado": "FALLIDA"},
          "D": {"estado": "DETENIDA"}, "E": {"estado": "BD"}}
    vals = ["A", "B", "C", "D", "E", "F"]
    assert lt.pendientes(vals, av) == ["D", "E", "F"]
    assert lt.pendientes(vals, av, reintentar_errores=True) == ["B", "C", "D", "E", "F"]


def test_novedades_csv_solo_lo_que_hay_que_revisar(tmp_path):
    ruta = tmp_path / "lote_x.jsonl"
    lt.registrar(ruta, {"valor": "A", "estado": "OK", "sin_filas": 0})
    lt.registrar(ruta, {"valor": "B", "estado": "OK", "sin_filas": 1})
    lt.registrar(ruta, {"valor": "C", "estado": "CON_ERRORES", "errores": 2, "sin_filas": 0,
                        "errores_detalle": ["8143|nucleoFamiliarId=1: FAULT 14", "8143|nucleoFamiliarId=2: FAULT 14"]})
    csv_ruta, n = lt.exportar_novedades(ruta, ["A", "B", "C"])
    filas = csv_ruta.read_text(encoding="utf-8-sig").splitlines()
    assert n == 2 and len(filas) == 3
    assert filas[1].startswith("B;OK;1 consulta(s) sin filas")
    assert "FAULT 14 | 8143" in filas[2]


# --------------------------------------------------------------------------- horario y barra

def test_hora_limite_hoy_o_manana_e_invalida():
    ahora = datetime(2026, 12, 19, 22, 0, tzinfo=TZ)
    assert lt.hora_limite("23:30", ahora) == datetime(2026, 12, 19, 23, 30, tzinfo=TZ)
    assert lt.hora_limite("06:00", ahora) == datetime(2026, 12, 20, 6, 0, tzinfo=TZ)
    for malo in ("25:00", "6", "06:60", "x"):
        with pytest.raises(ValueError):
            lt.hora_limite(malo, ahora)


def test_barra_y_duracion():
    assert lt.barra(5, 20, ancho=4) == "[█░░░] 5/20 (25 %)"
    assert lt.barra(0, 0, ancho=2) == "[██] 0/0 (100 %)"
    assert lt.duracion(3 * 3600 + 600) == "3 h 10 min" and lt.duracion(75) == "1 min 15 s"


# --------------------------------------------------------------------------- bucle (sin BD)

def correr(valores, resultados, **kw):
    """resultados: valor -> dict | Exception. Devuelve (resumen, registrados, sincronizaciones)."""
    reg, sync = [], []

    def procesar(v):
        r = resultados.get(v, {"estado": "OK", "consultas": 2, "errores": 0, "filas": 1})
        if isinstance(r, BaseException):
            raise r
        return r

    res = lt.ejecutar_lote(valores, procesar, al_registrar=reg.append, al_sincronizar=lambda: sync.append(1), **kw)
    return res, reg, sync


def test_lote_completo_sincroniza_por_tandas_y_al_final():
    res, reg, sync = correr(list("ABCDE"), {}, sincronizar_cada=2)
    assert res.motivo == "COMPLETO" and res.procesados == 5 and [r["valor"] for r in reg] == list("ABCDE")
    assert len(sync) == 3 and res.consultas == 10 and res.filas == 5


def test_max_valores_y_hora_limite():
    res, reg, _ = correr(list("ABCDE"), {}, max_valores=2)
    assert res.motivo == "MAX_VALORES" and len(reg) == 2
    reloj = iter([datetime(2026, 1, 1, 5, 58, tzinfo=TZ), datetime(2026, 1, 1, 6, 1, tzinfo=TZ)])
    res, reg, _ = correr(list("ABC"), {}, hasta=datetime(2026, 1, 1, 6, 0, tzinfo=TZ), ahora=lambda: next(reloj))
    assert res.motivo == "HORA_LIMITE" and [r["valor"] for r in reg] == ["A"]


def test_credenciales_rechazadas_detienen_el_lote_y_el_valor_queda_pendiente(tmp_path):
    res, reg, sync = correr(list("ABC"), {"B": {"estado": "DETENIDA", "freno": "credenciales", "consultas": 1,
                                                "freno_tipo": "AUTENTICACION"}}, dormir=lambda s: 1 / 0)
    assert res.motivo == "FRENO" and res.detenido and [r["valor"] for r in reg] == ["A", "B"]
    assert sync == [1] and res.pausas == 0   # lo hecho se sincroniza; con credenciales malas nunca se pausa
    assert lt.pendientes(list("ABC"), {r["valor"]: r for r in reg}) == ["B", "C"]


def test_freno_de_servicio_desfoga_rehace_el_valor_y_sigue():
    intentos, esperas, avisos = [], [], []
    detenida = {"estado": "DETENIDA", "freno": "5 errores de servicio", "consultas": 5, "errores": 5,
                "errores_servicio": 5, "freno_tipo": "SERVICIO"}

    def procesar(v):
        intentos.append(v)
        return detenida if intentos.count(v) <= 2 and v == "B" else {"estado": "OK", "consultas": 2, "errores": 0}

    res = lt.ejecutar_lote(list("ABC"), procesar, al_registrar=lambda r: None, al_sincronizar=lambda: None,
                           al_pausar=lambda *a: avisos.append(a), dormir=esperas.append, pausa_freno=60)
    assert intentos == ["A", "B", "B", "B", "C"] and res.motivo == "COMPLETO" and res.procesados == 3
    assert esperas == [60, 120] and res.pausas == 2 and res.pausa_s == 180 and len(avisos) == 2
    assert res.por_estado == {"OK": 3}


def test_freno_de_servicio_sin_mejora_se_detiene_tras_las_pausas_seguidas():
    detenida = {"estado": "DETENIDA", "freno": "red caída", "consultas": 5, "errores": 5, "errores_servicio": 5}
    esperas = []
    res, reg, _ = correr(list("AB"), {"A": detenida}, dormir=esperas.append, pausa_freno=60, pausas_seguidas=3)
    assert res.motivo == "FRENO" and res.detenido and esperas == [60, 120, 240] and len(reg) == 4
    assert lt.pendientes(list("AB"), {r["valor"]: r for r in reg}) == ["A", "B"]
    largo = []
    correr(list("A"), {"A": detenida}, dormir=largo.append, pausa_freno=600, pausas_seguidas=3)
    assert largo == [600, 900, 900]   # tope de 15 min por pausa


def test_error_de_bd_detiene_de_inmediato():
    res, reg, _ = correr(list("ABC"), {"A": {"estado": "BD", "consultas": 3, "errores": 1}})
    assert res.motivo == "BD" and res.detenido and len(reg) == 1


def test_fallidos_seguidos_detienen_pero_uno_bueno_reinicia_la_cuenta():
    f = {"estado": "FALLIDA", "consultas": 2, "errores": 2}
    res, reg, _ = correr(list("ABCDE"), {"A": f, "B": f, "C": {"estado": "OK", "consultas": 2}, "D": f, "E": f},
                         fallidos_seguidos=3, tasa_fallas=0)
    assert res.motivo == "COMPLETO"
    res, reg, _ = correr(list("ABCD"), {v: f for v in "ABCD"}, fallidos_seguidos=3, tasa_fallas=0)
    assert res.motivo == "FUENTE" and len(reg) == 3
    # fallidos solo por errores de la fuente (fault 14, 500 de la institución): no frenan
    fuente = {"estado": "FALLIDA", "consultas": 2, "errores": 2, "errores_servicio": 0}
    res, reg, _ = correr(list("ABCD"), {v: fuente for v in "ABCD"}, fallidos_seguidos=3)
    assert res.motivo == "COMPLETO" and len(reg) == 4


def test_errores_de_la_fuente_no_frenan_por_tasa():
    # el caso real del 19-12: 91 % de los 8143 con fault 14 / HTTP 500 de la SNGR
    fuente = {"estado": "CON_ERRORES", "consultas": 60, "errores": 55, "errores_servicio": 0}
    res, reg, _ = correr(list("ABCDE"), {v: fuente for v in "ABCDE"}, dormir=lambda s: 1 / 0)
    assert res.motivo == "COMPLETO" and len(reg) == 5 and res.pausas == 0


def test_tasa_de_errores_de_servicio_desfoga_y_sigue_o_se_detiene():
    mucho = {"estado": "CON_ERRORES", "consultas": 60, "errores": 55, "errores_servicio": 55}
    esperas = []
    res, reg, _ = correr(list("ABCD"), {v: mucho for v in "ABCD"}, tasa_fallas=0.8, min_consultas_tasa=100,
                         dormir=esperas.append, pausa_freno=60)
    assert res.motivo == "COMPLETO" and len(reg) == 4 and esperas == [60, 120]   # tras B y tras D (ventana limpia)
    res, reg, _ = correr(list("ABC"), {v: mucho for v in "ABC"}, tasa_fallas=0.8, min_consultas_tasa=100,
                         pausas_seguidas=0)
    assert res.motivo == "TASA" and res.detenido and len(reg) == 2
    poco = {"estado": "CON_ERRORES", "consultas": 60, "errores": 20, "errores_servicio": 20}
    res, _, _ = correr(list("ABC"), {v: poco for v in "ABC"}, tasa_fallas=0.8, min_consultas_tasa=100)
    assert res.motivo == "COMPLETO"


def test_ctrl_c_deja_el_valor_en_curso_pendiente_y_sincroniza():
    res, reg, sync = correr(list("ABC"), {"B": KeyboardInterrupt()})
    assert res.motivo == "INTERRUMPIDO" and [r["valor"] for r in reg] == ["A"] and sync == [1]


def test_detener_lote_y_error_inesperado_paran_ordenado():
    res, reg, _ = correr(list("AB"), {"A": lt.DetenerLote("sin conexión")})
    assert res.motivo == "BD" and reg == []
    res, reg, sync = correr(list("AB"), {"B": RuntimeError("bug")})
    assert res.motivo == "ERROR" and res.detenido and len(reg) == 1 and sync == [1]


# --------------------------------------------------------------------------- comando de punta a punta (sin PostgreSQL)

class ConexionFalsa:
    def __init__(self):
        self.closed = False
        self.broken = False

    def close(self):
        self.closed = True


@pytest.fixture()
def entorno(tmp_path, monkeypatch):
    """Data lake en memoria con la misma regla append-only (nueva versión solo si cambia algún registro)."""
    guardado, candados, syncs, conexiones = {}, [], [], []

    def guardar(conn, p, parametros, m, inicio, hijos=(), padre=None):
        h = sorted(m.huellas)
        clave = (p.tabla, tuple(sorted(parametros.items())))
        veces, previo = guardado.get(clave, (0, None))
        n = 0 if previo == h else len(m.filas)
        guardado[clave] = (veces + bool(n), h)
        cambios = {"nuevos": n, "modificados": 0, "terminados": 0, "iguales": len(m.filas) - n}
        return repo.Resultado("NUEVA_VERSION" if n else "SIN_CAMBIOS", len(m.filas), cambios, primera=previo is None)

    def canon(cfg, c):
        conn = ConexionFalsa()
        conexiones.append(conn)
        return conn

    # fixtures en una copia: el 8145 de 2023-1803 que responde bien (el del repositorio es una caída 404)
    sim = tmp_path / "sim"
    sim.mkdir()
    for f in FIX.glob("*.xml"):
        (sim / f.name).write_bytes(f.read_bytes())
    (sim / "8145__codigoEvento=2023-1803.xml").write_bytes((FIX / "8145_evento_ok.xml").read_bytes())

    monkeypatch.setattr(repo, "guardar", guardar)
    monkeypatch.setattr(repo, "tomar_candado", lambda conn: candados.append(conn))
    monkeypatch.setattr(cli, "_canon", canon)
    monkeypatch.setattr(cli, "_sincronizar_espejos", lambda cfg, c, conn, d, i: syncs.append(i) or True)
    cfg = Config(url="", usuario="", clave="", timeout=1, ca_bundle=None, db_canon="x", espejos={"r1": "y"},
                 dir_logs=tmp_path / "logs", dir_muestras=tmp_path, simulado_dir=sim, paquetes=PAQ)
    return {"cfg": cfg, "tmp": tmp_path, "guardado": guardado, "candados": candados, "syncs": syncs,
            "conexiones": conexiones}


def lanzar(e, *argv):
    a = cli.construir_parser().parse_args(list(argv))
    return cli.COMANDOS[a.comando](e["cfg"], Consola(e["cfg"].dir_logs), a)


def eventos(e):
    out = []
    for f in sorted(e["cfg"].dir_logs.glob("procesos_*.jsonl")):
        out += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    return out


def test_lote_carga_retoma_y_no_duplica(entorno, capsys):
    arch = entorno["tmp"] / "codigos.txt"
    arch.write_text("codigo\n2023-1803\n", encoding="utf-8")
    assert lanzar(entorno, "lote", str(arch)) == cli.CON_ERRORES   # el núcleo 9999 responde fault 13
    salida = capsys.readouterr().out
    assert "[████████████████████] 1/1 (100 %)" in salida and "2023-1803 CON_ERRORES" in salida
    # evento + núcleos + 2 núcleos con miembros (el 9999 falla): 4 versiones nuevas
    assert len(entorno["guardado"]) == 4
    av = lt.leer_avance(lt.ruta_avance(entorno["cfg"].dir_logs, arch))
    assert av["2023-1803"]["estado"] == "CON_ERRORES" and av["2023-1803"]["errores"] == 1
    assert "8143|nucleoFamiliarId=9999: FAULT 13" in av["2023-1803"]["errores_detalle"]
    nov = (entorno["cfg"].dir_logs / "lote_codigos_novedades.csv").read_text(encoding="utf-8-sig")
    assert "2023-1803;CON_ERRORES" in nov
    ev = eventos(entorno)
    tipos = [x.get("evento") for x in ev if x.get("evento")]
    assert tipos[0] == "LOTE_INICIO" and tipos[-1] == "LOTE_FIN" and "INICIO" in tipos and "FIN" in tipos
    fin = next(x for x in ev if x.get("evento") == "FIN")
    assert fin["lote"].startswith("lote-") and fin["replicas_ok"] is None and fin["errores"] == 1
    assert entorno["syncs"] and len(entorno["candados"]) == 1

    # relanzar: nada pendiente, no consulta ni guarda
    assert lanzar(entorno, "lote", str(arch)) == cli.OK
    assert "Nada pendiente" in capsys.readouterr().out and len(entorno["guardado"]) == 4

    # reintentar errores: lo ya guardado sale SIN CAMBIOS, nada se duplica
    assert lanzar(entorno, "lote", str(arch), "--reintentar-errores") == cli.CON_ERRORES
    assert "SIN CAMBIOS" in capsys.readouterr().out
    assert all(v == 1 for v, _ in entorno["guardado"].values())


def test_consultar_y_lote_comparten_datos(entorno, capsys):
    assert lanzar(entorno, "consultar", "8145", "2023-1803") == cli.CON_ERRORES
    fin = [x for x in eventos(entorno) if x.get("evento") == "FIN"][-1]
    assert fin["replicas_ok"] is True and "lote" not in fin and fin["nuevas"] == 4
    arch = entorno["tmp"] / "c.txt"
    arch.write_text("2023-1803\n", encoding="utf-8")
    lanzar(entorno, "lote", str(arch), "--saltar-horas", "0")
    fin = [x for x in eventos(entorno) if x.get("evento") == "FIN"][-1]
    assert fin["nuevas"] == 0 and fin["sin_cambios"] == 4   # lo cargado con consultar no se duplica


def test_lote_con_paralelo_3_da_lo_mismo_que_en_secuencia(entorno, capsys):
    import dataclasses
    from consumo.ritmo import Ritmo
    arch = entorno["tmp"] / "codigos.txt"
    arch.write_text("2023-1803\n", encoding="utf-8")
    entorno["cfg"] = dataclasses.replace(entorno["cfg"], ritmo=Ritmo(paralelo_max=3))
    assert lanzar(entorno, "lote", str(arch)) == cli.CON_ERRORES
    assert "hasta 3 a la vez" in capsys.readouterr().out
    assert len(entorno["guardado"]) == 4   # evento + núcleos + 2 núcleos con miembros (9999 = fault 13)
    av = lt.leer_avance(lt.ruta_avance(entorno["cfg"].dir_logs, arch))
    assert av["2023-1803"]["estado"] == "CON_ERRORES" and av["2023-1803"]["errores"] == 1
    assert av["2023-1803"]["errores_detalle"] == ["8143|nucleoFamiliarId=9999: FAULT 13"]


def test_relanzar_no_repite_lo_respondido_hace_poco(entorno, capsys):
    # el evento quedó a medias (o se cargó a mano): sus miembros ya respondieron hace un momento
    assert lanzar(entorno, "consultar", "8145", "2023-1803") == cli.CON_ERRORES
    capsys.readouterr()
    arch = entorno["tmp"] / "c.txt"
    arch.write_text("2023-1803\n", encoding="utf-8")
    assert lanzar(entorno, "lote", str(arch)) == cli.CON_ERRORES
    salida = capsys.readouterr().out
    # solo se repiten 8145 y 8144; los 3 núcleos (2 guardados + 9999 con fault 13) no se vuelven a pedir
    assert "nucleoFamiliarId=9999)" not in salida and "ya respondidas hace poco no se repiten" in salida
    fin = [x for x in eventos(entorno) if x.get("evento") == "FIN"][-1]
    assert fin["consultas"] == 2 and fin["saltadas"] == 3
    av = lt.leer_avance(lt.ruta_avance(entorno["cfg"].dir_logs, arch))
    # el fault saltado sigue contando: el código queda con su novedad
    assert av["2023-1803"]["estado"] == "CON_ERRORES" and av["2023-1803"]["errores"] == 1
    assert any("nucleoFamiliarId=9999: FAULT 13 (reciente" in d for d in av["2023-1803"]["errores_detalle"])
    # con --reintentar-errores el fault sí se repite (lo guardado no)
    lanzar(entorno, "lote", str(arch), "--reintentar-errores")
    assert "nucleoFamiliarId=9999)" in capsys.readouterr().out


def test_errores_de_servicio_seguidos_cruzan_valores_frenan_desfogan_y_siguen(entorno, monkeypatch, capsys):
    esperas = []
    monkeypatch.setattr(lt.time, "sleep", esperas.append)
    arch = entorno["tmp"] / "c.txt"
    # sin fixture → error de red simulado en 8145 y 8144: 2 por valor; el freno (5) salta en el 3.er valor,
    # se desfoga 60 s y se rehace 2099-0003 con el conteo en cero (2 errores: no frena); luego carga 2023-1803
    arch.write_text("2099-0001\n2099-0002\n2099-0003\n2023-1803\n", encoding="utf-8")
    assert lanzar(entorno, "lote", str(arch)) == cli.CON_ERRORES
    salida = capsys.readouterr().out
    assert "FRENO DE EMERGENCIA" in salida and "Pausa de desfogue 1/5" in salida and ": COMPLETO" in salida
    assert esperas == [60.0]
    av = lt.leer_avance(lt.ruta_avance(entorno["cfg"].dir_logs, arch))
    assert av["2099-0003"]["estado"] == "FALLIDA" and av["2099-0003"]["errores_servicio"] == 2
    assert av["2023-1803"]["estado"] == "CON_ERRORES" and len(entorno["guardado"]) == 4
    assert any(x.get("evento") == "LOTE_PAUSA" for x in eventos(entorno))


def test_lote_no_omite_los_fallidos_persistentes(entorno, capsys):
    arch = entorno["tmp"] / "c.txt"
    arch.write_text("2023-1803\n", encoding="utf-8")
    for _ in range(3):   # el núcleo 9999 falla con fault 13 en cada corrida: el lote lo vuelve a intentar siempre
        lanzar(entorno, "lote", str(arch), "--reintentar-errores")
    salida = capsys.readouterr().out
    assert salida.count("nucleoFamiliarId=9999)") == 3 and "se omiten" not in salida


def test_conexion_perdida_se_reconecta_y_retoma_el_candado(entorno, capsys):
    arch = entorno["tmp"] / "c.txt"
    arch.write_text("2023-1803\n2023-1802\n", encoding="utf-8")
    original = cli._correr

    def correr_y_romper(*args, **kw):
        r = original(*args, **kw)
        entorno["conexiones"][-1].broken = True   # la conexión se cae después del primer valor
        return r

    cli._correr = correr_y_romper
    try:
        lanzar(entorno, "lote", str(arch))
    finally:
        cli._correr = original
    assert "Reconectado al data lake" in capsys.readouterr().out
    assert len(entorno["conexiones"]) >= 2 and len(entorno["candados"]) == len(entorno["conexiones"])


def test_replica_caida_no_detiene_el_lote(entorno, monkeypatch, capsys):
    def falla(*a, **k):
        raise repo.ErrorBD("réplica sin conexión")
    monkeypatch.setattr(cli, "_sincronizar_espejos", falla)
    arch = entorno["tmp"] / "c.txt"
    arch.write_text("2023-1803\n", encoding="utf-8")
    assert lanzar(entorno, "lote", str(arch)) == cli.CON_ERRORES
    salida = capsys.readouterr().out
    assert "no se pudieron sincronizar" in salida and "Fin del lote" in salida
    assert lt.leer_avance(lt.ruta_avance(entorno["cfg"].dir_logs, arch))["2023-1803"]["estado"] == "CON_ERRORES"


def test_archivo_vacio_o_paquete_de_varios_parametros(entorno):
    arch = entorno["tmp"] / "c.txt"
    arch.write_text("codigo\n\n", encoding="utf-8")
    with pytest.raises(cli.ErrorConfig):
        lanzar(entorno, "lote", str(arch))
