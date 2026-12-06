"""
Modelos y dashboard — Minera Ejemplo
Ejecuta, sin Jupyter y sin ventanas, los notebooks de modelos y el script del dashboard:

  1. Modelo_LightGBMGerenciasPROD.ipynb  → json modelos/data_prod.json
  2. Modelo_LightGBM_Staff.ipynb         → json modelos/data_staff.json
  3. ClusteringNoEstr.ipynb              → json modelos/data_cluster.json
  4. generar_dashboard.py                → dashboard/dashboard_alertas.html
  5. exportar_agente.py                  → Agente/ (tablas resumen y diccionario para un agente de IA)

PROD corre en paralelo con Clustering → Staff (dos procesos): el tiempo total es el del más
largo. Los notebooks se leen tal cual desde la carpeta de modelos (no hay que convertirlos): si se
actualiza un notebook, basta con reemplazar el .ipynb. Se ejecutan sus celdas de código en
orden, salvo:
  · celdas interactivas (ipywidgets: Dropdown, Button, Output, HBox, VBox…)
  · la celda que imprime el propio notebook (abre un .ipynb)
  · cualquier celda que contenga el comentario  # EXE: omitir
Los gráficos se generan sin pantalla (matplotlib 'Agg') y se descartan.

Todos leen y escriben dentro de la carpeta del proyecto (variable ALERTAS_PROYECTO):
  <proyecto>/DatosCSV/datos_limpios.csv, <proyecto>/json modelos/, <proyecto>/cache/,
  <proyecto>/dashboard/
"""
import os
import re
import sys
import json
import time
import types
import contextlib

# ── Dependencias de los notebooks ───────────────────────────────────────
# Se importan aquí para que PyInstaller las incluya en el ejecutable (el código de los
# notebooks se ejecuta en tiempo de ejecución y PyInstaller no lo ve).
import matplotlib
matplotlib.use("Agg")                     # sin pantalla: sirve en el hilo de trabajo
import matplotlib.pyplot as plt
import matplotlib.gridspec                # noqa: F401
import matplotlib.lines                   # noqa: F401
import numpy                              # noqa: F401
import pandas                             # noqa: F401
import lightgbm                           # noqa: F401
import sklearn.cluster                    # noqa: F401
import sklearn.decomposition              # noqa: F401
import sklearn.metrics                    # noqa: F401
import sklearn.preprocessing              # noqa: F401
import collections, hashlib, pickle, pathlib, warnings, datetime, webbrowser  # noqa: F401,E401
import unicodedata, importlib.util  # noqa: F401,E401  (exportar_agente.py)

PASOS = [
    ("Modelo PROD",   "Modelo_LightGBMGerenciasPROD.ipynb"),
    ("Modelo Staff",  "Modelo_LightGBM_Staff.ipynb"),
    ("Clustering",    "ClusteringNoEstr.ipynb"),
]
SCRIPT_DASHBOARD = "generar_dashboard.py"
SCRIPT_AGENTE = "exportar_agente.py"
HTML_DASHBOARD = os.path.join("dashboard", "dashboard_alertas.html")

_UI_WIDGETS = re.compile(r"widgets\.(Dropdown|Button|Output|HBox|VBox|Label|SelectMultiple|IntSlider|Tab)\b")
_ABRE_IPYNB = re.compile(r"""open\(\s*['"][^'"]+\.ipynb['"]""")


class ErrorModelo(Exception):
    pass


# ============================================================
# Preparación del entorno (sin Jupyter)
# ============================================================
class _Cualquiera:
    """Objeto que acepta cualquier llamada o atributo (reemplazo de ipywidgets)."""
    def __init__(self, *a, **k):
        pass

    def __call__(self, *a, **k):
        return _Cualquiera()

    def __getattr__(self, nombre):
        return _Cualquiera()


def _modulos_reemplazo():
    """Módulos vacíos para ipywidgets / IPython: en el ejecutable no van, pero las celdas de
    configuración los importan (solo las interactivas, que no se ejecutan, los usan).
    No se registran en sys.modules: si matplotlib viera un IPython falso, fallaría."""
    w = types.ModuleType("ipywidgets")
    w.__getattr__ = lambda nombre: _Cualquiera
    dis = types.ModuleType("IPython.display")
    dis.display = dis.clear_output = dis.HTML = dis.Markdown = lambda *a, **k: None
    ip = types.ModuleType("IPython")
    ip.display = dis
    return {"ipywidgets": w, "IPython": ip, "IPython.display": dis}


