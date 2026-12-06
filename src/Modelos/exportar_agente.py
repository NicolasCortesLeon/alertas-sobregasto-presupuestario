"""
Tablas resumen para un agente de IA (Copilot, GPT con archivos, agente con Python…).

Los mismos datos y criterios del dashboard, ya calculados, para que el agente no tenga que
agregar las 245.000 filas de la base limpia ni adivinar las definiciones.

Lee, en la carpeta del proyecto:
    DatosCSV/datos_limpios.csv
    json modelos/data_cluster.json, data_prod.json, data_staff.json,
                 backtest_prod.json, backtest_staff.json
y escribe en <proyecto>/Agente:
    resumen_ceco.csv       una fila por CeCo: YTD, año anterior, tendencia, cierre, patrón, alerta
    gerencia_resumen.csv   una fila por gerencia: lo mismo agregado + rendimiento del modelo
    ceco_clase_ytd.csv     CeCo × clase de coste: en qué se explica la desviación del año
    ceco_mes.csv           CeCo × mes: Real, Plan, desviación y desviación acumulada del año
    LEEME_agente.md        diccionario: corte, unidades, signos y significado de cada columna

Los archivos se reemplazan todos juntos (nunca quedan mezclados dos cortes).
Se ejecuta solo desde el extractor después del dashboard; también a mano:
    python exportar_agente.py <carpeta del proyecto> [carpeta de destino]
"""
import os
import sys
import json
import unicodedata
from datetime import datetime

import numpy as np
import pandas as pd

# Unidad de Real y Plan en la base limpia (tal como vienen de SAP). Se escribe en el LEEME.
# (Los umbrales de los modelos usan la misma unidad: 15.000 = US$15 mil al mes.)
UNIDAD_MONTOS = 'dólares (USD)'

MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
         'Septiembre', 'Octubre', 'Noviembre', 'Diciembre']
_NUM_MES = {m: i + 1 for i, m in enumerate(MESES)}

# Mismas siglas y nombres que el dashboard (generar_dashboard.py)
GER_SIGLA = {
    'gerencia planta concentradora': 'GPLA', 'gerencia fusion': 'GFUS', 'gerencia mina rajo': 'GRAJ',
    'gerencia mina subterranea': 'GSUB', 'gerencia desarrollo mina': 'GDES', 'gerencia de desarrollo mina': 'GDES',
    'gerencia proyectos': 'GPRY', 'gerencia electrorrefinacion': 'GELE',
    'gerencia mantenimiento y servicios': 'GMAN', 'gerencia servicios y mantenimiento': 'GMAN',
    'gerencia recursos hidricos': 'GHID', 'gerencia de recursos hidricos': 'GHID', 'gerencia operaciones': 'GOPE',
    'gerencia general': 'GGEN', 'gerencia administracion y finanzas': 'GAF', 'gerencia personas': 'GPER',
    'gerencia de personas': 'GPER', 'gerencia salud': 'GSAL',
    'gerencia seguridad': 'GSEG', 'gerencia geologia y planificacion': 'GGEO',
    'gerencia lixiviacion': 'GLIX',
}
GER_NOMBRE = {
    'GPLA': 'Gerencia Planta Concentradora', 'GFUS': 'Gerencia Fusión', 'GRAJ': 'Gerencia Mina Rajo',
    'GSUB': 'Gerencia Mina Subterránea', 'GDES': 'Gerencia Desarrollo Mina', 'GPRY': 'Gerencia Proyectos',
    'GELE': 'Gerencia Electrorrefinación', 'GMAN': 'Gerencia Mantenimiento y Servicios', 'GHID': 'Gerencia Recursos Hídricos',
    'GOPE': 'Gerencia Operaciones', 'GGEN': 'Gerencia General', 'GAF': 'Gerencia Administración y Finanzas',
    'GPER': 'Gerencia Personas', 'GSAL': 'Gerencia Salud',
    'GSEG': 'Gerencia Seguridad', 'GGEO': 'Gerencia Geología y Planificación',
    'GLIX': 'Gerencia Lixiviación',
}
SIN_HOMOLOGAR = 'sin homologar'
VENTANA_BT = 10           # cortes de la ventana móvil del rendimiento (igual que el dashboard)

