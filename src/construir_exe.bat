@echo off
REM ============================================================
REM  Construye ExtractorAfO.exe con PyInstaller
REM  Los archivos fuente quedan donde estan; el resultado se genera
REM  FUERA de OneDrive para evitar bloqueos de sincronizacion.
REM ============================================================
cd /d "%~dp0"

REM --- Carpeta de salida (fuera de OneDrive) ---
set "OUT=%USERPROFILE%\ExtractorAfO_build"

REM --- Buscar Python (ruta de usuario, lanzador py o PATH) ---
set "PY="
if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if not defined PY (
  where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  echo No se encontro Python. Edita la linea "set PY=" de este archivo con la ruta a python.exe
  goto error
)
echo Usando Python: %PY%
echo Carpeta de salida: %OUT%

echo [1/5] Revisando y reparando librerias...
REM Instala las que falten y repara las danadas (instalaciones cortadas, restos "~" de pip),
REM sin actualizar las que funcionan: asi no cambian los resultados de los modelos.
"%PY%" "%~dp0verificar_entorno.py"
if errorlevel 1 goto error_pip

echo [2/5] Generando modulos de UI Automation (comtypes)...
"%PY%" -c "from pywinauto import Desktop; Desktop(backend='uia').windows()"

echo [3/5] Construyendo ejecutable...
REM Con PyInstaller 6 o superior, las librerias quedan en la carpeta "Sistema" (en vez de "_internal")
set "CONTENIDO="
"%PY%" -c "import PyInstaller,sys; sys.exit(0 if int(PyInstaller.__version__.split('.')[0])>=6 else 1)" && set "CONTENIDO=--contents-directory Sistema"
REM Guarda los resultados de la version anterior (dashboard, base y cache de los modelos)
REM para reponerlos despues de compilar: asi no se pierden al recompilar.
set "PREVIOS=%OUT%\_resultados_previos"
if not exist "%PREVIOS%" (
  if exist "%OUT%\dist\ExtractorAfO\1. Resultados" (
    move "%OUT%\dist\ExtractorAfO\1. Resultados" "%PREVIOS%" >nul
  ) else if exist "%OUT%\dist\ExtractorAfO\Salidas" (
    move "%OUT%\dist\ExtractorAfO\Salidas" "%PREVIOS%" >nul
  )
)
if exist "%OUT%\dist\ExtractorAfO" rmdir /S /Q "%OUT%\dist\ExtractorAfO"
REM Librerias que el programa NO usa pero PyInstaller arrastra si estan instaladas en el PC
REM (Jupyter, pyarrow, Qt, pytest, dask...). Sacarlas baja el programa de ~500 MB a ~250 MB.
REM pyarrow: pandas lo usa solo si esta; sin el, los resultados de los modelos son identicos.
set "EXCLUIR="
for %%M in (pyarrow IPython ipykernel ipywidgets jupyter_client jupyter_core jedi parso zmq tornado traitlets prompt_toolkit pygments debugpy dask distributed pytest _pytest numba llvmlite sqlalchemy botocore boto3 s3fs fsspec h5py tables bokeh plotly PyQt5 PyQt6 PySide2 PySide6 wx gi yaml docutils sphinx sympy PIL._avif PIL._webp PIL._imagingcms PIL._imagingtk PIL._imagingmath PIL.ImageTk PIL.AvifImagePlugin PIL.WebPImagePlugin scipy.cluster scipy.io sklearn.datasets sklearn.ensemble sklearn.feature_extraction) do call set "EXCLUIR=%%EXCLUIR%% --exclude-module %%M"
"%PY%" -m PyInstaller --noconfirm --onedir --windowed --name ExtractorAfO %CONTENIDO% ^
  --distpath "%OUT%\dist" --workpath "%OUT%\build" --specpath "%OUT%" ^
  --hidden-import win32timezone ^
  --hidden-import win32com.server.util ^
  --collect-submodules comtypes ^
  --collect-submodules pywinauto ^
  --hidden-import limpieza ^
  --hidden-import modelos ^
  --hidden-import vigilante ^
  --collect-all lightgbm ^
  --hidden-import sklearn.cluster ^
  --hidden-import sklearn.decomposition ^
  --hidden-import sklearn.metrics ^
  --hidden-import sklearn.preprocessing ^
  %EXCLUIR% ^
  "%~dp0extractor_afo.py"
if errorlevel 1 goto error

echo [4/5] Ordenando la carpeta: resultados, guias, configuracion y sistema...
"%PY%" "%~dp0armar_carpeta.py" "%OUT%\dist\ExtractorAfO"
if errorlevel 1 (
  echo.
  echo  ATENCION: faltan archivos en la carpeta ^(ver arriba^). Copialos antes de entregarla.
)
if exist "%PREVIOS%" (
  rmdir /S /Q "%OUT%\dist\ExtractorAfO\1. Resultados" 2>nul
  move "%PREVIOS%" "%OUT%\dist\ExtractorAfO\1. Resultados" >nul
  if exist "%OUT%\dist\ExtractorAfO\1. Resultados\PowerBI" rmdir /S /Q "%OUT%\dist\ExtractorAfO\1. Resultados\PowerBI"
  echo  Resultados de la version anterior repuestos en "1. Resultados" ^(dashboard, base y cache^).
)

echo [5/5] Comprimiendo para enviar...
REM 7-Zip comprime mucho mejor que .zip (~70 MB contra ~110 MB). Sin 7-Zip se hace un .zip.
REM No incluye los resultados (base, dashboard, cache): el que lo recibe parte de cero.
set "SIETEZIP="
if exist "%ProgramFiles%\7-Zip\7z.exe" set "SIETEZIP=%ProgramFiles%\7-Zip\7z.exe"
if not defined SIETEZIP if exist "%ProgramFiles(x86)%\7-Zip\7z.exe" set "SIETEZIP=%ProgramFiles(x86)%\7-Zip\7z.exe"
if exist "%OUT%\ExtractorAfO.7z" del "%OUT%\ExtractorAfO.7z"
if exist "%OUT%\ExtractorAfO.zip" del "%OUT%\ExtractorAfO.zip"
pushd "%OUT%\dist"
if defined SIETEZIP (
  "%SIETEZIP%" a -t7z -mx=9 -m0=lzma2 -ms=on "%OUT%\ExtractorAfO.7z" ExtractorAfO -xr!DatosCSV -xr!"json modelos" -xr!cache -xr!dashboard -xr!Agente -xr!PowerBI -xr!extractor_log.txt -xr!extractor_excel_pids.json >nul
  echo  Archivo para enviar: %OUT%\ExtractorAfO.7z
) else (
  tar -a -c -f "%OUT%\ExtractorAfO.zip" --exclude=DatosCSV --exclude="json modelos" --exclude=cache --exclude=dashboard --exclude=Agente --exclude=PowerBI --exclude=extractor_log.txt --exclude=extractor_excel_pids.json ExtractorAfO
  echo  Archivo para enviar: %OUT%\ExtractorAfO.zip  ^(instala 7-Zip para un archivo mas liviano^)
)
popd

echo.
echo Listo. La carpeta para distribuir es:
echo   %OUT%\dist\ExtractorAfO
explorer "%OUT%"
pause
exit /b 0

:error_pip
echo.
echo No se pudieron dejar listas las librerias (ver mensajes de arriba).
echo Si dice "Acceso denegado" o "en uso": cierra VS Code, Jupyter y cualquier python.exe
echo abierto (o reinicia el PC) y vuelve a ejecutar este archivo.
pause
exit /b 1

:error
echo.
echo Hubo un error. Revisa los mensajes de arriba.
pause
exit /b 1
