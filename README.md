# Sistema de alertas de sobregasto presupuestario

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![LightGBM](https://img.shields.io/badge/LightGBM-modelo%20predictivo-2B6CB0)
![SAP](https://img.shields.io/badge/SAP%20BW-Analysis%20for%20Office-0FAAFF)
![Estado](https://img.shields.io/badge/Estado-en%20uso%20por%20el%20%C3%A1rea-2E9E5B)
![Datos](https://img.shields.io/badge/Datos-sint%C3%A9ticos-8A93A3)

![Portada](docs/images/01_portada.png)

> **Aviso de confidencialidad.** Este repositorio es la versión de portafolio de un sistema que desarrollé en mi práctica profesional. **No contiene datos, códigos ni nombres de la empresa original**: la empresa ("Minera Ejemplo"), las gerencias, los centros de costo y todos los montos son **ficticios y generados sintéticamente**. La lógica de limpieza, los modelos y el dashboard son los mismos de la versión original.

📑 **Presentación completa en PDF:** [`docs/presentacion.pdf`](docs/presentacion.pdf) · 📊 **Dashboard de ejemplo:** [`docs/dashboard_ejemplo.html`](docs/dashboard_ejemplo.html)

## Contenido

1. [Contexto y mi rol](#1-contexto-y-mi-rol)
2. [El problema](#2-el-problema)
3. [Arquitectura](#3-arquitectura)
4. [Extracción desde SAP](#4-extracción-desde-sap)
5. [Limpieza de la base](#5-limpieza-de-la-base)
6. [Modelo predictivo](#6-modelo-predictivo)
7. [Validación walk-forward](#7-validación-walk-forward)
8. [Resultados del modelo](#8-resultados-del-modelo)
9. [Perfiles de comportamiento (clustering)](#9-perfiles-de-comportamiento-clustering)
10. [Dashboard](#10-dashboard)
    - [Ficha del centro](#101-ficha-del-centro-clic) · [Histórico del centro](#102-histórico-del-centro-clic-derecho) · [Vista por gerencia](#103-vista-por-gerencia)
11. [Ejecutable para el área](#11-ejecutable-para-el-área)
12. [Tablas para un agente de IA](#12-tablas-para-un-agente-de-ia)
13. [Resultados e impacto](#13-resultados-e-impacto)
14. [Correr la demo](#14-correr-la-demo)
15. [Estructura del repositorio](#15-estructura-del-repositorio)

---

## 1. Contexto y mi rol

Desarrollé este sistema durante mi práctica profesional en el área de **Estrategia y Control de Gestión** de una operación minera de cobre en Chile, entre agosto y octubre de 2026. Partió como un análisis exploratorio en notebooks y terminó como una herramienta que el área usa cada mes.

Lo diseñé y construí de punta a punta:

- **Automaticé la actualización mensual del control presupuestario**, desde la extracción en SAP hasta el dashboard por gerencia, reduciendo unas 4 horas de trabajo manual a pocos minutos.
- **Desarrollé los modelos predictivos** (LightGBM) que anticipan qué centros de costo van a sobregastar en los próximos 3 meses, y los validé con backtest walk-forward sobre más de 7 años de historia.
- **Segmenté los centros de costo en perfiles de comportamiento presupuestario** (clustering), para separar desviaciones puntuales de problemas estructurales y seguir su evolución año a año.
- **Empaqueté todo en un ejecutable de Windows** para que analistas sin conocimientos de Python actualicen la información con un clic.
- **Diseñé el dashboard** pensando en quien toma decisiones: qué centros revisar primero, por qué están en alerta y cómo vienen respecto del año anterior.

## 2. El problema

![El problema](docs/images/02_problema_y_solucion.png)

El seguimiento del presupuesto se armaba a mano cada mes: exportar desde SAP, limpiar y homologar en Excel, cruzar el plan con el real por centro y clase de costo, y preparar los gráficos por gerencia. Además de tomar horas, el análisis era **reactivo**: cuando el reporte estaba listo, el sobregasto ya había ocurrido.

El objetivo fue doble: **automatizar** el proceso completo y pasar de describir lo que pasó a **anticipar** lo que va a pasar.

## 3. Arquitectura

![Arquitectura](docs/images/03_arquitectura.png)

El sistema es un pipeline de cinco etapas. Cada una es un módulo independiente, así que se puede correr completo con un clic o por partes. Los modelos viven en notebooks de Jupyter que el sistema ejecuta directamente: si un analista mejora un notebook, el ejecutable toma la nueva versión sin recompilar nada.

## 4. Extracción desde SAP

![Extracción](docs/images/04_extraccion_sap.png)

`extractor_afo.py` controla Excel y el complemento **SAP Analysis for Office** por automatización COM: abre una instancia propia de Excel, inicia sesión, fija las variables de la consulta (año completo y versión del presupuesto), ejecuta la query y transforma el resultado al mismo formato de la base histórica.

La mayor parte del trabajo estuvo en hacerlo **robusto** para un usuario real:

- Un **vigilante** en un proceso aparte (`vigilante.py`, con pywinauto) acepta los avisos de SAP y detecta un login rechazado.
- Si Excel está ocupado, las llamadas se **reintentan** automáticamente.
- Puede **convivir con otros Excel** que el usuario abra o cierre mientras se actualiza.
- La contraseña queda en el **Administrador de credenciales de Windows**, nunca en un archivo.

## 5. Limpieza de la base

![Limpieza](docs/images/05_limpieza.png)

`limpieza.py` une la historia (2019–2025) con el año en curso —real hasta el mes de corte y plan del año completo— y aplica las reglas que antes se aplicaban a mano: homologación de códigos, exclusión de centros bloqueados, revisores de centros inactivos y detección de **reversiones contables** (un cargo +X que se anula con −X al mes siguiente), que de otro modo engañarían al modelo.

Los umbrales y excepciones están en un Excel de reglas ([`config/reglas_limpieza_ejemplo.xlsx`](config/reglas_limpieza_ejemplo.xlsx)), y cada corrida informa qué eliminó y por qué.

## 6. Modelo predictivo

![Modelo predictivo](docs/images/06_que_predice_el_modelo.png)

Para cada centro de costo y cada mes de corte, el modelo estima la probabilidad de que su situación **se deteriore en los 3 meses siguientes**. Un caso se marca como sobregasto si se cumplen tres condiciones: la desviación mensual empeora respecto del mes de corte, el acumulado del año queda sobre el plan en algún mes, y al final del horizonte el sobregasto no se corrigió solo.

Hay **dos modelos LightGBM** —gerencias operativas y gerencias de apoyo, porque su gasto se comporta distinto— entrenados con **49 variables** por centro: ejecución y tendencia del año, holgura respecto del plan, historia previa, estacionalidad, concentración del gasto, clase de costo dominante y comportamiento de su gerencia y tipo de centro.

Notebooks: [`Modelo_LightGBMGerenciasPROD.ipynb`](src/Modelos/Modelo_LightGBMGerenciasPROD.ipynb) y [`Modelo_LightGBM_Staff.ipynb`](src/Modelos/Modelo_LightGBM_Staff.ipynb).

## 7. Validación walk-forward

![Backtest](docs/images/07_backtest_walk_forward.png)

Para saber si el modelo funciona de verdad, lo probé **como si estuviera en el pasado**: en cada mes de corte desde 2019 se entrena solo con la información disponible a esa fecha y se evalúa con lo que ocurrió en los 3 meses siguientes. Son más de 70 cortes por modelo, sin filtración de información futura. Enero y diciembre se excluyen por las provisiones de cierre y apertura de año.

## 8. Resultados del modelo

![Resultados del modelo](docs/images/08_resultados_del_modelo.png)

En los últimos 10 cortes evaluados, de cada 10 alertas unas 7 terminan en sobregasto, y de cada 10 sobregastos el modelo había alertado más de 8 con anticipación. Las variables que más usa son la **tendencia reciente del gasto** y la **holgura que le queda respecto del plan**.

| Modelo | AUC promedio por año | Últimos 10 cortes |
|---|---|---|
| Gerencias operativas | 0,87 – 0,91 | precisión 70 % · recall 84 % |
| Gerencias de apoyo | 0,82 – 0,93 | precisión 66 % · recall 88 % |

*Cifras de la corrida con datos sintéticos incluida en este repositorio. Con los datos reales de la práctica, el AUC fue cercano a 0,87.*

## 9. Perfiles de comportamiento (clustering)

![Clustering](docs/images/09_clustering_perfiles.png)

El modelo predictivo dice qué puede pasar en los próximos meses; el clustering dice **cómo se ha comportado** cada centro. Con el sesgo (cuánto gasta sobre o bajo el plan) y la volatilidad (qué tan dispares son sus meses) de cada año, K-means agrupa los centros en seis perfiles: ahorrador, ahorrador volátil, neutral, volátil, sobregastador volátil y sobregastador. Comparar el perfil de un año con el del siguiente muestra quién mejora y quién empeora, y permite distinguir un problema puntual de uno estructural.

Notebook: [`ClusteringNoEstr.ipynb`](src/Modelos/ClusteringNoEstr.ipynb).

## 10. Dashboard

![Dashboard](docs/images/10_dashboard.png)

`generar_dashboard.py` junta los tres modelos en un **único archivo HTML**, sin servidor ni licencias, que se abre en cualquier navegador y se comparte por correo o Teams. Tiene filtros por gerencia, perfil y probabilidad; el mapa de comportamiento 2025 → 2026; las alertas ordenadas por probabilidad con etiquetas para priorizar (**DISPARO** cuando el desvío es anómalo para la historia del centro y **crónico** cuando sobregastó en 2 de los últimos 3 años); el detalle de cada centro y una guía de lectura integrada.

### 10.1 Ficha del centro (clic)

![Ficha del centro](docs/images/11_ficha_del_centro.png)

Al hacer clic en un centro, el panel derecho muestra su **probabilidad de sobregasto** frente al umbral de alerta, la etiqueta DISPARO si corresponde, el **YTD vs plan**, su perfil (plan anual, real del año, frecuencia histórica de sobregasto y años sobre plan) y un **spike mensual** que muestra si el desvío es un pico o algo sostenido. La pestaña *Cluster* compara su perfil del año anterior con el actual.

### 10.2 Histórico del centro (clic derecho)

Con clic derecho sobre cualquier centro se abre su histórico completo en cuatro pestañas.

**Real vs plan anual.** Una fila por año con la desviación de cada mes: sobregasto hacia arriba, ahorro hacia abajo, y el color separa la clase de costo dominante del resto. Con clic derecho en una barra se abre una dona con las 3 clases que explican ese mes, lo que permite distinguir en segundos un cargo puntual de un sobregasto que se repite.

![Histórico real vs plan](docs/images/12_historico_real_vs_plan.png)

**Líneas mensuales.** Todos los meses en una sola línea de tiempo, con un deslizador para elegir los años, el plan como línea discontinua y el desvío sombreado en rojo o verde.

![Histórico líneas](docs/images/13_historico_lineas.png)

**Evolución cluster.** El perfil de cada año con su sesgo, volatilidad y desviación, más una lectura automática de la trayectoria (por ejemplo, "transición de neutral a sobregastador volátil: deterioro progresivo").

![Evolución cluster](docs/images/14_historico_evolucion_cluster.png)

**Clases de costo.** Real, plan y desviación por clase en el rango de años elegido, con el % de la desviación total que explica cada una.

![Clases de costo](docs/images/15_historico_clases_de_costo.png)

### 10.3 Vista por gerencia

El botón *Gerencias* resume la división en una tabla: centros, alertas, DISPARO, crónicos, sobregastadores, real y desviación del año y % de ejecución. Con clic derecho sobre una gerencia se abre su panel con tres pestañas.

![Vista por gerencia](docs/images/16_vista_por_gerencia.png)

**Mensual.** Total, servicios de terceros o materiales; real contra plan por mes y la desviación acumulada del año frente a la del año anterior.

![Gerencia mensual](docs/images/17_gerencia_mensual.png)

**Qué explica la desviación.** Separa el sobregasto bruto del ahorro que lo compensa, y muestra qué centros y qué clases de costo suman a cada lado. Una desviación neta pequeña puede esconder un sobregasto grande.

![Qué explica la desviación](docs/images/18_gerencia_que_explica.png)

**vs año anterior.** El mismo período (enero a agosto) contra el año pasado, con los centros que más cambiaron y su perfil en ambos años.

![vs año anterior](docs/images/19_gerencia_vs_anio_anterior.png)

## 11. Ejecutable para el área

![Ejecutable](docs/images/20_ejecutable.png)

Para que la herramienta siguiera funcionando después de mi práctica, la empaqueté con **PyInstaller** en una carpeta ordenada para el usuario: el ejecutable, los resultados, las guías y la configuración, con las librerías aparte. Los modelos corren en **dos procesos paralelos** que se reparten los núcleos del PC, y excluí las librerías que el sistema no usa para dejar el ejecutable en menos de la mitad de su tamaño original.

## 12. Tablas para un agente de IA

![Agente de IA](docs/images/21_agente_ia.png)

Además del dashboard, cada corrida deja tablas resumen (`exportar_agente.py`) y un diccionario de datos escrito para que un asistente de IA pueda responder preguntas sobre el presupuesto en lenguaje natural, con las mismas definiciones que usa el dashboard.

## 13. Resultados e impacto

![Resultados](docs/images/22_resultados.png)

---

## 14. Correr la demo

Requiere Python 3.10 o superior. Funciona en Windows, macOS y Linux, y no necesita SAP.

```bash
git clone https://github.com/NicolasCortesLeon/alertas-sobregasto-presupuestario.git
cd alertas-sobregasto-presupuestario
pip install -r requirements.txt
python src/correr_demo.py
```

En unos 2 minutos genera los datos sintéticos, limpia la base, entrena los tres modelos y deja el dashboard en `salida_demo/dashboard/dashboard_alertas.html`.

**Datos sintéticos.** [`datos_sinteticos/generar_datos.py`](datos_sinteticos/generar_datos.py) crea 218 centros de costo en 17 gerencias ficticias (2019 a agosto de 2026, unas 150 mil filas) con las mismas 18 columnas de la base original. Cada centro tiene un perfil de gasto con sesgo persistente entre años, estacionalidad, centros que se cierran, nacen o se bloquean, y errores contables con su reversión, para que la limpieza y los modelos tengan algo real que hacer.

**Uso con SAP (Windows).** El extractor necesita Excel con el complemento SAP Analysis for Office y un libro de AfO con la consulta de plan y real (un crosstab llamado `SAPCrosstab1`). Ese libro y la homologación de la empresa no se incluyen porque contienen datos de conexión e información interna.

```bash
pip install -r requirements-windows.txt
copy config\config_ejemplo.json src\config.json   # ajustar rutas, datasource y variables de la consulta
python src\extractor_afo.py
```

## 15. Estructura del repositorio

```
├── src/
│   ├── correr_demo.py          # pipeline completo con datos sintéticos
│   ├── extractor_afo.py        # app de Windows: extracción desde SAP BW + limpieza + modelos
│   ├── vigilante.py            # maneja los diálogos de SAP/Excel durante la extracción
│   ├── limpieza.py             # limpieza y unificación de la base
│   ├── modelos.py              # ejecuta los notebooks sin Jupyter (en paralelo) y el dashboard
│   ├── verificar_entorno.py    # chequeo del entorno antes de compilar
│   ├── armar_carpeta.py        # arma la carpeta de distribución del ejecutable
│   ├── construir_exe.bat       # compila el ejecutable con PyInstaller
│   └── Modelos/
│       ├── Modelo_LightGBMGerenciasPROD.ipynb   # gerencias operativas
│       ├── Modelo_LightGBM_Staff.ipynb          # gerencias de apoyo
│       ├── ClusteringNoEstr.ipynb               # perfiles de comportamiento
│       ├── generar_dashboard.py                 # dashboard HTML autocontenido
│       └── exportar_agente.py                   # tablas para un agente de IA
├── datos_sinteticos/generar_datos.py
├── config/                     # configuración y reglas de limpieza de ejemplo
└── docs/                       # presentación, diapositivas y dashboard de ejemplo
```

## Stack

Python · pandas · LightGBM · scikit-learn · matplotlib · pywin32 (COM) · pywinauto · tkinter · PyInstaller · HTML/CSS/JavaScript

## Autor

**Nicolás Cortés León** · Ingeniero Civil Industrial
[LinkedIn](https://www.linkedin.com/in/nicolas-cortes-leon) · [GitHub](https://github.com/NicolasCortesLeon) · nicolas.kzn.ing@gmail.com
