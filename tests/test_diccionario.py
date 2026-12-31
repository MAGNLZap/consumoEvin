"""El diccionario publicado (HTML) describe solo lo vigente; el técnico (Markdown), el histórico."""

import re

from consumo import diccionario
from consumo.config import RAIZ, cargar_paquetes

PAQS = list(cargar_paquetes(RAIZ / "paquetes.toml").values())


def test_html_sin_historico_y_markdown_con_historico():
    h, m = diccionario.html(PAQS), diccionario.markdown(PAQS)
    visible = re.sub(r"<(style|script)>.*?</\1>", "", h, flags=re.S)
    for palabra in ("Histórico", "histórico", "ended_at IS NULL", "max(version)", "data lake", "réplica", "logs"):
        assert palabra not in visible, palabra
    assert visible.count("ended_at") == 1                     # solo su fila, como columna de uso interno
    assert "Histórico por registro" in m and "ended_at IS NULL" in m
    for p in PAQS:                                            # ninguna columna se pierde
        assert all(f"<code class=col>{c.nombre}</code>" in h for c in p.columnas)
    assert {n for n, *_ in diccionario.METADATA_VIGENTE} == {n for n, *_ in diccionario.METADATA}
