"""
Arma la carpeta que se entrega, después de que PyInstaller generó el ejecutable.
Lo llama construir_exe.bat (paso 4) con la ruta de la carpeta del programa:

    python armar_carpeta.py "<...>\\dist\\ExtractorAfO"

Estructura resultante:

    ExtractorAfO\\
    ├─ 1. Resultados\\        (vacía; aquí quedan el dashboard y los CSV)
    ├─ 2. Guías\\             Guía de uso del dashboard.pdf · LEEME - Extractor.txt
    ├─ 3. Configuración\\     Plantilla AfO.xlsx · HomologarGeneral.xlsx · reglas_limpieza.xlsx · config.json
    ├─ Sistema\\              librerías (PyInstaller) · Insumos\\ · Modelos\\
    └─ ExtractorAfO.exe

Sale con código 1 si falta algo imprescindible (avisa qué falta y dónde copiarlo).
"""
import os
import sys
import shutil

ORIGEN = os.path.dirname(os.path.abspath(__file__))

RESULTADOS = "1. Resultados"
GUIAS      = "2. Guías"
CONFIG     = "3. Configuración"
SISTEMA    = "Sistema"

# (archivo en el código fuente, carpeta de destino, nombre en destino, imprescindible, qué pasa si falta)
ARCHIVOS = [
    ("Plantilla AfO.xlsx",       CONFIG, "Plantilla AfO.xlsx",            True,
     "sin ella el programa no puede consultar SAP"),
    ("HomologarGeneral.xlsx",    CONFIG, "HomologarGeneral.xlsx",         True,
     "sin él no se puede homologar la extracción"),
    ("reglas_limpieza.xlsx",     CONFIG, "reglas_limpieza.xlsx",          True,
     "sin él no se genera la base limpia"),
    ("config.json",              CONFIG, "config.json",                   True,
     "el programa crearía uno con los valores por defecto"),
    ("Guia_uso_dashboard.pdf",   GUIAS,  "Guía de uso del dashboard.pdf", False,
     "el usuario no tendrá la guía del dashboard"),
    ("LEEME.txt",                GUIAS,  "LEEME - Extractor.txt",         False,
     "el usuario no tendrá las instrucciones del extractor"),
]
CARPETAS = [
    ("Insumos", SISTEMA, os.path.join("Insumos", "historico_raw.csv"),
     "sin el histórico 2019–2025 no se genera la base limpia"),
    ("Modelos", SISTEMA, os.path.join("Modelos", "generar_dashboard.py"),
     "sin los modelos el programa actualiza la base pero no genera el dashboard"),
]


def main(destino):
    if not os.path.isdir(destino):
        print(f"  ERROR: no existe la carpeta del programa: {destino}")
        return 1
    for d in (RESULTADOS, GUIAS, CONFIG, SISTEMA):
        os.makedirs(os.path.join(destino, d), exist_ok=True)

    faltan = []
    for nombre, carpeta, nombre_dest, imprescindible, efecto in ARCHIVOS:
        src = os.path.join(ORIGEN, nombre)
        dst = os.path.join(destino, carpeta, nombre_dest)
        if os.path.exists(src):
            shutil.copy2(src, dst)
            print(f"  ✓ {carpeta}\\{nombre_dest}")
        else:
            print(f"  ATENCIÓN: no se encontró \"{nombre}\": {efecto}.")
            print(f"            Cópialo a mano en {os.path.join(destino, carpeta)}")
            if imprescindible:
                faltan.append(nombre)

    for nombre, carpeta, prueba, efecto in CARPETAS:
        src = os.path.join(ORIGEN, nombre)
        dst = os.path.join(destino, carpeta, nombre)
        if os.path.exists(os.path.join(ORIGEN, prueba)):
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", ".ipynb_checkpoints"))
            print(f"  ✓ {carpeta}\\{nombre}\\")
        else:
            print(f"  ATENCIÓN: falta \"{prueba}\": {efecto}.")

    # Restos de la estructura anterior (si se construyó encima de una versión vieja)
    for viejo in ("config.json", "LEEME.txt", "Plantilla AfO.xlsx", "HomologarGeneral.xlsx",
                  "reglas_limpieza.xlsx"):
        p = os.path.join(destino, viejo)
        if os.path.isfile(p):
            os.remove(p)
    for viejo in ("Insumos", "Modelos"):
        p = os.path.join(destino, viejo)
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)

    # Datos de matplotlib que el programa no usa (los gráficos de los notebooks no se dibujan):
    # imágenes de ejemplo y fuentes para PDF/PostScript
    mpl = os.path.join(destino, SISTEMA, "matplotlib", "mpl-data")
    for sub in ("sample_data", os.path.join("fonts", "afm"), os.path.join("fonts", "pdfcorefonts")):
        shutil.rmtree(os.path.join(mpl, sub), ignore_errors=True)

    print()
    print("  Contenido de la carpeta a entregar:")
    for n in sorted(os.listdir(destino), key=lambda x: (not os.path.isdir(os.path.join(destino, x)), x.lower())):
        barra = "\\" if os.path.isdir(os.path.join(destino, n)) else ""
        print(f"    {n}{barra}")
    if faltan:
        print(f"\n  Faltan archivos imprescindibles: {', '.join(faltan)}")
        return 1
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Uso: python armar_carpeta.py <carpeta del programa>")
        sys.exit(1)
    sys.exit(main(sys.argv[1]))