# Etiquetas del modelo, sin íconos (igual significado que en el dashboard)
ETIQUETAS = {'DISPARO ★': 'disparo', 'crónico estructural 🔴': 'crónico estructural',
             'crónico': 'alerta', 'alerta': 'alerta', 'crónico sin alerta ⚡': 'crónico sin alerta',
             'sin alerta': 'sin alerta'}

ARCHIVOS = ['resumen_ceco.csv', 'gerencia_resumen.csv', 'ceco_clase_ytd.csv', 'ceco_mes.csv',
            'LEEME_agente.md']


def _norm(s):
    s = unicodedata.normalize('NFD', str(s or ''))
    return ''.join(ch for ch in s if unicodedata.category(ch) != 'Mn').lower().strip()


def sigla_ger(nombre):
    return GER_SIGLA.get(_norm(nombre)) or (str(nombre or '—').replace('Gerencia ', '').strip() or '—')


def _json(ruta, defecto):
    if os.path.exists(ruta):
        with open(ruta, encoding='utf-8') as f:
            return json.load(f)
    return defecto


def _div(a, b):
    try:
        return a / b if b else np.nan
    except TypeError:
        return np.nan


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def _tendencia(s_ant, s_act, pat_act):
    if pd.isna(s_ant) or pd.isna(s_act) or pat_act == 'por definir':
        return ''
    d = s_act - s_ant
    return 'empeora (más sobregasto)' if d > 0.05 else 'mejora (menos sobregasto)' if d < -0.05 else 'estable'


def _racha_sobre_plan(serie):
    """Meses seguidos con Real > Plan, contando hacia atrás desde el corte."""
    n = 0
    for r, p in reversed(serie):
        if pd.notna(r) and r > p:
            n += 1
        else:
            break
    return n


