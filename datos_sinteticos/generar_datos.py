"""
Genera datos SINTÉTICOS de ejecución presupuestaria (plan vs. real) para una minera ficticia.

Reproduce la estructura de la base que usa el pipeline (18 columnas, una fila por
centro de costo × clase de costo × mes), pero todos los nombres, códigos y montos son
inventados. Sirve para correr el proyecto completo sin datos reales.

Salida (en esta misma carpeta):
  historico_raw.csv          enero 2019 – diciembre 2025 (Real y Plan)
  extraccion_2026.csv        2026: Real hasta el mes de corte y Plan del año completo
                             (lo que entregaría el extractor de SAP)
  homologacion_ejemplo.xlsx  tablas de homologación (CECO, CLACO, Grupo Ceco) ficticias

Uso:  python generar_datos.py [--semilla 7] [--mes-corte 8]
"""
import argparse
import os

import numpy as np
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
         "Septiembre", "Octubre", "Noviembre", "Diciembre"]
COLUMNAS = ["Versión", "Año natural", "Mes natural", "Gerencia", "Centro de coste",
            "Nombre de centro de costo", "Tipo CeCo", "Elemento", "Clase de coste",
            "Nombre ClaCo", "Real", "Plan", "Variación Nominal", "Var. Porcentual",
            "Tiene ppto?", "Tipo de Variación", "Var. Abs.Nom.", "Categoria"]
TRAMOS = [(100, "Muy bajo"), (500, "Bajo"), (1_000, "Medio"), (6_000, "Medio alto"),
          (20_000, "Alto"), (1_000_000, "Muy alto"), (float("inf"), "Super Alto")]

# gerencia: (prefijo de código, n.º de centros, escala anual por centro en USD, tipos de centro)
GERENCIAS = {
    # ── Operación (modelo PROD) ──
    "Gerencia Planta Concentradora":     ("PL", 30, 5.0e6, {"Mantenimiento": .55, "Operaciones": .30, "Administracion Linea": .15}),
    "Gerencia Mina Rajo":                ("RJ", 28, 4.0e6, {"Mantenimiento": .50, "Operaciones": .35, "Administracion Linea": .15}),
    "Gerencia Mantenimiento y Servicios":("MT", 30, 3.0e6, {"Servicios": .40, "Mantenimiento": .35, "Suministros": .25}),
    "Gerencia Lixiviación":              ("LX", 20, 4.0e6, {"Operaciones": .50, "Mantenimiento": .40, "Administracion Linea": .10}),
    "Gerencia Mina Subterránea":         ("SB", 20, 4.5e6, {"Mantenimiento": .50, "Operaciones": .35, "Administracion Linea": .15}),
    "Gerencia Recursos Hídricos":        ("HD", 6,  9.0e6, {"Suministros": .60, "Servicios": .25, "Mantenimiento": .15}),
    "Gerencia Fusión":                   ("FU", 18, 3.5e6, {"Mantenimiento": .50, "Operaciones": .35, "Administracion Linea": .15}),
    "Gerencia Electrorrefinación":       ("EL", 10, 2.0e6, {"Operaciones": .55, "Mantenimiento": .35, "Administracion Linea": .10}),
    "Gerencia Desarrollo Mina":          ("DM", 4,  2.5e7, {"Administracion Linea": 1.0}),
    # ── Apoyo (modelo Staff) ──
    "Gerencia Geología y Planificación": ("GE", 12, 1.5e6, {"Servicios": .55, "Administracion Linea": .45}),
    "Gerencia Administración y Finanzas":("AF", 10, 1.0e6, {"Servicios": .55, "Administracion Superior": .25, "Administracion Linea": .20}),
    "Gerencia Salud":                    ("SL", 8,  6.0e5, {"Servicios": 1.0}),
    "Gerencia Seguridad":                ("SG", 6,  8.0e5, {"Administracion Linea": .70, "Administracion Superior": .30}),
    "Gerencia General":                  ("GG", 4,  7.0e5, {"Administracion Superior": .80, "Administracion Linea": .20}),
    "Gerencia Personas":                 ("PE", 5,  3.0e5, {"Administracion Linea": .70, "Servicios": .30}),
    "Gerencia Proyectos":                ("PY", 4,  4.0e5, {"Ingenieria": 1.0}),
    "Gerencia Operaciones":              ("OP", 3,  3.0e5, {"Administracion Linea": .70, "Administracion Superior": .30}),
}
# Códigos fijos que el código del proyecto usa como ejemplo (exclusiones manuales, chequeos)
CODIGOS_RESERVADOS = {"Gerencia Geología y Planificación": ["GE101", "GE105", "GE107", "GE109"],
                      "Gerencia Administración y Finanzas": ["AF103", "AF110"],
                      "Gerencia General": ["GG101"], "Gerencia Fusión": ["FU001"]}