def _importador():
    """__import__ para el código de los notebooks: usa ipywidgets / IPython reales si están
    instalados; si no, los reemplazos vacíos."""
    import builtins
    original = builtins.__import__
    reemplazos = _modulos_reemplazo()

    def importar(nombre, globals=None, locals=None, fromlist=(), level=0):
        try:
            return original(nombre, globals, locals, fromlist, level)
        except ImportError:
            raiz = nombre.split(".")[0]
            if level == 0 and raiz in ("ipywidgets", "IPython"):
                return reemplazos[nombre] if fromlist else reemplazos[raiz]
            raise
    return importar


def _instalar_reemplazos():
    plt.show = lambda *a, **k: plt.close("all")


class _Salida:
    """Destino de los print de los notebooks: el archivo de log (en el .exe con ventana no
    existe consola, y un print sin destino haría fallar el programa)."""
    def __init__(self, ruta_log):
        self.ruta_log = ruta_log

    def write(self, texto):
        if texto and self.ruta_log:
            try:
                with open(self.ruta_log, "a", encoding="utf-8") as f:
                    f.write(texto)
            except Exception:
                pass
        return len(texto or "")

    def flush(self):
        pass


# ============================================================
# Notebooks
# ============================================================
def celdas_ejecutables(ruta_ipynb):
    """Devuelve [(n_celda, código)] de las celdas que se ejecutan."""
    with open(ruta_ipynb, encoding="utf-8") as f:
        nb = json.load(f)
    celdas, n = [], 0
    for c in nb.get("cells", []):
        if c.get("cell_type") != "code":
            continue
        n += 1
        fuente = c.get("source", "")
        codigo = "".join(fuente) if isinstance(fuente, list) else fuente
        if "# EXE: omitir" in codigo or _UI_WIDGETS.search(codigo) or _ABRE_IPYNB.search(codigo):
            continue
        # Comandos mágicos de Jupyter (%matplotlib inline, !pip ...) fuera
        lineas = [l for l in codigo.splitlines() if not l.lstrip().startswith(("%", "!"))]
        codigo = "\n".join(lineas)
        if codigo.strip():
            celdas.append((n, codigo))
    return celdas


def _correr_codigo_suelto(nombre, codigo, proyecto, ruta_log, parar):
    """Corre un script (.py) con el mismo entorno que los notebooks."""
    _instalar_reemplazos()
    os.environ["ALERTAS_PROYECTO"] = proyecto
    cwd = os.getcwd()
    salida = _Salida(ruta_log)
    try:
        os.chdir(proyecto)
        with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(salida):
            _ejecutar_codigo(nombre, [(1, codigo)], ruta_log, parar)
    finally:
        os.chdir(cwd)


def _ejecutar_codigo(nombre, celdas, ruta_log, parar):
    import builtins
    mis_builtins = dict(vars(builtins))
    mis_builtins["__import__"] = _importador()
    ns = {"__name__": "__main__", "__file__": nombre, "__builtins__": mis_builtins}
    for n, codigo in celdas:
        if parar is not None and parar.is_set():
            raise ErrorModelo("Cancelado por el usuario.")
        _Salida(ruta_log).write(f"\n──── {nombre} · celda {n} ────\n")
        try:
            exec(compile(codigo, f"<{nombre} · celda {n}>", "exec"), ns)
        except Exception as e:
            raise ErrorModelo(f"{nombre}, celda {n}: {type(e).__name__}: {e}") from e
        finally:
            plt.close("all")
    return ns


# ============================================================
# Ejecución (en paralelo o en secuencia)
# ============================================================
# Grupos que corren en paralelo, cada uno en su propio proceso. Dentro de un grupo, en orden.
# El Clustering va ANTES que Staff en su grupo: su celda de diagnóstico lee data_prod.json y
# data_staff.json, y así los lee al principio, cuando ningún otro proceso los está escribiendo
# (PROD tarda bastante más en llegar a su exportación).
GRUPOS_PARALELO = [
    [PASOS[0]],               # Modelo PROD
    [PASOS[2], PASOS[1]],     # Clustering → Modelo Staff
]


