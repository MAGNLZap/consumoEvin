"""Cliente SOAP del interoperador v2 y parser tolerante de la respuesta.

La respuesta exitosa es genérica (paquete > entidades > entidad > filas > fila > columnas > columna).
El parser busca por nombre local (sin depender de namespaces) para tolerar variaciones.
"""

from __future__ import annotations

import base64
import ssl
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

NS_INT = "http://interoperabilidad.dinardap.gob.ec/interoperador/"


# --------------------------------------------------------------------------- errores

@dataclass
class ErrorConsulta(Exception):
    tipo: str            # FAULT | HTTP | RED | AUTENTICACION | RESPUESTA_VACIA | PARSEO
    mensaje: str
    fault_code: str | None = None
    http_status: int | None = None
    xml: bytes | None = None
    duracion_ms: int | None = None   # cuánto tardó la consulta que falló (para el log)

    def __str__(self) -> str:
        return f"[{self.tipo}] {self.mensaje}"


EXPLICACIONES = {
    ("FAULT", "13"): (
        "La fuente de información está INACTIVA en DINARDAP (la institución dueña del dato no la tiene publicada).",
        "No es un error nuestro. Reintentar más tarde o pedir a DINARDAP/al ente fuente que la activen.",
    ),
    ("FAULT", "14"): (
        "Error inesperado en la fuente: DINARDAP llegó a la institución pero ésta respondió con error (p. ej. 404).",
        "Verificar con DINARDAP que el paquete esté bien configurado y que el parámetro exista en la fuente.",
    ),
    ("FAULT", "05"): (
        "Error no determinado en DINARDAP o en la fuente. Es momentáneo: el mismo id respondió bien minutos después.",
        "Volver a consultar más tarde; lo ya guardado no se toca.",
    ),
    ("FAULT", None): (
        "Error interno de DINARDAP sin código de fault (p. ej. 'java.lang.String cannot be cast...'). "
        "Es momentáneo: el mismo id respondió bien en otra ejecución.",
        "Se vuelve a consultar una vez al final de la ejecución; si persiste, reportar a DINARDAP con el XML.",
    ),
    ("INCOMPLETA", None): (
        "DINARDAP devolvió filas sin ningún campo (respuesta incompleta). Es momentáneo: la misma consulta "
        "llega completa minutos después.",
        "Volver a consultar más tarde. No se guardó para no meter filas vacías en la base.",
    ),
    ("AUTENTICACION", None): (
        "DINARDAP rechazó el usuario/clave (o respondió vacío, que según el manual indica credenciales inválidas).",
        "Revisar DINARDAP_USUARIO y DINARDAP_CLAVE en .env.",
    ),
    ("RESPUESTA_VACIA", None): (
        "El servicio respondió sin contenido. Según el manual suele indicar credenciales inválidas.",
        "Revisar credenciales; si son correctas, reintentar y reportar a DINARDAP.",
    ),
    ("RED", None): (
        "No se pudo establecer conexión con DINARDAP (DNS, firewall, proxy, TLS o timeout).",
        "Probar conectividad desde este equipo/servidor a la URL; revisar DINARDAP_CA_BUNDLE si es un error de certificado.",
    ),
    ("HTTP", None): (
        "El servidor respondió con un código HTTP de error sin SOAP Fault.",
        "Revisar DINARDAP_URL (debe ser la URL del servicio, sin ?wsdl).",
    ),
    ("PARSEO", None): (
        "La respuesta no tiene la estructura esperada del interoperador.",
        "Revisar el XML guardado en logs/ y ajustar el parser si DINARDAP cambió el formato.",
    ),
}


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").upper()


def es_no_existe(err: ErrorConsulta) -> bool:
    """Fault 14 que envuelve '01:LA FUENTE NO DEVOLVIÓ DATOS[ ... No existe evento con el código ingresado.]'.
    Es una respuesta definitiva de la fuente (el código no existe): no se reintenta."""
    if err.tipo != "FAULT":
        return False
    m = _sin_tildes(err.mensaje or "")
    return "NO EXISTE" in m or "NO DEVOLVIO DATOS" in m


