"""La huella de `verificar` no debe depender de la configuración de cada servidor (orden, zona horaria)."""

from consumo import espejo as esp
from consumo.config import RAIZ, cargar_paquetes

PAQ = cargar_paquetes(RAIZ / "paquetes.toml")


class Conexion:
    """Devuelve las mismas cargas en el orden que se le pida, como dos servidores con distinta intercalación."""
    def __init__(self, cargas):
        self.cargas, self.sql = cargas, []

    def transaction(self):
        import contextlib
        return contextlib.nullcontext()

    def execute(self, sql, *a):
        self.sql.append(sql)
        self.r = [(len(self.cargas),)] if "count(*)" in sql else self.cargas
        return self

    def __iter__(self):
        return iter(self.r)

    def fetchone(self):
        return self.r[0]


def test_huella_no_depende_del_orden_del_servidor():
    cargas = [("2026-18017", "a" * 32), ("2026-18017R", "b" * 32), ("2026 - 1", "c" * 32)]
    x, y = Conexion(cargas), Conexion(cargas[::-1])
    assert esp.huella(x, list(PAQ.values())) == esp.huella(y, list(PAQ.values()))
    assert sum("TimeZone TO 'UTC'" in s for s in x.sql) == 3
    otra = Conexion([cargas[0], cargas[1], ("2026 - 1", "d" * 32)])
    assert esp.huella(x, list(PAQ.values())) != esp.huella(otra, list(PAQ.values()))