def _correr_pasos(pasos, proyecto, carpeta_modelos, ruta_log, avisar, parar=None):
    """Corre una lista de notebooks en orden. avisar(tipo, texto) informa el avance."""
    _instalar_reemplazos()
    os.environ["ALERTAS_PROYECTO"] = proyecto
    cwd = os.getcwd()
    salida = _Salida(ruta_log)
    try:
        os.chdir(proyecto)
        with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(salida), \
                warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for titulo, archivo in pasos:
                t = time.perf_counter()
                celdas = celdas_ejecutables(os.path.join(carpeta_modelos, archivo))
                avisar("log", f"   ▸ {titulo}: comenzando ({len(celdas)} celdas)...")
                _ejecutar_codigo(archivo, celdas, ruta_log, parar)
                avisar("log", f"   ✓ {titulo} ({time.perf_counter() - t:.0f} s)")
    finally:
        os.chdir(cwd)


def _limitar_hilos(n):
    """Hace que LightGBM use n hilos aunque el notebook pida n_jobs=-1 ("todos los núcleos").
    LightGBM calcula n_jobs=-1 como (núcleos del PC + 1 - 1); aquí se le informa que el PC
    tiene n núcleos. scikit-learn y numpy toman el límite de OMP_NUM_THREADS."""
    try:
        import lightgbm.sklearn as _lgbs
        _lgbs._LGBMCpuCount = lambda only_physical_cores=True: n
    except Exception:
        pass


def _proceso_grupo(pasos, proyecto, carpeta_modelos, ruta_log, cola, hilos=None):
    """Punto de entrada de cada proceso hijo (debe estar a nivel de módulo para Windows)."""
    try:
        if hilos:
            _limitar_hilos(hilos)
        _correr_pasos(pasos, proyecto, carpeta_modelos, ruta_log,
                      lambda tipo, texto: cola.put((tipo, texto)))
        cola.put(("fin", None))
    except BaseException as e:
        cola.put(("error", str(e) if isinstance(e, ErrorModelo) else f"{type(e).__name__}: {e}"))