def es_error_sngr(err: ErrorConsulta) -> bool:
    """Fault 14 con el error interno de la SNGR (JSON '"title":"An error occurred"', HTTP 500) o un '404 Not
    Found'. En producción (19–21/12/2026) fue ~47 % de las consultas al 8143 y el 98 % respondió bien al
    reintentar: es intermitencia de la fuente, no un problema del dato."""
    if err.tipo != "FAULT" or es_no_existe(err):
        return False
    m = _sin_tildes(err.mensaje or "")
    return '"TITLE"' in m or "404" in m


def explicar(err: ErrorConsulta) -> tuple[str, str]:
    if es_no_existe(err):
        return ("La fuente informa que el código consultado no existe.",
                "Nada: es una respuesta definitiva. Queda registrada en logs y no se reintenta.")
    if es_error_sngr(err):
        return ("Error interno de la SNGR (HTTP 500 / 404 detrás de DINARDAP). Es intermitente: casi siempre "
                "responde bien al reintentar.",
                "Se reintenta al final de la ejecución (varias rondas); si persiste, entra en el próximo barrido.")
    return (
        EXPLICACIONES.get((err.tipo, err.fault_code))
        or EXPLICACIONES.get((err.tipo, None))
        or ("Error no catalogado.", "Revisar el detalle en el log.")
    )


# --------------------------------------------------------------------------- modelo de respuesta

@dataclass
class Fila:
    entidad: str
    nro: int
    datos: dict[str, str]


@dataclass
class Respuesta:
    xml: bytes
    http_status: int
    duracion_ms: int
    filas: list[Fila] = field(default_factory=list)
    entidades: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- request

def construir_sobre(codigo_paquete: int, parametros: dict[str, str]) -> bytes:
    items = [("codigoPaquete", str(codigo_paquete)), *parametros.items()]
    params_xml = "".join(
        f"<parametro><nombre>{escape(n)}</nombre><valor>{escape(str(v))}</valor></parametro>"
        for n, v in items
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
        f'xmlns:int="{NS_INT}"><soapenv:Header/><soapenv:Body><int:consultar>'
        f"<parametros>{params_xml}</parametros>"
        "</int:consultar></soapenv:Body></soapenv:Envelope>"
    ).encode("utf-8")


