"""
Limpieza y unificación de la base de gasto primario (plan vs. real).
Versión en módulo del notebook de limpieza, sin widgets ni gráficos.

Entrada : histórico 2019–2025 (raw) + base nueva del extractor (2026 en adelante).
          De la base nueva se usa el Real hasta el mes de corte y el Plan completo (meses futuros
          quedan solo con Plan). Revisores y reversiones miran solo hasta el corte.
Salida  : DataFrame limpio con las mismas 18 columnas del raw y un reporte de lo que se hizo.

Las decisiones manuales (homologación de códigos, exclusiones fijas, stand-by y umbrales) se leen de
reglas_limpieza.xlsx, así que se pueden cambiar sin recompilar el ejecutable.
"""
import os

import numpy as np
import pandas as pd

COLUMNAS = ["Versión", "Año natural", "Mes natural", "Gerencia", "Centro de coste",
            "Nombre de centro de costo", "Tipo CeCo", "Elemento", "Clase de coste",
            "Nombre ClaCo", "Real", "Plan", "Variación Nominal", "Var. Porcentual",
            "Tiene ppto?", "Tipo de Variación", "Var. Abs.Nom.", "Categoria"]

MESES_NUM = {"Enero": 1, "Febrero": 2, "Marzo": 3, "Abril": 4, "Mayo": 5, "Junio": 6,
             "Julio": 7, "Agosto": 8, "Septiembre": 9, "Setiembre": 9, "Octubre": 10,
             "Noviembre": 11, "Diciembre": 12}
MESES_CORTO = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]

PARAMETROS_DEFECTO = {
    "umbral_monto_actividad": 50,       # revisor muertos: |Real| o |Plan| > esto cuenta como actividad
    "meses_muerto": 10,                 # revisor muertos: meses sin actividad hasta el corte
    "meses_real_apagado": 19,           # revisor real: meses sin Real hasta el corte
    "reversion_monto": 10_000,          # monto mínimo (USD) para considerar reversión
    "reversion_tol_ronda1": 0.015,
    "reversion_tol_ronda2": 0.04,
    "reversion_tol_3m": 0.05,
}

TRAMOS_DEFECTO = [(100, "Muy bajo"), (500, "Bajo"), (1_000, "Medio"), (6_000, "Medio alto"),
                  (20_000, "Alto"), (1_000_000, "Muy alto"), (float("inf"), "Super Alto")]


def _ym_txt(ym):
    return f"{MESES_CORTO[ym % 100 - 1]} {ym // 100}"