def _en_paralelo(proyecto, carpeta_modelos, log, ruta_log, parar):
    """Corre los grupos en procesos separados. Devuelve False si no se pudieron iniciar
    (entonces se corre en secuencia)."""
    import multiprocessing as mp
    ctx = mp.get_context("spawn")                     # lo que usa Windows siempre
    cola = ctx.Queue()
    logs = [f"{ruta_log}.parte{i}" if ruta_log else None for i in range(len(GRUPOS_PARALELO))]
    procesos = []
    # Repartir los núcleos: LightGBM (n_jobs=-1) y scikit-learn usan todos los núcleos, y dos
    # procesos peleando por todos se estorban (cada uno espera activamente al otro) y terminan
    # mucho más lentos que en secuencia. Cada proceso recibe su parte: LightGBM vía
    # _limitar_hilos, y numpy / scikit-learn vía variables de entorno que el hijo hereda.
    nucleos = os.cpu_count() or 2
    hilos = [max(1, nucleos - nucleos // 2), max(1, nucleos // 2)]   # PROD | Clustering → Staff
    VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")
    previas = {v: os.environ.get(v) for v in VARS}
    try:
        for grupo, rl, n in zip(GRUPOS_PARALELO, logs, hilos):
            for v in VARS:
                os.environ[v] = str(n)
            pr = ctx.Process(target=_proceso_grupo, daemon=True,
                             args=(grupo, proyecto, carpeta_modelos, rl, cola, n))
            pr.start()
            procesos.append(pr)
        log(f"   ({nucleos} núcleos: {hilos[0]} para PROD, {hilos[1]} para Clustering → Staff)")
    except Exception as e:
        for pr in procesos:
            pr.terminate()
        log(f"   (no se pudo correr en paralelo: {type(e).__name__}: {e}; se corre en secuencia)")
        return False
    finally:
        for v, val in previas.items():
            if val is None:
                os.environ.pop(v, None)
            else:
                os.environ[v] = val

    pendientes, error = len(procesos), None
    try:
        while pendientes:
            if parar is not None and parar.is_set():
                error = "Cancelado por el usuario."
                break
            try:
                tipo, texto = cola.get(timeout=0.5)
            except Exception:
                caidos = [pr for pr in procesos if not pr.is_alive() and pr.exitcode not in (0, None)]
                if caidos and cola.empty():
                    error = (f"Un proceso de los modelos terminó inesperadamente "
                             f"(código {caidos[0].exitcode}). Puede ser falta de memoria.")
                    break
                continue
            if tipo == "log":
                log(texto)
            elif tipo == "fin":
                pendientes -= 1
            elif tipo == "error":
                error = texto
                break
    finally:
        if error:
            for pr in procesos:
                if pr.is_alive():
                    pr.terminate()
        for pr in procesos:
            pr.join(timeout=10)
        # Lo que imprimieron los notebooks, al log principal (un bloque por proceso)
        for rl in logs:
            if rl and os.path.exists(rl):
                try:
                    with open(rl, encoding="utf-8") as f, open(ruta_log, "a", encoding="utf-8") as g:
                        g.write(f.read())
                    os.remove(rl)
                except Exception:
                    pass
    if error:
        raise ErrorModelo(error)
    return True


def exportar_agente(proyecto, carpeta_modelos, log, destino=None):
    """Tablas resumen para un agente de IA (exportar_agente.py). Si falla, solo avisa:
    el dashboard ya quedó listo. Devuelve la carpeta o None."""
    import importlib.util
    ruta = os.path.join(carpeta_modelos, SCRIPT_AGENTE)
    if not os.path.exists(ruta):
        return None
    t = time.perf_counter()
    try:
        spec = importlib.util.spec_from_file_location("exportar_agente", ruta)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        destino = mod.ejecutar(proyecto, destino, log=log)
        log(f"   ✓ Tablas para agente ({time.perf_counter() - t:.0f} s)")
        return destino
    except Exception as e:
        log(f"   ATENCIÓN: no se pudieron generar las tablas para agente ({type(e).__name__}: {e}). "
            f"La base y el dashboard sí quedaron actualizados.")
        return None


def revisar_cache(proyecto, log):
    """Borra los archivos de caché del backtest que esta versión no puede leer (por ejemplo,
    si se crearon con una librería que el ejecutable ya no incluye). Esa corrida recalcula
    el backtest (tarda más) y vuelve a crear la caché."""
    import pickle
    carpeta = os.path.join(proyecto, "cache")
    if not os.path.isdir(carpeta):
        return
    for nombre in os.listdir(carpeta):
        if not nombre.endswith(".pkl"):
            continue
        ruta = os.path.join(carpeta, nombre)
        try:
            with open(ruta, "rb") as f:
                pickle.load(f)
        except Exception as e:
            try:
                os.remove(ruta)
                log(f"   (caché {nombre} no compatible con esta versión: se recalcula · {type(e).__name__})")
            except OSError:
                pass


def ejecutar(proyecto, carpeta_modelos, log, ruta_log=None, parar=None, paralelo=True, agente=True):
    """Corre los 3 modelos y genera el dashboard (y, si agente=True, las tablas para agente).
    Devuelve la ruta del HTML."""
    proyecto = os.path.abspath(proyecto)
    csv = os.path.join(proyecto, "DatosCSV", "datos_limpios.csv")
    if not os.path.exists(csv):
        raise ErrorModelo(f"No existe la base limpia: {csv}")
    faltan = [f for _, f in PASOS if not os.path.exists(os.path.join(carpeta_modelos, f))]
    if not os.path.exists(os.path.join(carpeta_modelos, SCRIPT_DASHBOARD)):
        faltan.append(SCRIPT_DASHBOARD)
    if faltan:
        raise ErrorModelo(f"Faltan archivos en {carpeta_modelos}: {', '.join(faltan)}")

    revisar_cache(proyecto, log)
    t0 = time.perf_counter()
    hecho = False
    if paralelo:
        log("   Modelos en paralelo: PROD | Clustering → Staff")
        hecho = _en_paralelo(proyecto, carpeta_modelos, log, ruta_log, parar)
    if not hecho:
        _correr_pasos(PASOS, proyecto, carpeta_modelos, ruta_log,
                      lambda tipo, texto: log(texto), parar)
    log(f"   ✓ Modelos listos ({time.perf_counter() - t0:.0f} s)")

    t = time.perf_counter()
    log("   ▸ Dashboard...")
    with open(os.path.join(carpeta_modelos, SCRIPT_DASHBOARD), encoding="utf-8") as f:
        codigo = f.read()
    _correr_codigo_suelto(SCRIPT_DASHBOARD, codigo, proyecto, ruta_log, parar)
    log(f"   ✓ Dashboard ({time.perf_counter() - t:.0f} s)")

    html = os.path.join(proyecto, HTML_DASHBOARD)
    if not os.path.exists(html):
        raise ErrorModelo(f"El script del dashboard terminó pero no se encontró {html}")
    if agente:
        exportar_agente(proyecto, carpeta_modelos, log)
    return html