AREAS = {"Mantenimiento": ["Mantención Camiones", "Mantención Palas", "Mantención Molinos", "Mantención Chancado",
                           "Mantención Eléctrica", "Mantención Bombas", "Taller Neumáticos", "Confiabilidad",
                           "Mantención Correas", "Mantención Hornos", "Lubricación", "Instrumentación"],
         "Operaciones":   ["Operación Chancado", "Operación Molienda", "Operación Flotación", "Carguío",
                           "Transporte", "Perforación", "Tronadura", "Operación Hornos", "Operación Celdas",
                           "Pilas de Lixiviación", "Extracción por Solventes", "Electroobtención"],
         "Administracion Linea": ["Staff Gerencia", "Planificación", "Control de Gestión Área",
                                  "Ingeniería de Procesos", "Superintendencia", "Programación"],
         "Administracion Superior": ["Dirección", "Asesoría", "Gerencia"],
         "Servicios":     ["Servicios Generales", "Laboratorio", "Campamento", "Transporte Personal",
                           "Aseo Industrial", "Topografía", "Atención Médica", "Capacitación"],
         "Suministros":   ["Suministro de Agua", "Planta Desaladora", "Bodega Central", "Energía"],
         "Ingenieria":    ["Ingeniería de Proyectos", "Estudios"]}

CLASES_MAT = ["Repuestos mecánicos", "Repuestos eléctricos", "Neumáticos", "Lubricantes", "Aceros de desgaste",
              "Bolas de molienda", "Reactivos de flotación", "Ácido sulfúrico", "Explosivos", "Elementos de protección",
              "Herramientas", "Materiales de oficina", "Correas transportadoras", "Revestimientos", "Filtros",
              "Insumos de laboratorio", "Materiales eléctricos", "Combustibles", "Medicamentos", "Insumos de aseo"]
CLASES_SERV = ["Servicio de mantención", "Arriendo de equipos", "Servicio de transporte", "Servicio de alimentación",
               "Asesorías técnicas", "Servicio de aseo", "Servicio de laboratorio", "Servicio de seguridad",
               "Servicios informáticos", "Capacitación externa", "Servicio de ingeniería", "Servicios médicos",
               "Servicio de topografía", "Movimiento de tierra", "Servicio de izaje", "Servicio de vigilancia",
               "Mantención de caminos", "Servicio de muestreo", "Servicio de bombeo", "Otros servicios"]

PERFILES = {  # sesgo medio (real/plan − 1), dispersión mensual, persistencia del sesgo entre años
    "ahorrador":     (-0.12, 0.10, 0.75), "neutral": (0.00, 0.08, 0.6),
    "sobregastador": ( 0.13, 0.10, 0.80), "volatil": (0.00, 0.30, 0.4),
}
P_PERFIL = [0.33, 0.27, 0.27, 0.13]


def categoria(v):
    for lim, nom in TRAMOS:
        if v < lim:
            return nom
    return TRAMOS[-1][1]


def derivadas(df):
    real, plan = df["Real"], df["Plan"]
    df["Variación Nominal"] = (real.fillna(0) - plan.fillna(0)).round(2)
    df["Var. Porcentual"] = real.fillna(0) / plan.where(plan != 0)
    df["Tiene ppto?"] = np.where(plan.notna() & (plan != 0), "Si", "No")
    df["Tipo de Variación"] = np.where(df["Variación Nominal"] > 0, "Sobre gasto", "Ahorro")
    df["Var. Abs.Nom."] = df["Variación Nominal"].abs()
    lim = [-np.inf] + [l for l, _ in TRAMOS]
    df["Categoria"] = pd.cut(df["Var. Abs.Nom."], bins=lim, labels=[n for _, n in TRAMOS], right=False).astype(str)
    return df


