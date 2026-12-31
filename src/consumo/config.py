"""Configuración: variables de entorno (.env) + catálogo de paquetes (paquetes.toml)."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from consumo.ritmo import Ritmo

RAIZ = Path(__file__).resolve().parents[2]
# coordenada / altitud: en la BD son numeric; solo cambia cómo se lee el texto de la fuente (ver modelo.convertir)
TIPOS = {"text", "integer", "bigint", "numeric", "boolean", "date", "timestamp", "timestamptz", "coordenada", "altitud"}
IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


# qué recibe cada réplica (REPLICA_<NOMBRE>_TIPO): todo el histórico o solo una fila vigente por registro
COMPLETA, VIGENTE = "completa", "vigente"


class ErrorConfig(Exception):
    pass


def cargar_env(ruta: Path) -> None:
    """Carga KEY=VALUE de un .env sin pisar variables ya definidas en el entorno."""
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(clave.strip(), valor)


@dataclass(frozen=True)
class Cascada:
    paquete: int
    parametro: str                       # nombre del parámetro en el paquete hijo
    desde_parametro: str | None = None   # toma el valor de un parámetro de entrada del padre
    desde_campo: str | None = None       # toma los valores distintos de un campo de las filas del padre


@dataclass(frozen=True)
class Columna:
    campo: str      # nombre del campo en la respuesta DINARDAP, o "param:<nombre>"
    nombre: str     # nombre de la columna en la tabla
    tipo: str       # text | integer | bigint | numeric | boolean | date | timestamp | timestamptz
    comentario: str = ""

    @property
    def parametro(self) -> str | None:
        return self.campo[6:] if self.campo.startswith("param:") else None


@dataclass(frozen=True)
class Paquete:
    codigo: int
    nombre: str
    parametros: tuple[str, ...]
    descripcion: str = ""
    cascada: tuple[Cascada, ...] = ()
    tabla: str | None = None                 # sin tabla: solo se consulta e informa (estructura aún no definida)
    clave: tuple[tuple[str, str], ...] = ()  # (parámetro de entrada, columna) que identifica la consulta
    columnas: tuple[Columna, ...] = ()
    # pares de campos que la fuente puede enviar con los nombres cruzados: en cada fila se asignan según la
    # forma del valor (el que convierte al tipo de la columna), no según el nombre
    intercambiables: tuple[tuple[str, str], ...] = ()
    # columna con el id del registro en la fuente; None = una consulta devuelve un solo registro (la clave)
    registro: str | None = None
    # (tabla, columna) con el total de registros que la fuente declara para la misma clave: si llegan menos,
    # la respuesta puede estar incompleta y no se da por terminado ningún registro
    total_en: tuple[str, str] | None = None

    @property
    def llave(self) -> list[str]:
        """Columnas que identifican un registro (la llave primaria es esto + version)."""
        cols = [col for _, col in self.clave]
        return cols + ([self.registro] if self.registro and self.registro not in cols else [])

    @property
    def id_natural(self) -> str:
        """Columna que solo puede tener un registro vigente."""
        return self.registro or self.clave[0][1]

    def columna_clave(self, parametro: str) -> str:
        return dict(self.clave)[parametro]


@dataclass(frozen=True)
class Config:
    url: str
    usuario: str
    clave: str
    timeout: float
    ca_bundle: str | None
    db_canon: str | None
    espejos: dict[str, str]
    dir_logs: Path
    dir_muestras: Path
    simulado_dir: Path | None
    paquetes: dict[int, Paquete] = field(default_factory=dict)
    ritmo: Ritmo = field(default_factory=Ritmo)
    omitir_fallidos_ejecuciones: int = 2   # 0 = no omitir nunca
    omitir_fallidos_dias: float = 7
    vigentes: frozenset[str] = frozenset()   # réplicas que solo reciben lo vigente; las demás son completas

    def tipo_replica(self, nombre: str) -> str:
        return VIGENTE if nombre in self.vigentes else COMPLETA

    def paquete(self, codigo: int) -> Paquete:
        if codigo not in self.paquetes:
            raise ErrorConfig(
                f"El paquete {codigo} no está en paquetes.toml. "
                f"Paquetes conocidos: {', '.join(map(str, sorted(self.paquetes)))}"
            )
        return self.paquetes[codigo]


def _validar_ident(nombre: str, donde: str) -> str:
    if not IDENT.match(nombre):
        raise ErrorConfig(f"{donde}: '{nombre}' no es un nombre válido (minúsculas, números y _).")
    return nombre


def cargar_paquetes(ruta: Path) -> dict[int, Paquete]:
    if not ruta.exists():
        raise ErrorConfig(f"No existe el catálogo de paquetes: {ruta}")
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    paquetes: dict[int, Paquete] = {}
    for codigo_txt, p in datos.get("paquete", {}).items():
        codigo = int(codigo_txt)
        donde = f"paquetes.toml [{codigo}]"
        cascadas = []
        for c in p.get("cascada", []):
            if bool(c.get("desde_parametro")) == bool(c.get("desde_campo")):
                raise ErrorConfig(f"{donde} cascada a {c.get('paquete')}: "
                                  "defina exactamente uno de 'desde_parametro' o 'desde_campo'.")
            cascadas.append(Cascada(int(c["paquete"]), c["parametro"], c.get("desde_parametro"), c.get("desde_campo")))

        tabla = p.get("tabla")
        columnas, clave = [], []
        if tabla:
            _validar_ident(tabla, donde)
            parametros = set(p.get("parametros", []))
            for fila in p.get("columnas", []):
                if len(fila) != 4:
                    raise ErrorConfig(f"{donde}: cada columna es [campo, columna, tipo, comentario]: {fila}")
                campo, nombre, tipo, comentario = fila
                if tipo not in TIPOS:
                    raise ErrorConfig(f"{donde} columna {nombre}: tipo '{tipo}' no soportado ({', '.join(sorted(TIPOS))}).")
                col = Columna(campo, _validar_ident(nombre, donde), tipo, comentario)
                if col.parametro is not None and col.parametro not in parametros:
                    raise ErrorConfig(f"{donde} columna {nombre}: '{campo}' no es un parámetro del paquete.")
                columnas.append(col)
            clave = [(param, _validar_ident(col, donde)) for param, col in p.get("clave", {}).items()]
            if {k for k, _ in clave} != parametros:
                raise ErrorConfig(f"{donde}: 'clave' debe mapear exactamente los parámetros {sorted(parametros)} a columnas.")
            nombres = [c.nombre for c in columnas]
            if len(nombres) != len(set(nombres)):
                raise ErrorConfig(f"{donde}: hay columnas repetidas.")
            for _, col in clave:
                if col not in nombres:
                    raise ErrorConfig(f"{donde}: la columna clave '{col}' debe estar en 'columnas'.")
            reservadas = {"version", "created_at", "ended_at", "content_hash", "raw_data"}
            if reservadas & set(nombres):
                raise ErrorConfig(f"{donde}: {sorted(reservadas & set(nombres))} están reservadas para la metadata del proceso.")
            if p.get("registro") and p["registro"] not in nombres:
                raise ErrorConfig(f"{donde}: 'registro' debe ser una columna de 'columnas': {p['registro']}")
            if not p.get("registro") and len(clave) != 1:
                raise ErrorConfig(f"{donde}: con varias columnas clave hay que definir 'registro'.")
        total_en = p.get("total_en")
        if total_en and (len(total_en) != 2 or not all(IDENT.match(x) for x in total_en)):
            raise ErrorConfig(f"{donde}: 'total_en' es [tabla, columna]: {total_en}")
        intercambiables = []
        for par in p.get("intercambiables", []):
            campos = {c.campo for c in columnas}
            if len(par) != 2 or par[0] == par[1] or not set(par) <= campos:
                raise ErrorConfig(f"{donde}: 'intercambiables' son pares de campos mapeados en 'columnas': {par}")
            intercambiables.append((par[0], par[1]))

        paquetes[codigo] = Paquete(
            codigo=codigo,
            nombre=p["nombre"],
            parametros=tuple(p.get("parametros", [])),
            descripcion=p.get("descripcion", ""),
            cascada=tuple(cascadas),
            tabla=tabla,
            clave=tuple(clave),
            columnas=tuple(columnas),
            intercambiables=tuple(intercambiables),
            registro=p.get("registro"),
            total_en=tuple(total_en) if total_en else None,
        )
    for p in paquetes.values():
        for c in p.cascada:
            if c.paquete not in paquetes:
                raise ErrorConfig(f"paquetes.toml [{p.codigo}] cascada a {c.paquete}, que no está definido.")
    _sin_ciclos(paquetes)
    return paquetes


def _sin_ciclos(paquetes: dict[int, Paquete]) -> None:
    """Una cascada circular (p. ej. 8145 -> 8144 -> 8145) consultaría a DINARDAP sin fin: se rechaza al cargar."""
    def visitar(codigo: int, camino: list[int]) -> None:
        if codigo in camino:
            ruta = " -> ".join(map(str, camino[camino.index(codigo):] + [codigo]))
            raise ErrorConfig(f"paquetes.toml: cascada circular {ruta}. Quite una de esas cascadas.")
        for c in paquetes[codigo].cascada:
            visitar(c.paquete, camino + [codigo])
    for codigo in paquetes:
        visitar(codigo, [])


def cargar_config() -> Config:
    cargar_env(RAIZ / ".env")
    e = os.environ.get

    nombres_espejo = [n.strip() for n in (e("REPLICAS") or "").split(",") if n.strip()]
    espejos, vigentes = {}, set()
    for nombre in nombres_espejo:
        var = f"REPLICA_{nombre.upper()}"
        dsn = e(var)
        if not dsn:
            raise ErrorConfig(f"REPLICAS incluye '{nombre}' pero falta la variable {var}.")
        espejos[nombre] = dsn
        tipo = (e(f"{var}_TIPO") or COMPLETA).strip().lower()
        if tipo not in (COMPLETA, VIGENTE):
            raise ErrorConfig(f"{var}_TIPO='{tipo}' no es válido: use '{COMPLETA}' (todo el histórico) o "
                              f"'{VIGENTE}' (solo una fila vigente por registro).")
        if tipo == VIGENTE:
            vigentes.add(nombre)

    simulado = e("SIMULADO_DIR")
    ca = e("DINARDAP_CA_BUNDLE") or None
    if ca and not Path(ca).is_absolute():
        ca = str(RAIZ / ca)
    if not ca and (RAIZ / "certs" / "dinardap_ca.pem").exists():
        ca = str(RAIZ / "certs" / "dinardap_ca.pem")
    return Config(
        url=e("DINARDAP_URL", "https://interoperabilidad.dinardap.gob.ec/interoperador-v2"),
        usuario=e("DINARDAP_USUARIO", ""),
        clave=e("DINARDAP_CLAVE", ""),
        timeout=float(e("DINARDAP_TIMEOUT_SEG", "60")),
        ca_bundle=ca,
        db_canon=e("DATALAKE_DSN") or None,
        espejos=espejos,
        dir_logs=RAIZ / e("DIR_LOGS", "logs"),
        dir_muestras=RAIZ / e("DIR_MUESTRAS", "muestras"),
        simulado_dir=Path(simulado) if simulado else None,
        paquetes=cargar_paquetes(RAIZ / e("ARCHIVO_PAQUETES", "paquetes.toml")),
        ritmo=_ritmo(e),
        omitir_fallidos_ejecuciones=_entero_no_negativo(e, "OMITIR_FALLIDOS_EJECUCIONES", "2"),
        omitir_fallidos_dias=_entero_no_negativo(e, "OMITIR_FALLIDOS_DIAS", "7"),
        vigentes=frozenset(vigentes),
    )


def _entero_no_negativo(e, var: str, defecto: str) -> int:
    try:
        v = int(e(var, defecto))
    except ValueError as ex:
        raise ErrorConfig(f"{var} debe ser un número entero (0 desactiva): {ex}") from ex
    if v < 0:
        raise ErrorConfig(f"{var} no puede ser negativo (0 desactiva).")
    return v


def _ritmo(e) -> Ritmo:
    try:
        r = Ritmo(
            pausa_seg=float(e("RITMO_PAUSA_SEG", "0.3")),
            max_por_minuto=int(e("RITMO_MAX_POR_MIN", "120")),
            reintentos=int(e("RITMO_REINTENTOS", "2")),
            freno_errores=int(e("RITMO_FRENO_ERRORES", "5")),
            espera_diferida_seg=float(e("RITMO_ESPERA_DIFERIDA_SEG", "20")),
            rondas_reintento=int(e("RITMO_RONDAS_REINTENTO", "3")),
            pausa_freno_seg=float(e("RITMO_PAUSA_FRENO_SEG", "60")),
            paralelo_max=int(e("RITMO_PARALELO_MAX", "1")),
        )
    except ValueError as ex:
        raise ErrorConfig(f"Valor inválido en RITMO_PAUSA_SEG / RITMO_MAX_POR_MIN / RITMO_REINTENTOS / "
                          f"RITMO_FRENO_ERRORES / RITMO_ESPERA_DIFERIDA_SEG / RITMO_RONDAS_REINTENTO / "
                          f"RITMO_PAUSA_FRENO_SEG / RITMO_PARALELO_MAX: {ex}") from ex
    if (r.pausa_seg < 0.1 or r.max_por_minuto < 1 or r.max_por_minuto > 300 or r.freno_errores < 1
            or r.espera_diferida_seg < 10 or not 1 <= r.rondas_reintento <= 5 or r.pausa_freno_seg < 10
            or not 1 <= r.paralelo_max <= 3):
        raise ErrorConfig("Ritmo fuera de rango seguro: RITMO_PAUSA_SEG >= 0.1, 1 <= RITMO_MAX_POR_MIN <= 300, "
                          "RITMO_FRENO_ERRORES >= 1, RITMO_ESPERA_DIFERIDA_SEG >= 10, "
                          "1 <= RITMO_RONDAS_REINTENTO <= 5, RITMO_PAUSA_FRENO_SEG >= 10, "
                          "1 <= RITMO_PARALELO_MAX <= 3.")
    return r
