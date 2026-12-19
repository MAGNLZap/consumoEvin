"""Empaqueta el código para llevarlo a otro equipo, SIN credenciales ni datos personales.

Uso:  python scripts/empaquetar.py [destino.zip]
Por defecto crea ../ConsumoEvin_codigo_AAAAMMDD.zip junto a la carpeta del proyecto.

Se excluye: .env (credenciales), logs/ y muestras/ (datos personales, LOPDP), .venv/ (no es portable:
se recrea en el otro equipo) y cachés de Python. Sí va .env.example como plantilla.
"""
import sys
import zipfile
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EXCLUIR_CARPETAS = {".venv", "logs", "muestras", "__pycache__", ".pytest_cache", ".git"}
EXCLUIR_ARCHIVOS = {".env"}
EXCLUIR_SUFIJOS = (".pyc", ".egg-info")


def incluir(rel: Path) -> bool:
    if any(p in EXCLUIR_CARPETAS or p.endswith(".egg-info") for p in rel.parts[:-1]):
        return False
    return rel.name not in EXCLUIR_ARCHIVOS and not rel.name.endswith(EXCLUIR_SUFIJOS)


def main() -> None:
    destino = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ.parent / f"{RAIZ.name}_codigo_{date.today():%Y%m%d}.zip"
    archivos = sorted(p for p in RAIZ.rglob("*") if p.is_file() and incluir(p.relative_to(RAIZ)))
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for p in archivos:
            z.write(p, Path(RAIZ.name) / p.relative_to(RAIZ))
    nombres = {Path(n).parts[1] for n in zipfile.ZipFile(destino).namelist() if len(Path(n).parts) > 1}
    assert not nombres & ({".env", "logs", "muestras", ".venv"}), "se coló algo sensible"
    print(f"{destino} · {len(archivos)} archivos · {destino.stat().st_size / 1024:.0f} KB")
    print("Excluidos: .env, logs/, muestras/, .venv/ y cachés. En el otro equipo: ver README «Llevar el proyecto a otro equipo».")


if __name__ == "__main__":
    main()