def clases():
    filas = [(910100 + 10 * i, n, "Materiales") for i, n in enumerate(CLASES_MAT)]
    filas += [(920100 + 10 * i, n, "Servicios de Terceros") for i, n in enumerate(CLASES_SERV)]
    return pd.DataFrame(filas, columns=["codigo", "nombre", "elemento"])


def centros(rng):
    filas = []
    for ger, (pref, n, escala, tipos) in GERENCIAS.items():
        reservados = list(CODIGOS_RESERVADOS.get(ger, []))
        usados = set(reservados)
        for i in range(n):
            if reservados:
                cod = reservados.pop(0)
            else:
                while True:
                    cod = f"{pref}{rng.integers(100, 999)}"
                    if cod not in usados:
                        break
            usados.add(cod)
            tipo = rng.choice(list(tipos), p=list(tipos.values()))
            nombre = f"{rng.choice(AREAS[tipo])} {pref}-{i + 1:02d}"
            filas.append(dict(ceco=cod, nombre=nombre, gerencia=ger, tipo=tipo,
                              escala=escala * rng.lognormal(0, 0.7),
                              perfil=rng.choice(list(PERFILES), p=P_PERFIL)))
    c = pd.DataFrame(filas)
    # Ciclo de vida: algunos centros se cierran o se bloquean y otros nacen después de 2019
    n = len(c)
    c["inicio"] = 201901
    c["fin"] = 999999
    idx = rng.permutation(n)
    for k in idx[: int(n * 0.07)]:                  # centros que mueren (dejan de tener gasto)
        a = rng.integers(2020, 2025); c.loc[k, "fin"] = a * 100 + rng.integers(1, 13)
    for k in idx[int(n * 0.07): int(n * 0.14)]:     # centros nuevos
        a = rng.integers(2020, 2025); c.loc[k, "inicio"] = a * 100 + rng.integers(1, 13)
    for k in idx[int(n * 0.14): int(n * 0.17)]:     # centros bloqueados (se excluyen en la limpieza)
        c.loc[k, "tipo"] = "Bloqueado"; c.loc[k, "nombre"] = "BLOQ " + c.loc[k, "nombre"]
    return c


def _reversiones(df, rng, n=6):
    """Errores contables que se corrigen al mes siguiente: en algunos centros, un mes queda
    con un cargo grande (+X) y el siguiente con su reversión (−X). La limpieza los detecta
    y anula."""
    ym = df["Año natural"] * 100 + df["Mes natural"].map({m: i + 1 for i, m in enumerate(MESES)})
    activos = df.loc[(ym >= 202001) & (ym <= 202510), "Centro de coste"].unique()
    for ceco in rng.choice(activos, size=min(n, len(activos)), replace=False):
        meses = sorted(ym[(df["Centro de coste"] == ceco) & (ym >= 202001) & (ym <= 202510)].unique())
        if len(meses) < 3:
            continue
        i = int(rng.integers(0, len(meses) - 1))
        m1, m2 = meses[i], meses[i] + 1 if meses[i] % 100 < 12 else meses[i] + 89
        sel1, sel2 = (df["Centro de coste"] == ceco) & (ym == m1), (df["Centro de coste"] == ceco) & (ym == m2)
        if not sel1.any() or not sel2.any():
            continue
        x = float(df.loc[sel1, "Real"].sum()) * rng.uniform(2, 4) + 50_000
        df.loc[sel1 | sel2, "Real"] = 0.0
        df.loc[df.index[sel1][0], "Real"] = round(x, 2)
        df.loc[df.index[sel2][0], "Real"] = round(-x * (1 + rng.uniform(-0.01, 0.01)), 2)
    return df


