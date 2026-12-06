"""
Corre el pipeline completo con los datos sintéticos, sin SAP ni Windows:

  1. Genera los datos sintéticos si no existen   (datos_sinteticos/generar_datos.py)
  2. Limpieza y unificación                      (limpieza.py)  → salida_demo/DatosCSV/datos_limpios.csv
  3. Modelos LightGBM (PROD y Staff) y clustering (modelos.py ejecuta los notebooks)
  4. Dashboard HTML                              → salida_demo/dashboard/dashboard_alertas.html
  5. Tablas resumen para un agente de IA          → salida_demo/Agente/

Uso:  python src/correr_demo.py [--mes-corte 8] [--sin-paralelo]
"""
import argparse
import os
import subprocess
import sys
import time

import pandas as pd

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(RAIZ, "src")
sys.path.insert(0, SRC)

import limpieza  # noqa: E402
import modelos   # noqa: E402

DATOS = os.path.join(RAIZ, "datos_sinteticos")
REGLAS = os.path.join(RAIZ, "config", "reglas_limpieza_ejemplo.xlsx")
SALIDA = os.path.join(RAIZ, "salida_demo")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--anio-corte", type=int, default=2026)
    ap.add_argument("--mes-corte", type=int, default=8)
    ap.add_argument("--sin-paralelo", action="store_true", help="corre los modelos uno tras otro")
    a = ap.parse_args()
    t0 = time.perf_counter()

    hist_csv = os.path.join(DATOS, "historico_raw.csv")
    nuevo_csv = os.path.join(DATOS, f"extraccion_{a.anio_corte}.csv")
    if not (os.path.exists(hist_csv) and os.path.exists(nuevo_csv)):
        print("1) Generando datos sintéticos...")
        subprocess.run([sys.executable, os.path.join(DATOS, "generar_datos.py"),
                        "--anio-corte", str(a.anio_corte), "--mes-corte", str(a.mes_corte)], check=True)

    print("2) Limpieza y unificación...")
    hist = pd.read_csv(hist_csv, encoding="utf-8-sig", low_memory=False)
    nuevo = pd.read_csv(nuevo_csv, encoding="utf-8-sig", low_memory=False)
    reglas = limpieza.cargar_reglas(REGLAS)
    df, rep = limpieza.limpiar(hist, nuevo, reglas, a.anio_corte, a.mes_corte, a.anio_corte)
    carpeta = os.path.join(SALIDA, "DatosCSV")
    os.makedirs(carpeta, exist_ok=True)
    df.to_csv(os.path.join(carpeta, "datos_limpios.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")

    print("3) Modelos, dashboard y tablas para agente (tarda unos minutos)...")
    html = modelos.ejecutar(SALIDA, os.path.join(SRC, "Modelos"), print,
                            ruta_log=os.path.join(SALIDA, "log_modelos.txt"),
                            paralelo=not a.sin_paralelo, agente=True)
    print(f"\n✓ Listo en {time.perf_counter() - t0:.0f} s\n  Dashboard: {html}")


if __name__ == "__main__":
    main()
