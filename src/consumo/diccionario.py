"""Diccionario de datos generado desde paquetes.toml.

Dos lectores: el Markdown es técnico y describe el histórico (data lake, réplicas completas); el HTML es para quien
consulta los datos y describe solo lo vigente (réplica vigente: una fila por registro, sin versiones).

catalogos.toml agrega catálogos explicativos de la fuente: solo documentación, no toca tablas ni el proceso."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from html import escape
from string import Template

from consumo.config import ErrorConfig, Paquete
from consumo.modelo import METADATA, SQL_TIPO, columnas_clave, nombre_tabla


def _origen(c, p=None) -> str:
    if c.parametro:
        return f"parámetro `{c.parametro}`"
    for a, b in (p.intercambiables if p else ()):
        if c.campo in (a, b):
            return f"`{c.campo}` o `{b if c.campo == a else a}` (según la forma del valor)"
    return f"`{c.campo}`"


CONTEXTO = ("Datos de la Evaluación Inicial de Necesidades (EVIN) que se levanta tras un evento adverso. "
            "La información pertenece a la Secretaría Nacional de Gestión de Riesgos (SNGR), de ahí el prefijo "
            "sngr de las tablas, y se obtiene mediante el interoperador v2 de DINARDAP.")
CONTEXTO_MD = CONTEXTO.replace("Evaluación Inicial de Necesidades (EVIN)", "**Evaluación Inicial de Necesidades (EVIN)**").replace(
    "Secretaría Nacional de Gestión de Riesgos (SNGR)", "**Secretaría Nacional de Gestión de Riesgos (SNGR)**").replace(
    "prefijo sngr", "prefijo `sngr`")


# Cómo se enlazan las tablas. Los dos SQL los ejecuta un test.
ENLACE_SQL = """-- Un evento con sus núcleos y personas vigentes
SELECT ev.codigo_evento, ev.tipo_evento, ev.total_nucleos,
       count(DISTINCT nu.nucleo_familiar_id) AS nucleos_cargados,
       count(mi.miembro_familiar_id)         AS personas_cargadas
