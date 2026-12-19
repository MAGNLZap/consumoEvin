"""La huella de `verificar` no debe depender de la intercalación (collation) de cada servidor."""

from consumo import espejo as esp
from consumo.config import RAIZ, cargar_paquetes

PAQ = cargar_paquetes(RAIZ / "paquetes.toml")


class ConexionQueAnota:
    def __init__(self):
        self.sql = []

    def execute(self, sql, *a):
        self.sql.append(sql)
        return self

    def fetchone(self):
        return (0, 0, "x")


def test_huella_ordena_byte_a_byte_en_todas_las_tablas():
    conn = ConexionQueAnota()
    esp.huella(conn, list(PAQ.values()))
    assert len(conn.sql) == 3
    for sql in conn.sql:
        # tanto en el DISTINCT como en el ORDER BY (PostgreSQL exige la misma expresión en los dos)
        assert sql.count('COLLATE "C"') == 2
        distinto = sql.split("string_agg(DISTINCT ", 1)[1].split(", ','", 1)[0]
        orden = sql.split("ORDER BY ", 1)[1].rsplit("), '')", 1)[0]
        assert distinto == orden