class TransporteHttp:
    def __init__(self, url: str, usuario: str, clave: str, timeout: float, ca_bundle: str | None):
        if not usuario or not clave:
            raise ErrorConsulta("AUTENTICACION", "Faltan DINARDAP_USUARIO / DINARDAP_CLAVE en .env.")
        self.url = url.split("?")[0]
        self.timeout = timeout
        self.auth = "Basic " + base64.b64encode(f"{usuario}:{clave}".encode()).decode()
        # CAs del sistema + bundle adicional (DINARDAP no envía el certificado intermedio de Sectigo).
        self.ctx = ssl.create_default_context()
        if ca_bundle:
            self.ctx.load_verify_locations(cafile=ca_bundle)

    def enviar(self, codigo_paquete: int, parametros: dict[str, str]) -> tuple[int, bytes]:
        cuerpo = construir_sobre(codigo_paquete, parametros)
        req = urllib.request.Request(self.url, data=cuerpo, method="POST", headers={
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": '""',
            "Authorization": self.auth,
            "Content-Length": str(len(cuerpo)),
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ctx) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            # SOAP Fault llega con HTTP 500: se devuelve para parsearlo.
            return e.code, e.read()
        except (urllib.error.URLError, TimeoutError, ssl.SSLError, OSError) as e:
            razon = getattr(e, "reason", e)
            raise ErrorConsulta("RED", f"{type(e).__name__}: {razon}") from e


class TransporteSimulado:
    """Lee respuestas desde archivos: {dir}/{paquete}__{param}={valor}.xml o {dir}/{paquete}.xml."""

    def __init__(self, directorio: Path):
        self.dir = directorio

    def enviar(self, codigo_paquete: int, parametros: dict[str, str]) -> tuple[int, bytes]:
        sufijo = "__".join(f"{k}={v}" for k, v in sorted(parametros.items()))
        for nombre in (f"{codigo_paquete}__{sufijo}.xml", f"{codigo_paquete}.xml"):
            ruta = self.dir / nombre
            if ruta.exists():
                xml = ruta.read_bytes()
                return (500 if b"Fault>" in xml else 200), xml
        raise ErrorConsulta("RED", f"[simulado] no existe {self.dir / (str(codigo_paquete) + '__' + sufijo + '.xml')}")


# --------------------------------------------------------------------------- parseo

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _hijos(el: ET.Element, nombre: str) -> list[ET.Element]:
    return [h for h in el if _local(h.tag) == nombre]


def _buscar(el: ET.Element, nombre: str) -> list[ET.Element]:
    return [h for h in el.iter() if _local(h.tag) == nombre]


def _texto(el: ET.Element, nombre: str) -> str | None:
    for h in el:
        if _local(h.tag) == nombre:
            return (h.text or "").strip()
    return None


def parsear(http_status: int, xml: bytes, duracion_ms: int) -> Respuesta:
    if not xml or not xml.strip():
        tipo = "AUTENTICACION" if http_status in (401, 403) else "RESPUESTA_VACIA"
        raise ErrorConsulta(tipo, f"Respuesta vacía (HTTP {http_status}).", http_status=http_status, xml=xml)
    try:
        raiz = ET.fromstring(xml)
    except ET.ParseError as e:
        tipo = "AUTENTICACION" if http_status in (401, 403) else ("HTTP" if http_status >= 400 else "PARSEO")
        raise ErrorConsulta(tipo, f"HTTP {http_status}; contenido no es XML válido: {e}",
                            http_status=http_status, xml=xml) from e

    faults = _buscar(raiz, "Fault")
    if faults:
        f = faults[0]
        det = _buscar(f, "consultarFault")
        code = _texto(det[0], "faultCode") if det else None
        msg = (_texto(det[0], "faultString") if det else None) or _texto(f, "faultstring") or "SOAP Fault"
        raise ErrorConsulta("FAULT", msg, fault_code=code, http_status=http_status, xml=xml)

    if http_status >= 400:
        raise ErrorConsulta("HTTP", f"HTTP {http_status} sin SOAP Fault.", http_status=http_status, xml=xml)

    if not _buscar(raiz, "consultarResponse"):
        raise ErrorConsulta("PARSEO", "No se encontró <consultarResponse> en la respuesta.",
                            http_status=http_status, xml=xml)

    resp = Respuesta(xml=xml, http_status=http_status, duracion_ms=duracion_ms)
    for i, ent in enumerate(_buscar(raiz, "entidad"), start=1):
        nombre_ent = _texto(ent, "nombre") or f"entidad_{i}"
        resp.entidades.append(nombre_ent)
        for nro, fila in enumerate(_buscar(ent, "fila"), start=1):
            datos: dict[str, str] = {}
            for col in _buscar(fila, "columna"):
                campo = _texto(col, "campo") or _texto(col, "nombre")
                if campo is None:
                    raise ErrorConsulta("PARSEO", f"<columna> sin <campo>/<nombre> en entidad '{nombre_ent}'.",
                                        http_status=http_status, xml=xml)
                valor = _texto(col, "valor")
                if campo in datos:  # campo repetido en la misma fila: se conserva con sufijo
                    k = 2
                    while f"{campo}#{k}" in datos:
                        k += 1
                    campo = f"{campo}#{k}"
                datos[campo] = valor if valor is not None else None
            resp.filas.append(Fila(entidad=nombre_ent, nro=nro, datos=datos))
    vacias = sum(1 for f in resp.filas if not f.datos)
    if vacias:  # visto en 8143: <fila> sin <columna> en una respuesta que minutos después llega completa
        raise ErrorConsulta("INCOMPLETA", f"{vacias} de {len(resp.filas)} fila(s) llegaron sin ningún campo.",
                            http_status=http_status, xml=xml)
    return resp


def consultar(transporte, codigo_paquete: int, parametros: dict[str, str]) -> Respuesta:
    t0 = time.perf_counter()
    try:
        status, xml = transporte.enviar(codigo_paquete, parametros)
        return parsear(status, xml, int((time.perf_counter() - t0) * 1000))
    except ErrorConsulta as e:
        e.duracion_ms = int((time.perf_counter() - t0) * 1000)
        raise


def estructura_xml(xml: bytes) -> list[tuple[str, int]]:
    """Rutas de elementos (por nombre local) con su cantidad de apariciones: para explorar respuestas."""
    raiz = ET.fromstring(xml)
    conteo: Counter[str] = Counter()

    def recorrer(el: ET.Element, ruta: str) -> None:
        r = f"{ruta}/{_local(el.tag)}"
        conteo[r] += 1
        for h in el:
            recorrer(h, r)

    recorrer(raiz, "")
    return sorted(conteo.items())