def generar(semilla=7, anio_corte=2026, mes_corte=8):
    rng = np.random.default_rng(semilla)
    cl, ce = clases(), centros(rng)
    anios = list(range(2019, anio_corte + 1))
    estacional = 1 + 0.06 * np.sin(np.arange(12) / 12 * 2 * np.pi) + np.r_[[-0.05], np.zeros(10), [0.12]]
    filas = []
    for c in ce.itertuples():
        media, disp, pers = PERFILES[c.perfil]
        k = int(rng.integers(4, 11))
        mat = cl[cl.elemento == "Materiales"].sample(k // 2 + 1, random_state=int(rng.integers(1e9)))
        srv = cl[cl.elemento != "Materiales"].sample(k - k // 2, random_state=int(rng.integers(1e9)))
        lineas = pd.concat([mat, srv])
        pesos = rng.dirichlet(np.ones(len(lineas)) * 0.8)
        sesgo_anio = media + rng.normal(0, 0.06)
        for anio in anios:
            # el sesgo anual persiste (eso es lo que el modelo aprende) con algo de deriva
            sesgo_anio = pers * sesgo_anio + (1 - pers) * media + rng.normal(0, 0.05)
            crec = (1.03 ** (anio - 2019)) * rng.lognormal(0, 0.08)
            for (codigo, nombre, elemento), w in zip(lineas[["codigo", "nombre", "elemento"]].values, pesos):
                sin_plan = rng.random() < 0.06
                plan_anual = c.escala * w * crec
                dev = rng.normal(0, disp)
                for m in range(1, 13):
                    ym = anio * 100 + m
                    if ym < c.inicio or ym > c.fin:
                        continue
                    if anio == anio_corte and m > mes_corte and sin_plan:
                        continue
                    plan = np.nan if sin_plan else plan_anual / 12 * estacional[m - 1] * rng.lognormal(0, 0.06)
                    dev = 0.55 * dev + rng.normal(0, disp)              # desviación mensual autocorrelacionada
                    base = plan if not sin_plan else plan_anual / 12 * 0.15
                    real = base * (1 + sesgo_anio + dev)
                    if rng.random() < 0.004:                           # cargo y reversión al mes siguiente
                        real += rng.choice([1, -1]) * base * rng.uniform(3, 6)
                    real = max(real, 0) if rng.random() > 0.01 else -abs(real) * 0.2
                    if anio == anio_corte and m > mes_corte:
                        real = np.nan
                    filas.append((0, anio, MESES[m - 1], c.gerencia, c.ceco, c.nombre, c.tipo, elemento,
                                  int(codigo), nombre, None if np.isnan(real) else round(real, 2),
                                  None if np.isnan(plan) else round(plan, 2)))
    df = pd.DataFrame(filas, columns=COLUMNAS[:12])
    df = _reversiones(df, rng)
    for col in COLUMNAS[12:]:
        df[col] = None
    df = derivadas(df)[COLUMNAS]
    return df, ce, cl


def homologacion(ce, cl, ruta):
    with pd.ExcelWriter(ruta) as w:
        pd.DataFrame({"Nro Ceco": ce.ceco, "División": "Minera Ejemplo", "Gerencia": ce.gerencia,
                      "Nivel 2": ce.gerencia, "Ceco": ce.nombre, "Diminutivo": ce.nombre.str[:20]}
                     ).to_excel(w, "CECO", index=False)
        pd.DataFrame({"Tipo": "Primario", "Elemento": cl.elemento, "Sub elemento": cl.nombre,
                      "Nombre Clase de Costo": cl.nombre, "Clase de Costo": cl.codigo}
                     ).to_excel(w, "CLACO", index=False)
        pd.DataFrame({"Ceco": ce.ceco, "Tipo Ceco": ce.tipo}).to_excel(w, "Grupo Ceco", index=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--semilla", type=int, default=7)
    ap.add_argument("--anio-corte", type=int, default=2026)
    ap.add_argument("--mes-corte", type=int, default=8)
    a = ap.parse_args()
    df, ce, cl = generar(a.semilla, a.anio_corte, a.mes_corte)
    hist, nuevo = df[df["Año natural"] < a.anio_corte], df[df["Año natural"] == a.anio_corte]
    hist.to_csv(os.path.join(AQUI, "historico_raw.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    nuevo.to_csv(os.path.join(AQUI, "extraccion_2026.csv"), index=False, encoding="utf-8-sig", lineterminator="\n")
    homologacion(ce, cl, os.path.join(AQUI, "homologacion_ejemplo.xlsx"))
    print(f"historico_raw.csv: {len(hist):,} filas · extraccion_{a.anio_corte}.csv: {len(nuevo):,} filas · "
          f"{ce.ceco.nunique()} centros · {len(cl)} clases de costo")