def exportar(proyecto, destino=None, log=print):
    destino = destino or os.path.join(proyecto, 'Agente')
    os.makedirs(destino, exist_ok=True)
    dj = os.path.join(proyecto, 'json modelos')
    cluster = _json(os.path.join(dj, 'data_cluster.json'), [])
    prod = _json(os.path.join(dj, 'data_prod.json'), [])
    staff = _json(os.path.join(dj, 'data_staff.json'), [])
    bt = {'PROD': _json(os.path.join(dj, 'backtest_prod.json'), {}),
          'Staff': _json(os.path.join(dj, 'backtest_staff.json'), {})}
    if not cluster:
        raise RuntimeError('No hay data_cluster.json: corre primero los modelos.')

    c0 = cluster[0]
    a_act = int(c0.get('año_act'))
    a_ant = int(c0.get('año_ant') or a_act - 1)
    mes_c = int(c0.get('mes_corte'))
    corte = pd.Timestamp(a_act, mes_c, 1)
    corte_txt = corte.strftime('%Y-%m-%d')
    scoring_activo = mes_c not in (1, 12)

    # ── CeCos: misma unión que el dashboard (clustering + scoring), sin "Sin homologar" ──
    CL = {r['Centro de coste'].strip(): r for r in cluster}
    SC = {}
    for r in prod:
        SC[r['Centro de coste'].strip()] = (r, 'PROD')
    for r in staff:
        SC[r['Centro de coste'].strip()] = (r, 'Staff')
    info = {}
    for cod in sorted(set(CL) | set(SC)):
        r, modelo = SC.get(cod, ({}, 'Sin modelo'))
        cl = CL.get(cod, {})
        ger = r.get('GerenciaNombre') or cl.get('gerencia') or '—'
        if _norm(ger) == SIN_HOMOLOGAR:
            continue
        info[cod] = (r, modelo, cl, sigla_ger(ger))
    validos = set(info)

    # ── Base limpia ───────────────────────────────────────────────────────
    base = pd.read_csv(os.path.join(proyecto, 'DatosCSV', 'datos_limpios.csv'), encoding='utf-8-sig',
                       usecols=['Centro de coste', 'Año natural', 'Mes natural', 'Tipo CeCo', 'Elemento',
                                'Clase de coste', 'Nombre ClaCo', 'Real', 'Plan'], low_memory=False)
    base = base[base['Centro de coste'].isin(validos)].copy()
    base['Mes'] = base['Mes natural'].map(_NUM_MES)
    base = base.dropna(subset=['Mes', 'Año natural', 'Clase de coste'])
    base['Año'] = base['Año natural'].astype(int)
    base['Mes'] = base['Mes'].astype(int)
    base['ym'] = base['Año'] * 100 + base['Mes']
    ym_c = a_act * 100 + mes_c
    base.loc[base['ym'] > ym_c, 'Real'] = np.nan            # después del corte solo hay Plan
    base['Plan'] = base['Plan'].fillna(0.0)
    base['clase_codigo'] = base['Clase de coste'].astype('int64').astype(str)
    tipo = base.groupby('Centro de coste')['Tipo CeCo'].first().to_dict()

    ytd = base[(base['Año'] == a_act) & (base['Mes'] <= mes_c)]
    ytd_ant = base[(base['Año'] == a_ant) & (base['Mes'] <= mes_c)]

    def suma(df, claves):
        g = df.groupby(claves).agg(real=('Real', lambda s: s.sum(min_count=1)), plan=('Plan', 'sum'))
        g['real'] = g['real'].fillna(0.0)
        return g

    s_ytd = suma(ytd, 'Centro de coste')
    s_ant = suma(ytd_ant, 'Centro de coste')
    plan_anual = base[base['Año'] == a_act].groupby('Centro de coste')['Plan'].sum()

    # ── CeCo × mes ────────────────────────────────────────────────────────
    cm = suma(base, ['Centro de coste', 'Año', 'Mes']).reset_index()
    cm.loc[cm['Año'] * 100 + cm['Mes'] > ym_c, 'real'] = np.nan
    cm = cm[(cm['real'].fillna(0) != 0) | (cm['plan'] != 0)].copy()
    cm = cm.sort_values(['Centro de coste', 'Año', 'Mes'])
    cm['desviacion'] = cm['real'] - cm['plan']
    cm.loc[cm['real'].isna(), 'desviacion'] = np.nan
    cm['desviacion_acumulada_anio'] = cm.groupby(['Centro de coste', 'Año'])['desviacion'].cumsum()
    cm.loc[cm['real'].isna(), 'desviacion_acumulada_anio'] = np.nan

    # ── CeCo × clase, año en curso ────────────────────────────────────────
    cc = suma(ytd, ['Centro de coste', 'clase_codigo'])
    cc_ant = suma(ytd_ant, ['Centro de coste', 'clase_codigo'])
    cc = cc.join(cc_ant.add_suffix('_ant'), how='outer').fillna(0.0).reset_index()
    nombres_cl = base.drop_duplicates('clase_codigo').set_index('clase_codigo')[['Nombre ClaCo', 'Elemento']]
    cc['desviacion'] = cc['real'] - cc['plan']
    cc['desviacion_ant'] = cc['real_ant'] - cc['plan_ant']
    cc = cc[(cc[['real', 'plan', 'real_ant', 'plan_ant']] != 0).any(axis=1)].copy()
    desv_ceco = (s_ytd['real'] - s_ytd['plan'])
    cc['pct'] = [_div(d, desv_ceco.get(c, np.nan)) for c, d in zip(cc['Centro de coste'], cc['desviacion'])]

    def clase_principal(grupo, desv_total):
        """Clase que más empuja la desviación en su mismo sentido."""
        if grupo.empty or not desv_total:
            return None
        g = grupo.sort_values('desviacion', ascending=desv_total < 0)
        return g.iloc[0]

    # ── resumen_ceco ──────────────────────────────────────────────────────
    filas = []
    for cod in sorted(validos):
        r, modelo, cl, sig = info[cod]
        R = s_ytd['real'].get(cod, 0.0); P = s_ytd['plan'].get(cod, 0.0)
        Ra = s_ant['real'].get(cod, 0.0); Pa = s_ant['plan'].get(cod, 0.0)
        PA = plan_anual.get(cod, 0.0)
        serie = cm[(cm['Centro de coste'] == cod) & (cm['Año'] * 100 + cm['Mes'] <= ym_c)]
        serie_act = serie[serie['Año'] == a_act]
        ult = serie_act[serie_act['Mes'] == mes_c]
        ult3 = serie_act[serie_act['Mes'] > mes_c - 3]
        s_a, s_c = _num(cl.get(f'sesgo_{a_ant}')), _num(cl.get(f'sesgo_{a_act}'))
        pat_act = cl.get(f'patron_{a_act}') or ''
        etq = ETIQUETAS.get(r.get('etiqueta'), r.get('etiqueta') or ('sin alerta' if r else ''))
        alerta = int(r.get('alerta') or 0)
        cp = clase_principal(cc[cc['Centro de coste'] == cod], R - P)
        proy = R / mes_c * 12 if mes_c else np.nan
        filas.append({
            'corte': corte_txt, 'ceco': cod,
            'nombre_ceco': (r.get('NombreCeCo') or cl.get('nombre') or '').strip(),
            'gerencia_sigla': sig, 'gerencia': GER_NOMBRE.get(sig, sig), 'tipo_ceco': tipo.get(cod, ''),
            'modelo_alerta': modelo,
            'real_ytd': R, 'plan_ytd': P, 'desviacion_ytd': R - P,
            'desviacion_ytd_pct': _div(R - P, P), 'ejecucion_ytd_pct': _div(R, P),
            'real_mensual_promedio_ytd': R / mes_c,
            'real_ytd_anio_anterior': Ra, 'plan_ytd_anio_anterior': Pa, 'desviacion_ytd_anio_anterior': Ra - Pa,
            'cambio_desviacion_vs_anio_anterior': (R - P) - (Ra - Pa),
            'desviacion_ultimo_mes': ult['desviacion'].sum() if len(ult) else 0.0,
            'desviacion_ultimos_3_meses': ult3['desviacion'].sum() if len(ult3) else 0.0,
            'meses_consecutivos_sobre_plan': _racha_sobre_plan(list(zip(serie['real'], serie['plan']))),
            'plan_anual': PA, 'plan_restante_anio': PA - P,
            'proyeccion_cierre_ritmo_actual': proy, 'desviacion_proyectada_cierre': proy - PA,
            'patron_anio_anterior': cl.get(f'patron_{a_ant}') or '',
            'patron_anio_actual': pat_act,
            'sesgo_anio_anterior': s_a, 'sesgo_anio_actual': s_c,
            'volatilidad_anio_actual': _num(cl.get(f'volat_{a_act}')),
            'ceco_bajo_monto': 'Sí' if cl.get('bajo_umbral') else 'No',
            'tendencia_sesgo': _tendencia(s_a, s_c, pat_act),
            'con_alerta': 'Sí' if alerta == 1 else 'No',
            'probabilidad_sobregasto': _num(r.get('prob')), 'umbral_alerta': _num(r.get('THR_ger')),
            'etiqueta_alerta': etq,
            'ratio_ytd_vs_plan': _num(r.get('ratio_ytd')), 'z_anomalia': _num(r.get('z_anom')),
            'anios_sobre_plan_de_4': _num(r.get('n_años_sobregasto')),
            'clase_principal_codigo': cp['clase_codigo'] if cp is not None else '',
            'clase_principal_nombre': nombres_cl['Nombre ClaCo'].get(cp['clase_codigo'], '') if cp is not None else '',
            'clase_principal_desviacion': cp['desviacion'] if cp is not None else np.nan,
            'clase_principal_pct_de_la_desviacion': cp['pct'] if cp is not None else np.nan,
        })
    resumen = pd.DataFrame(filas)
    resumen['anios_sobre_plan_de_4'] = resumen['anios_sobre_plan_de_4'].round().astype('Int64')
    ger_de = dict(zip(resumen['ceco'], resumen['gerencia_sigla']))

    # ── gerencia_resumen ─────────────────────────────────────────────────
    # rendimiento del modelo en los últimos 10 cortes, por gerencia actual del CeCo (como el dashboard)
    perf = {}
    for b in bt.values():
        cs = sorted(b.get('cortes', []), key=lambda c: (c['a'], c['m']))[-VENTANA_BT:]
        gers = b.get('gerencias', [])
        for c in cs:
            for cod, gi, y, a in c.get('det', []):
                g_hist = gers[gi] if gi < len(gers) else ''
                if cod not in ger_de and _norm(g_hist) == SIN_HOMOLOGAR:
                    continue
                sig = ger_de.get(cod) or sigla_ger(g_hist)
                p = perf.setdefault(sig, [0, 0, 0])       # aciertos, alertas, sobregastos
                p[0] += int(y and a); p[1] += int(a); p[2] += int(y)
    gfil = []
    for sig, g in resumen.groupby('gerencia_sigla'):
        cg = cc[cc['Centro de coste'].isin(g['ceco'])]
        porc = cg.groupby('clase_codigo')['desviacion'].sum()
        R, P = g['real_ytd'].sum(), g['plan_ytd'].sum()
        Ra, Pa = g['real_ytd_anio_anterior'].sum(), g['plan_ytd_anio_anterior'].sum()
        dcl = None
        if len(porc) and (R - P):
            dcl = porc.sort_values(ascending=(R - P) < 0).index[0]
        tp, al, po = perf.get(sig, [0, 0, 0])
        gfil.append({
            'corte': corte_txt, 'gerencia_sigla': sig, 'gerencia': GER_NOMBRE.get(sig, sig),
            'cecos': len(g), 'cecos_con_alerta': int((g['con_alerta'] == 'Sí').sum()),
            'cecos_sobre_plan_ytd': int((g['desviacion_ytd'] > 0).sum()),
            'real_ytd': R, 'plan_ytd': P, 'desviacion_ytd': R - P,
            'desviacion_ytd_pct': _div(R - P, P), 'ejecucion_ytd_pct': _div(R, P),
            'sobregasto_bruto_ytd': g.loc[g['desviacion_ytd'] > 0, 'desviacion_ytd'].sum(),
            'ahorro_bruto_ytd': g.loc[g['desviacion_ytd'] < 0, 'desviacion_ytd'].sum(),
            'desviacion_ytd_anio_anterior': Ra - Pa, 'cambio_desviacion_vs_anio_anterior': (R - P) - (Ra - Pa),
            'plan_anual': g['plan_anual'].sum(),
            'clase_principal_codigo': dcl or '',
            'clase_principal_nombre': nombres_cl['Nombre ClaCo'].get(dcl, '') if dcl else '',
            'clase_principal_desviacion': porc.get(dcl, np.nan) if dcl else np.nan,
            'alertas_ultimos_10_cortes': al, 'aciertos_ultimos_10_cortes': tp,
            'sobregastos_ultimos_10_cortes': po,
            'precision_modelo_ultimos_10_cortes': _div(tp, al), 'recall_modelo_ultimos_10_cortes': _div(tp, po),
        })
    gerencia = pd.DataFrame(gfil).sort_values('desviacion_ytd', ascending=False)

    # ── ceco_clase_ytd y ceco_mes en formato final ───────────────────────
    cc_out = pd.DataFrame({
        'corte': corte_txt, 'ceco': cc['Centro de coste'], 'gerencia_sigla': cc['Centro de coste'].map(ger_de),
        'elemento': cc['clase_codigo'].map(nombres_cl['Elemento']),
        'clase_codigo': cc['clase_codigo'], 'clase_nombre': cc['clase_codigo'].map(nombres_cl['Nombre ClaCo']),
        'real_ytd': cc['real'], 'plan_ytd': cc['plan'], 'desviacion_ytd': cc['desviacion'],
        'pct_de_la_desviacion_del_ceco': cc['pct'],
        'real_ytd_anio_anterior': cc['real_ant'], 'plan_ytd_anio_anterior': cc['plan_ant'],
        'desviacion_ytd_anio_anterior': cc['desviacion_ant'],
        'plan_negativo': np.where(cc['plan'] < 0, 'Sí', 'No'),
    }).sort_values(['ceco', 'desviacion_ytd'], ascending=[True, False])
    cm_out = pd.DataFrame({
        'corte': corte_txt, 'ceco': cm['Centro de coste'], 'gerencia_sigla': cm['Centro de coste'].map(ger_de),
        'fecha': [f'{a}-{m:02d}-01' for a, m in zip(cm['Año'], cm['Mes'])],
        'anio': cm['Año'], 'mes': cm['Mes'],
        'hasta_corte': np.where(cm['Año'] * 100 + cm['Mes'] <= ym_c, 'Sí', 'No'),
        'real': cm['real'], 'plan': cm['plan'], 'desviacion': cm['desviacion'],
        'desviacion_acumulada_anio': cm['desviacion_acumulada_anio'],
    })

    tablas = {'resumen_ceco.csv': resumen, 'gerencia_resumen.csv': gerencia,
              'ceco_clase_ytd.csv': cc_out, 'ceco_mes.csv': cm_out}
    for df in tablas.values():
        for c in df.columns:
            if df[c].dtype.kind == 'f':
                df[c] = df[c].round(4 if ('pct' in c or c in ('sesgo_anio_anterior', 'sesgo_anio_actual',
                                          'volatilidad_anio_actual', 'probabilidad_sobregasto', 'umbral_alerta',
                                          'ratio_ytd_vs_plan', 'z_anomalia')) or c.startswith('precision')
                                    or c.startswith('recall') else 2)
    leeme = _leeme(corte, a_act, a_ant, mes_c, scoring_activo, resumen, gerencia, cc_out, cm_out)

    # Escribir todo en temporales y recién al final reemplazar (nunca mezcla cortes)
    tmps = []
    try:
        for nombre, df in tablas.items():
            tmp = os.path.join(destino, nombre + '.tmp')
            df.to_csv(tmp, index=False, encoding='utf-8-sig', lineterminator='\n')
            tmps.append(tmp)
        tmp = os.path.join(destino, 'LEEME_agente.md.tmp')
        with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
            f.write(leeme)
        tmps.append(tmp)
    except Exception:
        for t in tmps:
            try:
                os.remove(t)
            except OSError:
                pass
        raise
    for t in tmps:
        os.replace(t, t[:-4])
    log(f'   Tablas para agente: {len(resumen)} CeCos · {len(gerencia)} gerencias · corte '
        f'{MESES[mes_c - 1]} {a_act} → {destino}')
    return destino


