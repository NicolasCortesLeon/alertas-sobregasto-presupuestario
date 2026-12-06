"""
Extractor SAP BW (Analysis for Office) - Minera Ejemplo
Extrae la query de gasto primario (Real/Plan) mediante Excel + AfO, la guarda como base 2026+
y genera la base limpia unificada 2019+ (ver limpieza.py).
"""
import os, sys, json, time, threading, queue, traceback, getpass
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import pythoncom
import win32com.client as win32
import pywintypes
import win32gui, win32process, win32cred
import win32timezone  # noqa: F401  (CredRead lo necesita; PyInstaller no lo detecta solo)
import psutil
import numpy as np
import pandas as pd

import limpieza
import vigilante


# ============================================================
# Rutas y configuración
# ============================================================
def carpeta_base():
    if getattr(sys, "frozen", False):          # ejecutable de PyInstaller
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

BASE        = carpeta_base()

# ── Estructura de la carpeta que se entrega ─────────────────────────────
#   ExtractorAfO.exe
#   1. Resultados\     dashboard, DatosCSV (json modelos y cache: ocultas)
#   2. Guías\          guía del dashboard (PDF) y LEEME
#   3. Configuración\  plantilla AfO, HomologarGeneral, reglas de limpieza, config.json
#   Sistema\           librerías, Insumos\, Modelos\, log (no tocar)
# Si un archivo no está en su lugar nuevo se busca en la raíz (estructura anterior y
# ejecución desde el código fuente), así nada deja de funcionar.
DIR_RESULTADOS = "1. Resultados"
DIR_GUIAS      = "2. Guías"
DIR_CONFIG     = "3. Configuración"
DIR_SISTEMA    = "Sistema"


def _primera_existente(*rutas):
    """La primera ruta que existe; si ninguna existe, la primera (la de la estructura nueva)."""
    for r in rutas:
        if os.path.exists(r):
            return r
    return rutas[0]


_HAY_SISTEMA = os.path.isdir(os.path.join(BASE, DIR_SISTEMA))
_DIR_INTERNO = os.path.join(BASE, DIR_SISTEMA) if _HAY_SISTEMA else BASE
RUTA_CONFIG = _primera_existente(os.path.join(BASE, DIR_CONFIG, "config.json"),
                                 os.path.join(BASE, "config.json"))
RUTA_LOG    = os.path.join(_DIR_INTERNO, "extractor_log.txt")
RUTA_PIDS   = os.path.join(_DIR_INTERNO, "extractor_excel_pids.json")   # Excels abiertos por el programa

CONFIG_DEFECTO = {
    "plantilla": "3. Configuración/Plantilla AfO.xlsx",
    "homologacion": "3. Configuración/HomologarGeneral.xlsx",
    "carpeta_salida": "1. Resultados",
    "anio_inicio_base": 2026,                 # la base parte en enero de este año
    "datasource": "DS_1",
    "cliente": "000",                        # mandante SAP (ejemplo)
    "idioma": "ES",
    "version": "0",
    "servicio_credencial": "SAP_BW_EJEMPLO",
    "var_periodo": "Ejercicio/Período (intervalo)",
    "var_version": "Versiones (Opcional)",
    "var_division": "División Financiera (varios valores)",
    "botones_aceptar": ["ok", "aceptar", "continuar"],        # en orden de prioridad
    "botones_cerrar_si_unico": ["cerrar", "close"],           # solo si es el único botón
    "firmas_dialogo_error": ["portapapeles", "fichero de log", "clipboard", "log file"],
    # --- Formato raw ---
    "prefijo_nodo": "NODO",                                   # prefijo de los nodos de jerarquía (se descartan)
    "elementos_incluir": ["Materiales", "Servicios de Terceros"],
    "texto_sin_homologar": "Sin homologar",
    "tipo_ceco_por_defecto": "Servicios",
    "tramos_categoria": [[100, "Muy bajo"], [500, "Bajo"], [1000, "Medio"], [6000, "Medio alto"],
                         [20000, "Alto"], [1000000, "Muy alto"], [1e18, "Super Alto"]],
    # --- Limpieza y unificación (limpieza.py) ---
    "historico": "Sistema/Insumos/historico_raw.csv",           # raw 2019–2025, no cambia
    "reglas_limpieza": "3. Configuración/reglas_limpieza.xlsx",
    "nombre_limpios": "datos_limpios.csv",          # base 2019+ limpia
    "nombre_extraido": "datos_extraidos_sin_limpiar.csv",   # lo extraído de SAP, solo formato + homologación
    "subcarpeta_datos": "DatosCSV",                         # los CSV van en <salida>/DatosCSV (estructura del proyecto)
    # --- Modelos y dashboard (modelos.py) ---
    "generar_dashboard": True,                              # valor inicial de la casilla en la ventana
    "carpeta_modelos": "Sistema/Modelos",                   # notebooks .ipynb + generar_dashboard.py
    "modelos_en_paralelo": True,                            # PROD en paralelo con Clustering → Staff
    "generar_tablas_agente": True,                          # 1. Resultados/Agente: tablas resumen para IA
}

BOTONES_BARRA_TITULO = {"minimizar", "maximizar", "restaurar", "minimize", "maximize", "restore"}

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
         "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]


# Ubicación de cada archivo en la estructura anterior (todo en la raíz)
_RUTA_ANTERIOR = {
    "plantilla": "Plantilla AfO.xlsx", "homologacion": "HomologarGeneral.xlsx",
    "carpeta_salida": "Salidas", "historico": "Insumos/historico_raw.csv",
    "reglas_limpieza": "reglas_limpieza.xlsx",
    "carpeta_modelos": "Modelos",
}


def migrar_estructura_anterior(log=None):
    """Si la carpeta viene de una versión anterior (resultados en 'Salidas'), los mueve a
    '1. Resultados' para no perder el dashboard, la base ni la caché de los modelos."""
    viejo, nuevo = os.path.join(BASE, "Salidas"), os.path.join(BASE, DIR_RESULTADOS)
    nuevo_vacio = os.path.isdir(nuevo) and not os.listdir(nuevo)
    if os.path.isdir(viejo) and (not os.path.exists(nuevo) or nuevo_vacio) and _HAY_SISTEMA:
        try:
            if nuevo_vacio:
                os.rmdir(nuevo)
            os.rename(viejo, nuevo)
            if log:
                log(f"Carpeta 'Salidas' de la versión anterior movida a '{DIR_RESULTADOS}'.")
        except OSError as e:
            if log:
                log(f"No se pudo mover 'Salidas' a '{DIR_RESULTADOS}' ({e}). Se sigue usando 'Salidas'.")


# Restos de una versión de prueba que generaba tablas de Power BI (ya no se usan)
_RESTOS_POWERBI = {"ceco.csv", "gerencia.csv", "clase.csv", "gasto_mensual.csv", "calendario.csv",
                   "parametros.csv", "trayectoria.csv", "modelo.csv", "backtest_cortes.csv",
                   "backtest_detalle.csv", "Reporte"}


def quitar_restos_powerbi(carpeta_salida, carpeta_modelos=None, log=None):
    """Borra la carpeta '1. Resultados/PowerBI' y exportar_powerbi.py si quedaron de esa versión.
    Solo borra la carpeta si contiene únicamente archivos que generaba el programa."""
    import shutil
    pbi = os.path.join(carpeta_salida, "PowerBI")
    if os.path.isdir(pbi):
        contenido = {n[:-4] if n.endswith(".tmp") else n for n in os.listdir(pbi)}
        if contenido <= _RESTOS_POWERBI:
            shutil.rmtree(pbi, ignore_errors=True)
            if log and not os.path.exists(pbi):
                log(f"   (se eliminó la carpeta PowerBI de una versión anterior)")
    if carpeta_modelos:
        for n in ("exportar_powerbi.py", "powerbi_plantilla"):
            p = os.path.join(carpeta_modelos, n)
            try:
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                elif os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass


def ocultar_internas(carpeta_salida):
    """Marca como ocultas las carpetas internas de los modelos (json modelos y cache):
    el usuario ve en '1. Resultados' solo el dashboard y los CSV."""
    if os.name != "nt":
        return
    import ctypes
    for sub in ("json modelos", "cache"):
        ruta = os.path.join(carpeta_salida, sub)
        if os.path.isdir(ruta):
            try:
                ctypes.windll.kernel32.SetFileAttributesW(ruta, 0x02)   # FILE_ATTRIBUTE_HIDDEN
            except Exception:
                pass


def cargar_config():
    cfg = dict(CONFIG_DEFECTO)
    if os.path.exists(RUTA_CONFIG):
        with open(RUTA_CONFIG, encoding="utf-8") as f:
            cfg.update(json.load(f))
    else:
        os.makedirs(os.path.dirname(RUTA_CONFIG), exist_ok=True)
        with open(RUTA_CONFIG, "w", encoding="utf-8") as f:
            json.dump(CONFIG_DEFECTO, f, indent=2, ensure_ascii=False)
    migrar_estructura_anterior()
    try:
        quitar_restos_powerbi(os.path.join(BASE, DIR_RESULTADOS),
                              os.path.join(BASE, DIR_SISTEMA, "Modelos"))
    except Exception:
        pass
    for k in ("plantilla", "homologacion", "carpeta_salida", "historico", "reglas_limpieza",
              "carpeta_modelos"):
        if not os.path.isabs(cfg[k]):
            # ubicación nueva; si no existe, la de la estructura anterior (si existe)
            cfg[k] = _primera_existente(os.path.join(BASE, cfg[k]),
                                        os.path.join(BASE, _RUTA_ANTERIOR.get(k, cfg[k])))
    return cfg


# ============================================================
# Credenciales (Administrador de credenciales de Windows)
# ============================================================
ULTIMO_ERROR_CREDENCIAL = ""

def leer_credencial(servicio):
    """Devuelve (usuario, contraseña) o (None, None). Acepta la contraseña como bytes o texto."""
    global ULTIMO_ERROR_CREDENCIAL
    ULTIMO_ERROR_CREDENCIAL = ""
    try:
        c = win32cred.CredRead(servicio, win32cred.CRED_TYPE_GENERIC)
    except Exception as e:
        ULTIMO_ERROR_CREDENCIAL = f"no existe o no se pudo leer ({e})"
        return None, None
    try:
        blob = c.get("CredentialBlob")
        if isinstance(blob, str):
            pwd = blob
        elif blob:
            pwd = bytes(blob).decode("utf-16-le")
        else:
            pwd = None
        if not pwd:
            ULTIMO_ERROR_CREDENCIAL = "la credencial existe pero está vacía"
        return c.get("UserName"), pwd
    except Exception as e:
        ULTIMO_ERROR_CREDENCIAL = f"no se pudo decodificar ({type(e).__name__}: {e})"
        return None, None

def guardar_credencial(servicio, usuario, pwd):
    win32cred.CredWrite({
        "Type": win32cred.CRED_TYPE_GENERIC,
        "TargetName": servicio,
        "UserName": usuario,
        "CredentialBlob": pwd,
        "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
    }, 0)

def borrar_credencial(servicio):
    try:
        win32cred.CredDelete(servicio, win32cred.CRED_TYPE_GENERIC, 0)
    except Exception:
        pass

def usuario_windows():
    try:
        return os.getlogin().upper()
    except Exception:
        return getpass.getuser().upper()


def _norm(texto):
    return (texto or "").replace("&", "").strip().lower()


# ============================================================
# Transformación a formato raw (mismas columnas que el histórico)
# ============================================================
COLUMNAS_RAW = ["Versión", "Año natural", "Mes natural", "Gerencia", "Centro de coste",
                "Nombre de centro de costo", "Tipo CeCo", "Elemento", "Clase de coste",
                "Nombre ClaCo", "Real", "Plan", "Variación Nominal", "Var. Porcentual",
                "Tiene ppto?", "Tipo de Variación", "Var. Abs.Nom.", "Categoria"]