def _dif_meses(a, b):
    return (b // 100 - a // 100) * 12 + (b % 100 - a % 100)


# ============================================================
# Reglas (reglas_limpieza.xlsx)
# ============================================================
def cargar_reglas(ruta):
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No se encontró el archivo de reglas de limpieza: {ruta}")
    x = pd.ExcelFile(ruta)

    mapeo_codigos = {}
    if "Homologacion codigos" in x.sheet_names:
        hom = (pd.read_excel(x, "Homologacion codigos", dtype=str, header=1)
                 .dropna(subset=["Codigo origen", "Codigo destino"]))
        mapeo_codigos = {r["Codigo origen"].strip(): (r["Codigo destino"].strip(), str(r["Nombre destino"]).strip())
                         for _, r in hom.iterrows()}

    exc = pd.read_excel(x, "Excluir", dtype=str, header=1).dropna(subset=["Centro"])
    excluir = sorted(set(exc["Centro"].str.strip()))

    sb = pd.read_excel(x, "Stand-by", dtype=str, header=1).dropna(subset=["Centro"])
    standby = {}
    for _, r in sb.iterrows():
        protege = str(r.get("Protege de", "ambos") or "ambos").strip().lower()
        if protege not in ("muertos", "real", "ambos"):
            protege = "ambos"
        standby[r["Centro"].strip()] = protege

    params = dict(PARAMETROS_DEFECTO)
    par = pd.read_excel(x, "Parametros", header=1).dropna(subset=["Parametro"])
    for _, r in par.iterrows():
        k = str(r["Parametro"]).strip()
        if k in params and pd.notna(r["Valor"]):
            params[k] = float(r["Valor"])
    for k in ("meses_muerto", "meses_real_apagado"):
        params[k] = int(params[k])

    return {"mapeo_codigos": mapeo_codigos, "excluir": excluir, "standby": standby, "params": params}


def _protegido(centro, revisor, standby):
    p = standby.get(centro)
    return p is not None and (p == "ambos" or p == revisor)


# ============================================================
# Columnas derivadas (mismas reglas que el raw y el extractor)
# ============================================================
def recalcular_derivadas(d, tramos=TRAMOS_DEFECTO):
    d = d.copy()
    d["Real"] = pd.to_numeric(d["Real"], errors="coerce")
    d["Plan"] = pd.to_numeric(d["Plan"], errors="coerce")
    real, plan = d["Real"], d["Plan"]
    d["Variación Nominal"] = (real.fillna(0) - plan.fillna(0)).round(2)
    d["Var. Porcentual"]   = real.fillna(0) / plan.where(plan != 0)
    d["Tiene ppto?"]       = np.where(plan.notna() & (plan != 0), "Si", "No")
    d["Tipo de Variación"] = np.where(d["Variación Nominal"] > 0, "Sobre gasto", "Ahorro")
    d["Var. Abs.Nom."]     = d["Variación Nominal"].abs()
    limites = [-np.inf] + [float(l) for l, _ in tramos]
    nombres = [n for _, n in tramos]
    d["Categoria"] = pd.cut(d["Var. Abs.Nom."], bins=limites, labels=nombres, right=False).astype(str)
    return d


# ============================================================
# Pasos de limpieza
# ============================================================
def _agregar_ym(df):
    m = df["Mes natural"].astype(str).str.strip().str.capitalize().map(MESES_NUM)
    anio = pd.to_numeric(df["Año natural"], errors="coerce")
    return (anio * 100 + m)          # NaN si falta año o mes


def _apilar(df_hist, df_nuevo, anio_inicio, ym_corte, rep, log):
    hist = df_hist[pd.to_numeric(df_hist["Año natural"], errors="coerce") < anio_inicio]
    nuevo = df_nuevo.copy()
    nuevo["Real"] = pd.to_numeric(nuevo["Real"], errors="coerce")
    nuevo["Plan"] = pd.to_numeric(nuevo["Plan"], errors="coerce")
    ym = _agregar_ym(nuevo)
    nuevo = nuevo[ym >= anio_inicio * 100 + 1]
    ym = ym[nuevo.index]
    # Después del corte: solo Plan (el Real se vacía y se descartan filas sin Plan)
    futuro = ym > ym_corte
    nuevo.loc[futuro, "Real"] = np.nan
    nuevo = nuevo[~(futuro & nuevo["Plan"].isna())]
    df = pd.concat([hist, nuevo], ignore_index=True).drop_duplicates()
    df["Real"] = pd.to_numeric(df["Real"], errors="coerce")
    df["Plan"] = pd.to_numeric(df["Plan"], errors="coerce")
    ym_todo = _agregar_ym(df)
    plan_hasta = int(ym_todo[df["Plan"].notna()].max())
    rep["filas_apiladas"] = len(df)
    rep["plan_hasta"] = _ym_txt(plan_hasta)
    rep["filas_solo_plan"] = int((ym_todo > ym_corte).sum())
    log(f"   · Apilado: {len(hist):,} filas históricas + {len(nuevo):,} nuevas → {len(df):,} "
        f"(Real hasta {_ym_txt(ym_corte)} · Plan hasta {_ym_txt(plan_hasta)})")
    return df


def _homologar_codigos(df, mapeo, rep, log):
    """Centros que cambiaron de código: el código antiguo se renombra al nuevo, para que la
    historia quede en un solo centro (mapeo en la hoja 'Homologacion codigos' de las reglas)."""
    renombradas = 0
    for origen, (destino, nombre) in mapeo.items():
        m = df["Centro de coste"] == origen
        if m.any():
            df.loc[m, "Centro de coste"] = destino
            df.loc[m, "Nombre de centro de costo"] = nombre
            renombradas += int(m.sum())
    rep["homologacion"] = {"filas_renombradas": renombradas, "codigos": len(mapeo)}
    log(f"   · Homologación de códigos: {renombradas:,} filas renombradas ({len(mapeo)} códigos)")
    return df


def _excluir_fijos(df, excluir, rep, log):
    """Celda 8: centros con BLOQ en el nombre (no MACROBLOQUE) + lista fija del Excel."""
    nom = df["Nombre de centro de costo"].astype(str).str.upper()
    bloq = set(df.loc[nom.str.contains("BLOQ", na=False) & ~nom.str.contains("MACROBLOQUE", na=False),
                      "Centro de coste"].unique())
    fijos = set(excluir) & set(df["Centro de coste"].unique())
    quitar = bloq | fijos
    df = df[~df["Centro de coste"].isin(quitar)].copy()
    rep["excluidos_bloq"] = sorted(bloq)
    rep["excluidos_lista"] = sorted(fijos)
    log(f"   · Excluidos: {len(bloq)} BLOQ + {len(fijos)} de la lista fija")
    return df


def _matrices(df, ym_ini, ym_corte):
    """Matrices centro × mes (Real y Plan) desde ym_ini hasta el corte.
    Los meses posteriores al corte (solo Plan) no entran: un centro que solo tiene Plan futuro
    es nuevo, no muerto, así que los revisores no lo evalúan."""
    ym = _agregar_ym(df)
    base = df.assign(_ym=ym).dropna(subset=["_ym"])
    base["_ym"] = base["_ym"].astype(int)
    base = base[base["_ym"] <= ym_corte]
    meses = [a * 100 + m for a in range(ym_ini // 100, ym_corte // 100 + 1) for m in range(1, 13)]
    meses = [x for x in meses if ym_ini <= x <= ym_corte]
    real = base.groupby(["Centro de coste", "_ym"])["Real"].sum(min_count=1).unstack().reindex(columns=meses)
    plan = base.groupby(["Centro de coste", "_ym"])["Plan"].sum(min_count=1).unstack().reindex(columns=meses)
    plan = plan.reindex(real.index)
    return real, plan, meses


def _ultimo(mask_df):
    """Último mes True por fila (o None)."""
    cols = np.array(mask_df.columns)
    out = {}
    arr = mask_df.values
    for i, c in enumerate(mask_df.index):
        idx = np.flatnonzero(arr[i])
        out[c] = int(cols[idx[-1]]) if len(idx) else None
    return out


def _revisor_muertos(df, ym_ini, ym_corte, params, standby, rep, log):
    """Celdas 13–14: sin actividad (|Real| o |Plan| > umbral) hace ≥ N meses al corte."""
    real, plan, _ = _matrices(df, ym_ini, ym_corte)
    u = params["umbral_monto_actividad"]
    activo = (real.abs() > u) | (plan.abs() > u)
    ult = _ultimo(activo)
    det, salvados = [], []
    for c, y in ult.items():
        dist = _dif_meses(y, ym_corte) if y else 999
        if dist >= params["meses_muerto"]:
            info = {"centro": c, "ultima_actividad": _ym_txt(y) if y else "nunca", "meses": dist}
            (salvados if _protegido(c, "muertos", standby) else det).append(info)
    quitar = {d["centro"] for d in det}
    df = df[~df["Centro de coste"].isin(quitar)].copy()
    rep["muertos"] = det
    rep["muertos_standby"] = salvados
    log(f"   · Revisor muertos (≥{params['meses_muerto']} m): {len(det)} eliminados · {len(salvados)} en stand-by")
    return df


def _revisor_real(df, ym_ini, ym_corte, params, standby, rep, log):
    """Celdas 15–16: Real (≠ 0) apagado hace ≥ N meses al corte."""
    real, _, _ = _matrices(df, ym_ini, ym_corte)
    ult = _ultimo(real.notna() & (real != 0))
    det, salvados = [], []
    for c, y in ult.items():
        dist = _dif_meses(y, ym_corte) if y else 999
        if dist >= params["meses_real_apagado"]:
            info = {"centro": c, "ultimo_real": _ym_txt(y) if y else "nunca", "meses": dist}
            (salvados if _protegido(c, "real", standby) else det).append(info)
    quitar = {d["centro"] for d in det}
    df = df[~df["Centro de coste"].isin(quitar)].copy()
    rep["real_apagado"] = det
    rep["real_standby"] = salvados
    log(f"   · Revisor Real (≥{params['meses_real_apagado']} m): {len(det)} eliminados · {len(salvados)} en stand-by")
    return df


def _anular(df, celdas):
    """Pone Real = NaN en las filas de los (centro, ym) indicados."""
    if not celdas:
        return df, 0
    ym = _agregar_ym(df)
    clave = pd.MultiIndex.from_arrays([df["Centro de coste"], ym])
    m = clave.isin(list(celdas))
    df.loc[m, "Real"] = np.nan
    return df, int(m.sum())


def _sin_meses_compartidos(candidatos, meses_de):
    """Un mes de un centro solo puede pertenecer a UNA reversión.
    Si dos candidatas comparten un mes (ej. Abr/May y May/Jun), se queda la de menor residuo
    |suma| / |cargo| (la que mejor se anula) y la otra se descarta. Así no se borra Real
    legítimo en series que oscilan (+X, -X, +X), donde anular los 3 meses perdería X."""
    usados, elegidos, descartados = set(), [], []
    for p in sorted(candidatos, key=lambda p: (p["residuo"], p["centro"], meses_de(p)[0])):
        celdas = {(p["centro"], ym) for ym in meses_de(p)}
        if celdas & usados:
            descartados.append(p)
            continue
        usados |= celdas
        elegidos.append(p)
    key = lambda p: (p["centro"], meses_de(p)[0])
    return sorted(elegidos, key=key), sorted(descartados, key=key)


def _reversiones_2m(df, ym_ini, ym_corte, monto, tol):
    """Celdas 22/24: pares consecutivos con Real[t] + Real[t+1] ≈ 0."""
    real, _, meses = _matrices(df, ym_ini, ym_corte)
    R = real.values
    v1, v2 = R[:, :-1], R[:, 1:]
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = (~np.isnan(v1) & ~np.isnan(v2) & (np.abs(v1) >= monto)
              & (np.abs(v1 + v2) / np.abs(v1) < tol))
    candidatos = []
    for i, j in zip(*np.nonzero(ok)):
        a, b = float(v1[i, j]), float(v2[i, j])
        candidatos.append({"centro": real.index[i], "mes1": meses[j], "mes2": meses[j + 1],
                           "val1": a, "val2": b, "residuo": abs(a + b) / abs(a)})
    return _sin_meses_compartidos(candidatos, lambda p: (p["mes1"], p["mes2"]))


def _reversiones_3m(df, ym_ini, ym_corte, monto, tol):
    """Celda 26: patrones +X,+X,-2X (A) y +2X,-X,-X (B) en 3 meses."""
    real, _, meses = _matrices(df, ym_ini, ym_corte)
    R = real.values
    v1, v2, v3 = R[:, :-2], R[:, 1:-1], R[:, 2:]
    s = v1 + v2 + v3
    s1, s2, s3 = np.sign(v1), np.sign(v2), np.sign(v3)
    grandes = (np.abs(v1) > 1) & (np.abs(v2) > 1) & (np.abs(v3) > 1)
    nn = ~np.isnan(v1) & ~np.isnan(v2) & ~np.isnan(v3)
    with np.errstate(invalid="ignore", divide="ignore"):
        es_a = nn & grandes & (s1 == s2) & (s3 == -s1) & (np.abs(v1 + v2) >= monto) \
            & (np.abs(s) / np.abs(v1 + v2) < tol)
        es_b = nn & grandes & (s2 == s3) & (s1 == -s2) & (np.abs(v1) >= monto) \
            & (np.abs(s) / np.abs(v1) < tol)
    candidatos = []
    for i, j in zip(*np.nonzero(es_a | es_b)):
        a = bool(es_a[i, j])
        grande = abs(v1[i, j] + v2[i, j]) if a else abs(v1[i, j])
        candidatos.append({"centro": real.index[i], "patron": "A (2+1)" if a else "B (1+2)",
                           "meses": [meses[j], meses[j + 1], meses[j + 2]],
                           "vals": [float(v1[i, j]), float(v2[i, j]), float(v3[i, j])],
                           "residuo": float(abs(s[i, j]) / grande)})
    return _sin_meses_compartidos(candidatos, lambda p: p["meses"])


def _anular_reversiones(df, ym_ini, ym_corte, params, rep, log):
    """Celdas 22–27: ronda 1 (2 meses), ronda 2 (2 meses) y 3 meses, en ese orden."""
    monto = params["reversion_monto"]
    rep["reversiones"] = {}
    for nombre, tol in (("ronda1", params["reversion_tol_ronda1"]),
                        ("ronda2", params["reversion_tol_ronda2"])):
        pares, desc = _reversiones_2m(df, ym_ini, ym_corte, monto, tol)
        celdas = {(p["centro"], ym) for p in pares for ym in (p["mes1"], p["mes2"])}
        monto_abs = sum(abs(p["val1"]) for p in pares)
        df, filas = _anular(df, celdas)
        rep["reversiones"][nombre] = {"tolerancia": tol, "pares": pares, "descartados": desc,
                                      "filas": filas, "monto_abs": monto_abs}
        log(f"   · Reversiones {nombre} (tol {tol:.1%}): {len(pares)} pares · {filas} filas · "
            f"{monto_abs:,.0f} USD anulados" + (f" · {len(desc)} descartados por mes compartido" if desc else ""))
    tol = params["reversion_tol_3m"]
    pats, desc = _reversiones_3m(df, ym_ini, ym_corte, monto, tol)
    celdas = {(p["centro"], ym) for p in pats for ym in p["meses"]}
    df, filas = _anular(df, celdas)
    rep["reversiones"]["3m"] = {"tolerancia": tol, "patrones": pats, "descartados": desc,
                                "meses_unicos": len(celdas), "filas": filas}
    log(f"   · Reversiones 3 meses (tol {tol:.1%}): {len(pats)} patrones · {len(celdas)} meses · {filas} filas"
        + (f" · {len(desc)} descartados por mes compartido" if desc else ""))
    return df


# ============================================================
# Pipeline completo
# ============================================================
def limpiar(df_hist, df_nuevo, reglas, anio_corte, mes_corte, anio_inicio_base,
            log=print, tramos=TRAMOS_DEFECTO):
    """Devuelve (df_limpio, reporte)."""
    params, standby = reglas["params"], reglas["standby"]
    ym_corte = int(anio_corte) * 100 + int(mes_corte)
    rep = {"corte": _ym_txt(ym_corte), "parametros": params, "standby": standby}

    df = _apilar(df_hist, df_nuevo, int(anio_inicio_base), ym_corte, rep, log)
    ym_ini = int(_agregar_ym(df).min())
    df = _homologar_codigos(df, reglas["mapeo_codigos"], rep, log)
    rep["nombres"] = (df.dropna(subset=["Nombre de centro de costo"])
                        .groupby("Centro de coste")["Nombre de centro de costo"]
                        .agg(lambda s: s.mode().iloc[0]).to_dict())
    df = _excluir_fijos(df, reglas["excluir"], rep, log)
    df = _revisor_muertos(df, ym_ini, ym_corte, params, standby, rep, log)
    df = _revisor_real(df, ym_ini, ym_corte, params, standby, rep, log)
    df = _anular_reversiones(df, ym_ini, ym_corte, params, rep, log)
    df = recalcular_derivadas(df, tramos)
    df = df.reindex(columns=COLUMNAS)
    # Orden cronológico (año y mes). Estable: dentro de cada mes se mantiene el orden original.
    orden = _agregar_ym(df)
    df = df.loc[orden.sort_values(kind="stable").index].reset_index(drop=True)

    ym_fin = _agregar_ym(df)
    rep["filas_solo_plan"] = int((ym_fin > ym_corte).sum())
    if df["Plan"].notna().any():
        rep["plan_hasta"] = _ym_txt(int(ym_fin[df["Plan"].notna()].max()))
    sin_nombre = sorted(df.loc[df["Nombre de centro de costo"].isna(), "Centro de coste"].unique())
    rep["centros_sin_nombre"] = sin_nombre
    rep["filas_finales"] = len(df)
    rep["centros_finales"] = sorted(df["Centro de coste"].unique())
    rep["filas_por_anio"] = {int(k): int(v) for k, v in df["Año natural"].value_counts().sort_index().items()}
    log(f"   ✓ Limpia: {len(df):,} filas · {len(rep['centros_finales'])} centros")
    return df, rep