FROM sngr03_evento ev
JOIN sngr01_nucleo_familiar nu       ON nu.codigo_evento = ev.codigo_evento AND nu.ended_at IS NULL
LEFT JOIN sngr02_miembro_familiar mi ON mi.nucleo_familiar_id = nu.nucleo_familiar_id AND mi.ended_at IS NULL
WHERE ev.ended_at IS NULL
GROUP BY 1, 2, 3"""

# en una réplica vigente todas las filas son vigentes: sobran los filtros
ENLACE_SQL_VIGENTE = re.sub(r"( AND|\nWHERE) \w+\.ended_at IS NULL", "", ENLACE_SQL).replace(" vigentes\n", "\n")

ENLACES = [  # (desde, hacia, columna, cardinalidad, explicación)
    ("sngr03_evento", "sngr01_nucleo_familiar", "codigo_evento", "1 → N",
     "Un evento tiene muchos núcleos familiares. Los dos paquetes (8145 y 8144) se consultan con el mismo código de evento."),
    ("sngr01_nucleo_familiar", "sngr02_miembro_familiar", "nucleo_familiar_id", "1 → N",
     "Un núcleo tiene muchas personas. El 8143 se consulta con cada nucleo_familiar_id que devuelve el 8144."),
]
ENLACE_NOTAS = [
    ("Datos vigentes", "Cada registro (evento, núcleo o persona) lleva sus propias versiones. Para ver lo actual, "
     "filtrar ended_at IS NULL en cada tabla, como en el SQL. No usar max(version)."),
    ("Cómo estaba en una fecha", "Filtrar created_at <= fecha AND (ended_at IS NULL OR ended_at > fecha) en cada tabla. "
     "Las fechas son las de nuestras cargas, no las del sistema de la SNGR."),
    ("Control de completitud", "sngr03_evento.total_nucleos debe ser igual a los núcleos vigentes de "
     "sngr01. Si los miembros cargados son menos, faltan núcleos cuyo 8143 falló (ver logs)."),
    ("Ubicación", "La provincia, cantón y parroquia del evento son de referencia (zona del evento). "
     "Para analizar la afectación usar la ubicación de cada núcleo."),
    ("Fecha", "fecha_ocurrencia llega como medianoche UTC: para la fecha del evento usar "
     "(fecha_ocurrencia AT TIME ZONE 'UTC')::date; en hora de Ecuador se ve como el día anterior."),
]
ENLACE_NOTAS_VIGENTE = [
    ("Una fila por registro", "Hay una sola fila por cada id de evento, núcleo o persona, con su información más actualizada."),
    ("Control de completitud", "sngr03_evento.total_nucleos debe ser igual a los núcleos de sngr01 del mismo evento. "
     "Hay núcleos sin personas porque la fuente no las entrega: usar LEFT JOIN para no perderlos."),
    *ENLACE_NOTAS[3:],
]

# Metadata vista por quien consulta: las columnas existen en la tabla, pero solo created_at sirve para analizar.
METADATA_VIGENTE = [
    ("created_at", "timestamptz", "Desde cuándo está así el registro en nuestra base: fecha de su primera carga o de su último cambio."),
    ("raw_data", "jsonb", "Registro tal como llegó de la fuente. Sirve para ver un valor original que no se pudo convertir."),
    ("version", "integer", "Uso interno del proceso. No hace falta para analizar."),
    ("ended_at", "timestamptz", "Uso interno del proceso. Aquí siempre está vacía."),
    ("content_hash", "char(64)", "Uso interno del proceso. No hace falta para analizar."),
]


def _vigente(texto: str) -> str:
    """Texto de paquetes.toml (que describe el histórico) para la vista vigente."""
    return texto.split(" Histórico por registro:")[0].replace("las filas vigentes (ended_at IS NULL) de", "las filas de")


def _enlace_md() -> list[str]:
    out = ["", "## Cómo se enlazan las tablas", "",
           "```", "sngr03_evento ──codigo_evento (1→N)──▶ sngr01_nucleo_familiar ──nucleo_familiar_id (1→N)──▶ sngr02_miembro_familiar", "```", "",
           "| Desde | Hacia | Columna | Cardinalidad | Qué significa |", "|---|---|---|---|---|"]
    out += [f"| `{a}` | `{b}` | `{col}` | {card} | {txt} |" for a, b, col, card, txt in ENLACES]
    out += [""] + [f"- **{t}.** {txt}" for t, txt in ENLACE_NOTAS]
    out += ["", "```sql", ENLACE_SQL + ";", "```"]
    return out


def _enlace_html() -> str:
    e = escape
    filas = "".join(f"<tr><td><code class=col>{e(a)}</code></td><td><code class=col>{e(b)}</code></td>"
                    f"<td><code>{e(col)}</code></td><td><span class=ty>{e(card)}</span></td><td>{e(txt)}</td></tr>"
                    for a, b, col, card, txt in ENLACES)
    notas = "".join(f"<div><dt>{e(t)}</dt><dd>{e(txt)}</dd></div>" for t, txt in ENLACE_NOTAS_VIGENTE)
    return (f'<section class="band" id="enlace"><div class="in"><span class="eye">Relaciones</span>'
            f'<h2>Cómo se enlazan las tablas</h2>'
            f'<p class="lead">Evento → núcleos → personas. Las tablas se unen por estas columnas.</p>'
            f'<div class="scroll"><table class="stack"><thead><tr><th>Desde</th><th>Hacia</th><th>Columna</th>'
            f'<th>Cardinalidad</th><th>Qué significa</th></tr></thead><tbody>{filas}</tbody></table></div>'
            f'<dl class="ficha notas">{notas}</dl>'
            f'<p class="lead">Consulta de ejemplo (copiar y pegar):</p><pre class="sql"><code>{e(ENLACE_SQL_VIGENTE)};</code></pre>'
            f'</div></section>')


@dataclass(frozen=True)
class Catalogo:
    paquete: int
    columna: str
    campo: str
    fuente: str
    descripcion: str
    tipo_respuesta: str
    valores: tuple            # (código, categoría) según la fuente
    nota_fuente: tuple = ()
    observado: tuple = ()     # (código, texto que llega, personas) en los datos cargados
    observado_nota: str = ""

    @property
    def ancla(self) -> str:
        return f"cat-{self.columna}"


def cargar_catalogos(ruta: Path, paquetes: list[Paquete]) -> list[Catalogo]:
    """Lee catalogos.toml (si existe) y valida que cada catálogo apunte a una columna real del modelo."""
    if not ruta.exists():
        return []
    columnas = {(p.codigo, c.nombre) for p in paquetes for c in p.columnas}
    cats = []
    for d in tomllib.loads(ruta.read_text(encoding="utf-8")).get("catalogo", []):
        c = Catalogo(int(d["paquete"]), d["columna"], d["campo"], str(d["fuente"]), d["descripcion"], d["tipo_respuesta"],
                     tuple(tuple(v) for v in d["valores"]), tuple(d.get("nota_fuente", ())),
                     tuple(tuple(v) for v in d.get("observado", ())), d.get("observado_nota", ""))
        if (c.paquete, c.columna) not in columnas:
            raise ErrorConfig(f"{ruta.name}: la columna {c.columna} no existe en el paquete {c.paquete} de paquetes.toml.")
        cats.append(c)
    return cats


def _tabla_de(paquetes: list[Paquete], codigo: int) -> str:
    return next((nombre_tabla(p) for p in paquetes if p.codigo == codigo and p.tabla), str(codigo))


def _catalogos_md(cats: list[Catalogo], paquetes: list[Paquete]) -> list[str]:
    if not cats:
        return []
    out = ["", "## Catálogos explicativos de la fuente", "",
           "Definiciones entregadas por la SNGR para interpretar códigos. Solo documentación: los datos se guardan tal como llegan."]
    for c in cats:
        out += ["", f"### `{_tabla_de(paquetes, c.paquete)}.{c.columna}`", "",
                f"- **Fuente:** {c.fuente} · paquete {c.paquete} · variable `{c.campo}`",
                f"- **Descripción:** {c.descripcion}",
                f"- **Tipo de respuesta:** {c.tipo_respuesta}", "",
                "| Código | Categoría (según la fuente) |", "|---|---|"]
        out += [f"| {k} | {v} |" for k, v in c.valores]
        for t in c.nota_fuente:
            out += ["", t]
        if c.observado:
            out += ["", "**Observado en los datos cargados:**", "",
                    "| Código | Texto que llega | Personas |", "|---|---|---|"]
            out += [f"| {k} | {v} | {n:,} |".replace(",", " ") for k, v, n in c.observado]
        if c.observado_nota:
            out += ["", f"> ⚠ {c.observado_nota}"]
    return out


def _catalogos_html(cats: list[Catalogo], paquetes: list[Paquete]) -> str:
    if not cats:
        return ""
    e = escape
    bloques = []
    for c in cats:
        def_ = "".join(f"<tr><td class=n>{k}</td><td>{e(v)}</td></tr>" for k, v in c.valores)
        obs = "".join(f"<tr><td class=n>{k}</td><td>{e(v)}</td><td class=n>{n:,}</td></tr>".replace(",", "&#8239;")
                      for k, v, n in c.observado)
        notas = "".join(f"<p class=lead>{e(t)}</p>" for t in c.nota_fuente)
        lado_obs = (f'<div><h3>Observado en los datos cargados</h3><div class="scroll"><table class="stack"><thead><tr><th>Código</th>'
                    f'<th>Texto que llega</th><th>Personas</th></tr></thead><tbody>{obs}</tbody></table></div></div>') if c.observado else ""
        aviso = f'<p class="aviso">{e(c.observado_nota)}</p>' if c.observado_nota else ""
        bloques.append(
            f'<div class="cat" id="{e(c.ancla)}"><span class="eye">Fuente {e(c.fuente)} · paquete {c.paquete}</span>'
            f'<h3 class="ct"><code>{e(_tabla_de(paquetes, c.paquete))}.{e(c.columna)}</code></h3>'
            f'<dl class="ficha"><div><dt>Variable DINARDAP</dt><dd><code>{e(c.campo)}</code></dd></div>'
            f'<div><dt>Descripción</dt><dd>{e(c.descripcion)}</dd></div>'
            f'<div><dt>Tipo de respuesta</dt><dd>{e(c.tipo_respuesta)}</dd></div>'
            f'<div><dt>Categorías</dt><dd>{len(c.valores)} según la fuente</dd></div></dl>'
            f'{aviso}<div class="dos"><div><h3>Según la fuente</h3><div class="scroll"><table class="stack"><thead><tr><th>Código</th>'
            f'<th>Categoría</th></tr></thead><tbody>{def_}</tbody></table></div></div>{lado_obs}</div>{notas}</div>')
    return (f'<section class="band mt" id="catalogos"><div class="in"><span class="eye">Catálogos de la fuente</span>'
            f'<h2>Qué significan los códigos</h2><p class="lead">Definiciones entregadas por la SNGR para interpretar códigos. '
            f'Solo documentación: los datos se guardan tal como llegan.</p>{"".join(bloques)}</div></section>')


def markdown(paquetes: list[Paquete], catalogos: list[Catalogo] = ()) -> str:
    tablas = sorted((p for p in paquetes if p.tabla), key=lambda p: p.tabla)
    con_cat = {(c.paquete, c.columna) for c in catalogos}
    out = [
        "# Diccionario de datos · Evaluación Inicial de Necesidades (EVIN)",
        "",
        CONTEXTO_MD,
        "",
        f"> Generado desde `paquetes.toml` el {date.today():%d-%m-%Y} con `consumo diccionario`. No editar a mano.",
        "",
        "| Tabla | Paquete DINARDAP | Clave de consulta | Llave primaria |",
        "|---|---|---|---|",
    ]
    for p in tablas:
        pk = ", ".join(p.llave + ["version"])
        out.append(f"| `{nombre_tabla(p)}` | {p.codigo} {p.nombre} | {', '.join(columnas_clave(p))} | {pk} |")
    for p in paquetes:
        if not p.tabla:
            out.append(f"| — | {p.codigo} {p.nombre} | — | {p.descripcion} |")
    for p in tablas:
        out += ["", f"## `{nombre_tabla(p)}`", "", p.descripcion, "",
                "| # | Columna | Tipo | Origen | Descripción |", "|---|---|---|---|---|"]
        for i, c in enumerate(p.columnas, 1):
            clave = " (PK)" if c.nombre in p.llave else ""
            cat = " Ver catálogo de la fuente abajo." if (p.codigo, c.nombre) in con_cat else ""
            out.append(f"| {i} | `{c.nombre}`{clave} | {SQL_TIPO[c.tipo]} | {_origen(c, p)} | {c.comentario}{cat} |")
    out += _enlace_md()
    out += _catalogos_md(list(catalogos), paquetes)
    out += ["", "## Columnas de metadata (en todas las tablas)", "",
            "| Columna | Tipo | Descripción |", "|---|---|---|"]
    out += [f"| `{n}` | {t.replace(' NOT NULL', '')} | {d} |" for n, t, d in METADATA]
    return "\n".join(out) + "\n"


def _personal(c) -> bool:
    return "DATO PERSONAL" in c.comentario


def html(paquetes: list[Paquete], catalogos: list[Catalogo] = ()) -> str:
    tablas = sorted((p for p in paquetes if p.tabla), key=lambda p: p.tabla)
    anclas = {(c.paquete, c.columna): c.ancla for c in catalogos}
    pendientes = [p for p in paquetes if not p.tabla]
    e = escape

    def tabla_html(p: Paquete) -> str:
        claves = columnas_clave(p)
        filas = "".join(
            f"<tr><td class=n>{i}</td><td><code class=col>{e(c.nombre)}</code>"
            f"{'<span class=\"chip k\">clave</span>' if c.nombre in p.llave else ''}"
            f"{'<span class=\"chip pd\">dato personal</span>' if _personal(c) else ''}"
            f"{f'<a class=\"chip cg\" href=\"#{anclas[(p.codigo, c.nombre)]}\">catálogo</a>' if (p.codigo, c.nombre) in anclas else ''}</td>"
            f"<td><span class=ty>{SQL_TIPO[c.tipo]}</span></td><td><code class=src>{e(_origen(c, p).replace('`', ''))}</code></td>"
            f"<td>{e(_vigente(c.comentario.replace('DATO PERSONAL. ', '')))}</td></tr>"
            for i, c in enumerate(p.columnas, 1))
        pd = sum(_personal(c) for c in p.columnas)
        return (
            f'<section class="band tabla" id="{e(p.tabla)}"><div class="in">'
            f'<p class="eye">Paquete {p.codigo} · {e(p.nombre)}</p><h2><code>{e(nombre_tabla(p))}</code></h2>'
            f'<dl class="ficha"><div><dt>Clave de consulta</dt><dd><code>{e(", ".join(claves))}</code></dd></div>'
            f'<div><dt>Identifica cada fila</dt><dd><code>{e(" + ".join(p.llave))}</code></dd></div>'
            f'<div><dt>Columnas</dt><dd>{len(p.columnas)} de información + {len(METADATA)} del proceso</dd></div>'
            f'<div><dt>Datos personales</dt><dd>{pd} columnas</dd></div></dl>'
            f'<p class="lead">{e(_vigente(p.descripcion))}</p>'
            f'<div class="busca"><input class="f" type="search" id="f-{e(p.tabla)}" placeholder="Filtrar por nombre, tipo o descripción" '
            f'aria-label="Filtrar columnas de {e(p.tabla)}"><span class="cnt" aria-live="polite"></span></div>'
            f'<div class="scroll"><table class="stack"><thead><tr><th>#</th><th>Columna</th><th>Tipo</th>'
            f'<th>Campo DINARDAP</th><th>Descripción</th></tr></thead><tbody>{filas}</tbody></table></div></div></section>')

    meta = "".join(f"<tr><td><code class=col>{n}</code></td><td><span class=ty>{t}</span></td><td>{e(d)}</td></tr>"
                   for n, t, d in METADATA_VIGENTE)
    tarjetas = "".join(
        f'<a class="card" href="#{e(p.tabla)}"><span class="eye">Paquete {p.codigo}</span><code>{e(nombre_tabla(p))}</code>'
        f'<span>Clave <code>{e(", ".join(columnas_clave(p)))}</code></span><b>{len(p.columnas)}</b><span>columnas de información</span></a>'
        for p in tablas)
    tarjetas += "".join(
        f'<div class="card res"><span class="eye">Paquete {p.codigo} · reservada</span><code>{e(p.nombre)}</code>'
        f'<span>{e(p.descripcion)}</span></div>' for p in pendientes)
    nav = "".join(f'<a href="#{e(p.tabla)}">{e(nombre_tabla(p))}</a>' for p in tablas)
    if catalogos:
        nav += '<a href="#catalogos">Catálogos de la fuente</a>'
    n = {p.tabla: len(p.columnas) for p in tablas}
    return PLANTILLA.substitute(
        contexto=e(CONTEXTO), hoy=f"{date.today():%d-%m-%Y}",
        n_tablas=len(tablas), n_info=sum(len(p.columnas) for p in tablas),
        n_pd=sum(_personal(c) for p in tablas for c in p.columnas), n_meta=len(METADATA),
        diagrama=DIAGRAMA.substitute(n1=n.get("sngr01_nucleo_familiar", 0), n2=n.get("sngr02_miembro_familiar", 0), n3=n.get("sngr03_evento", 0)), tarjetas=tarjetas, nav=nav,
        tablas="".join(tabla_html(p) for p in tablas) + _catalogos_html(list(catalogos), paquetes), meta=meta, enlace=_enlace_html())


# Diagrama de la relación entre tablas (posiciones fijas; los conteos salen de paquetes.toml).
DIAGRAMA = Template("""
<svg class="er" viewBox="0 0 980 560" role="img" aria-label="Diagrama: sngr03_evento se relaciona uno a muchos con sngr01_nucleo_familiar por codigo_evento, y sngr01_nucleo_familiar uno a muchos con sngr02_miembro_familiar por nucleo_familiar_id">
 <g class="c"><rect width="400" height="316" rx="16"/><line x1="0" x2="400" y1="70" y2="70"/><line x1="24" x2="376" y1="252" y2="252"/></g>
 <text x="24" y="36" class="tn">sngr01_nucleo_familiar</text><text x="24" y="56" class="ts">paquete 8144 · 1 fila = 1 núcleo familiar</text>
 <rect x="24" y="85" width="26" height="16" rx="4" class="pk"/><text x="37" y="97" class="pkt">ID</text>
 <text x="60" y="98" class="b rl">codigo_evento</text><text x="376" y="98" class="ty">text</text>
 <rect x="24" y="113" width="26" height="16" rx="4" class="pk"/><text x="37" y="125" class="pkt">ID</text><text x="60" y="126" class="b rl">nucleo_familiar_id</text><text x="376" y="126" class="ty">bigint</text>
 <text x="60" y="154">edificacion_id</text><text x="376" y="154" class="ty">bigint</text>
 <text x="60" y="182">provincia · canton · parroquia</text>
 <text x="60" y="210">jefe_familia_* · informante_*</text>
 <text x="60" y="238" class="ts">$n1 columnas de información</text>
 <text x="60" y="278" >created_at</text><text x="376" y="278" class="ty">timestamptz</text>
 <text x="60" y="300" class="ts">y otras 4 columnas del proceso</text>

 <g class="c" transform="translate(580 0)"><rect width="400" height="316" rx="16"/><line x1="0" x2="400" y1="70" y2="70"/><line x1="24" x2="376" y1="252" y2="252"/></g>
 <text x="604" y="36" class="tn">sngr02_miembro_familiar</text><text x="604" y="56" class="ts">paquete 8143 · 1 fila = 1 persona</text>
 <rect x="604" y="85" width="26" height="16" rx="4" class="pk"/><text x="617" y="97" class="pkt">ID</text>
 <text x="640" y="98" class="b rl">nucleo_familiar_id</text><text x="956" y="98" class="ty">bigint</text>
 <rect x="604" y="113" width="26" height="16" rx="4" class="pk"/><text x="617" y="125" class="pkt">ID</text>
 <text x="640" y="126" class="b">miembro_familiar_id</text><text x="956" y="126" class="ty">bigint</text>
 <text x="640" y="154">cedula · nombres · apellidos</text>
 <text x="640" y="182">edad · sexo_id · sexo</text>
 <text x="640" y="210">parentesco · herido · fallecido</text>
 <text x="640" y="238" class="ts">$n2 columnas de información</text>
 <text x="640" y="278" >created_at</text><text x="956" y="278" class="ty">timestamptz</text>
 <text x="640" y="300" class="ts">y otras 4 columnas del proceso</text>

 <path d="M400 121 H490 V93 H580" class="ln"/><circle cx="400" cy="121" r="5" class="dot"/><circle cx="580" cy="93" r="5" class="dot"/>
 <text x="412" y="111" class="card">1</text><text x="560" y="84" class="card">N</text>
 <text x="490" y="158" text-anchor="middle" class="cap">un núcleo,</text>
 <text x="490" y="176" text-anchor="middle" class="cap">N personas</text>
 <text x="490" y="202" text-anchor="middle" class="cap2">por nucleo_familiar_id</text>

 <g class="c" transform="translate(0 392)"><rect width="400" height="160" rx="16"/><line x1="0" x2="400" y1="62" y2="62"/></g>
 <text x="24" y="424" class="tn">sngr03_evento</text><text x="24" y="444" class="ts">paquete 8145 · 1 fila = 1 evento</text>
 <rect x="24" y="469" width="26" height="16" rx="4" class="pk"/><text x="37" y="481" class="pkt">ID</text>
 <text x="60" y="482" class="b rl">codigo_evento</text><text x="376" y="482" class="ty">text</text>
 <text x="60" y="510">tipo · estado · fecha_ocurrencia · total_nucleos</text>
 <text x="60" y="536" class="ts">$n3 columnas de información</text>

 <path d="M200 392 V316" class="ln"/><circle cx="200" cy="392" r="5" class="dot"/><circle cx="200" cy="316" r="5" class="dot"/>
 <text x="212" y="384" class="card">1</text><text x="212" y="334" class="card">N</text>
 <text x="440" y="440" class="cap">un evento, N núcleos</text>
 <text x="440" y="462" class="cap2">por codigo_evento (parámetro de 8144 y 8145).</text>
 <text x="440" y="490" class="cap">control de completitud</text>
 <text x="440" y="512" class="cap2">total_nucleos del evento = núcleos</text>
 <text x="440" y="530" class="cap2">de ese evento en sngr01.</text>