def _leeme(corte, a_act, a_ant, mes_c, scoring_activo, resumen, gerencia, cc_out, cm_out):
    per = 'enero' if mes_c == 1 else f'enero a {MESES[mes_c - 1].lower()}'
    alertas = int((resumen['con_alerta'] == 'Sí').sum())
    aviso_scoring = '' if scoring_activo else (
        f'\n> **En este corte no hay alertas**: el modelo no emite alertas con corte en enero ni en diciembre '
        f'(meses de apertura y cierre, con provisiones que distorsionan el gasto). Las columnas de alerta '
        f'vienen vacías o en "No".\n')
    aviso_feb = '' if mes_c != 2 else (
        '\n> Con corte en febrero las alertas usan solo 2 meses del año: tomarlas con más cautela.\n')
    return f"""# Tablas de gasto y alertas de sobregasto — Minera Ejemplo

Generado: {datetime.now():%Y-%m-%d %H:%M} · **Corte: {MESES[mes_c - 1]} {a_act}** (último mes con Real)

Resumen del gasto en **Servicios de Terceros y Materiales** por centro de costo (CeCo), con los mismos
datos y criterios del dashboard de alertas. Fuente: SAP BW (Real y Plan), base limpia del extractor,
modelos LightGBM (alertas) y clustering (patrones).
{aviso_scoring}{aviso_feb}
## Convenciones (leer antes de calcular)

- **Montos** en {UNIDAD_MONTOS}, como vienen de SAP.
- **Desviación = Real − Plan.** Positiva = **sobregasto** (se gastó más de lo planificado); negativa = ahorro / subejecución.
- **YTD** = año {a_act} acumulado de {per} (hasta el corte). **Año anterior** = {a_ant} en el **mismo período** ({per}), para comparar en igualdad de condiciones.
- `_pct` = proporción (0.12 = 12%). `ejecucion_ytd_pct` = Real / Plan (1.10 = gastó 110% del plan).
- Después del corte solo hay Plan (el Real viene vacío).
- Se excluyen los CeCos "Sin homologar" (sin gerencia asignada), igual que el dashboard.
- Todas las tablas traen la columna `corte`: no mezclar archivos de cortes distintos.
- Para totales por gerencia usar `gerencia_resumen.csv` (ya calculado) en vez de sumar a mano.

## Archivos

| Archivo | Una fila por | Filas | Para preguntas como |
|---|---|---|---|
| `resumen_ceco.csv` | CeCo | {len(resumen)} | ¿Qué CeCos están peor? ¿Cuáles tienen alerta? ¿Cuáles empeoraron vs el año pasado? |
| `gerencia_resumen.csv` | Gerencia | {len(gerencia)} | ¿Cómo va cada gerencia? ¿Cuánto sobregasto esconde la desviación neta? |
| `ceco_clase_ytd.csv` | CeCo × clase de coste | {len(cc_out)} | ¿En qué se explica la desviación de un CeCo o gerencia? |
| `ceco_mes.csv` | CeCo × mes ({cm_out['anio'].min()}–{cm_out['anio'].max()}) | {len(cm_out)} | ¿Desde cuándo se desvía? ¿Cómo evolucionó mes a mes? |

En este corte: {len(resumen)} CeCos, {alertas} con alerta.

## resumen_ceco.csv

| Columna | Significado |
|---|---|
| ceco, nombre_ceco | Código y nombre del centro de costo |
| gerencia_sigla, gerencia | Gerencia a la que pertenece (sigla, p. ej. GPLA, y nombre) |
| tipo_ceco | Tipo de CeCo (Mantenimiento, Operaciones, Servicios…) |
| modelo_alerta | Modelo que evalúa el CeCo: PROD (gerencias operativas), Staff (apoyo) o Sin modelo |
| real_ytd, plan_ytd, desviacion_ytd | Real, Plan y Real − Plan del año, hasta el corte |
| desviacion_ytd_pct | Desviación / Plan YTD |
| ejecucion_ytd_pct | Real / Plan YTD |
| real_mensual_promedio_ytd | Real YTD / meses transcurridos (tamaño del CeCo) |
| real_ytd_anio_anterior, plan_ytd_anio_anterior, desviacion_ytd_anio_anterior | Lo mismo para {a_ant}, mismo período |
| cambio_desviacion_vs_anio_anterior | Desviación {a_act} − desviación {a_ant}. Positivo = empeoró |
| desviacion_ultimo_mes | Real − Plan del mes de corte |
| desviacion_ultimos_3_meses | Real − Plan de los últimos 3 meses del año (o menos si el corte es ene/feb) |
| meses_consecutivos_sobre_plan | Meses seguidos con Real > Plan, contando hacia atrás desde el corte |
| plan_anual, plan_restante_anio | Plan de todo {a_act} y Plan que queda después del corte |
| proyeccion_cierre_ritmo_actual | Real YTD / meses × 12: cierre si sigue gastando al mismo ritmo (referencial; no considera estacionalidad) |
| desviacion_proyectada_cierre | Proyección de cierre − plan anual |
| patron_anio_anterior, patron_anio_actual | Patrón de comportamiento presupuestario (ver abajo) |
| sesgo_anio_anterior, sesgo_anio_actual | Sesgo entre −1 y 1: positivo = tiende a gastar sobre el plan; negativo = bajo el plan |
| volatilidad_anio_actual | Qué tan dispares son los meses (mayor = más errático) |
| ceco_bajo_monto | Sí = CeCo de bajo monto (< US$15 mil/mes de plan y de real): su patrón se asigna por cercanía y pesa poco |
| tendencia_sesgo | Cambio del sesgo respecto al año anterior: empeora / mejora / estable |
| con_alerta | Sí si el modelo predice que su sobregasto **empeorará en los próximos 3 meses** (ver abajo) |
| probabilidad_sobregasto | Probabilidad estimada por el modelo (0 a 1). Hay alerta si es ≥ umbral_alerta |
| umbral_alerta | Umbral del modelo |
| etiqueta_alerta | disparo / crónico estructural / alerta / crónico sin alerta / sin alerta (ver abajo) |
| ratio_ytd_vs_plan | Real YTD / Plan YTD según el modelo |
| z_anomalia | Desviación YTD respecto de su propia historia, en desviaciones típicas (z > 2 = muy inusual). Vacío = sin historia suficiente |
| anios_sobre_plan_de_4 | En cuántos de los últimos 4 años cerró sobre el plan |
| clase_principal_codigo, clase_principal_nombre | Clase de coste que más explica la desviación YTD (en su mismo sentido) |
| clase_principal_desviacion, clase_principal_pct_de_la_desviacion | Desviación de esa clase y qué parte de la desviación del CeCo explica (puede ser > 1 si otras clases compensan) |

### Patrones (clustering)
- **sobregastador**: gasta sistemáticamente sobre el plan, con desviación mensual estable.
- **sobregastador volátil**: gasta sobre el plan, con meses muy dispares (picos).
- **neutral**: gasta cerca del plan, de forma estable.
- **volátil**: en el año gasta cerca del plan, pero con meses muy dispares que se compensan.
- **ahorrador volátil**: gasta bajo el plan, con meses muy dispares.
- **ahorrador**: gasta sistemáticamente bajo el plan.
- **por definir**: el año tiene menos de 3 meses de datos (cortes de enero y febrero). Vacío = sin datos ese año.
- Comparar el patrón del año anterior con el actual distingue un problema **puntual** (cambió este año) de uno **estructural** (se repite).

### Alerta y probabilidad
La probabilidad es la de que, en los **3 meses siguientes** al corte, la desviación mensual empeore respecto
del mes de corte, el acumulado del año quede sobre el plan en algún mes y, al final de esos 3 meses, el
sobregasto **no se haya corregido solo**. Hay alerta si la probabilidad es ≥ umbral_alerta. Solo se evalúan
CeCos con plan anual sobre un monto mínimo.

### Etiquetas de alerta
- **disparo**: alerta y además la desviación YTD es anómala para su propia historia (z > 2) y supera un monto mínimo. Revisar primero.
- **crónico estructural**: alerta en un CeCo que sobregastó (≥ 10% y sobre un monto mínimo) en 2 o más de los últimos 3 años más el año en curso. Problema de fondo.
- **alerta**: probabilidad ≥ umbral, sin anomalía fuerte ni historial crónico.
- **crónico sin alerta**: el modelo no alerta para los próximos 3 meses, pero el CeCo tiene historial de sobregasto. Vigilar.
- **sin alerta**: probabilidad bajo el umbral y sin historial crónico.
- Vacío: el CeCo no lo evalúa el modelo (modelo_alerta = Sin modelo).

## gerencia_resumen.csv
Mismas columnas YTD que el resumen por CeCo, sumadas por gerencia, más:
- `cecos`, `cecos_con_alerta`, `cecos_sobre_plan_ytd`
- `sobregasto_bruto_ytd` (suma de los CeCos sobre el plan) y `ahorro_bruto_ytd` (suma de los que están bajo el plan): la desviación neta puede ser chica aunque haya CeCos con grandes sobregastos compensados por otros.
- `clase_principal_*`: clase que más explica la desviación de la gerencia.
- Rendimiento del modelo de alertas en los **últimos {VENTANA_BT} cortes evaluados** para los CeCos de la gerencia: `alertas_…`, `aciertos_…` (alertas que terminaron en sobregasto), `sobregastos_…` (CeCos que sobregastaron), `precision_modelo_…` (aciertos / alertas) y `recall_modelo_…` (aciertos / sobregastos).

## ceco_clase_ytd.csv
Una fila por CeCo y clase de coste con Real, Plan y desviación YTD (y del año anterior, mismo período).
`pct_de_la_desviacion_del_ceco` = desviación de la clase / desviación total del CeCo.
`elemento` = Servicios de Terceros o Materiales.
`plan_negativo` = Sí cuando el Plan YTD de la clase es negativo: es una **reclasificación contable del Plan
entre clases** del mismo CeCo (el Plan se carga en una clase y se descuenta en otra). En esos CeCos la
desviación por clase se ve distorsionada (aparecen clases con desviaciones enormes que se compensan), pero el
total del CeCo es correcto. No interpretarlo como un sobregasto real de esa clase.

## ceco_mes.csv
Una fila por CeCo y mes con `real`, `plan`, `desviacion` y `desviacion_acumulada_anio` (desde enero de ese año).
`hasta_corte` = No para los meses posteriores al corte (solo Plan).

## Limitaciones
- Las alertas son probabilidades de un modelo, no certezas: en los últimos cortes evaluados, una parte de las alertas no terminó en sobregasto (ver precisión en gerencia_resumen.csv).
- La proyección de cierre es lineal y no considera estacionalidad ni compromisos.
- Los códigos de clase de coste y los nombres vienen de SAP; algunos nombres vienen truncados.
- Si la clase principal de un CeCo tiene Plan negativo (ver `plan_negativo` en ceco_clase_ytd.csv), su
  `clase_principal_*` refleja una reclasificación del Plan, no la causa real de la desviación.
- `cambio_desviacion_vs_anio_anterior` y la proyección de cierre son cálculos simples; para conclusiones
  sobre deterioro futuro usar la alerta del modelo.
"""


def ejecutar(proyecto, destino=None, log=print):
    return exportar(proyecto, destino, log)


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    ejecutar(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