def _num(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return np.nan
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def _clase(v):
    """Código de clase de coste como entero, o None si es un nodo de jerarquía."""
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def cargar_homologacion(ruta):
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No se encontró el archivo de homologación: {ruta}")
    x = pd.ExcelFile(ruta)
    ceco  = pd.read_excel(x, "CECO",       dtype={"Nro Ceco": str})
    claco = pd.read_excel(x, "CLACO")
    grupo = pd.read_excel(x, "Grupo Ceco", dtype={"Ceco": str})
    claco = claco.dropna(subset=["Clase de Costo"]).copy()
    claco["Clase de Costo"] = claco["Clase de Costo"].astype(float).astype(int)
    return {
        "gerencia": dict(zip(ceco["Nro Ceco"].str.strip(), ceco["Gerencia"])),
        "tipo":     dict(zip(grupo["Ceco"].str.strip(), grupo["Tipo Ceco"])),
        "elemento": dict(zip(claco["Clase de Costo"], claco["Elemento"])),
        "nombre":   dict(zip(claco["Clase de Costo"], claco["Nombre Clase de Costo"])),
    }


def _categoria(v, tramos):
    for limite, nombre in tramos:
        if v < limite:
            return nombre
    return tramos[-1][1]


def _derivadas(df, cfg):
    """Columnas derivadas con las reglas del raw (Real vacío se toma como 0)."""
    df = df.copy()
    real, plan = df["Real"], df["Plan"]
    df["Variación Nominal"] = real.fillna(0) - plan.fillna(0)     # sin redondear, igual que el raw
    df["Var. Porcentual"]   = real.fillna(0) / plan.where(plan != 0)
    df["Tiene ppto?"]       = np.where(plan.notna() & (plan != 0), "Si", "No")
    df["Tipo de Variación"] = np.where(df["Variación Nominal"] > 0, "Sobre gasto", "Ahorro")
    df["Var. Abs.Nom."]     = df["Variación Nominal"].abs()
    tramos = [(float(l), n) for l, n in cfg["tramos_categoria"]]
    df["Categoria"]         = df["Var. Abs.Nom."].apply(lambda v: _categoria(v, tramos))
    return df


def transformar_a_raw(vals, hom, cfg, log):
    """vals: grilla del crosstab. Devuelve un DataFrame con el formato del histórico raw."""
    h = next(i for i, r in enumerate(vals) if str(r[0]).strip() == "Centro de coste")
    etiquetas = {str(vals[i][4]).strip(): i for i in range(h)}
    if "Mes natural" not in etiquetas:
        raise ValueError("La plantilla no tiene la fila 'Mes natural' en el encabezado del crosstab.")
    f_mes  = vals[etiquetas["Mes natural"]]
    f_anio = vals[etiquetas["Año natural"]] if "Año natural" in etiquetas else None
    f_ver  = vals[etiquetas["Versión"]]     if "Versión" in etiquetas else None

    columnas_mes = [j for j in range(5, len(f_mes)) if str(f_mes[j]).strip() in MESES]
    prefijo   = cfg["prefijo_nodo"].upper()
    elementos = set(cfg["elementos_incluir"])

    datos, orden = {}, []
    for r in vals[h + 1:]:
        ceco, tipo = str(r[0] or "").strip(), str(r[4] or "").strip()
        if not ceco or ceco.upper().startswith(prefijo) or tipo not in ("Real", "Plan"):
            continue
        clase = _clase(r[2])
        if clase is None:
            continue
        clave = (ceco, clase)
        if clave not in datos:
            datos[clave] = {"desc_ceco": r[1], "desc_clase": r[3], "meses": {}}
            orden.append(clave)
        for j in columnas_mes:
            v = _num(r[j])
            if np.isnan(v):
                continue
            k = (str(f_ver[j]).strip() if f_ver else cfg["version"],
                 str(f_anio[j]).strip() if f_anio else "",
                 str(f_mes[j]).strip())
            datos[clave]["meses"].setdefault(k, {})[tipo] = v

    filas, sin_ceco, sin_clase = [], set(), set()
    for (ceco, clase) in orden:
        d = datos[(ceco, clase)]
        elemento = hom["elemento"].get(clase)
        if elemento is None:
            sin_clase.add(clase)
            elemento = cfg["texto_sin_homologar"]
        elif elemento not in elementos:
            continue
        gerencia = hom["gerencia"].get(ceco)
        if gerencia is None:
            sin_ceco.add(ceco)
            gerencia = cfg["texto_sin_homologar"]
        tipo_ceco    = hom["tipo"].get(ceco, cfg["tipo_ceco_por_defecto"])
        nombre_clase = hom["nombre"].get(clase, d["desc_clase"])
        for mes in MESES:
            for k, rp in d["meses"].items():
                if k[2] == mes:
                    filas.append([_num(k[0]), _num(k[1]), mes, gerencia, ceco, d["desc_ceco"],
                                  tipo_ceco, elemento, float(clase), nombre_clase,
                                  rp.get("Real", np.nan), rp.get("Plan", np.nan)])

    df = _derivadas(pd.DataFrame(filas, columns=COLUMNAS_RAW[:12]), cfg)

    if sin_ceco:
        log(f"   Observación: {len(sin_ceco)} CeCo(s) sin homologar (agregar a HomologarGeneral): "
            f"{', '.join(sorted(sin_ceco))}")
    if sin_clase:
        log(f"   Observación: {len(sin_clase)} clase(s) de coste sin homologar: "
            f"{', '.join(map(str, sorted(sin_clase)))}")
    df.attrs["sin_homologar"] = sorted(sin_ceco) + [str(c) for c in sorted(sin_clase)]
    return df[COLUMNAS_RAW]


# ============================================================
# Extracción
# ============================================================
# ============================================================
# Guardado y limpieza
# ============================================================
def guardar_csv(df, carpeta, nombre_archivo):
    """Escribe a un .tmp y luego reemplaza: si algo falla, el archivo anterior queda intacto."""
    os.makedirs(carpeta, exist_ok=True)
    ruta = os.path.join(carpeta, nombre_archivo)
    temporal = ruta + ".tmp"
    # Mismo formato que el raw: UTF-8 con BOM, separador coma y saltos de línea LF
    df.to_csv(temporal, index=False, encoding="utf-8-sig", lineterminator="\n")
    try:
        os.replace(temporal, ruta)
    except PermissionError:
        raise RuntimeError(f"No se pudo reemplazar {ruta}. Probablemente está abierto en Excel: "
                           f"ciérralo y vuelve a actualizar. Los datos nuevos quedaron en {temporal}.")
    return ruta


def _leer_csv(ruta, descripcion):
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No se encontró {descripcion}: {ruta}")
    return pd.read_csv(ruta, encoding="utf-8-sig", low_memory=False)


def carpeta_datos(carpeta_salida, cfg):
    return os.path.join(carpeta_salida, cfg.get("subcarpeta_datos") or "")


def ejecutar_modelos(carpeta_salida, cfg, log, cancelar=None):
    """Modelos PROD, Staff y Clustering + dashboard (modelos.py). Devuelve la ruta del HTML."""
    import modelos                       # import tardío: lightgbm y sklearn tardan en cargar
    quitar_restos_powerbi(carpeta_salida, cfg["carpeta_modelos"], log)
    return modelos.ejecutar(carpeta_salida, cfg["carpeta_modelos"], log,
                            ruta_log=RUTA_LOG, parar=cancelar,
                            paralelo=bool(cfg.get("modelos_en_paralelo", True)),
                            agente=bool(cfg.get("generar_tablas_agente", True)))


def ejecutar_limpieza(df_nuevo, anio_corte, mes_corte, carpeta_salida, cfg, log):
    """Histórico + base nueva → datos_limpios.csv. Devuelve (ruta, avisos)."""
    reglas = limpieza.cargar_reglas(cfg["reglas_limpieza"])
    hist = _leer_csv(cfg["historico"], "el histórico 2019–2025")
    tramos = [(float(l), n) for l, n in cfg["tramos_categoria"]]
    df, rep = limpieza.limpiar(hist, df_nuevo, reglas, anio_corte, mes_corte,
                               cfg["anio_inicio_base"], log=log, tramos=tramos)
    ruta = guardar_csv(df, carpeta_datos(carpeta_salida, cfg), cfg["nombre_limpios"])
    log(f"   ✓ {ruta}  ({len(df):,} filas · {df['Centro de coste'].nunique()} centros)")

    avisos = []
    if rep["centros_sin_nombre"]:
        avisos.append("Centros sin nombre en la base limpia: " + ", ".join(rep["centros_sin_nombre"]))
    return ruta, avisos


# ============================================================
# Reintentos cuando Excel está ocupado (filtro de mensajes COM)
# ============================================================
SERVERCALL_REJECTED, SERVERCALL_RETRYLATER = 1, 2
ESPERA_EXCEL_OCUPADO_MS = 60_000      # cuánto se reintenta una llamada que Excel rechaza por estar ocupado


class FiltroMensajes:
    """Si Excel está ocupado (redibujando tras conectar/desconectar una pantalla, un aviso
    abierto, etc.) rechaza las llamadas COM con 'Call was rejected by callee'. Este filtro
    hace que Windows reintente la llamada cada 250 ms durante un máximo de 60 s."""
    _public_methods_ = ["HandleInComingCall", "RetryRejectedCall", "MessagePending"]
    _com_interfaces_ = [pywintypes.IID("{00000016-0000-0000-C000-000000000046}")]   # IMessageFilter

    def HandleInComingCall(self, dwCallType, htaskCaller, dwTickCount, lpInterfaceInfo):
        return 0                                   # SERVERCALL_ISHANDLED

    def RetryRejectedCall(self, htaskCallee, dwTickCount, dwRejectType):
        if dwRejectType in (SERVERCALL_REJECTED, SERVERCALL_RETRYLATER) \
                and dwTickCount < ESPERA_EXCEL_OCUPADO_MS:
            return 250                             # reintentar en 250 ms
        return -1                                  # rendirse: la llamada lanza el error

    def MessagePending(self, htaskCallee, dwTickCount, dwPendingType):
        return 2                                   # PENDINGMSG_WAITDEFPROCESS


def registrar_filtro_mensajes(log):
    """Registra el filtro en el hilo actual. Si falla, el programa sigue igual que antes."""
    try:
        from win32com.server.util import wrap
        pythoncom.CoRegisterMessageFilter(wrap(FiltroMensajes()))
        return True
    except Exception as e:
        log(f"   (no se pudo activar el reintento ante Excel ocupado: {type(e).__name__}: {e})")
        return False


def quitar_filtro_mensajes():
    try:
        pythoncom.CoRegisterMessageFilter(None)
    except Exception:
        pass


# ============================================================
# Excels abiertos por el programa (para no cerrar nunca un Excel del usuario)
# ============================================================
def _leer_pids():
    try:
        with open(RUTA_PIDS, encoding="utf-8") as f:
            return [(int(p), float(t)) for p, t in json.load(f)]
    except Exception:
        return []


def _escribir_pids(pids):
    try:
        if pids:
            with open(RUTA_PIDS, "w", encoding="utf-8") as f:
                json.dump(pids, f)
        elif os.path.exists(RUTA_PIDS):
            os.remove(RUTA_PIDS)
    except Exception:
        pass


def anotar_pid(pid):
    try:
        creado = psutil.Process(pid).create_time()
    except Exception:
        return
    _escribir_pids([x for x in _leer_pids() if x[0] != pid] + [(pid, creado)])


def quitar_pid(pid):
    _escribir_pids([x for x in _leer_pids() if x[0] != pid])


def es_excel_propio(pid, creado):
    """True si el proceso sigue vivo y es el mismo Excel que abrió el programa
    (se compara la hora de creación para no confundirlo con otro proceso que reutilice el número)."""
    try:
        p = psutil.Process(pid)
        return (p.name() or "").upper() == "EXCEL.EXE" and abs(p.create_time() - creado) < 1
    except Exception:
        return False


class ErrorLogin(Exception):
    pass


class Extractor:
    def __init__(self, cfg, usuario, pwd, anio_corte, mes_corte, carpeta_salida, log,
                 generar_dashboard=False):
        self.cfg            = cfg
        self.usuario        = usuario
        self._pwd           = pwd
        self.anio_ini       = int(cfg["anio_inicio_base"])
        self.anio_corte     = int(anio_corte)
        self.mes_corte      = int(mes_corte)
        # Corte que usan la limpieza y los modelos: el elegido, o el último mes con Real si el
        # elegido todavía no tiene Real en SAP (lo ajusta _leer)
        self.anio_corte_limpieza, self.mes_corte_limpieza = self.anio_corte, self.mes_corte
        # Primer intento: año completo del corte (la plantilla cambia solo una vez al año).
        # Respaldo: solo hasta el mes de corte, por si SAP rechaza el año completo.
        # Una consulta por año (ene–dic de cada año, desde anio_ini hasta el año de corte):
        # así el tamaño de cada consulta no crece con los años.
        self.anios          = list(range(self.anio_ini, self.anio_corte + 1))
        self.periodo_aplicado = ""
        self.texto_corte    = f"{MESES[self.mes_corte - 1]} {self.anio_corte}"
        self.carpeta_salida = carpeta_salida
        self.generar_dashboard = generar_dashboard
        self.dashboard      = None
        self.cancelar       = threading.Event()   # el usuario cerró la ventana
        self.log            = log
        self.ds             = cfg["datasource"]
        self.excel          = None
        self.wb             = None
        self.pid            = None
        self.vig            = None                # vigilante de avisos (vigilante.py)
        self.avisos_error   = []                  # problemas reales (o mensajes de AfO)
        self.observaciones  = []                  # información: no indica que algo falló
        self.plan_hasta     = ""

    # ---------- utilidades ----------
    def _sap(self, *args):
        """Llama a una función de AfO con la plantilla como libro activo. Si el usuario abrió
        un archivo propio y Windows lo puso en este Excel, AfO trabajaría sobre ese libro."""
        try:
            if self.wb is not None and self.excel.ActiveWorkbook.Name != self.wb.Name:
                self.wb.Activate()
        except Exception:
            pass
        return self.excel.Run(*args)

    def _run(self, nombre, *args):
        t = time.perf_counter()
        r = self._sap(nombre, *args)
        self.log(f"   {nombre}{args} -> {r}  ({time.perf_counter() - t:.1f} s)")
        return r

    def _esperar(self, condicion, timeout, descripcion):
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < timeout:
            try:
                if condicion():
                    self.log(f"   ✓ {descripcion} ({time.perf_counter() - t0:.1f} s)")
                    return
            except Exception:
                pass
            time.sleep(0.5)
        raise TimeoutError(f"Tiempo agotado ({timeout} s) esperando: {descripcion}")

    # ---------- vigilante de avisos ----------
    # ---------- pasos ----------
    def _limpiar(self):
        """Cierra solo los Excel que abrió el propio programa en corridas anteriores (por ejemplo,
        si una corrida se cortó). Nunca cierra un Excel del usuario. Si la plantilla está abierta
        en un Excel del usuario, se detiene y pide cerrarla."""
        self.log("0) Revisando Excel abiertos por corridas anteriores...")
        for pid, creado in _leer_pids():
            if es_excel_propio(pid, creado):
                try:
                    psutil.Process(pid).kill()
                    self.log(f"   ✓ Excel de una corrida anterior cerrado (proceso {pid})")
                except Exception:
                    pass
            quitar_pid(pid)
        time.sleep(1)

        base_libro = os.path.splitext(os.path.basename(self.cfg["plantilla"]))[0].lower()
        con_plantilla, con_ventana, pids_plantilla = [], set(), set()

        def revisar(h, _):
            pid = win32process.GetWindowThreadProcessId(h)[1]
            if win32gui.IsWindowVisible(h):
                con_ventana.add(pid)
            if win32gui.GetClassName(h) == "XLMAIN" and base_libro in win32gui.GetWindowText(h).lower():
                pids_plantilla.add(pid)
                if win32gui.IsWindowVisible(h):
                    con_plantilla.append(win32gui.GetWindowText(h))
        win32gui.EnumWindows(revisar, None)
        # Excel invisible con la plantilla: quedó de una corrida que se cortó (versiones antiguas
        # no anotaban sus procesos). Nadie puede estar usándolo, así que se cierra.
        for pid in pids_plantilla - con_ventana:
            try:
                psutil.Process(pid).kill()
                self.log(f"   ✓ Excel oculto de una corrida anterior cerrado (proceso {pid})")
            except Exception:
                pass
        if con_plantilla:
            raise RuntimeError(f"La plantilla está abierta en Excel ('{con_plantilla[0]}').\n\n"
                               f"Ciérrala (guarda tus otros archivos si quieres) y vuelve a "
                               f"presionar 'Actualizar base'.")
        otros = sum(1 for p in psutil.process_iter(["name", "pid"])
                    if (p.info["name"] or "").upper() == "EXCEL.EXE" and p.info["pid"] in con_ventana)
        if otros:
            self.log(f"   · Hay {otros} Excel tuyo(s) abierto(s): no se tocan. "
                     f"Si abres un archivo de Excel mientras se actualiza, puede quedar en el Excel del "
                     f"programa: no se perderá (al terminar se deja abierto), pero conviene esperar.")

    def _abrir(self):
        plantilla = self.cfg["plantilla"]
        if not os.path.exists(plantilla):
            raise FileNotFoundError(f"No se encontró la plantilla: {plantilla}")

        self.log("1) Abriendo Excel y plantilla...")
        self.excel = win32.DispatchEx("Excel.Application")
        self.excel.Visible = True
        self.excel.DisplayAlerts = False
        self.pid = win32process.GetWindowThreadProcessId(self.excel.Hwnd)[1]
        anotar_pid(self.pid)                 # para poder cerrarlo si la corrida se corta
        # Vigilante de avisos de SAP/AfO: un proceso nuevo en cada actualización (ver vigilante.py)
        self.vig = vigilante.Vigilante(self.pid, self.cfg, self.log, self.avisos_error.append)
        self.vig.iniciar()
        self.wb = self.excel.Workbooks.Open(plantilla, ReadOnly=True)   # nunca se guarda
        try:
            self.wb.AutoSaveOn = False    # evita el aviso de AfO por guardado automático (OneDrive)
        except Exception:
            pass
        self.wb.Activate()

        self.log("2) Conectando Analysis for Office...")
        afo = next((a for a in self.excel.COMAddIns if a.ProgId == "SapExcelAddIn"), None)
        if afo is None:
            raise RuntimeError("Analysis for Office no está instalado en este PC.")
        afo.Connect = False
        time.sleep(1)
        afo.Connect = True
        self._esperar(lambda: self._sap("SAPGetProperty", "IsConnected", self.ds) is not None,
                      60, "AfO inicializado")

    def _login(self):
        self.log(f"3) Iniciando sesión en SAP como {self.usuario}...")
        self.vig.en_login(True)
        t = time.perf_counter()
        try:
            r = self._sap("SAPLogon", self.ds, self.cfg["cliente"], self.usuario,
                               self._pwd, self.cfg["idioma"])
        except Exception as e:
            r = None
            self.log(f"   SAPLogon lanzó error: {e}")
        finally:
            self.vig.en_login(False)
        try:
            conectado = self._sap("SAPGetProperty", "IsConnected", self.ds)
        except Exception:
            conectado = False
        self.log(f"   Login -> {r} | conectado: {conectado}  ({time.perf_counter() - t:.1f} s)")
        if self.vig.login_rechazado():
            raise ErrorLogin("SAP rechazó el usuario o la contraseña.")
        if r != 1 or not conectado:
            # No es la contraseña (SAP no mostró su ventana de login): red, VPN, SAP caído,
            # o la conexión bloqueada por el administrador. La credencial se conserva.
            raise RuntimeError("No se pudo conectar a SAP. Revisa tu conexión a la red corporativa "
                               "(VPN) y vuelve a intentar. Tu usuario y contraseña se mantienen "
                               "guardados.")

    def _activar(self):
        self.log("4) Ejecutando la query (esto tarda un par de minutos)...")
        self._run("SAPExecuteCommand", "Refresh", self.ds)
        self._esperar(lambda: self._sap("SAPGetProperty", "IsDataSourceActive", self.ds) is True,
                      30, "Datasource activo")

    def _aplicar_y_ejecutar(self, periodo):
        """Fija período y versión, y ejecuta la query. Lanza excepción si algo falla."""
        self._run("SAPExecuteCommand", "PauseVariableSubmit", "On")
        valores = {self.cfg["var_periodo"]: periodo, self.cfg["var_version"]: self.cfg["version"]}
        for nombre, valor in valores.items():
            r = self._run("SAPSetVariable", nombre, valor, "INPUT_STRING", self.ds)
            if r != 1:
                raise RuntimeError(f"SAP no aceptó el valor '{valor}' para '{nombre}' (devolvió {r}).")
        self._run("SAPExecuteCommand", "PauseVariableSubmit", "Off")    # aquí corre la query
        self._esperar(lambda: self._sap("SAPGetProperty", "IsDataSourceActive", self.ds) is True,
                      30, "Datasource activo")

    def _periodos(self, anio):
        """Período a pedir para un año: el año completo (para traer el Plan de todo el año).
        En el año de corte, si SAP rechaza el año completo, se reintenta hasta el mes de corte."""
        completo = f"001.{anio} - 012.{anio}"
        if anio == self.anio_corte and self.mes_corte < 12:
            return [completo, f"001.{anio} - {self.mes_corte:03d}.{anio}"]
        return [completo]

    def _variables(self, anio):
        self.log(f"5) Año {anio}: revisando variables...")
        lista = self._sap("SAPListOfVariables", self.ds, "INPUT_STRING", "ALL")
        actuales = dict(lista) if isinstance(lista, (list, tuple)) else {}
        if anio == self.anios[0]:
            # La división NO se cambia: se usa la que trae guardada la plantilla
            self.log(f"   · División (de la plantilla): '{actuales.get(self.cfg['var_division'], '?')}'")
        self.log(f"   · Período actual: '{actuales.get(self.cfg['var_periodo'])}' | "
                 f"versión: '{actuales.get(self.cfg['var_version'])}'")

        candidatos = self._periodos(anio)
        # Si la query ya tiene el año completo aplicado, no se repite
        version_ok = actuales.get(self.cfg["var_version"]) == self.cfg["version"]
        if version_ok and actuales.get(self.cfg["var_periodo"]) == candidatos[0]:
            self.periodo_aplicado = candidatos[0]
            self.log("   ✓ Período ya aplicado, no se repite la query")
            return

        ultimo_error = None
        for i, periodo in enumerate(candidatos):
            self.log(f"   Aplicando período {periodo}...")
            try:
                self._aplicar_y_ejecutar(periodo)
                self.periodo_aplicado = periodo
                if i > 0:
                    self.avisos_error.append(
                        f"SAP no aceptó el año {anio} completo ({candidatos[0]}); se extrajo solo hasta "
                        f"el mes de corte ({periodo}), así que la base NO trae el Plan de los meses "
                        f"siguientes de {anio}.")
                return
            except Exception as e:
                ultimo_error = e
                self.log(f"   ⚠ Falló con el período {periodo}: {e}")
                if i + 1 < len(candidatos):
                    self.log("   Reintentando solo hasta el mes de corte...")
        raise RuntimeError(f"SAP no aceptó ningún período para el año {anio}. "
                           f"Último error: {ultimo_error}")

    def _leer_anio(self, anio):
        """Lee el crosstab con el período del año ya aplicado y lo pasa a formato raw."""
        self.log(f"6) Año {anio}: leyendo datos y transformando a formato raw...")
        rng = self.wb.Names("SAPCrosstab1").RefersToRange
        self.log(f"   Tamaño del crosstab: {rng.Rows.Count} filas x {rng.Columns.Count} columnas")
        if rng.Rows.Count < 7:
            contenido = rng.Value if rng.Rows.Count == 1 and rng.Columns.Count == 1 else ""
            raise ValueError(f"La query no devolvió datos para {self.periodo_aplicado}. "
                             f"Mensaje de SAP: {contenido!r}")
        vals = [list(r) for r in rng.Value]
        df = transformar_a_raw(vals, self.hom, self.cfg, self.log)
        if df.empty:
            raise ValueError(f"La transformación del año {anio} no produjo filas. Revisa que la "
                             f"plantilla muestre el detalle por Centro de coste y Clase de coste.")
        sin_homologar = df.attrs.get("sin_homologar", [])
        anio_col = pd.to_numeric(df["Año natural"], errors="coerce")
        df["Año natural"] = anio_col.fillna(anio)            # por si el crosstab no trae la fila de año
        df = df[df["Año natural"].astype(int) == anio]       # solo el año pedido (evita duplicados)
        df.attrs["sin_homologar"] = sin_homologar
        return df

    def _leer(self, partes):
        """Une los años extraídos y aplica el corte."""
        sin_homologar = sorted({c for p in partes for c in p.attrs.get("sin_homologar", [])})
        df = pd.concat(partes, ignore_index=True)

        # ── Corte: Real hasta el mes de corte; Plan de todos los meses que traiga SAP ──
        num_mes = df["Mes natural"].map({m: i + 1 for i, m in enumerate(MESES)})
        ym = df["Año natural"].astype(int) * 100 + num_mes
        ym_ini, ym_fin = self.anio_ini * 100 + 1, self.anio_corte * 100 + self.mes_corte
        df, ym = df[ym >= ym_ini], ym[ym >= ym_ini]
        futuro = ym > ym_fin
        df.loc[futuro, "Real"] = np.nan                      # después del corte, solo Plan
        df = df[~(futuro & df["Plan"].isna())]
        df = _derivadas(df, self.cfg).reset_index(drop=True)
        # Avisar solo de los códigos sin homologar que quedan en la base
        presentes = set(df["Centro de coste"]) | {str(int(c)) for c in df["Clase de coste"]}
        df.attrs["sin_homologar"] = [c for c in sin_homologar if c in presentes]
        if df.empty:
            raise ValueError(f"No hay datos desde enero {self.anio_ini}.")
        ym = df["Año natural"].astype(int) * 100 + df["Mes natural"].map({m: i + 1 for i, m in enumerate(MESES)})
        con_plan = ym[df["Plan"].notna()]
        self.plan_hasta = (f"{MESES[con_plan.max() % 100 - 1]} {con_plan.max() // 100}"
                           if len(con_plan) else self.texto_corte)
        n_futuro = int((ym > ym_fin).sum())
        self.log(f"   Corte aplicado: Real enero {self.anio_ini} – {self.texto_corte} · "
                 f"Plan hasta {self.plan_hasta} ({n_futuro:,} filas solo con Plan)")

        # ── Último mes con Real: avisar si el mes de corte aún no tiene Real ──
        con_real = df[df["Real"].notna()]
        if con_real.empty:
            ultimo_real = None
        else:
            ym_real = int((con_real["Año natural"].astype(int) * 100
                           + con_real["Mes natural"].map({m: i + 1 for i, m in enumerate(MESES)})).max())
            ultimo_real = f"{MESES[ym_real % 100 - 1]} {ym_real // 100}"
        if ultimo_real != self.texto_corte:
            texto = (f"El mes de corte ({self.texto_corte}) todavía no tiene Real en SAP "
                     f"(último mes con Real: {ultimo_real or 'ninguno'}).")
            if ultimo_real and ym_real < ym_fin:
                # La limpieza y los modelos usan el último mes con Real como corte. Si usaran un
                # mes sin Real, lo contarían como un mes sin gasto: el revisor de CeCos muertos
                # eliminaría centros activos y la base no sería igual a la del corte correcto.
                self.anio_corte_limpieza, self.mes_corte_limpieza = divmod(ym_real, 100)
                texto += (f" La base y los modelos se calculan con corte {ultimo_real}; "
                          f"el Plan de los meses siguientes se mantiene.")
            self.observaciones.append(texto)

        self.log(f"   ✓ {len(df)} filas | {df['Centro de coste'].nunique()} CeCos | "
                 f"{df['Clase de coste'].nunique()} clases | último mes Real: {ultimo_real or 'ninguno'}")
        return df

    def _libros_ajenos(self):
        """Libros abiertos en el Excel del programa que no son la plantilla: archivos que el
        usuario abrió mientras corría la extracción y que Windows puso en este Excel.
        Primero se pregunta a Excel; si no responde (por ejemplo, al cerrar la ventana del
        programa desde otro hilo), se miran las ventanas de libros de ese proceso."""
        base = os.path.splitext(os.path.basename(self.cfg["plantilla"]))[0].lower()
        try:
            return [b.Name for b in self.excel.Workbooks
                    if os.path.splitext(b.Name)[0].lower() != base]
        except Exception:
            pass
        titulos = []
        try:
            def hijo(h, _):
                if win32gui.GetClassName(h) == "EXCEL7":          # ventana de un libro
                    titulos.append(win32gui.GetWindowText(h))
            def principal(h, _):
                if (win32gui.GetClassName(h) == "XLMAIN"
                        and win32process.GetWindowThreadProcessId(h)[1] == self.pid):
                    win32gui.EnumChildWindows(h, hijo, None)
            win32gui.EnumWindows(principal, None)
        except Exception:
            pass
        return [x for x in titulos if x and base not in x.lower()]

    def _cerrar(self):
        if self.vig is not None:
            self.vig.pedir_parada()          # que deje de revisar ventanas antes de cerrar Excel
        if self.pid:
            ajenos = self._libros_ajenos() if self.excel is not None else []
            if ajenos:
                # Hay archivos del usuario en este Excel: NO se cierra el proceso (perdería sus
                # cambios). Se cierra solo la plantilla y el Excel queda en manos del usuario.
                try:
                    self.wb.Close(SaveChanges=False)
                except Exception:
                    pass
                try:
                    self.excel.DisplayAlerts = True
                    self.excel.UserControl = True
                    self.excel.Visible = True
                except Exception:
                    pass
                self.log(f"   ✓ Plantilla cerrada. Excel queda abierto con tus archivos: {', '.join(ajenos)}")
                self.observaciones.append(
                    "Mientras corría la actualización abriste " + ", ".join(ajenos) + " y Windows lo abrió en "
                    "el Excel del programa. Se dejó abierto, sin tocarlo: revísalo y guárdalo si hiciste cambios.")
            else:
                try:
                    psutil.Process(self.pid).kill()
                    self.log("   ✓ Excel cerrado")
                except psutil.NoSuchProcess:
                    pass
            quitar_pid(self.pid)
            self.pid = None
            self.wb = None
            self.excel = None
        if self.vig is not None:
            self.vig.detener()
            self.vig = None

    def ejecutar(self):
        t0 = time.perf_counter()
        self.log("Cargando homologación...")
        self.hom = cargar_homologacion(self.cfg["homologacion"])
        self.log(f"   ✓ {len(self.hom['gerencia'])} CeCos | {len(self.hom['elemento'])} clases de coste")
        self._limpiar()
        try:
            self._abrir()
            self._login()
            self._activar()
            partes = []
            for anio in self.anios:                  # una consulta por año
                self._variables(anio)
                partes.append(self._leer_anio(anio))
            df = self._leer(partes)
            self._cerrar()                       # Excel ya no se necesita para la limpieza
            ruta_ext = guardar_csv(df, carpeta_datos(self.carpeta_salida, self.cfg),
                                   self.cfg["nombre_extraido"])
            self.log(f"   ✓ {ruta_ext}  (sin limpieza, {len(df):,} filas)")
            self.log("7) Limpieza y unificación con el histórico 2019+...")
            salida, avisos = ejecutar_limpieza(df, self.anio_corte_limpieza, self.mes_corte_limpieza,
                                               self.carpeta_salida, self.cfg, self.log)
            self.observaciones += avisos
            if self.generar_dashboard:
                self.log("8) Modelos y dashboard (tarda unos minutos)...")
                try:
                    self.dashboard = ejecutar_modelos(self.carpeta_salida, self.cfg, self.log,
                                                      self.cancelar)
                    ocultar_internas(self.carpeta_salida)
                    self.log(f"   ✓ {self.dashboard}")
                except Exception as e:
                    self.log(traceback.format_exc())
                    self.avisos_error.append(f"La base se actualizó, pero los modelos o el "
                                             f"dashboard fallaron: {e}\n\nEl dashboard de la "
                                             f"carpeta NO corresponde a esta base (es de la "
                                             f"corrida anterior). Usa 'Solo dashboard (sin SAP)' "
                                             f"para reintentar.")
            sin_hom = df.attrs.get("sin_homologar")
            if sin_hom:
                self.observaciones.append(
                    f"{len(sin_hom)} código(s) nuevos aún no están en HomologarGeneral y quedaron en la "
                    f"base como \"Sin homologar\" (los datos sí se extrajeron). Para asignarles gerencia "
                    f"o elemento, agrégalos a HomologarGeneral: " + ", ".join(sin_hom))
            if self.avisos_error:
                self.log(f"Terminó con {len(self.avisos_error)} advertencia(s) (ver arriba)")
            for o in self.observaciones:
                self.log(f"   Observación: {o}")
            self.log(f"Listo en {time.perf_counter() - t0:.0f} s")
            return salida
        finally:
            self._cerrar()


# ============================================================
# Interfaz
# ============================================================
def pedir_credenciales(parent, usuario_defecto):
    dlg = tk.Toplevel(parent)
    dlg.title("Credenciales SAP")
    dlg.resizable(False, False)
    dlg.transient(parent)
    dlg.grab_set()
    res = {}

    frm = ttk.Frame(dlg, padding=15)
    frm.pack()
    ttk.Label(frm, text="Usuario SAP:").grid(row=0, column=0, sticky="w", pady=3)
    e_user = ttk.Entry(frm, width=25)
    e_user.insert(0, usuario_defecto)
    e_user.grid(row=0, column=1, pady=3)
    ttk.Label(frm, text="Contraseña:").grid(row=1, column=0, sticky="w", pady=3)
    e_pwd = ttk.Entry(frm, width=25, show="•")
    e_pwd.grid(row=1, column=1, pady=3)
    ttk.Label(frm, foreground="gray",
              text="Se guarda de forma segura en el Administrador\n"
                   "de credenciales de Windows de este PC.").grid(row=2, column=0, columnspan=2, pady=(8, 8))

    def aceptar(_=None):
        u, p = e_user.get().strip().upper(), e_pwd.get()
        if u and p:
            res["usuario"], res["pwd"] = u, p
            dlg.destroy()

    btns = ttk.Frame(frm)
    btns.grid(row=3, column=0, columnspan=2)
    ttk.Button(btns, text="Aceptar", command=aceptar).pack(side="left", padx=5)
    ttk.Button(btns, text="Cancelar", command=dlg.destroy).pack(side="left", padx=5)
    dlg.bind("<Return>", aceptar)
    e_pwd.focus_set()
    parent.wait_window(dlg)
    return res.get("usuario"), res.get("pwd")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = cargar_config()
        self.q = queue.Queue()
        self.extractor = None
        self.ultima_salida = None

        self.title("Extractor SAP BW – Gasto primario")
        self.geometry("680x560")
        self.minsize(560, 440)

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        # --- Mes de corte ---
        per = ttk.LabelFrame(frm, text="Mes de corte", padding=8)
        per.pack(fill="x")
        hoy = datetime.now()
        anio_ini = int(self.cfg["anio_inicio_base"])
        # Por defecto: mes anterior al actual (sin bajar del inicio de la base)
        a_def, m_def = (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)
        if a_def < anio_ini:
            a_def, m_def = anio_ini, 1
        ttk.Label(per, text="Año:").grid(row=0, column=0, sticky="w")
        self.v_anio = tk.StringVar(value=str(a_def))
        ttk.Spinbox(per, from_=anio_ini, to=hoy.year + 1, width=7,
                    textvariable=self.v_anio).grid(row=0, column=1, padx=(4, 16))
        ttk.Label(per, text="Mes:").grid(row=0, column=2, sticky="w")
        self.v_mes = tk.StringVar(value=MESES[m_def - 1])
        ttk.Combobox(per, values=MESES, width=12, state="readonly",
                     textvariable=self.v_mes).grid(row=0, column=3, padx=4)
        ttk.Label(per, foreground="gray",
                  text=f"La base se genera desde enero {anio_ini} hasta el mes de corte. "
                       f"La división y demás filtros vienen de la plantilla.").grid(
                  row=1, column=0, columnspan=6, sticky="w", pady=(8, 0))

        # --- Salida y usuario ---
        sal = ttk.LabelFrame(frm, text="Salida", padding=8)
        sal.pack(fill="x", pady=8)
        self.v_salida = tk.StringVar(value=self.cfg["carpeta_salida"])
        ttk.Entry(sal, textvariable=self.v_salida).pack(side="left", fill="x", expand=True)
        ttk.Button(sal, text="…", width=3, command=self._elegir_carpeta).pack(side="left", padx=4)

        usr = ttk.Frame(frm)
        usr.pack(fill="x")
        self.l_usuario = ttk.Label(usr)
        self.l_usuario.pack(side="left")
        ttk.Button(usr, text="Cambiar credenciales", command=self._cambiar_credenciales).pack(side="right")
        self._mostrar_usuario()

        # --- Modelos y dashboard ---
        mod = ttk.Frame(frm)
        mod.pack(fill="x")
        self.v_dashboard = tk.BooleanVar(value=bool(self.cfg.get("generar_dashboard", True)))
        ttk.Checkbutton(mod, variable=self.v_dashboard,
                        text="Después de actualizar, generar modelos y dashboard (unos minutos más)"
                        ).pack(side="left")
        self.b_solo_dash = ttk.Button(mod, text="Solo dashboard (sin SAP)", command=self._solo_dashboard)
        self.b_solo_dash.pack(side="right")

        # --- Acciones ---
        acc = ttk.Frame(frm)
        acc.pack(fill="x", pady=8)
        self.b_extraer = ttk.Button(acc, text="Actualizar base", command=self._extraer)
        self.b_extraer.pack(side="left")
        self.b_abrir = ttk.Button(acc, text="Abrir carpeta", state="disabled", command=self._abrir_carpeta)
        self.b_abrir.pack(side="left", padx=6)
        self.b_dash = ttk.Button(acc, text="Abrir dashboard", command=self._abrir_dashboard)
        self.b_dash.pack(side="left")
        self.barra = ttk.Progressbar(acc, mode="indeterminate")
        self.barra.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # --- Registro ---
        reg = ttk.Frame(frm)
        reg.pack(fill="both", expand=True)
        self.t_log = tk.Text(reg, height=12, font=("Consolas", 9), state="disabled", wrap="word")
        scroll = ttk.Scrollbar(reg, command=self.t_log.yview)
        self.t_log.configure(yscrollcommand=scroll.set)
        self.t_log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.protocol("WM_DELETE_WINDOW", self._al_cerrar)
        self.after(150, self._revisar_cola)

    # ---------- utilidades de interfaz ----------
    def _mostrar_usuario(self):
        u, p = leer_credencial(self.cfg["servicio_credencial"])
        self.l_usuario.config(text=f"Usuario SAP: {u}" if p else "Usuario SAP: (se pedirá al extraer)")

    def _elegir_carpeta(self):
        c = filedialog.askdirectory(initialdir=self.v_salida.get())
        if c:
            self.v_salida.set(c)

    def _cambiar_credenciales(self):
        u, _ = leer_credencial(self.cfg["servicio_credencial"])
        nu, npwd = pedir_credenciales(self, u or usuario_windows())
        if nu:
            guardar_credencial(self.cfg["servicio_credencial"], nu, npwd)
            self._mostrar_usuario()

    def _abrir_carpeta(self):
        os.startfile(self.v_salida.get())

    def _ruta_dashboard(self):
        import modelos
        return os.path.join(self.v_salida.get(), modelos.HTML_DASHBOARD)

    def _abrir_dashboard(self):
        ruta = self._ruta_dashboard()
        if os.path.exists(ruta):
            # Si la base limpia es más nueva que el dashboard, el dashboard es de una corrida
            # anterior (puede ser de otro mes de corte): avisar antes de abrirlo.
            csv = os.path.join(carpeta_datos(self.v_salida.get(), self.cfg), self.cfg["nombre_limpios"])
            if os.path.exists(csv) and os.path.getmtime(ruta) < os.path.getmtime(csv):
                if not messagebox.askyesno(
                        "Dashboard desactualizado",
                        "Este dashboard es anterior a la última actualización de la base, así que "
                        "puede ser de otro mes de corte (los modelos no terminaron en la última "
                        "corrida).\n\nPara actualizarlo usa 'Solo dashboard (sin SAP)'.\n\n"
                        "¿Abrirlo igual?"):
                    return
            os.startfile(ruta)
        else:
            messagebox.showinfo("Dashboard", f"Todavía no hay dashboard en:\n{ruta}\n\n"
                                             f"Usa 'Actualizar base' con la casilla marcada, o "
                                             f"'Solo dashboard (sin SAP)'.")

    def _solo_dashboard(self):
        """Corre los modelos y el dashboard con la base limpia que ya existe (sin SAP).
        Sirve después de cambiar un notebook o si los modelos fallaron en la actualización."""
        csv = os.path.join(carpeta_datos(self.v_salida.get(), self.cfg), self.cfg["nombre_limpios"])
        if not os.path.exists(csv):
            messagebox.showwarning("Sin base", f"No existe {csv}.\nPrimero usa 'Actualizar base'.")
            return
        self.b_extraer.config(state="disabled")
        self.b_solo_dash.config(state="disabled")
        self.barra.start(12)
        self.cancelar_dash = threading.Event()
        self.log("=== Modelos y dashboard (sin SAP) ===")
        threading.Thread(target=self._trabajo_dashboard, daemon=True).start()

    def _trabajo_dashboard(self):
        try:
            t0 = time.perf_counter()
            html = ejecutar_modelos(self.v_salida.get(), self.cfg, self.log, self.cancelar_dash)
            ocultar_internas(self.v_salida.get())
            self.log(f"   ✓ {html}")
            self.log(f"Listo en {time.perf_counter() - t0:.0f} s")
            self.q.put(("fin", ("ok", (None, [], html, []))))
        except Exception as e:
            self.log(traceback.format_exc())
            self.q.put(("fin", ("error", f"Los modelos o el dashboard fallaron:\n{e}")))

    def log(self, msg):
        linea = f"[{datetime.now():%H:%M:%S}] {msg}"
        self.q.put(("log", linea))
        try:
            with open(RUTA_LOG, "a", encoding="utf-8") as f:
                f.write(linea + "\n")
        except Exception:
            pass

    def _escribir(self, linea):
        self.t_log.configure(state="normal")
        self.t_log.insert("end", linea + "\n")
        self.t_log.see("end")
        self.t_log.configure(state="disabled")

    def _revisar_cola(self):
        try:
            while True:
                tipo, dato = self.q.get_nowait()
                if tipo == "log":
                    self._escribir(dato)
                elif tipo == "fin":
                    self._terminar(*dato)
        except queue.Empty:
            pass
        self.after(150, self._revisar_cola)

    # ---------- flujo ----------
    def _corte(self):
        try:
            anio = int(self.v_anio.get())
        except ValueError:
            raise ValueError("El año de corte no es válido.")
        mes = MESES.index(self.v_mes.get()) + 1
        anio_ini = int(self.cfg["anio_inicio_base"])
        hoy = datetime.now()
        if anio < anio_ini:
            raise ValueError(f"El corte no puede ser anterior a enero {anio_ini}.")
        if anio * 100 + mes > hoy.year * 100 + hoy.month:
            raise ValueError(f"El corte ({MESES[mes - 1]} {anio}) está en el futuro.")
        return anio, mes

    def _extraer(self):
        try:
            anio_corte, mes_corte = self._corte()
        except ValueError as e:
            messagebox.showwarning("Mes de corte inválido", str(e))
            return

        servicio = self.cfg["servicio_credencial"]
        usuario, pwd = leer_credencial(servicio)
        if pwd:
            self.log(f"Credencial de {usuario} leída del Administrador de credenciales")
        else:
            self.log(f"Sin credencial guardada: {ULTIMO_ERROR_CREDENCIAL}. Se pedirá.")
            usuario, pwd = pedir_credenciales(self, usuario or usuario_windows())
            if not pwd:
                return
            try:
                guardar_credencial(servicio, usuario, pwd)
            except Exception as e:
                self.log(f"ATENCIÓN: no se pudo guardar la credencial ({e})")
            u2, p2 = leer_credencial(servicio)
            if p2 == pwd:
                self.log("Credencial guardada y verificada")
            else:
                self.log(f"ATENCIÓN: la credencial no quedó guardada correctamente: {ULTIMO_ERROR_CREDENCIAL}")
            self._mostrar_usuario()

        self.b_extraer.config(state="disabled")
        self.b_solo_dash.config(state="disabled")
        self.b_abrir.config(state="disabled")
        self.barra.start(12)
        self.log(f"=== Actualización: enero {self.cfg['anio_inicio_base']} – "
                 f"{MESES[mes_corte - 1]} {anio_corte} ===")

        self.extractor = Extractor(self.cfg, usuario, pwd, anio_corte, mes_corte,
                                   self.v_salida.get(), self.log,
                                   generar_dashboard=self.v_dashboard.get())
        threading.Thread(target=self._trabajo, args=(self.extractor,), daemon=True).start()

    def _trabajo(self, extractor):
        pythoncom.CoInitialize()
        registrar_filtro_mensajes(self.log)
        try:
            salida = extractor.ejecutar()
            self.q.put(("fin", ("ok", (salida, list(extractor.avisos_error), extractor.dashboard,
                                       list(extractor.observaciones)))))
        except ErrorLogin as e:
            self.q.put(("fin", ("login", str(e))))
        except Exception as e:
            self.log(traceback.format_exc())
            msg = str(e)
            if extractor.avisos_error:
                msg += "\n\nMensaje de AfO (posible causa):\n" + extractor.avisos_error[-1][:400]
            self.q.put(("fin", ("error", msg)))
        finally:
            quitar_filtro_mensajes()
            pythoncom.CoUninitialize()

    def _terminar(self, estado, dato):
        self.barra.stop()
        self.b_extraer.config(state="normal")
        self.b_solo_dash.config(state="normal")
        self.extractor = None
        if estado == "ok":
            salida, avisos, html, observaciones = dato
            self.ultima_salida = salida
            self.b_abrir.config(state="normal")
            partes = []
            if salida:
                partes.append(f"Base limpia guardada:\n{salida}")
            if html:
                partes.append(f"Dashboard generado (se abrió en el navegador):\n{html}")
            texto = "\n\n".join(partes)
            if observaciones:
                texto += "\n\nObservaciones:\n\n" + "\n\n".join("• " + o[:400] for o in observaciones)
            if avisos:
                detalle = "\n\n".join(a[:300] for a in avisos)
                messagebox.showwarning("Terminado con advertencias",
                                       f"{texto}\n\nAdvertencias:\n\n{detalle}")
            else:
                messagebox.showinfo("Terminado exitosamente", "Terminado exitosamente.\n\n" + texto)
        elif estado == "login":
            borrar_credencial(self.cfg["servicio_credencial"])
            self._mostrar_usuario()
            messagebox.showwarning("Credenciales rechazadas",
                                   f"{dato}\n\nVuelve a presionar 'Actualizar base' para ingresarlas de nuevo.")
        else:
            messagebox.showerror("Error", f"{dato}\n\nEl detalle quedó en:\n{RUTA_LOG}")

    def _al_cerrar(self):
        if self.extractor:
            if not messagebox.askyesno("Actualización en curso",
                                       "Hay una actualización en curso. ¿Cancelarla y salir?"):
                return
            self.extractor.cancelar.set()
            self.extractor._cerrar()
        if getattr(self, "cancelar_dash", None):
            self.cancelar_dash.set()
        self.destroy()


if __name__ == "__main__":
    # Necesario en el .exe: los modelos corren en procesos aparte, y cada uno vuelve a
    # lanzar este ejecutable. freeze_support() hace que esos procesos corran su tarea
    # en vez de abrir otra ventana del programa.
    import multiprocessing
    multiprocessing.freeze_support()
    App().mainloop()