</svg>""")

PLANTILLA = Template("""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Diccionario de datos EVIN</title>
<meta name="claude:search" content="Diccionario de datos EVIN: qué guarda cada tabla y qué significa cada columna de sngr01_nucleo_familiar, sngr02_miembro_familiar y sngr03_evento. Muestra el diagrama de relaciones, qué identifica cada fila, tipos, campo de origen en DINARDAP, catálogos de la fuente y SQL de enlace. Una fila por registro, lo más actualizado. Página en índigo oscuro y amarillo.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Sora:wght@600;700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light dark;--noche:#14103F;--indigo:#4A41C4;--sol:#FFC62E;--cian:#19B5D9;--coral:#F0614E;
--bg:light-dark(#F7F6FC,#0C0A26);--card:light-dark(#fff,#16133A);--ink:light-dark(#14103F,#ECEBFA);--mute:light-dark(#5E5A85,#A7A3CC);
--line:light-dark(#E6E4F3,#2A265A);--acc:light-dark(#4A41C4,#A9A3FF);--bruma:light-dark(#E7E5FB,#262163);
--pdbg:light-dark(#FDE6E2,#3B1C2A);--pdtx:light-dark(#A3321F,#FFB3A5)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
html{scroll-padding-top:24px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 Inter,system-ui,sans-serif;overflow-x:clip;-webkit-font-smoothing:antialiased}
h1,h2{font-family:Sora,Inter,sans-serif;font-weight:700;line-height:1.08;margin:0 0 .45em;letter-spacing:-.01em}
h1{font-size:clamp(34px,5.2vw,54px)}h2{font-size:clamp(22px,2.8vw,30px);overflow-wrap:anywhere}
h2 code{font:inherit}
p{max-width:72ch;margin:0 0 1em}
code{font-family:"JetBrains Mono",ui-monospace,Consolas,monospace;font-size:.88em;overflow-wrap:anywhere}
a{color:var(--acc)}
.band{padding-block:clamp(36px,5vw,72px);padding-inline:max(5vw,16px)}.in{max-width:1240px;margin:0 auto}
.eye{display:block;font-size:13px;font-weight:600;color:var(--acc);margin:0 0 8px}
.hero{position:relative;background:radial-gradient(rgba(255,255,255,.07) 1px,transparent 1.6px) 0 0/22px 22px,var(--noche);color:#fff;overflow:hidden}
.hero .eye{color:var(--sol)}
.hero p{color:#CFCBF0;font-size:17px}
.hero .meta{font-size:14px;color:#A9A4DA}.hero code{color:#fff}
.sky i{position:absolute;border-radius:50%;width:var(--s);height:var(--s);background:var(--c);top:var(--y);right:var(--x)}
.figs{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:32px 0 40px;border-top:1px solid #2E2A6B}
@media(max-width:700px){.figs{grid-template-columns:repeat(2,minmax(0,1fr))}}
.figs div{padding:16px 16px 0 0}.figs b{display:block;font:700 clamp(30px,4vw,44px)/1 Sora,sans-serif}
.figs .s b{color:var(--sol)}.figs span{font-size:14px;color:#B9B5E2}
.diag{overflow-x:auto;padding-bottom:4px}
svg.er{display:block;width:100%;min-width:640px;max-width:1100px;height:auto}
.er text{font:14px Inter,sans-serif;fill:#14103F}.er .c rect{fill:#fff}.er .c line{stroke:#E6E4F3}
.er .tn{font:700 19px Sora,sans-serif}.er .ts{font-size:13px;fill:#6A6690}.er .b{font-weight:600}
.er .ty{font:13px "JetBrains Mono",monospace;fill:#6A6690;text-anchor:end}.er .rl{fill:#0E7E9C}
.er .pk{fill:var(--sol)}.er .pkt{font:700 10px Inter,sans-serif;fill:#14103F;text-anchor:middle}
.er .dot{fill:var(--cian)}.er .ln{fill:none;stroke:var(--cian);stroke-width:2.5}
.er .card{font:700 16px Sora,sans-serif;fill:var(--cian)}.er .cap{font:600 14px Inter,sans-serif;fill:#fff}.er .cap2{font-size:13px;fill:#B9B5E2}
.er .res{fill:none;stroke:var(--sol);stroke-width:1.5;stroke-dasharray:6 6}.er .rt{font:700 15px Sora,sans-serif;fill:var(--sol)}
.nota{font-size:14px;color:#A9A4DA;margin-top:14px}
.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
@media(max-width:860px){.cards{grid-template-columns:minmax(0,1fr)}}
.card{display:flex;flex-direction:column;gap:4px;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px 24px;color:var(--ink);text-decoration:none;font-size:14px;transition:border-color .2s}
a.card:hover{border-color:var(--acc)}a.card:focus-visible{outline:3px solid var(--sol);outline-offset:2px}
.card>code{font-size:16px;font-weight:600;margin-bottom:6px}.card b{font:700 34px/1 Sora,sans-serif;color:var(--acc);margin-top:12px}
.card span{color:var(--mute)}.card .eye{color:var(--acc)}
.card.res{border-style:dashed;background:transparent}.card.res .eye{color:var(--mute)}
.scroll{overflow-x:auto}
.links{display:flex;gap:8px;flex-wrap:wrap;margin-top:24px}
.links a{flex:none;font-size:14px;padding:8px 14px;border-radius:99px;background:var(--bruma);color:var(--acc);text-decoration:none;font-weight:600}
.tabla:nth-of-type(even){background:var(--card)}
.ficha{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0;margin:18px 0 22px;border-block:1px solid var(--line)}
@media(max-width:860px){.ficha{grid-template-columns:repeat(2,minmax(0,1fr))}}
.ficha div{padding:12px 16px 12px 0}.ficha dt{font-size:13px;color:var(--mute)}.ficha dd{margin:2px 0 0;font-weight:600}
.lead{color:var(--mute)}
.busca{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;margin:6px 0 14px}
.f{font:16px Inter,sans-serif;min-height:44px;width:min(100%,380px);padding:8px 14px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink)}
.f:focus-visible{outline:3px solid var(--sol);outline-offset:1px;border-color:var(--indigo)}
.cnt{font-size:14px;color:var(--mute)}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mute);font-size:13px;font-weight:500;border-bottom-color:var(--ink)}
td.n{color:var(--mute);font-variant-numeric:tabular-nums;width:3em}
.col{font-weight:600;color:var(--ink);margin-right:8px}.src{color:var(--mute)}
.ty{font:13px "JetBrains Mono",ui-monospace,monospace;color:var(--acc);white-space:nowrap}
.chip{display:inline-block;font-size:12px;padding:1px 9px;border-radius:99px;font-weight:600;white-space:nowrap;margin:2px 6px 0 0}
.k{background:var(--sol);color:#14103F}.pd{background:var(--pdbg);color:var(--pdtx)}
.mt{background:var(--bruma)}.mt .lead{color:var(--ink)}
.mt table{background:var(--card);border-radius:14px}
.chip.cg{background:var(--bruma);color:var(--acc);text-decoration:none}
.cat{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:24px;margin-top:20px}
.cat h3{font:600 16px Sora,Inter,sans-serif;margin:18px 0 8px}.cat h3.ct{font-size:20px;margin:0 0 4px}.cat h3.ct code{font:inherit}
.dos{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px}@media(max-width:860px){.dos{grid-template-columns:minmax(0,1fr)}}
.aviso{border-left:4px solid var(--sol);background:var(--bruma);padding:12px 16px;border-radius:0 10px 10px 0;max-width:none}
.cat .lead{margin-top:14px}
pre.sql{background:var(--noche);color:#ECEBFA;border-radius:14px;padding:18px 20px;overflow-x:auto;font-size:13px;line-height:1.55;margin:0}
.notas{grid-template-columns:repeat(2,minmax(0,1fr))}.notas dd{font-weight:400}
@media(max-width:700px){.notas{grid-template-columns:minmax(0,1fr)}}
footer{background:var(--noche);color:#A9A4DA;font-size:14px}
footer p{margin:0}
@media(max-width:600px){table{font-size:13px}.stack thead{display:none}.stack tr{display:grid;padding-block:10px;border-bottom:1px solid var(--line)}.stack td{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;width:auto}.stack td::before{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;color:var(--mute);font-size:12px}.stack td:empty{display:none}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
</style>
<script>new MutationObserver(()=>{for(const c of document.querySelectorAll('.stack td:not([data-l])')){let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}).observe(document,{childList:true,subtree:true})</script>
</head><body>
<header class="band hero"><div class="sky" aria-hidden="true"><i style="--s:14px;--c:#FFC62E;--y:12%;--x:12%"></i><i style="--s:6px;--c:#fff;--y:26%;--x:20%"></i><i style="--s:10px;--c:#19B5D9;--y:40%;--x:26%"></i><i style="--s:9px;--c:#8E86F5;--y:36%;--x:7%"></i></div>
<div class="in">
<span class="eye">Diccionario de datos · Evaluación Inicial de Necesidades (EVIN)</span>
<h1>Qué guarda cada tabla y qué significa cada columna</h1>
<p>$contexto</p>
<p class="meta">Cada tabla tiene una fila por registro, con su información más actualizada. Documento del $hoy.</p>
<div class="figs"><div><b>$n_tablas</b><span>tablas de información</span></div><div><b>$n_info</b><span>columnas de información</span></div><div class="s"><b>$n_pd</b><span>columnas con datos personales</span></div><div><b>$n_meta</b><span>columnas del proceso en cada tabla</span></div></div>
<div class="diag">$diagrama</div>
<p class="nota">ID = columnas que identifican cada fila.</p>
</div></header>
<section class="band"><div class="in">
<span class="eye">Tablas</span><h2>Una tabla por paquete DINARDAP</h2>
<p class="lead">Una fila por evento, por núcleo familiar y por persona: siempre lo más actualizado que entregó la fuente.</p>
<div class="cards">$tarjetas</div>
<nav class="links scroll" aria-label="Secciones"><a href="#enlace">Cómo se enlazan</a>$nav<a href="#metadata">Columnas del proceso</a></nav>
</div></section>
$enlace
$tablas
<section class="band mt" id="metadata"><div class="in">
<span class="eye">Columnas del proceso</span><h2>Cinco columnas al final de todas las tablas</h2>
<p class="lead">Las agrega el proceso de carga, no vienen de la fuente. Para analizar solo interesa <code>created_at</code>.</p>
<div class="scroll"><table class="stack"><thead><tr><th>Columna</th><th>Tipo</th><th>Descripción</th></tr></thead><tbody>$meta</tbody></table></div>
</div></section>
<footer class="band"><div class="in"><p>Valores guardados tal como llegan de la fuente: solo el vacío pasa a NULL y lo que no convierte al tipo queda NULL con el original en <code>raw_data</code>. Columnas marcadas como dato personal: aplica la LOPDP.</p></div></footer>
<script>{
for(const f of document.querySelectorAll('.f')){
 const s=f.closest('section'),t=s.querySelector('tbody'),c=s.querySelector('.cnt'),n=t.rows.length;
 const upd=()=>{const q=f.value.trim().toLowerCase();let k=0;for(const r of t.rows){r.hidden=!!q&&!r.textContent.toLowerCase().includes(q);if(!r.hidden)k++}
  c.textContent=q?(k?k+' de '+n+' columnas':'Ninguna columna coincide'):n+' columnas'};
 f.addEventListener('input',upd);upd()}
}</script>
</body></html>
""")
