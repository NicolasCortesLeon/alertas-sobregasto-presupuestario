"""
Revisa y repara las librerías que necesita el ejecutable, antes de compilar.
Lo llama construir_exe.bat. Para cada librería:

  1. Si no está instalada → la instala (con sus dependencias).
  2. Si está instalada pero no se puede importar (instalación cortada, archivos faltantes)
     → la reinstala en la MISMA versión, sin tocar las demás librerías. Si pip no puede
     desinstalarla (falta el archivo RECORD), la escribe encima (--ignore-installed).
  3. Borra los restos de instalaciones cortadas: carpetas que empiezan con "~" en
     site-packages (pip las deja al renombrar una versión vieja; nunca son necesarias).

Nunca actualiza una librería que funciona: así no cambian los resultados de los modelos.
Si hay otros Python abiertos (VS Code, Jupyter), avisa: tienen archivos en uso y Windows no
deja reemplazarlos ("Acceso denegado").

Sale con código 0 si todo quedó bien, 1 si algo no se pudo reparar.
"""
import os
import sys
import shutil
import site
import sysconfig
import subprocess

# (nombre pip, módulo que se prueba al importar)
LIBRERIAS = [
    ("pyinstaller",  "PyInstaller"),
    ("pywin32",      "win32com.client"),
    ("psutil",       "psutil"),
    ("pandas",       "pandas"),
    ("openpyxl",     "openpyxl"),
    ("pywinauto",    "pywinauto"),
    ("lightgbm",     "lightgbm"),
    ("scikit-learn", "sklearn.metrics"),
    ("matplotlib",   "matplotlib.pyplot"),
]
if os.environ.get("VERIFICAR_LIBRERIAS"):          # solo para pruebas
    LIBRERIAS = [tuple(x.split(":")) for x in os.environ["VERIFICAR_LIBRERIAS"].split(",")]

PY = sys.executable


def p(msg=""):
    print(msg, flush=True)


def carpetas_site():
    rutas = {sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"]}
    try:
        rutas.add(site.getusersitepackages())
    except Exception:
        pass
    return [r for r in rutas if r and os.path.isdir(r)]


def borrar_restos():
    """Carpetas '~...' que pip deja en site-packages cuando una instalación se corta."""
    borradas, fallidas = [], []
    for sp in carpetas_site():
        for nombre in os.listdir(sp):
            if not nombre.startswith("~"):
                continue
            ruta = os.path.join(sp, nombre)
            try:
                if os.path.isdir(ruta):
                    shutil.rmtree(ruta)
                else:
                    os.remove(ruta)
                borradas.append(nombre)
            except Exception as e:
                fallidas.append(f"{nombre} ({e.__class__.__name__})")
    if borradas:
        p(f"   · Restos de instalaciones cortadas borrados: {', '.join(borradas)}")
    if fallidas:
        p(f"   ⚠ No se pudieron borrar (en uso): {', '.join(fallidas)}")
    return not fallidas


def otros_python():
    """Procesos python.exe / pythonw.exe distintos de este (Windows)."""
    if os.name != "nt":
        return []
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             errors="replace").stdout
    except Exception:
        return []
    procesos = []
    for linea in out.splitlines():
        partes = [x.strip('"') for x in linea.split('","')]
        if len(partes) >= 2 and partes[0].lower() in ("python.exe", "pythonw.exe") \
                and partes[1] != str(os.getpid()):
            procesos.append(f"{partes[0]} (PID {partes[1]})")
    return procesos


def version_instalada(pip_nombre):
    from importlib import metadata
    try:
        return metadata.version(pip_nombre)
    except Exception:
        return None


def importa(modulo):
    """Prueba el import en un proceso aparte (no deja nada cargado en este)."""
    r = subprocess.run([PY, "-c", f"import {modulo}"], capture_output=True, text=True,
                       errors="replace")
    ultima = (r.stderr.strip().splitlines() or [""])[-1]
    return r.returncode == 0, ultima


def pip(*args):
    r = subprocess.run([PY, "-m", "pip", *args, "--disable-pip-version-check"],
                       capture_output=True, text=True, errors="replace")
    salida = (r.stdout + r.stderr).strip()
    return r.returncode == 0, salida


def resumen_error(salida):
    lineas = [l for l in salida.splitlines() if l.strip()]
    clave = [l for l in lineas if "error" in l.lower() or "denegado" in l.lower()
             or "denied" in l.lower()]
    return (clave or lineas or ["(sin detalle)"])[-1][:300]


def reparar(pip_nombre, modulo):
    version = version_instalada(pip_nombre)
    if version is None:
        p(f"   · {pip_nombre}: no está instalada → instalando...")
        ok, salida = pip("install", pip_nombre)
    else:
        req = f"{pip_nombre}=={version}"
        p(f"   · {pip_nombre} {version}: instalación dañada → reinstalando la misma versión...")
        ok, salida = pip("install", "--force-reinstall", "--no-deps", req)
        if not ok and ("RECORD" in salida or "uninstall-no-record-file" in salida):
            p(f"     pip no puede desinstalarla (falta RECORD) → se escribe encima...")
            ok, salida = pip("install", "--ignore-installed", "--no-deps", req)
    if not ok:
        p(f"   ✗ {pip_nombre}: {resumen_error(salida)}")
        if "denegado" in salida.lower() or "denied" in salida.lower() or "WinError 5" in salida:
            p("     → Archivos en uso: cierra VS Code, Jupyter y todo python.exe, y vuelve a intentar.")
        return False
    borrar_restos()
    bien, err = importa(modulo)
    if not bien:
        p(f"   ✗ {pip_nombre}: sigue sin importar ({err})")
    return bien


def main():
    p(f"Python: {PY}")
    otros = otros_python()
    if otros:
        p(f"   ⚠ Hay otros Python abiertos: {', '.join(otros)}")
        p("     Si hay que reparar algo y falla con 'Acceso denegado', ciérralos (VS Code, Jupyter).")
    borrar_restos()

    problemas = []
    for pip_nombre, modulo in LIBRERIAS:
        bien, err = importa(modulo)
        if bien:
            p(f"   ✓ {pip_nombre} {version_instalada(pip_nombre) or ''}".rstrip())
            continue
        estaba = version_instalada(pip_nombre) is not None
        if estaba:
            p(f"   ⚠ {pip_nombre}: no se puede importar ({err})")
        if not reparar(pip_nombre, modulo):
            problemas.append(pip_nombre)
        else:
            p(f"   ✓ {pip_nombre} {'reparada' if estaba else 'instalada'}")

    if problemas:
        p("")
        p(f"No se pudieron dejar funcionando: {', '.join(problemas)}.")
        if otros_python():
            p("Hay otros Python abiertos: ciérralos (o reinicia el PC) y vuelve a ejecutar.")
        return 1
    p("Entorno listo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
