# ══════════════════════════════════════════════════════════════════════
# CELDA — Generar dashboard HTML con panel histórico lateral
# Lee desde: json modelos/
# Escribe en: dashboard/dashboard_alertas.html
#
# v2 — Barra de búsqueda por CeCo/nombre en panel Clustering
# v3 — Años leídos del JSON (año_act / año_ant), rutas relativas a la
#      carpeta del proyecto, etiqueta única "alerta", filtros comunes
#      a mapa y ranking, chip de corte con año y fecha de generación
# v4 — Enero/febrero: histórico de cluster sin error con volatilidad
#      vacía, volatilidad "—" en vez de 0.00, filtro "Por definir",
#      y aviso de scoring pausado en enero y diciembre
# v5 — Guía de uso (botón "? Guía") con glosario de etiquetas y patrones,
#      tooltips en etiquetas y patrones, y vista "Gerencias" con resumen
#      de alertas y desviación YTD por gerencia (clic → filtra por gerencia)
# v6 — "Años sobre plan" sobre 4 períodos (3 años + YTD), z y frecuencia
#      histórica "—" cuando el CeCo no tiene historia, y sin flecha de
#      tendencia cuando el patrón está por definir o falta el sesgo
# ══════════════════════════════════════════════════════════════════════
import json, os
from datetime import datetime
from pathlib import Path

# ── Carpeta del proyecto ──────────────────────────────────────────────
# 1) variable de entorno ALERTAS_PROYECTO, si existe
# 2) si no, la primera carpeta (actual o superior) que contenga DatosCSV
def _raiz_proyecto():
    env = os.environ.get('ALERTAS_PROYECTO')
    if env:
        return Path(env)
    for p in [Path.cwd(), *Path.cwd().parents]:
        if (p / 'DatosCSV').is_dir():
            return p
    raise FileNotFoundError('No se encontró la carpeta del proyecto (debe contener DatosCSV). '
                            'Define la variable de entorno ALERTAS_PROYECTO.')

BASE_DIR  = _raiz_proyecto()
BASE_JSON = BASE_DIR / 'json modelos'
HTML_OUT  = BASE_DIR / 'dashboard' / 'dashboard_alertas.html'
HTML_OUT.parent.mkdir(parents=True, exist_ok=True)
GENERADO  = datetime.now().strftime('%d-%m-%Y %H:%M')

def load_json(path):
    if path.exists():
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        print(f'  ✓ {path.name:<25} {len(data)} registros')
        return data
    print(f'  ⚠  {path.name:<25} no encontrado — se omite')
    return []

print('Cargando JSONs...')
data_prod    = load_json(BASE_JSON / 'data_prod.json')
data_staff   = load_json(BASE_JSON / 'data_staff.json')
data_cluster = load_json(BASE_JSON / 'data_cluster.json')
# Rendimiento del backtest por corte (lo exportan los notebooks PROD y Staff)
bt_prod      = load_json(BASE_JSON / 'backtest_prod.json')  or {}
bt_staff     = load_json(BASE_JSON / 'backtest_staff.json') or {}

# ── Los 3 JSON tienen que ser del mismo corte ─────────────────────────
# Si un modelo falló después de cambiar el mes de corte, su JSON queda con el
# corte anterior: mezclarlo daría un dashboard con alertas de un mes y mapa de otro.
def _ultimo_mes(data):
    meses = [m for r in data for m in (r.get('sparkM') or [])]
    return max(meses) if meses else None

_cortes = {nombre: _ultimo_mes(d) for nombre, d in
           [('data_prod.json', data_prod), ('data_staff.json', data_staff),
            ('data_cluster.json', data_cluster)] if d}
for _n, _bt in [('backtest_prod.json', bt_prod), ('backtest_staff.json', bt_staff)]:
    if _bt.get('corte'):
        _cortes[_n] = _bt['corte']
if len(set(_cortes.values()) - {None}) > 1:
    raise RuntimeError(
        'Los JSON de los modelos son de cortes distintos ('
        + ', '.join(f'{k}: {v}' for k, v in _cortes.items())
        + '). Algún modelo no terminó en la última corrida. Vuelve a correr los 3 modelos '
          "(en el ejecutable: 'Solo dashboard (sin SAP)'); el dashboard anterior no se modificó.")
print(f"  Corte de los JSON: {', '.join(sorted(set(_cortes.values()) - {None})) or '—'}")

# ── Códigos de clase de coste (para mostrarlos junto a los nombres) ──
# Los JSON de los modelos solo traen el nombre de la clase; el código se toma
# de la base limpia. Cada nombre tiene un único código. Si la base no está,
# el dashboard se genera igual, sin códigos.
CLASE_COD, CECO_CLASES = {}, {}
_ruta_base = BASE_DIR / 'DatosCSV' / 'datos_limpios.csv'
try:
    import pandas as pd
    _b = pd.read_csv(_ruta_base, encoding='utf-8-sig',
                     usecols=['Centro de coste', 'Clase de coste', 'Nombre ClaCo']).dropna()
    _b['Clase de coste'] = _b['Clase de coste'].astype('int64').astype(str)
    _b = _b.drop_duplicates()
    CLASE_COD = dict(zip(_b['Nombre ClaCo'], _b['Clase de coste']))
    CECO_CLASES = {c: sorted(g.unique()) for c, g in _b.groupby('Centro de coste')['Clase de coste']}
    print(f'  ✓ Códigos de clase: {len(CLASE_COD)} clases')
except Exception as e:
    print(f'  ⚠  Sin códigos de clase ({type(e).__name__}: {e})')

# El desglose mensual (sparkClase → top3) trae los nombres recortados a 22
# caracteres. Si en un CeCo dos clases empiezan igual ("Consultorías Asociadas
# a …"), el recorte no basta: se identifica la clase por su % de la desviación
# del mes, calculado desde la base, y se guarda el código en la entrada ('cod').
def _resolver_recortes():
    if not CLASE_COD:
        return 0
    nombres = list(CLASE_COD)
    pend = []                                    # (entrada top3, CeCo, 'YYYY-MM', candidatos)
    for d in (data_prod, data_staff, data_cluster):
        for r in d:
            ceco = r.get('Centro de coste')
            propias = set(CECO_CLASES.get(ceco, []))
            for m in r.get('sparkClase') or []:
                for t in m.get('top3') or []:
                    n = t.get('c') or ''
                    if n in CLASE_COD:
                        continue
                    cand = [x for x in nombres if x.startswith(n) and CLASE_COD[x] in propias]
                    if len(cand) > 1:
                        pend.append((t, ceco, m.get('m'), cand))
    if not pend:
        return 0
    cols = ['Centro de coste', 'Año natural', 'Mes natural', 'Nombre ClaCo', 'Variación Nominal']
    v = pd.read_csv(_ruta_base, encoding='utf-8-sig', usecols=cols)
    v = v[v['Centro de coste'].isin({p[1] for p in pend})]
    _meses = {m: i + 1 for i, m in enumerate(['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
                                              'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'])}
    v['ym'] = (v['Año natural'].astype(int).astype(str) + '-'
               + v['Mes natural'].map(_meses).astype(int).map('{:02d}'.format))
    por_clase = v.groupby(['Centro de coste', 'ym', 'Nombre ClaCo'])['Variación Nominal'].sum()
    total = v.groupby(['Centro de coste', 'ym'])['Variación Nominal'].sum()
    n_ok = 0
    for t, ceco, ym, cand in pend:
        tot = total.get((ceco, ym), 0.0)
        if not tot:
            continue
        # la clase cuyo % de la desviación del mes es el que muestra el desglose
        dif = {c: abs(por_clase.get((ceco, ym, c), 0.0) / tot * 100 - (t.get('p') or 0)) for c in cand}
        mejor = min(dif, key=dif.get)
        if dif[mejor] < 0.15 and sum(1 for x in dif.values() if x < 0.15) == 1:
            t['cod'] = CLASE_COD[mejor]
            n_ok += 1
    return n_ok, len(pend)

try:
    _res = _resolver_recortes()
    if _res:
        print(f'  ✓ Nombres recortados ambiguos resueltos: {_res[0]} de {_res[1]}')
except Exception as e:
    print(f'  ⚠  No se resolvieron los nombres recortados ({type(e).__name__}: {e})')
# ── Series mensuales por elemento (Servicios de Terceros / Materiales) ──
# Para la pestaña Mensual del panel de gerencia. Se toman de la base limpia
# (año anterior y año en curso, hasta el mes de corte de los JSON); la suma de
# los dos elementos es igual a las series totales de los JSON.
# Formato: {CeCo: [[ 'YYYY-MM', realServ, planServ, realMat, planMat ], ...]}
ELEM_SERIE = {}
try:
    import pandas as pd
    _corte = max(v for v in _cortes.values() if v) if any(_cortes.values()) else None
    if _corte:
        _ini = f'{int(_corte[:4]) - 1}-01'
        _e = pd.read_csv(_ruta_base, encoding='utf-8-sig',
                         usecols=['Centro de coste', 'Año natural', 'Mes natural', 'Elemento', 'Real', 'Plan'])
        _mm = {m: i + 1 for i, m in enumerate(['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
                                               'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'])}
        _e['ym'] = (_e['Año natural'].astype(int).astype(str) + '-'
                    + _e['Mes natural'].map(_mm).astype(int).map('{:02d}'.format))
        _e = _e[(_e['ym'] >= _ini) & (_e['ym'] <= _corte)]
        _e['el'] = _e['Elemento'].map({'Servicios de Terceros': 'S', 'Materiales': 'M'})
        _e = _e.dropna(subset=['el'])
        _t = (_e.groupby(['Centro de coste', 'ym', 'el'])[['Real', 'Plan']].sum()
                .unstack('el', fill_value=0).round(0))
        for _c, _g in _t.groupby(level=0):
            ELEM_SERIE[_c] = [[ym,
                               float(_g.loc[(_c, ym)].get(('Real', 'S'), 0)), float(_g.loc[(_c, ym)].get(('Plan', 'S'), 0)),
                               float(_g.loc[(_c, ym)].get(('Real', 'M'), 0)), float(_g.loc[(_c, ym)].get(('Plan', 'M'), 0))]
                              for ym in _g.index.get_level_values(1)]
        print(f'  ✓ Series por elemento: {len(ELEM_SERIE)} CeCos ({_ini} – {_corte})')
except Exception as e:
    print(f'  ⚠  Sin series por elemento ({type(e).__name__}: {e})')
JS_ELEM_SERIE = json.dumps(ELEM_SERIE, ensure_ascii=False, separators=(',',':'))

JS_CLASE_COD   = json.dumps(CLASE_COD,   ensure_ascii=False, separators=(',',':'))
JS_CECO_CLASES = json.dumps(CECO_CLASES, ensure_ascii=False, separators=(',',':'))

JS_PROD    = json.dumps(data_prod,    ensure_ascii=False, separators=(',',':'))
JS_STAFF   = json.dumps(data_staff,   ensure_ascii=False, separators=(',',':'))
JS_CLUSTER = json.dumps(data_cluster, ensure_ascii=False, separators=(',',':'))

# ── TEMPLATE ──────────────────────────────────────────────────────────
HTML = r"""
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sistema de alertas — Minera Ejemplo</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%;font-family:'Segoe UI',system-ui,sans-serif;background:#0E1117;color:#E8EAF0;overflow:hidden}

/* ── LAYOUT RAÍZ ── */
#root{display:flex;position:absolute;top:0;left:0;width:100vw;height:100vh;transform-origin:0 0}
.slide{flex:1;min-width:0;display:flex;flex-direction:column;padding:16px 22px 12px;gap:10px;overflow:hidden;transition:filter .25s ease}
.slide.blurred{filter:blur(3px) brightness(0.55);pointer-events:none;user-select:none}

/* ── OVERLAY BACKDROP ── */
#hist-backdrop,#ger-backdrop{display:none;position:fixed;inset:0;z-index:90;background:rgba(5,8,14,0.55);backdrop-filter:blur(3px);-webkit-backdrop-filter:blur(3px)}
#hist-backdrop.open,#ger-backdrop.open{display:block}

/* ── PANEL HISTÓRICO — overlay centrado ── */
#hist-panel,#ger-panel{
  display:none;
  position:fixed;
  top:50%;left:50%;
  transform:translate(-50%,-50%) scale(0.96);
  width:88%;height:88%;
  max-width:1300px;
  background:#0C1018;
  border:0.5px solid #2A3348;
  border-radius:14px;
  box-shadow:0 32px 80px rgba(0,0,0,0.7);
  z-index:100;
  flex-direction:column;
  overflow:hidden;
  opacity:0;
  transition:opacity .22s ease, transform .22s ease;
}
#hist-panel.open,#ger-panel.open{
  display:flex;
  opacity:1;
  transform:translate(-50%,-50%) scale(1);
}
.hist-hdr{display:flex;align-items:center;justify-content:space-between;padding:14px 20px;border-bottom:0.5px solid #1E2A3C;flex-shrink:0;background:#111827;border-radius:14px 14px 0 0}
.hist-hdr-left{display:flex;align-items:center;gap:14px}
.hist-hdr-badge{background:#1C2230;border:0.5px solid #2A3348;border-radius:6px;padding:3px 10px;font-size:10px;color:#CF8D3F;font-weight:500}
.hist-hdr-title{font-size:14px;font-weight:600;color:#E8EAF0}
.hist-hdr-sub{font-size:11px;color:#6B7280;margin-top:2px}
.hist-hdr-actions{display:flex;align-items:center;gap:6px}
.hist-close{background:rgba(107,114,128,.1);border:0.5px solid #2A3348;color:#9CA3AF;font-size:13px;cursor:pointer;padding:5px 10px;border-radius:6px;line-height:1;transition:all .15s}
.hist-close:hover{color:#E8EAF0;background:#1C2230;border-color:#4B5563}
.hist-tabs{display:flex;border-bottom:0.5px solid #1E2A3C;flex-shrink:0;background:#0F1623;padding:0 20px}
.htab{padding:9px 16px;font-size:12px;color:#6B7280;cursor:pointer;border-bottom:2px solid transparent;white-space:nowrap;transition:color .15s}
.htab.act{color:#5AA3E8;border-bottom-color:#5AA3E8}
.htab:hover:not(.act){color:#9CA3AF}
/* cuerpo con dos columnas en pantalla grande */
.hist-body{flex:1;overflow-y:auto;padding:20px 24px;display:grid;grid-template-columns:1fr 1fr;gap:24px;align-content:start}
.hist-body.single-col{grid-template-columns:1fr}
.hist-body::-webkit-scrollbar{width:5px}
.hist-body::-webkit-scrollbar-thumb{background:#2A3348;border-radius:3px}

/* ── HEADER (1 fila) ── */
.header{display:flex;align-items:center;justify-content:space-between;flex-shrink:0;gap:14px}
.header .logo-block{flex-shrink:0}
.logo-block .title,.logo-block .subtitle{white-space:nowrap}
.hdr-mid{flex:1;min-width:0;display:flex;justify-content:flex-end;align-items:stretch;gap:9px}
.lcard-h .chips{flex-direction:column;flex-wrap:nowrap;gap:4px;padding-left:12px;border-left:0.5px solid #1E2A3C}
.lcard-h .chip{white-space:nowrap}
.fcard-h{flex-direction:row;align-items:center;gap:14px;padding:6px 12px}
.fcard-h .ftitle,.lcard-h .ftitle{margin:0}
.fcard-h .fg{flex-direction:row;align-items:center;gap:6px}
.fcard-h .fl{white-space:nowrap}
.fcard-h .fg select{width:auto}
.lcard-h{display:flex;align-items:center;gap:12px;padding:6px 12px}
.li-grid{display:grid;grid-template-columns:repeat(3,auto);column-gap:14px;row-gap:1px}
.lcard-h .li{padding:0;white-space:nowrap}
.logo-block{display:flex;align-items:center;gap:10px}
.logo-dot{width:9px;height:9px;border-radius:50%;background:#CF8D3F}
.title{font-size:14px;font-weight:600}
.subtitle{font-size:11px;color:#6B7280;margin-top:1px}
.chips{display:flex;gap:7px;flex-wrap:wrap}
.chip{background:#1C2230;border:0.5px solid #2A3348;border-radius:6px;padding:4px 10px;font-size:10px;color:#9CA3AF}
.chip b{color:#E8EAF0;font-weight:500}

/* ── KPIs ── */
.kpi-row{display:flex;gap:9px;flex-shrink:0}
.kpi{background:#141924;border:0.5px solid #1E2A3C;border-radius:8px;padding:8px 12px;flex:1;display:flex;align-items:center;gap:9px}
.kpi-icon{width:24px;height:24px;border-radius:5px;display:flex;align-items:center;justify-content:center;font-size:12px;flex-shrink:0}
.kpi-n{font-size:19px;font-weight:600;line-height:1}
.kpi-l{font-size:10px;color:#6B7280;margin-top:2px}
.kpi-red .kpi-icon{background:rgba(220,60,60,.12)}.kpi-red .kpi-n{color:#E05555}
.kpi-amber .kpi-icon{background:rgba(190,120,20,.12)}.kpi-amber .kpi-n{color:#CF8D3F}
.kpi-blue .kpi-icon{background:rgba(55,138,221,.12)}.kpi-blue .kpi-n{color:#5AA3E8}
.kpi-green .kpi-icon{background:rgba(40,180,100,.12)}.kpi-green .kpi-n{color:#40B870}

/* ── MAIN ── */
.main{display:flex;gap:10px;flex:1;min-height:0}
.left-col{width:155px;flex-shrink:0;display:flex;flex-direction:column;gap:9px}
.center-panels{flex:1;min-width:0;display:flex;gap:10px}
.right-col{width:210px;flex-shrink:0;display:flex;flex-direction:column;background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;overflow:hidden}

/* ── FILTROS ── */
.fcard{background:#141924;border:0.5px solid #1E2A3C;border-radius:8px;padding:10px;display:flex;flex-direction:column;gap:7px}
.ftitle{font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em;margin-bottom:2px}
.fg{display:flex;flex-direction:column;gap:3px}
.fl{font-size:10px;color:#6B7280}
.fg select{font-size:11px;background:#0E1117;border:0.5px solid #2A3348;border-radius:5px;color:#D1D5DB;padding:3px 6px;width:100%;cursor:pointer;appearance:none}
.fg select:focus{outline:none;border-color:#5AA3E8}
.lcard{background:#141924;border:0.5px solid #1E2A3C;border-radius:8px;padding:10px}
.li{display:flex;align-items:center;gap:6px;font-size:10px;color:#9CA3AF;padding:2px 0}
.ld{width:7px;height:7px;border-radius:50%;flex-shrink:0}

/* ── TABLA ── */
.panel{flex:1;min-width:0;background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;display:flex;flex-direction:column;overflow:hidden}
.panel-hdr{display:flex;align-items:center;justify-content:space-between;padding:8px 13px;border-bottom:0.5px solid #1E2A3C;flex-shrink:0;background:#111827}
.panel-title{font-size:12px;font-weight:600;color:#D1D5DB;display:flex;align-items:center;gap:6px}
.panel-badge{font-size:9px;padding:2px 7px;border-radius:8px;font-weight:500}
.pb-blue{background:rgba(90,163,232,.15);color:#5AA3E8}
.pb-teal{background:rgba(20,184,166,.15);color:#2DC8BE}
.panel-meta{font-size:10px;color:#4B5563}
.search-input{background:#0E1117;border:0.5px solid #2A3348;border-radius:6px;color:#D1D5DB;font-size:11px;padding:3px 8px 3px 26px;width:160px;outline:none;transition:border-color .15s;font-family:inherit}
.search-input:focus{border-color:#5AA3E8}
.search-input::placeholder{color:#374151}
.search-wrap{position:relative;display:flex;align-items:center}
.search-wrap .si{position:absolute;left:8px;font-size:11px;color:#4B5563;pointer-events:none;line-height:1}
.tbl-wrap{flex:1;overflow-y:auto}
.tbl-wrap::-webkit-scrollbar{width:4px}
.tbl-wrap::-webkit-scrollbar-thumb{background:#2A3348;border-radius:2px}
.col-hdr{display:grid;grid-template-columns:minmax(160px,1fr) 117px 117px 56px 52px 60px;gap:0;border-bottom:0.5px solid #1A2030;flex-shrink:0;background:#0F1623}
.ch{padding:5px 8px;font-size:10px;font-weight:500;color:#4B5563;white-space:nowrap;user-select:none}
.ch-sort{cursor:pointer;transition:color .15s}
.ch-sort:hover{color:#9CA3AF}
.ch-sort.on{color:#D1D5DB}
.trow{display:grid;grid-template-columns:minmax(160px,1fr) 117px 117px 56px 52px 60px;gap:0;border-bottom:0.5px solid #121923;cursor:pointer;transition:background .1s}
.trow:hover .tc{background:#1A2435}
.trow.sel .tc{background:#172035}
.tc{padding:5px 8px;font-size:11px;color:#D1D5DB;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.no-data{padding:24px;text-align:center;color:#4B5563;font-size:12px}

/* ── RANKING ── */
.rank-panel{width:400px;flex-shrink:0;background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;display:flex;flex-direction:column;overflow:hidden}
.rank-hdr{padding:8px 11px;border-bottom:0.5px solid #1E2A3C;font-size:11px;font-weight:600;color:#D1D5DB;background:#111827;flex-shrink:0;display:flex;align-items:center;justify-content:space-between}
.rank-wrap{flex:1;overflow-y:auto;padding:7px;display:grid;grid-template-columns:1fr 1fr;gap:5px;align-content:start}
.rank-wrap .rcard{margin-bottom:0;min-width:0}
.rank-wrap .no-data{grid-column:1/-1}
.rank-perf{padding:7px 11px 8px;border-bottom:0.5px solid #1E2A3C;background:#0F1623;flex-shrink:0}
.rank-perf .rp-t{font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.06em;margin-bottom:5px;display:flex;justify-content:space-between;gap:6px}
.rank-perf .rp-t span{text-transform:none;letter-spacing:0;font-weight:400}
.rank-perf table{width:100%;border-collapse:collapse;font-size:10px;color:#9CA3AF}
.rank-perf td{padding:2px 0;white-space:nowrap}
.rank-perf .rp-m{font-weight:600;color:#D1D5DB;width:38px}
.rank-perf b{color:#E8EAF0;font-variant-numeric:tabular-nums;font-weight:600}
.rank-perf .rp-a{color:#6B7280;text-align:right}
.rank-wrap::-webkit-scrollbar{width:4px}
.rank-wrap::-webkit-scrollbar-thumb{background:#2A3348;border-radius:2px}
.rcard{background:#1A2130;border:0.5px solid #222E42;border-radius:7px;padding:8px 10px;margin-bottom:5px;cursor:pointer;transition:border-color .15s}
.rcard:hover{border-color:#3A4D68}
.rcard.rsel{border-color:#5AA3E8;background:#172035}
.rcard-code{font-size:11px;font-weight:600;color:#E8EAF0}
.rcard-name{font-size:10px;color:#6B7280;margin-bottom:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rcard-meta{display:flex;gap:3px;flex-wrap:wrap}
.mini-bars{display:flex;align-items:flex-end;gap:2px;height:18px;margin-top:6px}

/* ── DETALLE ── */
.det-hdr{padding:8px 11px;border-bottom:0.5px solid #1E2A3C;font-size:11px;font-weight:500;color:#9CA3AF;background:#0F1623;flex-shrink:0}
.det-body{flex:1;overflow-y:auto;padding:10px}
.det-body::-webkit-scrollbar{width:4px}
.det-body::-webkit-scrollbar-thumb{background:#2A3348;border-radius:2px}
.sec{font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.06em;margin:8px 0 5px}
.cs{display:flex;gap:5px;margin-bottom:6px}
.csb{flex:1;background:#111827;border:0.5px solid #1E2A3C;border-radius:5px;padding:6px}
.csb .cy{font-size:9px;font-weight:600;letter-spacing:.05em;margin-bottom:2px}
.csb .cp{font-size:16px;font-weight:700;line-height:1}
.csb .cd{font-size:10px;margin-top:2px}
.mr{display:flex;justify-content:space-between;align-items:center;font-size:10px;padding:3px 0;border-bottom:0.5px solid #151D2B}
.mr:last-child{border-bottom:none}
.ml{color:#6B7280}.mv{color:#D1D5DB;font-weight:500}

/* ── BADGES / PILLS ── */
.badge{display:inline-flex;padding:2px 6px;border-radius:8px;font-size:9px;font-weight:500}
.b-red{background:rgba(220,60,60,.15);color:#E05555}
.b-amber{background:rgba(190,120,20,.15);color:#CF8D3F}
.b-blue{background:rgba(90,163,232,.15);color:#5AA3E8}
.b-gray{background:rgba(107,114,128,.1);color:#6B7280;border:0.5px solid #2A3348}
.pat-pill{font-size:9px;padding:1px 6px;border-radius:7px;font-weight:500}

/* ── TABS DETALLE ── */
.tab-bar{display:flex;border-bottom:0.5px solid #1E2A3C;flex-shrink:0;background:#0F1623}
.tab{padding:7px 10px;font-size:11px;color:#6B7280;cursor:pointer;border-bottom:1.5px solid transparent;transition:color .15s;white-space:nowrap}
.tab.act{color:#5AA3E8;border-bottom-color:#5AA3E8}

/* ── BOTÓN HISTÓRICO ── */
.btn-hist{background:#1C2230;border:0.5px solid #2A3348;border-radius:5px;padding:3px 9px;font-size:10px;color:#9CA3AF;cursor:pointer;transition:all .15s;white-space:nowrap}
.btn-hist:hover{border-color:#5AA3E8;color:#5AA3E8}
.btn-hist.active{border-color:#CF8D3F;color:#CF8D3F;background:#1A1610}

/* ── SPARK ROWS ── */
.spark-row{display:flex;align-items:flex-end;gap:1px;height:16px}
.sb{border-radius:1px 1px 0 0}

/* ── PANEL HISTÓRICO — contenido ── */
.hist-section{margin-bottom:18px}
.hist-sec-title{font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em;margin-bottom:8px}

/* Timeline cluster */
.tl{display:flex;flex-direction:column;gap:0}
.tl-row{display:flex;align-items:stretch;gap:0}
.tl-left{width:48px;display:flex;flex-direction:column;align-items:center;flex-shrink:0;padding-top:6px}
.tl-dot{width:10px;height:10px;border-radius:50%;flex-shrink:0;margin-top:2px}
.tl-line{width:1.5px;flex:1;background:#1E2A3C;margin:4px 0}
.tl-year{font-size:10px;font-weight:600;color:#6B7280;margin-bottom:2px}
.tl-card{flex:1;background:#141924;border:0.5px solid #1E2A3C;border-radius:8px;padding:9px 11px;margin-bottom:8px}
.tl-pat{font-size:12px;font-weight:600;margin-bottom:4px}
.tl-stats{display:flex;gap:12px;font-size:10px;color:#6B7280}
.tl-stat span{color:#D1D5DB;font-weight:500}

/* Gráfico años a años */
.year-chart{display:flex;flex-direction:column;gap:6px}
.yc-row{display:flex;align-items:center;gap:8px}
.yc-label{font-size:10px;color:#6B7280;width:34px;flex-shrink:0;text-align:right}
.yc-bars{flex:1;display:flex;flex-direction:column;gap:2px}
.yc-bar-wrap{display:flex;align-items:center;gap:4px}
.yc-bar-bg{flex:1;height:7px;background:#141924;border-radius:2px;overflow:hidden;position:relative}
.yc-bar-fill{height:100%;border-radius:2px;transition:width .4s ease}
.yc-val{font-size:9px;width:44px;flex-shrink:0;text-align:right}
.yc-legend{display:flex;gap:12px;font-size:9px;color:#4B5563;margin-top:4px}

/* Tabla clases */
.clases-table{width:100%;border-collapse:collapse}
.clases-table th{font-size:9px;font-weight:600;color:#4B5563;padding:4px 6px;text-align:left;border-bottom:0.5px solid #1E2A3C}
.clases-table td{font-size:10px;color:#D1D5DB;padding:4px 6px;border-bottom:0.5px solid #151D2B}
.clases-table tr:last-child td{border-bottom:none}
.clases-table .desv-pos{color:#E05555}
.clases-table .desv-neg{color:#40B870}
.clases-bar{height:3px;border-radius:1px;margin-top:2px}

/* ── VISTA CeCos / Gerencias ── */
.vtoggle{display:flex;background:#0E1117;border:0.5px solid #2A3348;border-radius:6px;overflow:hidden}
.vtoggle span{font-size:10px;padding:3px 10px;color:#6B7280;cursor:pointer;user-select:none}
.vtoggle span.act{background:#1C2230;color:#5AA3E8;font-weight:600}
.col-hdr-ger,.grow{display:grid;grid-template-columns:minmax(190px,1fr) 52px 58px 62px 62px 74px 84px 86px 58px;gap:0}
.col-hdr-ger{border-bottom:0.5px solid #1A2030;flex-shrink:0;background:#0F1623}
.grow{border-bottom:0.5px solid #121923;cursor:pointer;transition:background .1s}
.grow:hover .tc{background:#1A2435}
.grow.gtot{cursor:default;border-top:0.5px solid #2A3348}
.grow.gtot .tc{font-weight:600;background:#0F1623}
.tc.num{text-align:right;font-variant-numeric:tabular-nums}
/* ── Panel de gerencia ── */
.ger-open{margin-left:6px;font-size:10px;cursor:pointer;opacity:.5;transition:opacity .15s}
.ger-open:hover{opacity:1}
.ger-ley{display:flex;gap:14px;flex-wrap:wrap;font-size:10px;color:#9CA3AF;padding-top:6px}
.ger-elem{display:flex;gap:8px;flex-wrap:wrap}
.ger-elem > div{flex:1;min-width:170px;background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:8px 12px;cursor:pointer;transition:border-color .15s}
.ger-elem > div:hover{border-color:#3A4D68}
.ger-elem > div.act{border-color:#CF8D3F;background:#1A1610}
.ger-elem .ge-t{font-size:10px;font-weight:600;color:#9CA3AF;text-transform:uppercase;letter-spacing:.05em}
.ger-elem > div.act .ge-t{color:#CF8D3F}
.ger-elem .ge-v{font-size:14px;font-weight:600;margin-top:3px;font-variant-numeric:tabular-nums}
.ger-elem .ge-s{font-size:10px;color:#6B7280;margin-top:1px}
.ger-ley i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;vertical-align:-1px}
.ger-tbl{width:100%;border-collapse:collapse;font-size:11px;color:#D1D5DB}
.ger-tbl th{text-align:left;font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.05em;padding:5px 8px;border-bottom:0.5px solid #1E2A3C}
.ger-tbl td{padding:5px 8px;border-bottom:0.5px solid #121923;white-space:nowrap}
.ger-tbl .n{text-align:right;font-variant-numeric:tabular-nums}
.ger-tr{cursor:pointer}.ger-tr:hover td{background:#1A2435}
.ger-ceco{display:grid;grid-template-columns:minmax(150px,1.4fr) 112px 1fr 70px 38px;gap:8px;align-items:center;padding:5px 4px;border-bottom:0.5px solid #121923;cursor:pointer;font-size:11px}
.ger-ceco:hover{background:#1A2435}
.gc-id{overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:#E8EAF0}
.gc-id span{color:#6B7280;font-size:9px;margin-left:6px}
.gc-bar{height:8px;background:#121923;border-radius:2px;overflow:hidden}.gc-bar div{height:100%;border-radius:2px;opacity:.85}
.gc-v{text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
.gc-p{text-align:right;color:#9CA3AF;font-size:10px}
.cod-cl{font-family:Consolas,'Courier New',monospace;font-size:9px;color:#6B7280;margin-right:6px;letter-spacing:.02em}
.gc-id .cod-cl{font-size:9px;margin-left:0;margin-right:6px}
.ger-cls{grid-template-columns:minmax(150px,1.4fr) 62px 1fr 70px 38px}
.ger-cls .gc-id b{font-weight:500}
.gcl-car{display:inline-block;width:11px;color:#4B5563;font-size:9px;transition:transform .15s}
.ger-cls.open .gcl-car{transform:rotate(90deg)}
.ger-cls.open{background:#1A2435}
.gcl-n{font-size:10px;color:#9CA3AF;text-align:center}
.gcl-sub{display:none;background:#0F1623;border-bottom:0.5px solid #1E2A3C;padding:2px 0 4px 18px}
.gcl-sub.open{display:block}
.gcl-sub .ger-ceco{grid-template-columns:minmax(140px,1.6fr) 1fr 66px 38px;font-size:10px;padding:4px 4px}
.gcl-mas{font-size:10px;color:#4B5563;padding:5px 4px 1px}
.ger-kv{display:flex;justify-content:space-between;font-size:11px;color:#9CA3AF;padding:3px 0}
.ger-kv b{color:#E8EAF0;font-variant-numeric:tabular-nums}

/* ── BOTÓN Y PANEL GUÍA ── */
.btn-help{background:#1C2230;border:0.5px solid #2A3348;border-radius:6px;padding:4px 10px;font-size:10px;color:#9CA3AF;cursor:pointer;margin-left:6px;white-space:nowrap;font-family:inherit;transition:all .15s}
.btn-help:hover{border-color:#5AA3E8;color:#5AA3E8}
#help-panel{display:none;position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);width:78%;height:86%;max-width:1050px;background:#0C1018;border:0.5px solid #2A3348;border-radius:14px;box-shadow:0 32px 80px rgba(0,0,0,0.7);z-index:110;flex-direction:column;overflow:hidden}
#help-panel.open{display:flex}
#help-backdrop{display:none;position:fixed;inset:0;z-index:105;background:rgba(5,8,14,0.55)}
#help-backdrop.open{display:block}
.help-body{flex:1;overflow-y:auto;padding:18px 26px 26px;display:grid;grid-template-columns:1fr 1fr;gap:18px 28px;align-content:start}
.help-body::-webkit-scrollbar{width:5px}
.help-body::-webkit-scrollbar-thumb{background:#2A3348;border-radius:3px}
.hsec{grid-column:span 1}
.hsec.full{grid-column:1/-1}
.hsec h3{font-size:10px;font-weight:600;color:#CF8D3F;text-transform:uppercase;letter-spacing:.07em;margin-bottom:8px}
.hsec p{font-size:11px;color:#9CA3AF;line-height:1.55;margin-bottom:6px}
.hsec b{color:#D1D5DB;font-weight:600}
.hdef{display:grid;grid-template-columns:150px 1fr;gap:6px 12px;align-items:start;font-size:11px;color:#9CA3AF;line-height:1.5}
.hdef .k{display:flex;align-items:flex-start}

.footer{display:flex;justify-content:space-between;align-items:center;flex-shrink:0;border-top:0.5px solid #1A2030;padding-top:5px}
.footer span{font-size:10px;color:#374151}
</style>
</head>
<body>
<div id="root">

<!-- ══ DASHBOARD PRINCIPAL ══════════════════════════════════════════ -->
<div class="slide" id="slide-main">
  <div class="header">
    <div class="logo-block">
      <div class="logo-dot"></div>
      <div>
        <div class="title">Sistema de alertas de sobregasto</div>
        <div class="subtitle">LightGBM · Clustering presupuestario · Minera Ejemplo</div>
      </div>
      <button class="btn-help" onclick="openHelp()" title="Cómo leer el dashboard">? Guía</button>
    </div>
    <div class="hdr-mid">
      <div class="fcard fcard-h">
        <div class="ftitle">Filtros</div>
        <div class="fg"><div class="fl">Gerencia</div><select id="sel-ger" style="max-width:220px"></select></div>
        <div class="fg"><div class="fl">Patrón <span class="y-act">—</span></div>
          <select id="sel-pat">
            <option value="all">Todos</option>
            <option value="sobregastador volátil">Sobregastador volátil</option>
            <option value="sobregastador">Sobregastador</option>
            <option value="volátil">Volátil</option>
            <option value="neutral">Neutral</option>
            <option value="ahorrador volátil">Ahorro volátil</option>
            <option value="ahorrador">Ahorrador</option>
            <option value="por definir">Por definir (&lt; 3 meses)</option>
          </select>
        </div>
        <div class="fg"><div class="fl">Prob. mín. (alertas)</div>
          <select id="sel-prob">
            <option value="0">Todas</option>
            <option value="0.5">≥ 50%</option>
            <option value="0.65">≥ 65%</option>
            <option value="0.8">≥ 80%</option>
          </select>
        </div>
      </div>
      <div class="lcard lcard-h">
        <div class="ftitle">Patrones</div>
        <div class="li-grid">
          <div class="li"><div class="ld" style="background:#9C27B0"></div>Sobregastador volátil</div>
          <div class="li"><div class="ld" style="background:#E24B4A"></div>Sobregastador</div>
          <div class="li"><div class="ld" style="background:#FF9800"></div>Volátil</div>
          <div class="li"><div class="ld" style="background:#4CAF50"></div>Neutral</div>
          <div class="li"><div class="ld" style="background:#FFC107"></div>Ahorro volátil</div>
          <div class="li"><div class="ld" style="background:#2196F3"></div>Ahorrador</div>
        </div>
        <div class="chips">
          <div class="chip">Corte <b id="chip-corte">—</b></div>
          <div class="chip">Modelos <b id="chip-modelos">—</b></div>
          <div class="chip">Generado <b id="chip-generado">—</b></div>
        </div>
      </div>
    </div>
  </div>


  <div class="main">
    <div class="center-panels">
      <!-- ── Panel central: Clustering ── -->
      <div class="panel">
        <div class="panel-hdr">
          <div class="panel-title">
            <span class="panel-badge pb-teal">Clustering</span>
            <span id="tit-cecos">Mapa de comportamiento presupuestario <span class="y-ant">—</span> → <span class="y-act">—</span></span>
            <span id="tit-ger" style="display:none">Resumen por gerencia · <span class="y-act">—</span> YTD</span>
          </div>
          <div style="display:flex;align-items:center;gap:10px">
            <div class="vtoggle">
              <span id="vt-cecos" class="act" onclick="setVista('cecos')">CeCos</span>
              <span id="vt-ger" onclick="setVista('ger')">Gerencias</span>
            </div>
            <span class="panel-meta" id="meta-orden" hidden title="Promedio mensual real YTD del año en curso. Clic en «Sesgo» para agrupar por sesgo positivo / negativo.">Orden: <span id="orden-sesgo"></span>real/mes <span class="y-act">—</span> ↓</span>
            <div class="search-wrap">
              <span class="si">🔍</span>
              <input class="search-input" id="search-ceco" type="text" placeholder="Buscar CeCo o nombre..." autocomplete="off">
            </div>
            </div>
        </div>
        <div class="col-hdr">
          <div class="ch">Centro de costo</div>
          <div class="ch">Patrón <span class="y-ant">—</span></div>
          <div class="ch">Patrón <span class="y-act">—</span></div>
          <div class="ch ch-sort" id="th-sesgo" style="text-align:right" onclick="toggleOrdenSesgo()" title="Clic: sesgo positivo primero → negativo primero → orden normal. Arriba van los que además sobregastaron (o ahorraron) en el último mes; luego el resto del mismo sesgo; después el sesgo contrario. Dentro de cada grupo se mantiene el orden por Real/mes.">Sesgo <span class="y-act2">—</span></div>
          <div class="ch" style="text-align:right">Volat <span class="y-act2">—</span></div>
          <div class="ch">Spike</div>
        </div>
        <div class="col-hdr-ger" id="col-hdr-ger" style="display:none">
          <div class="ch">Gerencia</div>
          <div class="ch" style="text-align:right" title="CeCos en el mapa de clustering">CeCos</div>
          <div class="ch" style="text-align:right" title="Alertas de CeCos con riesgo de deterioro (modelo LightGBM, prob. ≥ 50%)">Alertas</div>
          <div class="ch" style="text-align:right" title="Alertas con desviación YTD anómala para su propia historia">DISPARO</div>
          <div class="ch" style="text-align:right" title="Alertas en CeCos con sobregasto en 2 o más de los últimos años">Crónicos</div>
          <div class="ch" style="text-align:right" title="CeCos con patrón sobregastador o sobregastador volátil en el año en curso">Sobregast.</div>
          <div class="ch" style="text-align:right" title="Real acumulado del año en curso">Real YTD</div>
          <div class="ch" style="text-align:right" title="Real − Plan acumulado del año en curso">Desv. YTD</div>
          <div class="ch" style="text-align:right" title="Real / Plan acumulado del año en curso">Ejec.</div>
        </div>
        <div class="tbl-wrap" id="tbl-rows"></div>
      </div>

      <!-- ── Panel lateral: Alertas LightGBM ── -->
      <div class="rank-panel">
        <div class="rank-hdr">
          <span>Alertas CeCos riesgo deterioro</span>
          <span style="font-size:10px;color:#4B5563" id="rank-n">—</span>
        </div>
        <div class="rank-perf" id="rank-perf" style="display:none"></div>
        <div class="rank-wrap" id="rank-cards"></div>
      </div>
    </div>

    <div class="right-col">
      <div class="tab-bar">
        <div class="tab act" id="tab-score" onclick="switchTab('score')">Scoring</div>
        <div class="tab" id="tab-clus" onclick="switchTab('clus')">Cluster</div>
        <div style="flex:1"></div>
        <button class="btn-hist" id="btn-hist" onclick="toggleHist()" style="margin:4px 6px;display:none">
          📋 Histórico
        </button>
      </div>
      <div class="det-hdr" id="dhdr">— Selecciona un CeCo —</div>
      <div class="det-body" id="dbody">
        <div style="color:#4B5563;font-size:11px;padding:14px 4px;text-align:center">Haz clic en una fila para ver el perfil.</div>
      </div>
    </div>
  </div>

  <div class="footer">
    <span>Minera Ejemplo (empresa ficticia) · datos sintéticos · Control de Gestión</span>
  </div>
</div>

<!-- ══ GUÍA DE USO ═══════════════════════════════════════════════════ -->
<div id="help-backdrop" onclick="closeHelp()"></div>
<div id="help-panel">
  <div class="hist-hdr">
    <div class="hist-hdr-left">
      <span class="hist-hdr-badge">Guía</span>
      <div>
        <div class="hist-hdr-title">Cómo leer el dashboard</div>
        <div class="hist-hdr-sub">Alertas CeCos riesgo deterioro · Patrones de clustering · Glosario</div>
      </div>
    </div>
    <div class="hist-hdr-actions"><button class="hist-close" onclick="closeHelp()">✕ Cerrar</button></div>
  </div>
  <div class="help-body">

    <div class="hsec full">
      <h3>Qué muestra</h3>
      <p>El dashboard combina dos análisis sobre los centros de costo (CeCos) de la división, con datos reales hasta <b><span id="help-corte">—</span></b>:</p>
      <p><b>Alertas CeCos riesgo deterioro</b> (panel derecho del centro, modelo LightGBM): un modelo de machine learning estima, para cada CeCo, la probabilidad de que su sobregasto se <b>deteriore en los próximos 3 meses</b>. Hay dos modelos: <b>prod</b> (gerencias operativas) y <b>staff</b> (gerencias de apoyo).</p>
      <p><b>Mapa de clustering</b> (tabla central): clasifica el comportamiento presupuestario de cada CeCo en el año anterior y en el año en curso, para ver si es un comportamiento puntual o estructural.</p>
    </div>

    <div class="hsec">
      <h3>Etiquetas de alerta</h3>
      <div class="hdef">
        <div class="k"><span class="badge b-red">DISPARO ★</span></div><div>Alerta, y además la desviación YTD es <b>anómala para su propia historia</b> (más de 2 desviaciones típicas sobre lo habitual) y supera un monto mínimo. Revisar primero.</div>
        <div class="k"><span class="badge b-red">crónico estructural 🔴</span></div><div>Alerta en un CeCo que sobregastó (≥ 10% y sobre un monto mínimo) en <b>2 o más</b> de los últimos 3 años más el año en curso. Problema de fondo, no puntual.</div>
        <div class="k"><span class="badge b-amber">alerta</span></div><div>Probabilidad ≥ 50%, sin anomalía fuerte ni historial crónico.</div>
        <div class="k"><span class="badge b-gray">crónico sin alerta ⚡</span></div><div>El modelo no alerta para los próximos 3 meses, pero el CeCo tiene historial de sobregasto. Vigilar.</div>
        <div class="k"><span class="badge b-gray">sin alerta</span></div><div>Probabilidad &lt; 50% y sin historial crónico.</div>
      </div>
    </div>

    <div class="hsec">
      <h3>Probabilidad de sobregasto</h3>
      <p>Es la probabilidad de que en los <b>3 meses siguientes</b> al corte ocurra lo siguiente: la desviación mensual empeora respecto del mes de corte, el acumulado del año queda sobre el plan en algún mes, y al final de esos 3 meses el sobregasto <b>no se corrigió solo</b>.</p>
      <p>Se emite alerta cuando la probabilidad es <b>≥ 50%</b>. En las pruebas históricas (desde 2019) aproximadamente <b>2 de cada 3 alertas</b> se materializaron y se capturaron <b>3 de cada 4</b> sobregastos; el detalle actualizado está en las métricas del backtest de cada notebook.</p>
      <p><b>Rendimiento del modelo</b> (arriba del panel de alertas): de los <b>últimos 10 cortes ya evaluados</b> (un año de alertas, feb–nov), <b>Prec</b> = de las alertas emitidas, % que terminó en sobregasto; <b>Rec</b> = de los CeCos que sobregastaron, % que tenía alerta. Un corte se puede evaluar recién cuando pasan sus 3 meses de horizonte (el de mayo, con el corte de agosto). Al lado va el año en curso cuando ya tiene 3 cortes evaluados. Con el filtro de <b>Gerencia</b>, las cifras se calculan solo con los CeCos de esa gerencia (en naranjo si hay menos de 10 alertas: con tan pocos casos la cifra cambia mucho). No se muestra en enero ni diciembre.</p>
      <p>Solo se evalúan CeCos con plan anual sobre un monto mínimo.</p>
    </div>

    <div class="hsec">
      <h3>Patrones de clustering</h3>
      <div class="hdef">
        <div class="k">${PILL:sobregastador}</div><div>Gasta sistemáticamente sobre el plan, con desviación mensual estable.</div>
        <div class="k">${PILL:sobregastador volátil}</div><div>Gasta sobre el plan, con meses muy dispares (picos).</div>
        <div class="k">${PILL:neutral}</div><div>Gasta cerca del plan, de forma estable.</div>
        <div class="k">${PILL:volátil}</div><div>En el año gasta cerca del plan, pero con meses muy dispares que se compensan.</div>
        <div class="k">${PILL:ahorrador volátil}</div><div>Gasta bajo el plan, con meses muy dispares.</div>
        <div class="k">${PILL:ahorrador}</div><div>Gasta sistemáticamente bajo el plan.</div>
        <div class="k">${PILL:por definir}</div><div>El año en curso tiene menos de 3 meses de datos (enero y febrero): aún no se asigna patrón.</div>
        <div class="k"><span class="badge b-gray">menor</span></div><div>CeCo de bajo monto (&lt; US$15 mil/mes de plan y de real). No entrena el clustering; su patrón se asigna por cercanía.</div>
      </div>
    </div>

    <div class="hsec">
      <h3>Columnas del mapa</h3>
      <div class="hdef">
        <div class="k"><b>Sesgo</b></div><div>(Real − Plan) acumulado del año dividido por el gasto del año. <b>+0,20</b> = gastó ~20% sobre el plan; <b>−0,20</b> = ~20% bajo el plan. Se recortan los meses extremos para que un solo mes no domine.</div>
        <div class="k"><b>Volatilidad</b></div><div>Qué tanto varía la desviación de un mes a otro, relativa al gasto mensual. Mientras más alta, más dispares son los meses (picos y caídas).</div>
        <div class="k"><b>▲ ▼ →</b></div><div>Cambio del sesgo respecto del año anterior: ▲ empeora, ▼ mejora, → estable.</div>
        <div class="k"><b>Spike</b></div><div>Últimos 9 meses: barra <span style="color:#E05555">roja</span> = real sobre plan ese mes; <span style="color:#40B870">verde</span> = bajo plan. La altura es el monto real.</div>
        <div class="k"><b>🔔</b></div><div>El CeCo tiene alerta LightGBM activa.</div>
      </div>
    </div>

    <div class="hsec">
      <h3>Cómo usarlo</h3>
      <p><b>Clic</b> en una fila o tarjeta: ficha del CeCo a la derecha (pestañas <b>Scoring</b> y <b>Cluster</b>).</p>
      <p><b>Clic derecho</b>, o el botón <b>📋 Histórico</b>: historia completa del CeCo (real vs plan por año, líneas mensuales, evolución del patrón y clases de costo). En las barras del histórico, clic derecho muestra qué clases de costo explican ese mes.</p>
      <p><b>Gerencias</b> (arriba del mapa): resumen por gerencia; clic en una gerencia filtra todo el dashboard por ella. <b>Clic derecho</b> (o 📈) abre el análisis de la gerencia: evolución mensual Real vs Plan, qué CeCos explican la desviación y comparación con el año anterior a la misma fecha.</p>
      <p>Los filtros de gerencia, patrón y la búsqueda aplican al mapa y a las alertas. La probabilidad mínima aplica solo a las alertas.</p>
    </div>

    <div class="hsec full">
      <h3>Calendario y limitaciones</h3>
      <p><b>Enero y diciembre no emiten alertas</b>: son meses de cierre y apertura con provisiones que distorsionan el gasto. <b>Febrero</b> sí emite alertas, pero con solo 2 meses de datos del año su precisión histórica es menor: tomarlas con más cautela.</p>
      <p>El modelo se reentrena cada mes con toda la historia desde 2019. La probabilidad es una señal para priorizar la revisión, no una certeza: un CeCo sin alerta puede igual sobregastar por eventos que no estaban en los datos (contratos nuevos, fallas, reasignaciones).</p>
    </div>

  </div>
</div>

<!-- ══ BACKDROP ══════════════════════════════════════════════════════ -->
<div id="hist-backdrop" onclick="closeHist()"></div>

<!-- ══ PANEL HISTÓRICO — overlay centrado ══════════════════════════════ -->
<div id="hist-panel">
  <div class="hist-hdr">
    <div class="hist-hdr-left">
      <span class="hist-hdr-badge">Histórico</span>
      <div>
        <div class="hist-hdr-title" id="hist-title">—</div>
        <div class="hist-hdr-sub"   id="hist-sub">—</div>
      </div>
    </div>
    <div class="hist-hdr-actions">
      <button class="hist-close" onclick="closeHist()">✕ Cerrar</button>
    </div>
  </div>
  <div class="hist-tabs">
    <div class="htab act" id="ht-spark"   onclick="switchHistTab('spark')">📈 Real vs Plan anual</div>
    <div class="htab"     id="ht-lineas"  onclick="switchHistTab('lineas')">〰 Líneas mensual</div>
    <div class="htab"     id="ht-cluster" onclick="switchHistTab('cluster')">🔵 Evolución cluster</div>
    <div class="htab"     id="ht-clases"  onclick="switchHistTab('clases')">📊 Clases de costo</div>
  </div>
  <div class="hist-body" id="hist-body">
    <div style="color:#4B5563;font-size:12px;text-align:center;padding:40px;grid-column:1/-1">Selecciona un CeCo en el dashboard.</div>
  </div>
</div>

<!-- ══ PANEL GERENCIA — clic derecho en la vista Gerencias ══════════════ -->
<div id="ger-backdrop" onclick="closeGer()"></div>
<div id="ger-panel">
  <div class="hist-hdr">
    <div class="hist-hdr-left">
      <span class="hist-hdr-badge">Gerencia</span>
      <div>
        <div class="hist-hdr-title" id="ger-title">—</div>
        <div class="hist-hdr-sub"   id="ger-sub">—</div>
      </div>
    </div>
    <div class="hist-hdr-actions">
      <button class="hist-close" onclick="closeGer()">✕ Cerrar</button>
    </div>
  </div>
  <div class="hist-tabs">
    <div class="htab act" id="gt-mensual" onclick="switchGerTab('mensual')">📈 Mensual</div>
    <div class="htab"     id="gt-explica" onclick="switchGerTab('explica')">🎯 Qué explica la desviación</div>
    <div class="htab"     id="gt-yoy"     onclick="switchGerTab('yoy')">↔ vs año anterior</div>
  </div>
  <div class="hist-body single-col" id="ger-body"></div>
</div>

</div><!-- #root -->

<script>
// ══════════════════════════════════════════════════════════════
// ESCALADO A LA PANTALLA
// El diseño está calibrado para la ventana del notebook (BASE_W × BASE_H).
// En pantallas más grandes todo se agranda en la misma proporción.
// ══════════════════════════════════════════════════════════════
const BASE_W = 1536, BASE_H = 730;      // ← calibrar con la ventana del notebook
const ESCALA_MIN = 0.80, ESCALA_MAX = 2.0;
let UI_SCALE = 1;

function ajustarEscala() {
  const s = Math.min(window.innerWidth / BASE_W, window.innerHeight / BASE_H);
  UI_SCALE = Math.max(ESCALA_MIN, Math.min(ESCALA_MAX, s));
  const root = document.getElementById('root');
  root.style.transform = `scale(${UI_SCALE})`;
  root.style.width  = (window.innerWidth  / UI_SCALE) + 'px';
  root.style.height = (window.innerHeight / UI_SCALE) + 'px';
}
ajustarEscala();

let _tEscala;
window.addEventListener('resize', () => {
  clearTimeout(_tEscala);
  _tEscala = setTimeout(() => {
    ajustarEscala();
    if (histOpen) { const d = DATA.find(x => x.codigo === selId); if (d) renderHist(d); }
  }, 150);
});

// ══════════════════════════════════════════════════════════════
// DATOS
// ══════════════════════════════════════════════════════════════
const RAW_PROD    = __DATA_PROD__;
const RAW_STAFF   = __DATA_STAFF__;
const RAW_CLUSTER = __DATA_CLUSTER__;
const BT_PROD     = __BT_PROD__;       // backtest por corte: {cortes:[{a,m,n,tp,fp,fn,tn}]}
const BT_STAFF    = __BT_STAFF__;
const CLASE_COD   = __CLASE_COD__;     // nombre de clase → código
const CECO_CLASES = __CECO_CLASES__;   // CeCo → códigos de sus clases
const ELEM_SERIE  = __ELEM_SERIE__;    // CeCo → [[mes, real serv., plan serv., real mat., plan mat.]]

// Código de una clase a partir de su nombre. Algunos nombres vienen recortados
// (desglose mensual): se buscan por prefijo, primero entre las clases del CeCo.
const _COD_NOMBRE = Object.fromEntries(Object.entries(CLASE_COD).map(([n, c]) => [c, n]));
const _codCache = {};
function codClase(nombre, ceco) {
  if (!nombre) return '';
  if (CLASE_COD[nombre]) return CLASE_COD[nombre];
  const k = (ceco || '') + '|' + nombre;
  if (k in _codCache) return _codCache[k];
  const n = String(nombre).replace(/…$/, '');
  const buscar = codigos => codigos.filter(c => (_COD_NOMBRE[c] || '').startsWith(n));
  let cand = ceco && CECO_CLASES[ceco] ? buscar(CECO_CLASES[ceco]) : [];
  if (cand.length !== 1) cand = buscar(Object.keys(_COD_NOMBRE));
  return (_codCache[k] = cand.length === 1 ? cand[0] : '');
}
// HTML del código para poner junto al nombre (vacío si no se conoce)
function codHTML(nombre, ceco) {
  const c = codClase(nombre, ceco);
  return c ? `<span class="cod-cl">${c}</span>` : '';
}

// ── Índices por código ────────────────────────────────────────
const CL = {};
RAW_CLUSTER.forEach(r => { const c=(r['Centro de coste']||'').trim(); if(c) CL[c]=r; });
const SC = {};
RAW_PROD.forEach(r  => { const c=(r['Centro de coste']||'').trim(); if(c) SC[c]={r, modelo:'prod'}; });
RAW_STAFF.forEach(r => { const c=(r['Centro de coste']||'').trim(); if(c) SC[c]={r, modelo:'staff'}; });

const MES_CORTE = +(RAW_CLUSTER[0]?.mes_corte || RAW_PROD[0]?.mes_corte || RAW_STAFF[0]?.mes_corte || 0);
const GENERADO  = '__GENERADO__';

// ── Años del mapa: vienen del clustering (año_act / año_ant) ──────
// Respaldo 1: el mayor año con columna patron_AAAA
// Respaldo 2: el año del último mes de la serie de prod/staff
const _C0       = RAW_CLUSTER[0] || {};
const _añosPat  = Object.keys(_C0).filter(k => /^patron_\d{4}$/.test(k)).map(k => +k.slice(7)).sort((a,b) => a-b);
const _ultMesSc = (RAW_PROD[0]?.sparkM || RAW_STAFF[0]?.sparkM || []).slice(-1)[0] || '';
const AÑO_ACT   = +(_C0['año_act'] || _añosPat[_añosPat.length-1] || _ultMesSc.slice(0,4) || 0);
const AÑO_ANT   = +(_C0['año_ant'] || (AÑO_ACT ? AÑO_ACT - 1 : 0));
const N_MESES_ACT = +(_C0['n_meses_act'] || MES_CORTE || 0);   // meses con real en el año en curso
// Enero y diciembre: los modelos exportan JSON vacío (no hay scoring ese mes)
const SCORING_PAUSADO = (MES_CORTE === 1 || MES_CORTE === 12) && !RAW_PROD.length && !RAW_STAFF.length;

// Etiqueta única para "alerta sin disparo ni cronicidad" en prod y staff
// (los JSON de prod anteriores la llamaban "crónico")
const normEtq = e => e === 'crónico' ? 'alerta' : e;

// Fila unificada: clustering (mapa) + scoring LightGBM (alertas) si existe
function buildRow(codigo) {
  const s  = SC[codigo];
  const r  = s ? s.r : {};
  const cl = CL[codigo] || {};
  const pick = (a, b) => (a && a.length) ? a : (b || []);
  return {
    codigo,
    nombre:     (r['NombreCeCo'] || cl['nombre'] || '').slice(0,38),
    gerencia:   r['GerenciaNombre'] || cl['gerencia'] || '—',
    hasScore:   !!s,
    inCluster:  !!CL[codigo],
    bajoUmbral: !!cl['bajo_umbral'],
    motivo:     cl['motivo_clasif'] || '',
    prob:      +(r['prob']    || 0),
    thr:       +(r['THR_ger'] || 0.5),
    alerta:    +(r['alerta']  || 0),
    etiqueta:  s ? normEtq(r['etiqueta'] || 'sin alerta') : '—',
    disparo:   +(r['disparo'] || 0),
    cronico:   +(r['cronico_estructural'] || 0),
    ratio_ytd: +(r['ratio_ytd'] || 1),
    cumR:      +(r['cumR']  || 0),
    cumP:      +(r['cumP']  || 0),
    PlanA:     +(r['PlanA'] || 0),
    z_anom:    r['z_anom'] != null ? +r['z_anom'] : null,    // null: CeCo sin historia suficiente
    n_sobre:   +(r['n_años_sobregasto'] || 0),
    h_freq:    r['h_freq'] != null ? +r['h_freq'] : null,
    mes_corte: +(r['mes_corte'] || MES_CORTE || 0),
    modelo:    s ? s.modelo : 'cluster',
    sparkR:     pick(r['sparkR'],     cl['sparkR']),
    sparkP:     pick(r['sparkP'],     cl['sparkP']),
    sparkM:     pick(r['sparkM'],     cl['sparkM']),
    sparkClase: pick(r['sparkClase'], cl['sparkClase']),
    topClases:  pick(r['topClases'],  cl['topClases']),
    share_sin: r['share_sin_ppto_ytd'] ?? null,
    delta_cat: r['delta_cat']          ?? null,
    ratio_sa:  r['ratio_sobre_ahorro'] ?? null,
    patAnt: cl[`patron_${AÑO_ANT}`] || '—',
    patAct: cl[`patron_${AÑO_ACT}`] || '—',
    // volat puede venir vacía (null) con < 3 meses de datos en el año en curso
    // flecha de tendencia solo si hay sesgo en ambos años y el patrón actual está definido
    tendOk: cl[`sesgo_${AÑO_ANT}`] != null && cl[`sesgo_${AÑO_ACT}`] != null
            && (cl[`patron_${AÑO_ACT}`] || '—') !== 'por definir',
    sesgoAnt: +(cl[`sesgo_${AÑO_ANT}`] || 0), volatAnt: cl[`volat_${AÑO_ANT}`] != null ? +cl[`volat_${AÑO_ANT}`] : null,
    sesgoAct: +(cl[`sesgo_${AÑO_ACT}`] || 0), volatAct: cl[`volat_${AÑO_ACT}`] != null ? +cl[`volat_${AÑO_ACT}`] : null,
    trayectoria: cl['trayectoria'] || [],
    rMensAct: cl['r_mens_ytd'] != null
                  ? +cl['r_mens_ytd']
                  : +(cl[`R${AÑO_ACT}`] || 0) / Math.max(1, N_MESES_ACT || 1),
    _cl: cl,
  };
}

const CODIGOS = [...new Set([...Object.keys(CL), ...Object.keys(SC)])];
const DATA    = CODIGOS.map(buildRow);

// ── Siglas de gerencias ───────────────────────────────────────
// Búsqueda por nombre normalizado (sin tildes, minúsculas) para tolerar
// variaciones del CSV ("Gerencía", "de Aguas", mayúsculas, etc.)
const _normG = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();

const GER_SIGLA = {
  'gerencia planta concentradora'                   : 'GPLA',
  'gerencia fusion'                       : 'GFUS',
  'gerencia mina rajo'                            : 'GRAJ',
  'gerencia mina subterranea'         : 'GSUB',
  'gerencia desarrollo mina'                          : 'GDES',
  'gerencia de desarrollo mina'                      : 'GDES',
  'gerencia proyectos'                       : 'GPRY',
  'gerencia electrorrefinacion'                       : 'GELE',
  'gerencia mantenimiento y servicios' : 'GMAN',
  'gerencia servicios y mantenimiento'         : 'GMAN',
  'gerencia recursos hidricos'              : 'GHID',
  'gerencia de recursos hidricos'                 : 'GHID',
  'gerencia operaciones'                     : 'GOPE',
  'gerencia general'                         : 'GGEN',
  'gerencia administracion y finanzas'                  : 'GAF',
  'gerencia personas'                : 'GPER',
  'gerencia de personas'             : 'GPER',
  'gerencia salud'              : 'GSAL',
  'gerencia seguridad'   : 'GSEG',
  'gerencia geologia y planificacion'   : 'GGEO',
  'gerencia lixiviacion'        : 'GLIX',
};

const GER_NOMBRE = {
  GPLA : 'Gerencia Planta Concentradora',
  GFUS  : 'Gerencia Fusión',
  GRAJ : 'Gerencia Mina Rajo',
  GSUB: 'Gerencia Mina Subterránea',
  GDES : 'Gerencia Desarrollo Mina',
  GPRY   : 'Gerencia Proyectos',
  GELE : 'Gerencia Electrorrefinación',
  GMAN : 'Gerencia Mantenimiento y Servicios',
  GHID  : 'Gerencia Recursos Hídricos',
  GOPE  : 'Gerencia Operaciones',
  GGEN   : 'Gerencia General',
  GAF  : 'Gerencia Administración y Finanzas',
  GPER  : 'Gerencia Personas',
  GSAL : 'Gerencia Salud',
  GSEG : 'Gerencia Seguridad',
  GGEO : 'Gerencia Geología y Planificación',
  GLIX  : 'Gerencia Lixiviación',
};

// Sigla sola (tabla, tarjetas); si no está en el mapa, nombre sin "Gerencia "
function siglaGer(g) {
  return GER_SIGLA[_normG(g)] || (g || '—').replace('Gerencia ', '');
}
// Sigla + nombre oficial (filtro, detalle, histórico)
function etiquetaGer(g) {
  const s = GER_SIGLA[_normG(g)];
  return s ? `${s} · ${GER_NOMBRE[s]}` : (g || '—');
}

// ── chips header ──────────────────────────────────────────────
const mesCorte = MES_CORTE;
const _MESES_NOMBRE = ['','Enero','Febrero','Marzo','Abril','Mayo','Junio','Julio','Agosto','Septiembre','Octubre','Noviembre','Diciembre'];
document.getElementById('chip-corte').textContent   = mesCorte ? `${_MESES_NOMBRE[mesCorte]||'m'+mesCorte} ${AÑO_ACT||''}`.trim() : '—';
document.getElementById('chip-generado').textContent = GENERADO;
document.querySelectorAll('.y-act' ).forEach(e => e.textContent = AÑO_ACT || '—');
document.querySelectorAll('.y-ant' ).forEach(e => e.textContent = AÑO_ANT || '—');
document.querySelectorAll('.y-act2').forEach(e => e.textContent = AÑO_ACT ? String(AÑO_ACT).slice(-2) : '—');
document.getElementById('chip-modelos').textContent = [RAW_PROD.length&&'Prod', RAW_STAFF.length&&'Staff', RAW_CLUSTER.length&&'Clustering'].filter(Boolean).join(' + ') || '—';

// ══════════════════════════════════════════════════════════════
// ESTADO
// ══════════════════════════════════════════════════════════════
let selId=null, activeTab='score', histTab='spark', histOpen=false;
let fGer='all', fPat='all', fProb=0, fSearch='';

// ── Filtro gerencias ──────────────────────────────────────────
const gers = [...new Set(DATA.map(d=>d.gerencia).filter(g=>g&&g!=='—'))]
               .sort((a,b) => siglaGer(a).localeCompare(siglaGer(b)));
const sg   = document.getElementById('sel-ger');
sg.innerHTML = '<option value="all">Todas</option>';
gers.forEach(g => { const o=document.createElement('option'); o.value=g; o.textContent=etiquetaGer(g); sg.appendChild(o); });

sg.onchange = () => { fGer=sg.value; render(); };
document.getElementById('sel-pat').onchange  = e => { fPat=e.target.value; render(); };
document.getElementById('sel-prob').onchange = e => { fProb=parseFloat(e.target.value); render(); };
document.getElementById('search-ceco').addEventListener('input', e => { fSearch=e.target.value.trim().toLowerCase(); render(); });
document.getElementById('search-ceco').addEventListener('keydown', e => { if(e.key==='Escape'){ e.target.value=''; fSearch=''; render(); } });

// ══════════════════════════════════════════════════════════════
// HELPERS VISUALES
// ══════════════════════════════════════════════════════════════
const PCOL = {'sobregastador volátil':'#9C27B0','sobregastador':'#E24B4A','volátil':'#FF9800','neutral':'#4CAF50','ahorrador volátil':'#FFC107','ahorrador':'#2196F3','por definir':'#8B95A5'};
const PBG  = {'sobregastador volátil':'rgba(156,39,176,.15)','sobregastador':'rgba(226,75,74,.15)','volátil':'rgba(255,152,0,.15)','neutral':'rgba(76,175,80,.15)','ahorrador volátil':'rgba(255,193,7,.15)','ahorrador':'rgba(33,150,243,.15)','por definir':'rgba(139,149,165,.15)'};
const ECLS = {'DISPARO ★':'b-red','crónico estructural 🔴':'b-red','crónico estructural':'b-amber','alerta':'b-amber','sin alerta':'b-gray','crónico sin alerta ⚡':'b-gray'};

const pc  = p => p>=.8?'#E05555':p>=.6?'#CF8D3F':p>=.4?'#5AA3E8':'#6B7280';
const fmt = n => Math.abs(n)>=1e6?(n/1e6).toFixed(1)+'M':Math.abs(n)>=1e3?(n/1e3).toFixed(0)+'k':n.toFixed(0);
// Descripciones cortas (tooltips). El detalle completo está en la Guía.
const ETQ_DESC = {
  'DISPARO ★'             : 'Alerta con desviación YTD anómala para su propia historia. Revisar primero.',
  'crónico estructural 🔴' : 'Alerta en un CeCo con sobregasto en 2 o más de los últimos años: problema de fondo.',
  'alerta'                : 'Probabilidad ≥ 50% de deterioro del sobregasto en los próximos 3 meses.',
  'crónico sin alerta ⚡'  : 'Sin alerta para los próximos 3 meses, pero con historial de sobregasto. Vigilar.',
  'sin alerta'            : 'Probabilidad < 50% y sin historial crónico.',
};
const PAT_DESC = {
  'sobregastador'         : 'Gasta sistemáticamente sobre el plan, de forma estable.',
  'sobregastador volátil' : 'Gasta sobre el plan, con meses muy dispares.',
  'neutral'               : 'Gasta cerca del plan, de forma estable.',
  'volátil'               : 'Cerca del plan en el año, pero con meses muy dispares.',
  'ahorrador volátil'     : 'Gasta bajo el plan, con meses muy dispares.',
  'ahorrador'             : 'Gasta sistemáticamente bajo el plan.',
  'por definir'           : 'Menos de 3 meses de datos en el año: aún sin patrón.',
};
const badge   = e => `<span class="badge ${ECLS[e]||'b-gray'}" title="${ETQ_DESC[e]||''}">${e}</span>`;
const patPill = p => p&&p!=='—'?`<span class="pat-pill" title="${PAT_DESC[p]||''}" style="background:${PBG[p]||'rgba(107,114,128,.1)'};color:${PCOL[p]||'#6B7280'}">${p}</span>`:'';

function sparkBars(sR, sP, h=16) {
  if(!sR||!sR.length) return '<span style="color:#374151;font-size:10px">—</span>';
  const ref = sP&&sP.length ? sP.reduce((a,b)=>a+b,0)/sP.length : 1;
  const mx  = Math.max(...sR, ref, 1);
  return sR.slice(-9).map((v,i)=>{
    const hh   = Math.max(2, Math.round((v/mx)*h));
    const over = sP&&sP[sP.length-9+i]!=null ? v>sP[sP.length-9+i] : v>ref;
    return `<div class="sb" style="flex:1;height:${hh}px;background:${over?'#E05555':'#40B870'};opacity:.85;border-radius:1px 1px 0 0"></div>`;
  }).join('');
}

// ══════════════════════════════════════════════════════════════
// FILTRADO Y ORDEN
// ══════════════════════════════════════════════════════════════
// Filtros comunes a mapa y ranking: gerencia, patrón y búsqueda
// (la probabilidad mínima aplica solo al ranking de alertas)
function pasaFiltros(d) {
  return (fGer==='all' || d.gerencia===fGer) &&
         (fPat==='all' || d.patAct===fPat) &&
         (!fSearch || d.codigo.toLowerCase().includes(fSearch) || d.nombre.toLowerCase().includes(fSearch));
}
// Mapa central: solo CeCos del clustering
function filteredMapa() {
  return DATA.filter(d => d.inCluster && pasaFiltros(d));
}
// Orden: real mensual promedio del año en curso, de mayor a menor.
// Con clic en "Sesgo" se agrupan primero los de sesgo positivo (o negativo).
// Dentro del grupo que va primero, arriba quedan los que además se desviaron
// en ese mismo sentido en el último mes (sobregasto si es "+ primero", ahorro
// si es "− primero"); los que no, van al final de su grupo, pero siempre sobre
// el grupo de sesgo contrario. En cada subgrupo se mantiene el orden por real
// mensual. Los CeCos sin patrón en el año actual (sesgo "—") quedan al final.
let ordenSesgo = null;   // null = normal · 'pos' = positivos primero · 'neg' = negativos primero
const _MES_ULT = `${AÑO_ACT}-${String(MES_CORTE).padStart(2,'0')}`;
// Real − Plan del último mes (mes de corte); null si el CeCo no tiene ese mes
function desvUltMes(d) {
  const i = (d.sparkM || []).lastIndexOf(_MES_ULT);
  return i < 0 ? null : (+d.sparkR[i] || 0) - (+d.sparkP[i] || 0);
}
function grupoSesgo(d) {
  if (!ordenSesgo) return 0;
  if (d.patAct === '—') return 3;
  const pos = ordenSesgo === 'pos';
  if ((d.sesgoAct >= 0) !== pos) return 2;            // sesgo contrario
  const v = desvUltMes(d);
  return v !== null && (pos ? v > 0 : v < 0) ? 0 : 1; // último mes en el mismo sentido
}
function sorted(arr) {
  return [...arr].sort((a,b) => (grupoSesgo(a) - grupoSesgo(b)) || (b.rMensAct - a.rMensAct));
}
function toggleOrdenSesgo() {
  ordenSesgo = ordenSesgo === null ? 'pos' : ordenSesgo === 'pos' ? 'neg' : null;
  const th = document.getElementById('th-sesgo');
  th.classList.toggle('on', !!ordenSesgo);
  th.style.color = ordenSesgo === 'pos' ? '#E05555' : ordenSesgo === 'neg' ? '#40B870' : '';
  // La etiqueta "Orden:" del encabezado del panel indica el agrupamiento activo
  const ind = document.getElementById('orden-sesgo');
  ind.textContent = ordenSesgo === 'pos' ? 'sesgo + y sobregasto último mes primero · ' : ordenSesgo === 'neg' ? 'sesgo − y ahorro último mes primero · ' : '';
  ind.style.color = ordenSesgo === 'pos' ? '#E05555' : '#40B870';
  ind.style.fontWeight = '600';
  render();
}

// ══════════════════════════════════════════════════════════════
// KPIs
// ══════════════════════════════════════════════════════════════

// ══════════════════════════════════════════════════════════════
// RENDER TABLA — Clustering (panel central)
// ══════════════════════════════════════════════════════════════
function renderTable(rows) {
  const wrap = document.getElementById('tbl-rows');
  wrap.innerHTML = '';
  if(!rows.length){ wrap.innerHTML='<div class="no-data">Sin resultados.</div>'; return; }

  rows.forEach(d => {
    const row = document.createElement('div');
    row.className = 'trow'+(selId===d.codigo?' sel':'');
    const delta   = d.sesgoAct - d.sesgoAnt;
    const darr    = !d.tendOk ? '' : delta > 0.05 ? '▲' : delta < -0.05 ? '▼' : '→';
    const darrc   = delta > 0.05 ? '#E05555' : delta < -0.05 ? '#40B870' : '#6B7280';
    const sActSign = d.sesgoAct >= 0 ? '+' : '';
    const bMenor  = d.bajoUmbral
      ? `<span class="badge b-gray" title="${d.motivo}: no entrena el clustering, patrón asignado por centroide más cercano" style="margin-left:4px;font-size:8px;padding:1px 5px">menor</span>` : '';
    const bAlerta = d.alerta === 1
      ? `<span title="Alerta LightGBM (${Math.round(d.prob*100)}%)" style="margin-left:4px;font-size:9px">🔔</span>` : '';

    row.innerHTML = `
      <div class="tc" style="font-size:10px">
        <div style="font-weight:600;color:#E8EAF0">${d.codigo}${bMenor}${bAlerta} <span title="${etiquetaGer(d.gerencia)}" style="color:#4B5563;font-weight:600;font-size:9px">· ${siglaGer(d.gerencia)}</span></div>
        <div style="color:#6B7280;overflow:hidden;text-overflow:ellipsis;font-size:9px">${d.nombre}</div>
      </div>
      <div class="tc">${patPill(d.patAnt)}</div>
      <div class="tc">
        <div style="display:flex;align-items:center;gap:4px">
          <span style="color:${darrc};font-size:11px">${darr}</span>
          ${patPill(d.patAct)}
        </div>
      </div>
      <div class="tc" style="text-align:right;color:${d.sesgoAct>=0?'#E05555':'#40B870'};font-weight:600;font-size:10px">${d.patAct!=='—'?sActSign+d.sesgoAct.toFixed(2):'—'}</div>
      <div class="tc" style="text-align:right;color:#9CA3AF;font-size:10px">${d.patAct!=='—' && d.volatAct!=null ? d.volatAct.toFixed(2) : '—'}</div>
      <div class="tc"><div class="spark-row">${sparkBars(d.sparkR,d.sparkP,16)}</div></div>`;
    row.onclick       = () => sel(d.codigo);
    row.oncontextmenu = e => { e.preventDefault(); sel(d.codigo); openHist(d.codigo); };
    wrap.appendChild(row);
  });
}

// ══════════════════════════════════════════════════════════════
// RENDER RANKING — Alertas LightGBM (panel lateral)
// ══════════════════════════════════════════════════════════════
// ── Rendimiento del modelo (backtest) ───────────────────────────
// Ventana móvil: últimos 10 cortes ya evaluados (un año de alertas: feb–nov).
// Se suman aciertos y errores de los cortes y se calcula una sola precisión y
// un solo recall. Al lado, el año en curso cuando ya tiene 3 cortes evaluados.
const BT_VENTANA = 10, BT_MIN_AÑO = 3;
function _btSuma(cortes) {
  const t = cortes.reduce((s,c) => ({tp:s.tp+c.tp, fp:s.fp+c.fp, fn:s.fn+c.fn}), {tp:0, fp:0, fn:0});
  return {...t, n: cortes.length, al: t.tp + t.fp, pos: t.tp + t.fn,
          prec: t.tp + t.fp ? t.tp / (t.tp + t.fp) : null,
          rec:  t.tp + t.fn ? t.tp / (t.tp + t.fn) : null};
}
// Con el filtro de gerencia, los aciertos se cuentan solo con los CeCos de esa
// gerencia: la actual si el CeCo sigue en el mapa (lo mismo que muestra el
// filtro), si no, la que tenía en ese corte. Las gerencias se comparan por
// sigla (los nombres cambiaron entre años). null = el JSON no trae el detalle.
const _gKey = g => GER_SIGLA[_normG(g)] || _normG(g);
let _gerActual = null;
function _btCortesGer(bt, ger) {
  const cs = (bt && bt.cortes) || [];
  if (ger === 'all') return cs;
  if (cs.some(c => !c.det)) return null;
  if (!_gerActual) _gerActual = Object.fromEntries(DATA.map(d => [d.codigo, d.gerencia]));
  const k = _gKey(ger), gs = bt.gerencias || [];
  return cs.map(c => {
    let tp = 0, fp = 0, fn = 0;
    c.det.forEach(([cc, gi, y, a]) => {
      if (_gKey(_gerActual[cc] || gs[gi]) !== k) return;
      if (a && y) tp++; else if (a) fp++; else if (y) fn++;
    });
    return {a: c.a, m: c.m, tp, fp, fn};
  });
}
function _btResumen(bt, ger = 'all') {
  const base = _btCortesGer(bt, ger);
  if (base === null) return {sinDetalle: true};
  const cs = base.slice().sort((x,y) => x.a - y.a || x.m - y.m);
  if (!cs.length) return null;
  const ven = cs.slice(-BT_VENTANA), act = cs.filter(c => c.a === AÑO_ACT);
  return {ven: _btSuma(ven), ini: ven[0], fin: ven[ven.length-1],
          año: act.length >= BT_MIN_AÑO ? _btSuma(act) : null, nAño: act.length};
}
function renderRankPerf() {
  const box = document.getElementById('rank-perf');
  const mesExcluido = (MES_CORTE === 1 || MES_CORTE === 12);
  const filas = [['PROD', _btResumen(BT_PROD, fGer)], ['Staff', _btResumen(BT_STAFF, fGer)]].filter(x => x[1]);
  if (mesExcluido || !filas.length) { box.style.display = 'none'; return; }
  const pct = v => v == null ? '—' : Math.round(v*100) + '%';
  const mes = c => `${_MES_ABR[c.m].toLowerCase()} ${c.a}`;
  const conGer = fGer !== 'all';
  if (filas.every(x => x[1].sinDetalle)) {
    box.innerHTML = `<div class="rp-t">Rendimiento del modelo · ${siglaGer(fGer)}</div>
      <div style="font-size:10px;color:#6B7280">Para ver el rendimiento por gerencia, vuelve a correr los modelos con las celdas de exportación actualizadas.</div>`;
    box.style.display = ''; return;
  }
  const r0 = filas.find(x => !x[1].sinDetalle)[1];
  const POCAS = 10;   // con menos alertas que esto, la precisión cambia mucho con un caso
  const celda = (x, quien) => {
    if (!x.al && !x.pos) return `<span style="color:#4B5563">sin CeCos ${conGer ? 'de esta gerencia ' : ''}en el modelo</span>`;
    return `<span title="${tip(x, quien)}">Prec <b>${pct(x.prec)}</b> · Rec <b>${pct(x.rec)}</b>`
      + (conGer && x.al < POCAS ? ` <span style="color:#CF8D3F" title="Solo ${x.al} alertas: cifra poco estable">· ${x.al} alertas</span>` : '')
      + '</span>';
  };
  const tip = (x, quien) => `${quien}: ${x.al} alertas, ${x.tp} se cumplieron (precisión). `
    + `${x.pos} CeCos sobregastaron, ${x.tp} tenían alerta (recall). ${x.n} cortes.`;
  box.innerHTML = `<div class="rp-t" title="Precisión: de las alertas emitidas, qué % terminó en sobregasto. Recall: de los CeCos que sobregastaron, a qué % se alertó. Un corte se evalúa cuando pasaron sus 3 meses de horizonte.">
      <div>Rendimiento del modelo${conGer ? ' · <b style="color:#CF8D3F">' + siglaGer(fGer) + '</b>' : ''}</div><span>últimos ${r0.ven.n} cortes · ${mes(r0.ini)} – ${mes(r0.fin)}</span></div>
    <table>${filas.map(([m, r]) => r.sinDetalle
      ? `<tr><td class="rp-m">${m}</td><td colspan="2" style="color:#4B5563">sin detalle por gerencia (actualizar notebook)</td></tr>`
      : `<tr>
      <td class="rp-m">${m}</td>
      <td>${celda(r.ven, 'Últimos ' + r.ven.n + ' cortes')}</td>
      <td class="rp-a">${r.año
          ? ((r.año.al || r.año.pos) ? `<span title="${tip(r.año, String(AÑO_ACT))}">${AÑO_ACT} (${r.año.n} cortes): <b>${pct(r.año.prec)}</b> · <b>${pct(r.año.rec)}</b>`
              + (conGer && r.año.al < POCAS ? ` <span style="color:#CF8D3F" title="Solo ${r.año.al} alertas: cifra poco estable">· ${r.año.al} al.</span>` : '') + '</span>' : '')
          : `${AÑO_ACT}: ${r.nAño} de ${BT_MIN_AÑO} cortes evaluados`}</td></tr>`).join('')}</table>`;
  box.style.display = '';
}

function renderRank() {
  const wrap = document.getElementById('rank-cards');
  wrap.innerHTML = '';
  renderRankPerf();

  // Alertas LightGBM (prod + staff) con los filtros comunes + prob. mínima
  const todas   = DATA.filter(d => d.hasScore && d.alerta === 1);
  const alertas = todas
    .filter(pasaFiltros)
    .filter(d => d.prob >= fProb)
    .sort((a,b) => b.prob - a.prob);

  const hayFiltro = fGer!=='all' || fPat!=='all' || fSearch || fProb>0;
  document.getElementById('rank-n').textContent =
    hayFiltro ? `${alertas.length} de ${todas.length}` : `${alertas.length} alertas`;

  if(!alertas.length) {
    const mesExcluido = (MES_CORTE === 1 || MES_CORTE === 12);
    wrap.innerHTML = mesExcluido
      ? '<div class="no-data" style="font-size:10px;line-height:1.5">Sin alertas en enero y diciembre<br>(meses de cierre y apertura).<br>El scoring se reanuda en febrero.</div>'
      : todas.length
        ? '<div class="no-data" style="font-size:10px">Ninguna alerta cumple los filtros.</div>'
        : '<div class="no-data" style="font-size:10px">Sin alertas activas.</div>';
    return;
  }

  alertas.forEach(d => {
    const card = document.createElement('div');
    card.className = 'rcard'+(selId===d.codigo?' rsel':'');
    card.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:2px">
        <span class="rcard-code">${d.codigo} <span title="${etiquetaGer(d.gerencia)}" style="font-size:9px;color:#4B5563;font-weight:400">${siglaGer(d.gerencia)} · ${d.modelo}</span></span>
        <span style="font-size:12px;font-weight:700;color:${pc(d.prob)}">${Math.round(d.prob*100)}%</span>
      </div>
      <div class="rcard-name">${d.nombre}</div>
      <div class="rcard-meta" style="gap:3px;margin-bottom:3px">${badge(d.etiqueta)}</div>
      <div class="rcard-meta">${patPill(d.patAct)}</div>
      <div class="mini-bars">${sparkBars(d.sparkR,d.sparkP,18)}</div>`;
    card.onclick       = () => sel(d.codigo);
    card.oncontextmenu = e => { e.preventDefault(); sel(d.codigo); openHist(d.codigo); };
    wrap.appendChild(card);
  });
}

// ══════════════════════════════════════════════════════════════
// SELECCIÓN Y DETALLE
// ══════════════════════════════════════════════════════════════
function sel(codigo) {
  selId = selId===codigo ? null : codigo;
  render();
  const d = DATA.find(x=>x.codigo===selId);
  if(d) {
    renderDetail(d);
    document.getElementById('btn-hist').style.display = 'block';
    document.getElementById('btn-hist').classList.toggle('active', histOpen);
    if(histOpen) renderHist(d);
  } else {
    document.getElementById('dhdr').textContent = '— Selecciona un CeCo —';
    document.getElementById('dbody').innerHTML  = '<div style="color:#4B5563;font-size:11px;padding:14px 4px;text-align:center">Haz clic en una fila para ver el perfil.</div>';
    document.getElementById('btn-hist').style.display = 'none';
  }
}

function switchTab(tab) {
  activeTab = tab;
  document.getElementById('tab-score').classList.toggle('act', tab==='score');
  document.getElementById('tab-clus').classList.toggle('act',  tab==='clus');
  const d = DATA.find(x=>x.codigo===selId);
  if(d) renderDetail(d);
}

function renderDetail(d) {
  document.getElementById('dhdr').textContent = d.codigo+' · '+d.nombre.slice(0,16);
  const body = document.getElementById('dbody');
  if(activeTab==='score' && !d.hasScore) {
    body.innerHTML = `
      <div style="margin-bottom:7px">
        <div style="font-size:11px;font-weight:600;color:#E8EAF0">${d.nombre}</div>
        <div style="font-size:10px;color:#6B7280;margin-top:1px">${etiquetaGer(d.gerencia)}</div>
      </div>
      <div style="color:#6B7280;font-size:11px;padding:10px 4px;line-height:1.5">
        ${SCORING_PAUSADO
          ? 'Scoring pausado: en enero y diciembre no se emiten alertas (meses de cierre y apertura). Se reanuda con el corte de febrero.<br>'
          : 'Sin scoring LightGBM: este CeCo no está en los modelos prod ni staff.<br>'}
        Revisa su comportamiento en la pestaña <b style="color:#5AA3E8">Cluster</b>.
      </div>
      <div class="sec">Spike mensual</div>
      <div style="display:flex;gap:1px;align-items:flex-end;height:28px">${sparkBars(d.sparkR,d.sparkP,28)}</div>`;
    return;
  }
  if(activeTab==='score') {
    const pct = d.cumP>0?((d.cumR/d.cumP-1)*100).toFixed(1):'—';
    const rc  = d.ratio_ytd>=1.1?'#E05555':d.ratio_ytd>=1?'#CF8D3F':'#40B870';
    const staffExtra = d.share_sin!==null ? `
      <div class="sec">Indicadores staff</div>
      <div class="mr"><span class="ml">Sin presupuesto</span><span class="mv" style="color:${d.share_sin>.2?'#CF8D3F':'#9CA3AF'}">${(d.share_sin*100).toFixed(1)}%</span></div>
      <div class="mr"><span class="ml">Δ categoría</span><span class="mv" style="color:${d.delta_cat>0?'#E05555':'#9CA3AF'}">${d.delta_cat!=null?(d.delta_cat>0?'+':'')+d.delta_cat.toFixed(1):'—'}</span></div>` : '';
    body.innerHTML = `
      <div style="margin-bottom:7px">
        <div style="font-size:11px;font-weight:600;color:#E8EAF0">${d.nombre}</div>
        <div style="font-size:10px;color:#6B7280;margin-top:1px">${etiquetaGer(d.gerencia)} · <span style="color:#4B5563">${d.modelo}</span></div>
      </div>
      <div class="sec">Scoring</div>
      <div class="cs">
        <div class="csb">
          <div class="cy" style="color:#CF8D3F">Prob. sobregasto</div>
          <div class="cp" style="color:${pc(d.prob)}">${Math.round(d.prob*100)}%</div>
          <div class="cd" style="color:#6B7280">THR: ${(d.thr*100).toFixed(0)}%</div>
          <div style="margin-top:4px">${badge(d.etiqueta)}</div>
        </div>
        <div class="csb">
          <div class="cy" style="color:#5AA3E8">YTD vs Plan</div>
          <div class="cp" style="color:${rc}">${d.ratio_ytd.toFixed(2)}</div>
          <div class="cd" style="color:${rc}">${pct!=='—'?(parseFloat(pct)>0?'+':'')+pct+'%':'—'}</div>
          <div style="margin-top:4px;font-size:10px;color:#6B7280" title="Desviación YTD respecto de su propia historia (en desviaciones típicas)">z: ${d.z_anom!=null ? d.z_anom.toFixed(1) : '— (sin historia)'}</div>
        </div>
      </div>
      <div class="sec">Perfil</div>
      <div class="mr"><span class="ml">Plan anual</span><span class="mv">$${fmt(d.PlanA)}</span></div>
      <div class="mr"><span class="ml">Real YTD</span><span class="mv" style="color:${d.cumR>d.cumP?'#CF8D3F':'#9CA3AF'}">$${fmt(d.cumR)}</span></div>
      <div class="mr"><span class="ml">Freq. hist.</span><span class="mv">${d.h_freq!=null?Math.round(d.h_freq*100)+'%':'—'}</span></div>
      <div class="mr"><span class="ml" title="Años con sobregasto ≥ 10% entre los 3 últimos años cerrados y el año en curso">Años sobre plan (3a + YTD)</span><span class="mv" style="color:${d.n_sobre>=2?'#CF8D3F':'#9CA3AF'}">${d.n_sobre}/4</span></div>
      ${staffExtra}
      <div class="sec">Spike mensual</div>
      <div style="display:flex;gap:1px;align-items:flex-end;height:28px;margin-bottom:3px">${sparkBars(d.sparkR,d.sparkP,28)}</div>
      <div style="display:flex;gap:8px;font-size:9px;color:#4B5563">
        <span>■ <span style="color:#E05555">sobre</span></span>
        <span>■ <span style="color:#40B870">bajo</span></span>
      </div>`;
  } else {
    const hasCluster = d.patAnt!=='—'||d.patAct!=='—';
    if(!hasCluster){ body.innerHTML='<div style="color:#4B5563;font-size:11px;padding:14px 4px;text-align:center">Sin datos de clustering.</div>'; return; }
    const delta = d.sesgoAct-d.sesgoAnt;
    const darr  = !d.tendOk ? '·' : delta>.05?'▲':delta<-.05?'▼':'→';
    const dcol  = delta>.05?'#E05555':delta<-.05?'#40B870':'#9CA3AF';
    const cl    = d._cl;
    const _desv  = a => (+cl[`P${a}`]>0) ? ((cl[`R${a}`]/cl[`P${a}`]-1)*100).toFixed(1)+'%' : '—';
    const desvAnt = _desv(AÑO_ANT);
    const desvAct = _desv(AÑO_ACT);
    body.innerHTML = `
      <div style="margin-bottom:7px">
        <div style="font-size:12px;font-weight:600;color:#E8EAF0">${d.nombre}</div>
        <div style="font-size:10px;color:#6B7280;margin-top:1px">${etiquetaGer(d.gerencia)}</div>
      </div>
      <div class="sec">Patrón ${AÑO_ANT} → ${AÑO_ACT}</div>
      <div class="cs">
        <div class="csb">
          <div class="cy" style="color:#5AA3E8">${AÑO_ANT} · Cierre</div>
          <div style="margin:4px 0">${patPill(d.patAnt)}</div>
          <div style="font-size:10px;color:${d.sesgoAnt>=0?'#E05555':'#40B870'}">sesgo ${(d.sesgoAnt>=0?'+':'')+d.sesgoAnt.toFixed(3)}</div>
          <div style="font-size:10px;color:${parseFloat(desvAnt)>0?'#E05555':'#40B870'};margin-top:2px">${desvAnt}</div>
        </div>
        <div style="display:flex;align-items:center;padding:0 2px"><span style="font-size:14px;color:${dcol}">${darr}</span></div>
        <div class="csb">
          <div class="cy" style="color:#CF8D3F">${AÑO_ACT} · ${N_MESES_ACT && N_MESES_ACT < 12 ? 'YTD' : 'Cierre'}</div>
          <div style="margin:4px 0">${patPill(d.patAct)}</div>
          <div style="font-size:10px;color:${d.sesgoAct>=0?'#E05555':'#40B870'}">sesgo ${(d.sesgoAct>=0?'+':'')+d.sesgoAct.toFixed(3)}</div>
          <div style="font-size:10px;color:${parseFloat(desvAct)>0?'#E05555':'#40B870'};margin-top:2px">${desvAct}</div>
        </div>
      </div>`;
  }
}

// ══════════════════════════════════════════════════════════════
// PANEL HISTÓRICO
// ══════════════════════════════════════════════════════════════
function toggleHist() {
  const d = DATA.find(x=>x.codigo===selId);
  if(!d) return;
  histOpen ? closeHist() : openHist(d.codigo);
}

function openHist(codigo) {
  const d = DATA.find(x=>x.codigo===codigo);
  if(!d) return;
  histOpen = true;
  if(selId !== codigo) { selId = codigo; render(); renderDetail(d); }
  document.getElementById('hist-backdrop').classList.add('open');
  document.getElementById('hist-panel').classList.add('open');
  document.getElementById('btn-hist').classList.add('active');
  document.getElementById('slide-main').classList.add('blurred');
  document.getElementById('hist-title').textContent = d.codigo+' — '+d.nombre;
  document.getElementById('hist-sub').textContent   = etiquetaGer(d.gerencia)+' · '+d.modelo;
  renderHist(d);
}

function closeHist() {
  histOpen = false;
  document.getElementById('hist-backdrop').classList.remove('open');
  document.getElementById('hist-panel').classList.remove('open');
  document.getElementById('btn-hist').classList.remove('active');
  document.getElementById('slide-main').classList.remove('blurred');
}

document.addEventListener('keydown', e => {
  if(e.key!=='Escape') return;
  if(helpOpen) closeHelp(); else if(histOpen) closeHist(); else if(gerOpen) closeGer();
});

// ══════════════════════════════════════════════════════════════
// GUÍA DE USO
// ══════════════════════════════════════════════════════════════
let helpOpen = false;
(function initHelp(){
  // Píldoras de patrones con los mismos colores del mapa
  const body = document.querySelector('#help-panel .help-body');
  body.innerHTML = body.innerHTML.replace(/\$\{PILL:([^}]+)\}/g, (_, p) => patPill(p));
  const hc = document.getElementById('help-corte');
  if(hc) hc.textContent = document.getElementById('chip-corte').textContent;
})();
function openHelp(){
  helpOpen = true;
  document.getElementById('help-backdrop').classList.add('open');
  document.getElementById('help-panel').classList.add('open');
}
function closeHelp(){
  helpOpen = false;
  document.getElementById('help-backdrop').classList.remove('open');
  document.getElementById('help-panel').classList.remove('open');
}

// ══════════════════════════════════════════════════════════════
// VISTA POR GERENCIA
// ══════════════════════════════════════════════════════════════
let vista = 'cecos';
function setVista(v){
  vista = v;
  document.getElementById('vt-cecos').classList.toggle('act', v==='cecos');
  document.getElementById('vt-ger').classList.toggle('act',   v==='ger');
  document.getElementById('tit-cecos').style.display   = v==='cecos' ? '' : 'none';
  document.getElementById('tit-ger').style.display     = v==='ger'   ? '' : 'none';
  document.getElementById('meta-orden').style.display  = 'none';   // la etiqueta "Orden: …" no se muestra
  document.querySelector('.col-hdr').style.display     = v==='cecos' ? '' : 'none';
  document.getElementById('col-hdr-ger').style.display = v==='ger'   ? '' : 'none';
  document.getElementById('search-ceco').placeholder   = v==='cecos' ? 'Buscar CeCo o nombre...' : 'Buscar gerencia...';
  render();
}

// CeCos que el extractor no pudo homologar (gerencia "Sin homologar"): no se muestran
// como gerencia ni suman al total división. Siguen visibles en la vista CeCos.
const _sinHomologar = g => _normG(g) === 'sin homologar';
function resumenGerencias(){
  const g = {};
  DATA.forEach(d => {
    if(!d.gerencia || d.gerencia==='—' || _sinHomologar(d.gerencia)) return;
    const k = d.gerencia;
    if(!g[k]) g[k] = {ger:k, cecos:0, eval:0, alertas:0, disparo:0, cronico:0, sobreg:0, R:0, P:0};
    const x = g[k];
    if(d.inCluster){
      x.cecos++;
      if(d.patAct==='sobregastador' || d.patAct==='sobregastador volátil') x.sobreg++;
      x.R += +(d._cl[`R${AÑO_ACT}`] || 0);
      x.P += +(d._cl[`P${AÑO_ACT}`] || 0);
    }
    if(d.hasScore){
      x.eval++;
      if(d.alerta===1){
        x.alertas++;
        if(d.etiqueta==='DISPARO ★')              x.disparo++;
        if(d.etiqueta==='crónico estructural 🔴') x.cronico++;
      }
    }
  });
  return Object.values(g);
}

function renderGerencias(){
  const wrap = document.getElementById('tbl-rows');
  wrap.innerHTML = '';
  const q = fSearch;
  let rows = resumenGerencias()
    .filter(x => !q || x.ger.toLowerCase().includes(q) || siglaGer(x.ger).toLowerCase().includes(q) || etiquetaGer(x.ger).toLowerCase().includes(q))
    .sort((a,b) => (b.R-b.P) - (a.R-a.P));
  if(!rows.length){ wrap.innerHTML='<div class="no-data">Sin resultados.</div>'; return; }

  const pausado = SCORING_PAUSADO;
  // En enero y febrero el patrón del año en curso aún está "por definir"
  const patDef  = DATA.some(d => d.inCluster && d.patAct!=='—' && d.patAct!=='por definir');
  const cnt  = v => pausado ? '<span style="color:#4B5563">—</span>' : (v ? v : '<span style="color:#374151">0</span>');
  const usd  = v => (v<0?'−':'')+'$'+fmt(Math.abs(v));
  const fila = (x, total) => {
    const desv = x.R - x.P;
    const ejec = x.P > 0 ? x.R / x.P : null;
    const cD   = desv > 0 ? '#E05555' : '#40B870';
    const cE   = ejec==null ? '#6B7280' : ejec>1.05 ? '#E05555' : ejec<0.95 ? '#40B870' : '#9CA3AF';
    const pctS = x.cecos ? Math.round(x.sobreg/x.cecos*100) : 0;
    const row  = document.createElement('div');
    row.className = 'grow' + (total ? ' gtot' : '');
    row.innerHTML = `
      <div class="tc" style="font-size:10px">
        ${total ? '<div style="font-weight:600;color:#E8EAF0">Total división<span class="ger-open" title="Análisis de la división">📈</span></div>'
                : `<div style="font-weight:600;color:#E8EAF0">${siglaGer(x.ger)}<span class="ger-open" title="Análisis de la gerencia (o clic derecho en la fila)">📈</span></div>
                   <div style="color:#6B7280;font-size:9px;overflow:hidden;text-overflow:ellipsis">${etiquetaGer(x.ger).replace(/^[A-Z]+ · /,'')}</div>`}
      </div>
      <div class="tc num" style="color:#9CA3AF">${x.cecos}</div>
      <div class="tc num" style="font-weight:600;color:${x.alertas&&!pausado?'#CF8D3F':'#9CA3AF'}">${cnt(x.alertas)}</div>
      <div class="tc num" style="color:${x.disparo&&!pausado?'#E05555':'#9CA3AF'}">${cnt(x.disparo)}</div>
      <div class="tc num" style="color:${x.cronico&&!pausado?'#E05555':'#9CA3AF'}">${cnt(x.cronico)}</div>
      <div class="tc num" style="color:#9CA3AF" title="${patDef ? x.sobreg+' de '+x.cecos+' CeCos' : 'Patrón del año aún por definir (< 3 meses)'}">${patDef ? x.sobreg+' <span style="color:#4B5563;font-size:9px">('+pctS+'%)</span>' : '<span style="color:#4B5563">—</span>'}</div>
      <div class="tc num" style="color:#9CA3AF">$${fmt(x.R)}</div>
      <div class="tc num" style="font-weight:600;color:${cD}">${desv>0?'+':''}${usd(desv)}</div>
      <div class="tc num" style="color:${cE}">${ejec==null?'—':Math.round(ejec*100)+'%'}</div>`;
    const gKey = total ? GER_TODAS : x.ger;
    if(!total){
      row.title   = 'Clic: filtrar el dashboard por esta gerencia · Clic derecho o 📈: análisis de la gerencia';
      row.onclick = () => { fGer = x.ger; document.getElementById('sel-ger').value = x.ger; setVista('cecos'); };
    } else {
      row.title   = 'Clic derecho o 📈: análisis de toda la división';
    }
    row.oncontextmenu = e => { e.preventDefault(); openGer(gKey); };
    row.querySelector('.ger-open').onclick = e => { e.stopPropagation(); openGer(gKey); };
    wrap.appendChild(row);
  };
  rows.forEach(x => fila(x, false));
  if(!q){
    const T = rows.reduce((a,x) => { for(const k of ['cecos','alertas','disparo','cronico','sobreg','R','P']) a[k]+=x[k]; return a; },
                          {cecos:0,alertas:0,disparo:0,cronico:0,sobreg:0,R:0,P:0});
    fila(T, true);
  }
}

// ══════════════════════════════════════════════════════════════
// PANEL DE GERENCIA — clic derecho (o 📈) en la vista Gerencias
//   · Mensual: Real vs Plan por mes y desviación acumulada vs año anterior
//   · Qué explica la desviación: CeCos que más suman / compensan
//   · vs año anterior: mismo período (ene → mes de corte) en ambos años
// Usa las series mensuales del clustering (mismos montos que la tabla).
// ══════════════════════════════════════════════════════════════
let gerOpen = false, gerSel = null, gerTab = 'mensual';
let gerElem = 'T';   // pestaña Mensual: 'T' total · 'S' servicios de terceros · 'M' materiales
const _ELEM_NOM = {T: 'Total', S: 'Servicios de Terceros', M: 'Materiales'};
const GER_TODAS = '__todas__';
const _MES_ABR  = ['','Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic'];
const _usd  = v => (v<0?'−':'')+'$'+fmt(Math.abs(v));
const _usdS = v => (v>0?'+':v<0?'−':'')+'$'+fmt(Math.abs(v));
const _cDev = v => v > 0 ? '#E05555' : v < 0 ? '#40B870' : '#9CA3AF';
// Período acumulado: "Ene" con corte en enero, "Ene–Ago" con corte en agosto
const _perTxt = N => N > 1 ? `Ene–${_MES_ABR[N]}` : 'Ene';
const _pct  = (r,p) => p > 0 ? Math.round(r/p*100)+'%' : '—';
const _mk   = (a,m) => `${a}-${String(m).padStart(2,'0')}`;
const _nMes = () => N_MESES_ACT || MES_CORTE || 12;

function cecosGer(g) {
  return DATA.filter(d => d.inCluster && d.gerencia && d.gerencia !== '—' && !_sinHomologar(d.gerencia)
                         && (g === GER_TODAS || d.gerencia === g));
}
// Serie mensual {AAAA-MM: {r, p}} sumando los CeCos de la lista
function serieMensual(lista, elem) {
  const s = {};
  if (elem === 'S' || elem === 'M') {               // solo un elemento (desde ELEM_SERIE)
    const o = elem === 'S' ? 1 : 3;
    lista.forEach(d => (ELEM_SERIE[d.codigo] || []).forEach(f => {
      const x = s[f[0]] || (s[f[0]] = {r:0, p:0}); x.r += f[o]; x.p += f[o+1];
    }));
    return s;
  }
  lista.forEach(d => {
    const M = d._cl.sparkM || [], R = d._cl.sparkR || [], P = d._cl.sparkP || [];
    M.forEach((k,i) => { const x = s[k] || (s[k] = {r:0, p:0}); x.r += +R[i] || 0; x.p += +P[i] || 0; });
  });
  return s;
}
// Acumulado enero → mes 'hasta' de un año
function acumulado(serie, año, hasta) {
  let r = 0, p = 0;
  for (let m = 1; m <= hasta; m++) { const x = serie[_mk(año, m)]; if (x) { r += x.r; p += x.p; } }
  return {r, p};
}

function openGer(g) {
  gerSel = g; gerOpen = true;
  const lista = cecosGer(g);
  const N = _nMes();
  const a = acumulado(serieMensual(lista), AÑO_ACT, N);
  document.getElementById('ger-title').textContent = g === GER_TODAS ? 'Total división' : etiquetaGer(g);
  document.getElementById('ger-sub').innerHTML =
    `${lista.length} CeCos · Real YTD $${fmt(a.r)} · Desv. YTD <b style="color:${_cDev(a.r-a.p)}">${_usdS(a.r-a.p)}</b>`
    + ` · Ejec. ${_pct(a.r, a.p)} · ${_perTxt(N)} ${AÑO_ACT}`;
  document.getElementById('ger-backdrop').classList.add('open');
  document.getElementById('ger-panel').classList.add('open');
  document.getElementById('slide-main').classList.add('blurred');
  renderGerPanel();
}
function closeGer() {
  gerOpen = false;
  document.getElementById('ger-backdrop').classList.remove('open');
  document.getElementById('ger-panel').classList.remove('open');
  if (!histOpen) document.getElementById('slide-main').classList.remove('blurred');
}
function switchGerTab(t) {
  gerTab = t;
  ['mensual','explica','yoy'].forEach(x => document.getElementById('gt-'+x).classList.toggle('act', x === t));
  renderGerPanel();
}
// Desde el panel de gerencia, abrir el detalle de un CeCo
function gerAbrirCeco(codigo) { closeGer(); openHist(codigo); }

function renderGerPanel() {
  const body = document.getElementById('ger-body');
  const lista = cecosGer(gerSel);
  if (!lista.length) { body.innerHTML = '<div class="no-data">Sin CeCos en el mapa para esta gerencia.</div>'; return; }
  if (gerTab === 'mensual') renderGerMensual(lista, body);
  if (gerTab === 'explica') renderGerExplica(lista, body);
  if (gerTab === 'yoy')     renderGerYoY(lista, body);
  body.querySelectorAll('[data-ceco]').forEach(el => el.onclick = () => gerAbrirCeco(el.dataset.ceco));
}

// Marcas del eje Y "redondas"
function _ticks(min, max, n=4) {
  if (min === max) { max = min + 1; }
  const paso0 = (max - min) / n, pot = Math.pow(10, Math.floor(Math.log10(paso0)));
  const paso = [1,2,2.5,5,10].map(f => f*pot).find(s => s >= paso0) || paso0;
  // De la marca bajo el mínimo a la marca sobre el máximo: el gráfico nunca se sale del área
  const ini = Math.floor(min/paso), fin = Math.ceil(max/paso);
  const t = []; for (let k = ini; k <= fin; k++) t.push(+(k*paso).toFixed(6));
  return t;
}
const _card = (titulo, html, extra='') =>
  `<div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:12px 14px;${extra}">
     <div style="font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em;margin-bottom:8px">${titulo}</div>${html}</div>`;

// ── Pestaña 1: Mensual ──────────────────────────────────────────
function renderGerMensual(lista, body) {
  const N = _nMes();
  const hayElem = Object.keys(ELEM_SERIE).length > 0;
  if (!hayElem) gerElem = 'T';
  const S = serieMensual(lista, gerElem);
  const nomE = gerElem === 'T' ? '' : ` · ${_ELEM_NOM[gerElem]}`;
  // Selector Total / Servicios de Terceros / Materiales, con la desviación a la fecha de cada uno
  const selector = !hayElem ? '' : '<div class="ger-elem">' + ['T','S','M'].map(e => {
      const a = acumulado(serieMensual(lista, e), AÑO_ACT, N), v = a.r - a.p;
      return `<div class="${e === gerElem ? 'act' : ''}" onclick="gerElem='${e}';renderGerPanel()">
        <div class="ge-t">${_ELEM_NOM[e]}</div>
        <div class="ge-v" style="color:${_cDev(v)}">${_usdS(v)}</div>
        <div class="ge-s">Real $${fmt(a.r)} · Plan $${fmt(a.p)} · Ejec. ${_pct(a.r, a.p)}</div></div>`;
    }).join('') + '</div>';
  const meses = [...Array(N)].map((_,i) => i+1);
  const act = meses.map(m => S[_mk(AÑO_ACT,m)] || {r:0,p:0});

  // Gráfico 1: barras Real (color según desvío) sobre Plan (gris) por mes
  const W = 1000, H = 230, L = 64, Rm = 10, T = 12, B = 26;
  const maxV = Math.max(1, ...act.map(x => Math.max(x.r, x.p)));
  const minV = Math.min(0, ...act.map(x => Math.min(x.r, x.p)));
  const tk = _ticks(minV, maxV), y0 = tk[0], y1 = tk[tk.length-1];
  const Y = v => T + (H-T-B) * (1 - (v - y0) / (y1 - y0));
  const bw = (W-L-Rm) / 12;
  let g1 = tk.map(v => `<line x1="${L}" x2="${W-Rm}" y1="${Y(v)}" y2="${Y(v)}" stroke="#1E2A3C" stroke-width="1"/>
                        <text x="${L-6}" y="${Y(v)+3}" text-anchor="end" font-size="10" fill="#4B5563">${_usd(v)}</text>`).join('');
  for (let m = 1; m <= 12; m++) {
    const x = L + (m-1)*bw;
    g1 += `<text x="${x+bw/2}" y="${H-8}" text-anchor="middle" font-size="10" fill="${m<=N?'#9CA3AF':'#374151'}">${_MES_ABR[m]}</text>`;
    if (m > N) continue;
    const d = act[m-1], c = d.r > d.p ? '#E05555' : '#40B870';
    const yP = Y(Math.max(d.p,0)), yR = Y(Math.max(d.r,0));
    g1 += `<g><title>${_MES_ABR[m]} ${AÑO_ACT} · Real $${fmt(d.r)} · Plan $${fmt(d.p)} · Desv. ${_usdS(d.r-d.p)} · Ejec. ${_pct(d.r,d.p)}</title>
             <rect x="${x+bw*0.14}" y="${yP}" width="${bw*0.72}" height="${Math.max(0,Y(0)-yP)}" fill="#2A3348" rx="2"/>
             <rect x="${x+bw*0.30}" y="${yR}" width="${bw*0.40}" height="${Math.max(0,Y(0)-yR)}" fill="${c}" opacity=".9" rx="2"/></g>`;
  }

  // Gráfico 2: desviación acumulada (Real − Plan) año anterior vs año en curso
  const acum = (año, hasta) => { let s = 0; return [...Array(hasta)].map((_,i) => { const x = S[_mk(año,i+1)] || {r:0,p:0}; s += x.r - x.p; return s; }); };
  const cAnt = acum(AÑO_ANT, 12), cAct = acum(AÑO_ACT, N);
  const hayAnt = Object.keys(S).some(k => k.startsWith(AÑO_ANT+'-'));
  const vals = [...(hayAnt ? cAnt : []), ...cAct, 0];
  const tk2 = _ticks(Math.min(...vals), Math.max(...vals)), z0 = tk2[0], z1 = tk2[tk2.length-1];
  const H2 = 210, Y2 = v => T + (H2-T-B) * (1 - (v - z0) / (z1 - z0));
  const X2 = m => L + (m-0.5)*bw;
  const linea = (arr, col, dash) => arr.length ? `<polyline fill="none" stroke="${col}" stroke-width="2.2" ${dash?'stroke-dasharray="5 4"':''} points="${arr.map((v,i)=>`${X2(i+1)},${Y2(v)}`).join(' ')}"/>`
      + arr.map((v,i)=>`<circle cx="${X2(i+1)}" cy="${Y2(v)}" r="3.2" fill="${col}"><title>${_MES_ABR[i+1]} · desv. acumulada ${_usdS(v)}</title></circle>`).join('') : '';
  let g2 = tk2.map(v => `<line x1="${L}" x2="${W-Rm}" y1="${Y2(v)}" y2="${Y2(v)}" stroke="${v===0?'#3A4D68':'#1E2A3C'}" stroke-width="1"/>
                         <text x="${L-6}" y="${Y2(v)+3}" text-anchor="end" font-size="10" fill="#4B5563">${_usdS(v)}</text>`).join('');
  for (let m = 1; m <= 12; m++) g2 += `<text x="${X2(m)}" y="${H2-8}" text-anchor="middle" font-size="10" fill="#9CA3AF">${_MES_ABR[m]}</text>`;
  g2 += (hayAnt ? linea(cAnt, '#9CA3AF', true) : '') + linea(cAct, '#CF8D3F', false);

  // Tabla mensual del año en curso
  let acc = 0;
  const filas = act.map((d,i) => { acc += d.r - d.p; return `<tr>
      <td>${_MES_ABR[i+1]}</td><td class="n">$${fmt(d.r)}</td><td class="n">$${fmt(d.p)}</td>
      <td class="n" style="color:${_cDev(d.r-d.p)};font-weight:600">${_usdS(d.r-d.p)}</td>
      <td class="n">${_pct(d.r,d.p)}</td><td class="n" style="color:${_cDev(acc)}">${_usdS(acc)}</td></tr>`; }).join('');

  body.className = 'hist-body single-col';
  body.innerHTML = selector +
    _card(`Real vs Plan por mes — ${AÑO_ACT}${nomE}`,
      `<svg viewBox="0 0 ${W} ${H}" style="width:100%;display:block">${g1}</svg>
       <div class="ger-ley"><span><i style="background:#2A3348"></i>Plan</span><span><i style="background:#E05555"></i>Real sobre plan</span><span><i style="background:#40B870"></i>Real bajo plan</span></div>`)
    + _card(`Desviación acumulada (Real − Plan) — ${AÑO_ACT} vs ${AÑO_ANT}${nomE}`,
      `<svg viewBox="0 0 ${W} ${H2}" style="width:100%;display:block">${g2}</svg>
       <div class="ger-ley"><span><i style="background:#CF8D3F"></i>${AÑO_ACT}</span>${hayAnt?`<span><i style="background:#9CA3AF"></i>${AÑO_ANT} (año completo)</span>`:''}
       <span style="color:#4B5563">Sobre cero = sobregasto acumulado · si la línea ${AÑO_ACT} sube más rápido que la de ${AÑO_ANT}, la gerencia viene empeorando</span></div>`)
    + _card(`Detalle mensual — ${AÑO_ACT}${nomE}`,
      `<table class="ger-tbl"><thead><tr><th>Mes</th><th class="n">Real</th><th class="n">Plan</th><th class="n">Desv.</th><th class="n">Ejec.</th><th class="n">Desv. acumulada</th></tr></thead><tbody>${filas}</tbody></table>`);
}

// ── Pestaña 2: Qué explica la desviación ───────────────────────
function renderGerExplica(lista, body) {
  const filas = lista.map(d => {
    const r = +(d._cl[`R${AÑO_ACT}`] || 0), p = +(d._cl[`P${AÑO_ACT}`] || 0);
    return {d, r, p, v: r - p};
  });
  const pos = filas.filter(x => x.v > 0).sort((a,b) => b.v - a.v);
  const neg = filas.filter(x => x.v < 0).sort((a,b) => a.v - b.v);
  const bPos = pos.reduce((s,x) => s + x.v, 0), bNeg = neg.reduce((s,x) => s + x.v, 0);
  const neto = bPos + bNeg;
  const maxAbs = Math.max(1, ...filas.map(x => Math.abs(x.v)));
  const TOP = 12;
  const top3 = pos.slice(0,3).reduce((s,x) => s + x.v, 0);

  const filaCeco = (x, bruto) => {
    const d = x.d, c = _cDev(x.v), w = Math.max(1.5, Math.abs(x.v)/maxAbs*100);
    const bell = d.alerta === 1 ? ` <span title="Alerta LightGBM (${Math.round(d.prob*100)}%)">🔔</span>` : '';
    return `<div class="ger-ceco" data-ceco="${d.codigo}" title="Clic: ver el detalle de ${d.codigo}">
      <div class="gc-id"><b>${d.codigo}</b>${bell}<span>${d.nombre}</span></div>
      <div class="gc-pat">${patPill(d.patAct)}</div>
      <div class="gc-bar"><div style="width:${w}%;background:${c}"></div></div>
      <div class="gc-v" style="color:${c}">${_usdS(x.v)}</div>
      <div class="gc-p">${bruto ? Math.round(x.v/bruto*100)+'%' : '—'}</div></div>`;
  };
  const columna = (titulo, arr, bruto, vacio) =>
    _card(titulo, (arr.length ? arr.slice(0,TOP).map(x => filaCeco(x, bruto)).join('') : `<div class="no-data">${vacio}</div>`)
      + (arr.length > TOP ? `<div style="font-size:10px;color:#4B5563;padding:6px 2px 0">+ ${arr.length-TOP} CeCos más (${_usdS(arr.slice(TOP).reduce((s,x)=>s+x.v,0))})</div>` : ''));

  const kpi = (lbl, val, col, sub) => `<div style="flex:1;background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:10px 14px">
      <div style="font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em">${lbl}</div>
      <div style="font-size:18px;font-weight:600;color:${col};margin-top:4px">${val}</div><div style="font-size:10px;color:#6B7280;margin-top:2px">${sub}</div></div>`;

  body.className = 'hist-body single-col';
  body.innerHTML =
    `<div style="display:flex;gap:10px">
       ${kpi('Sobregasto bruto', _usdS(bPos), '#E05555', `${pos.length} CeCos sobre plan`)}
       ${kpi('Ahorro bruto', _usdS(bNeg), '#40B870', `${neg.length} CeCos bajo plan`)}
       ${kpi('Desviación neta YTD', _usdS(neto), _cDev(neto), bPos ? `Los 3 primeros explican el ${Math.round(top3/bPos*100)}% del sobregasto bruto` : '—')}
     </div>
     <div style="font-size:10px;color:#6B7280;padding:0 2px">Real − Plan acumulado ${_perTxt(_nMes()).toLowerCase()} ${AÑO_ACT}. El % es sobre el sobregasto (o ahorro) bruto de la gerencia: una desviación neta pequeña puede esconder un sobregasto grande compensado por ahorros. Clic en un CeCo para ver su detalle.</div>
     <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px">
       ${columna('Qué suma al sobregasto', pos, bPos, 'Ningún CeCo sobre plan.')}
       ${columna('Qué compensa (ahorro)', neg, bNeg, 'Ningún CeCo bajo plan.')}
     </div>
     ${_gerClasesHTML(lista)}`;
  // Clic en una clase: despliega los CeCos que la explican
  body.querySelectorAll('.ger-cls').forEach(el => el.onclick = () => {
    el.classList.toggle('open');
    const sub = el.nextElementSibling;
    if (sub && sub.classList.contains('gcl-sub')) sub.classList.toggle('open');
  });
}

// Misma lectura, pero por clase de costo (suma de todos los CeCos de la gerencia)
const _escH = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
function _gerClasesHTML(lista) {
  const conDato = lista.filter(d => Array.isArray(d._cl.clasesYTD));
  if (!conDato.length)
    return _card('Por clase de costo', `<div class="no-data">Este dashboard se generó con un data_cluster.json sin el detalle por clase.
      Vuelve a ejecutar el notebook de Clustering (celda de exportación actualizada) y regenera el dashboard.</div>`);

  const agg = new Map();
  conDato.forEach(d => d._cl.clasesYTD.forEach(c => {
    const v = (+c.r || 0) - (+c.p || 0);
    if (!agg.has(c.c)) agg.set(c.c, {clase: c.c, v: 0, cecos: []});
    const a = agg.get(c.c);
    a.v += v;
    if (v !== 0) a.cecos.push({d, v});
  }));
  const clases = [...agg.values()].filter(x => Math.round(x.v) !== 0);
  const pos = clases.filter(x => x.v > 0).sort((a,b) => b.v - a.v);
  const neg = clases.filter(x => x.v < 0).sort((a,b) => a.v - b.v);
  const bPos = pos.reduce((s,x) => s + x.v, 0), bNeg = neg.reduce((s,x) => s + x.v, 0);
  const maxAbs = Math.max(1, ...clases.map(x => Math.abs(x.v)));
  const TOP = 12, TOP_SUB = 8;

  const subLista = x => {
    const arr = x.cecos.slice().sort((a,b) => Math.abs(b.v) - Math.abs(a.v));
    const maxS = Math.max(1, ...arr.map(y => Math.abs(y.v)));
    const filas = arr.slice(0, TOP_SUB).map(y => {
      const c = _cDev(y.v), w = Math.max(1.5, Math.abs(y.v)/maxS*100);
      return `<div class="ger-ceco" data-ceco="${y.d.codigo}" title="Clic: ver el detalle de ${y.d.codigo}">
        <div class="gc-id"><b>${y.d.codigo}</b><span>${y.d.nombre}</span></div>
        <div class="gc-bar"><div style="width:${w}%;background:${c}"></div></div>
        <div class="gc-v" style="color:${c}">${_usdS(y.v)}</div>
        <div class="gc-p">${String(Math.round(y.v/x.v*100)).replace('-','−')}%</div></div>`;
    }).join('');
    const resto = arr.slice(TOP_SUB);
    return `<div class="gcl-sub">${filas}${resto.length
      ? `<div class="gcl-mas">+ ${resto.length} CeCos más (${_usdS(resto.reduce((s,y)=>s+y.v,0))})</div>` : ''}</div>`;
  };
  const filaClase = (x, bruto) => {
    const c = _cDev(x.v), w = Math.max(1.5, Math.abs(x.v)/maxAbs*100), n = x.cecos.length;
    return `<div class="ger-ceco ger-cls" title="Clic: ver qué CeCos explican esta clase">
      <div class="gc-id" title="${_escH(x.clase)}"><span class="gcl-car">▶</span>${codHTML(x.clase)}<b>${_escH(x.clase)}</b></div>
      <div class="gcl-n">${n} CeCo${n === 1 ? '' : 's'}</div>
      <div class="gc-bar"><div style="width:${w}%;background:${c}"></div></div>
      <div class="gc-v" style="color:${c}">${_usdS(x.v)}</div>
      <div class="gc-p">${bruto ? Math.round(x.v/bruto*100)+'%' : '—'}</div></div>` + subLista(x);
  };
  const columna = (titulo, arr, bruto, vacio) =>
    _card(titulo, (arr.length ? arr.slice(0,TOP).map(x => filaClase(x, bruto)).join('') : `<div class="no-data">${vacio}</div>`)
      + (arr.length > TOP ? `<div style="font-size:10px;color:#4B5563;padding:6px 2px 0">+ ${arr.length-TOP} clases más (${_usdS(arr.slice(TOP).reduce((s,x)=>s+x.v,0))})</div>` : ''));

  return `<div style="font-size:10px;color:#6B7280;padding:4px 2px 0;border-top:0.5px solid #1E2A3C">
      <b style="color:#9CA3AF">Por clase de costo</b> · Sobregasto bruto por clase ${_usdS(bPos)} · ahorro bruto ${_usdS(bNeg)} · neto ${_usdS(bPos+bNeg)}.
      Los brutos por clase son menores que los por CeCo: dentro de una clase, el sobregasto de unos CeCos se compensa con el ahorro de otros.
      Clic en una clase para ver los CeCos que la explican (el % es sobre la desviación de la clase; puede pasar de 100% si otros CeCos la compensan).</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px">
      ${columna('Clases que suman al sobregasto', pos, bPos, 'Ninguna clase sobre plan.')}
      ${columna('Clases que compensan (ahorro)', neg, bNeg, 'Ninguna clase bajo plan.')}
    </div>`;
}

// ── Pestaña 3: vs año anterior, a la misma fecha ───────────────
function renderGerYoY(lista, body) {
  const N = _nMes(), per = _perTxt(N);
  const S = serieMensual(lista);
  const a0 = acumulado(S, AÑO_ANT, N), a1 = acumulado(S, AÑO_ACT, N);
  const d0 = a0.r - a0.p, d1 = a1.r - a1.p, dd = d1 - d0;
  const hayAnt = a0.r !== 0 || a0.p !== 0;

  const bloque = (año, x) => {
    const dv = x.r - x.p;
    return `<div style="flex:1;background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:12px 14px">
      <div style="font-size:12px;font-weight:600;color:#E8EAF0;margin-bottom:8px">${per} ${año}</div>
      <div class="ger-kv"><span>Real</span><b>$${fmt(x.r)}</b></div>
      <div class="ger-kv"><span>Plan</span><b>$${fmt(x.p)}</b></div>
      <div class="ger-kv"><span>Desviación</span><b style="color:${_cDev(dv)}">${_usdS(dv)}</b></div>
      <div class="ger-kv"><span>Ejecución</span><b>${_pct(x.r, x.p)}</b></div></div>`;
  };
  const cambio = !hayAnt ? '<div style="font-size:12px;color:#9CA3AF">Sin datos del año anterior para comparar.</div>'
    : `<div style="font-size:22px;font-weight:600;color:${_cDev(dd)}">${dd>0?'▲':dd<0?'▼':'→'} ${_usdS(dd)}</div>
       <div style="font-size:11px;color:#9CA3AF;margin-top:4px">${dd>0?'Más sobregasto (o menos ahorro) que el año anterior a la misma fecha':dd<0?'Mejor que el año anterior a la misma fecha':'Igual que el año anterior'}</div>`;

  // CeCos con mayor cambio de desviación
  const filas = lista.map(d => {
    const s = serieMensual([d]);
    const x0 = acumulado(s, AÑO_ANT, N), x1 = acumulado(s, AÑO_ACT, N);
    return {d, v0: x0.r - x0.p, v1: x1.r - x1.p, nuevo: x0.r === 0 && x0.p === 0};
  }).map(x => ({...x, dv: x.v1 - x.v0})).filter(x => x.dv !== 0)
    .sort((a,b) => Math.abs(b.dv) - Math.abs(a.dv)).slice(0, 15);
  const tabla = filas.map(x => `<tr class="ger-tr" data-ceco="${x.d.codigo}" title="Clic: ver el detalle de ${x.d.codigo}">
      <td><b>${x.d.codigo}</b> <span style="color:#6B7280;font-size:9px">${x.d.nombre}</span>${x.nuevo?' <span class="badge b-gray" style="font-size:8px;padding:1px 5px">nuevo</span>':''}</td>
      <td>${patPill(x.d.patAnt)}</td><td>${patPill(x.d.patAct)}</td>
      <td class="n" style="color:${_cDev(x.v0)}">${_usdS(x.v0)}</td>
      <td class="n" style="color:${_cDev(x.v1)}">${_usdS(x.v1)}</td>
      <td class="n" style="color:${_cDev(x.dv)};font-weight:600">${x.dv>0?'▲':'▼'} ${_usdS(x.dv)}</td></tr>`).join('');

  body.className = 'hist-body single-col';
  body.innerHTML =
    `<div style="display:flex;gap:10px;align-items:stretch">
       ${bloque(AÑO_ANT, a0)}${bloque(AÑO_ACT, a1)}
       ${_card('Cambio en la desviación', cambio, 'flex:1')}
     </div>`
    + _card(`CeCos con mayor cambio — desviación ${per} ${AÑO_ANT} vs ${AÑO_ACT}`,
        filas.length ? `<table class="ger-tbl"><thead><tr><th>CeCo</th><th>Patrón ${AÑO_ANT}</th><th>Patrón ${AÑO_ACT}</th>
          <th class="n">Desv. ${AÑO_ANT}</th><th class="n">Desv. ${AÑO_ACT}</th><th class="n">Cambio</th></tr></thead><tbody>${tabla}</tbody></table>
          <div style="font-size:10px;color:#4B5563;padding-top:6px">Mismo período en ambos años (${per}). ▲ = empeora (más sobregasto o menos ahorro). Clic en un CeCo para ver su detalle.</div>`
        : '<div class="no-data">Sin cambios.</div>');
}

function switchHistTab(tab) {
  histTab = tab;
  ['spark','lineas','cluster','clases'].forEach(t => {
    const el = document.getElementById('ht-'+t);
    if(el) el.classList.toggle('act', t===tab);
  });
  const d = DATA.find(x=>x.codigo===selId);
  if(d) renderHist(d);
}

function renderHist(d) {
  const body = document.getElementById('hist-body');
  body.className = 'hist-body';
  if(histTab==='spark')   renderHistSpark(d, body);
  if(histTab==='lineas')  renderHistLineas(d, body);
  if(histTab==='cluster') renderHistCluster(d, body);
  if(histTab==='clases')  renderHistClases(d, body);
}

// ── Tab 1: Real vs Plan año a año — eje central + popup torta ──────────

// ── Popup de torta (singleton) ───────────────────────────────────────────
(function() {
  let _popup = null;

  window._closePiePopup = function() {
    if (_popup) { _popup.remove(); _popup = null; }
  };

  document.addEventListener('click', function(e) {
    if (_popup && !_popup.contains(e.target)) window._closePiePopup();
  });

  window._showPiePopup = function(e, mesLabel, top3, sobre) {
    window._closePiePopup();
    if (!top3 || !top3.length) return;

    const COLS_SOBRE = ['#9C27B0', '#E05555', '#888888'];
    const COLS_AHORRO = ['#1A3A6B', '#5AA3E8', '#888888'];
    const COLS = sobre ? COLS_SOBRE : COLS_AHORRO;

    const total = top3.reduce(function(s, t) { return s + Math.abs(t.p || 0); }, 0);
    if (total === 0) return;

    // Crear popup
    var pop = document.createElement('div');
    pop.style.cssText = [
      'position:fixed',
      'z-index:99999',
      'background:#141924',
      'border:0.5px solid #2A3348',
      'border-radius:10px',
      'box-shadow:0 12px 40px rgba(0,0,0,.8)',
      'padding:14px 16px',
      'width:240px',
      'font-family:Segoe UI,system-ui,sans-serif',
    ].join(';');

    // Posición — evitar salir de pantalla
    var vw = window.innerWidth, vh = window.innerHeight;
    var s  = UI_SCALE;
    var pw = 255 * s, ph = 320 * s;
    var px = e.clientX + 14, py = e.clientY - 14;
    if (px + pw > vw) px = e.clientX - pw - 3;
    if (py + ph > vh) py = Math.max(10, vh - ph - 5);
    pop.style.left = px + 'px';
    pop.style.top  = py + 'px';
    pop.style.transform       = 'scale(' + s + ')';
    pop.style.transformOrigin = 'top left';

    // Título
    var tit = document.createElement('div');
    tit.style.cssText = 'display:flex;justify-content:space-between;align-items:center;margin-bottom:10px';
    var titTxt = document.createElement('span');
    titTxt.style.cssText = 'font-size:11px;font-weight:600;color:#E8EAF0';
    titTxt.textContent = mesLabel;
    var titX = document.createElement('span');
    titX.style.cssText = 'font-size:11px;color:#6B7280;cursor:pointer;padding:0 4px';
    titX.textContent = '✕';
    titX.onclick = window._closePiePopup;
    tit.appendChild(titTxt);
    tit.appendChild(titX);
    pop.appendChild(tit);

    // Canvas
    var cv = document.createElement('canvas');
    cv.width = 130; cv.height = 130;
    cv.style.cssText = 'display:block;margin:0 auto 12px';
    pop.appendChild(cv);

    // Leyenda
    var leg = document.createElement('div');
    leg.style.cssText = 'display:flex;flex-direction:column;gap:6px';
    top3.forEach(function(t, i) {
      var pctStr = (t.p >= 0 ? '+' : '') + parseFloat(t.p || 0).toFixed(1) + '%';
      var row = document.createElement('div');
      row.style.cssText = 'display:flex;align-items:center;gap:7px;font-size:10px;color:#D1D5DB';

      var dot = document.createElement('span');
      dot.style.cssText = 'display:inline-block;width:9px;height:9px;border-radius:2px;flex-shrink:0;background:' + (COLS[i] || '#555');

      var nom = document.createElement('span');
      nom.style.cssText = 'flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:10px';
      var cod = t.cod || codClase(t.c, selId);
      if (cod) {
        var sc = document.createElement('span');
        sc.className = 'cod-cl';
        sc.textContent = cod;
        nom.appendChild(sc);
      }
      nom.appendChild(document.createTextNode(t.c || '—'));

      var pct = document.createElement('span');
      pct.style.cssText = 'font-weight:700;flex-shrink:0;color:' + ((t.p || 0) > 0 ? '#E05555' : '#5AA3E8');
      pct.textContent = pctStr;

      row.appendChild(dot);
      row.appendChild(nom);
      row.appendChild(pct);
      leg.appendChild(row);
    });
    pop.appendChild(leg);

    _popup = pop;
    document.body.appendChild(pop);

    // Dibujar torta con RAF
    requestAnimationFrame(function() {
      var ctx = cv.getContext('2d');
      var cx = 65, cy = 65, r = 56, rIn = 24;
      var angle = -Math.PI / 2;

      top3.forEach(function(t, i) {
        var slice = (Math.abs(t.p || 0) / total) * 2 * Math.PI;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.arc(cx, cy, r, angle, angle + slice);
        ctx.closePath();
        ctx.fillStyle = COLS[i] || '#555555';
        ctx.fill();
        ctx.strokeStyle = '#141924';
        ctx.lineWidth = 1.5;
        ctx.stroke();
        angle += slice;
      });

      // Hueco central
      ctx.beginPath();
      ctx.arc(cx, cy, rIn, 0, 2 * Math.PI);
      ctx.fillStyle = '#141924';
      ctx.fill();

      // Texto central
      var pct0 = Math.abs(top3[0].p || 0).toFixed(0) + '%';
      ctx.fillStyle = '#E8EAF0';
      ctx.font = 'bold 14px Segoe UI,system-ui,sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(pct0, cx, cy - 5);
      ctx.fillStyle = '#6B7280';
      ctx.font = '8px Segoe UI,system-ui,sans-serif';
      ctx.fillText('dom.', cx, cy + 9);
    });
  };
})();

function renderHistSpark(d, body) {
  body.className = 'hist-body single-col';
  if (!d.sparkM || !d.sparkM.length) {
    body.innerHTML = '<div class="no-data">Sin datos mensuales históricos.</div>';
    return;
  }

  // Agrupar por año
  var byYear = {};
  d.sparkM.forEach(function(m, i) {
    var año = m.split('-')[0];
    if (!byYear[año]) byYear[año] = { r:[], p:[], m:[] };
    byYear[año].r.push(d.sparkR[i] || 0);
    byYear[año].p.push(d.sparkP[i] || 0);
    byYear[año].m.push(m);
  });

  // Índice de clase por mes
  var claseIdx = {};
  if (d.sparkClase && d.sparkClase.length)
    d.sparkClase.forEach(function(c) { claseIdx[c.m] = c; });

  var años  = Object.keys(byYear).sort().reverse();
  var MESES = ['','Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic'];

  // Escala global por desviación
  var maxDesv = 1;
  años.forEach(function(a) {
    byYear[a].r.forEach(function(rv, i) {
      var dev = Math.abs(rv - byYear[a].p[i]);
      if (dev > maxDesv) maxDesv = dev;
    });
  });

  var HALF_H = 110;
  var BAR_W  = 34;

  var C_SOBRE_DOM  = '#9C27B0';
  var C_SOBRE_REST = '#E05555';
  var C_AHORRO_DOM = '#1A3A6B';
  var C_AHORRO_REST= '#5AA3E8';
  var C_EJE        = '#2A3348';

  // Construir HTML sin handlers inline
  var html = '<div style="margin-bottom:10px;display:flex;gap:12px;flex-wrap:wrap;font-size:10px;color:#9CA3AF;align-items:center">'
    + '<span><span style="display:inline-block;width:9px;height:9px;background:' + C_SOBRE_DOM + ';border-radius:2px;margin-right:3px"></span>Dom. sobregasto</span>'
    + '<span><span style="display:inline-block;width:9px;height:9px;background:' + C_SOBRE_REST + ';border-radius:2px;margin-right:3px"></span>Resto sobregasto</span>'
    + '<span><span style="display:inline-block;width:9px;height:9px;background:' + C_AHORRO_DOM + ';border-radius:2px;margin-right:3px"></span>Dom. ahorro</span>'
    + '<span><span style="display:inline-block;width:9px;height:9px;background:' + C_AHORRO_REST + ';border-radius:2px;margin-right:3px"></span>Resto ahorro</span>'
    + '<span style="color:#4B5563;font-size:9px">· Clic derecho en barra → desglose por clase</span>'
    + '</div>';

  años.forEach(function(año) {
    var yd     = byYear[año];
    var totalR = yd.r.reduce(function(a,b){return a+b;},0);
    var totalP = yd.p.reduce(function(a,b){return a+b;},0);
    var desv   = totalP > 0 ? ((totalR/totalP - 1)*100) : 0;
    var dc     = desv > 5 ? C_SOBRE_DOM : desv < -5 ? C_AHORRO_REST : '#9CA3AF';
    var ds     = (desv >= 0 ? '+' : '') + desv.toFixed(1) + '%';
    var minW   = yd.r.length * BAR_W;

    html += '<div style="margin-bottom:32px">'
      + '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;padding-bottom:5px;border-bottom:0.5px solid #1E2A3C">'
      + '<span style="font-size:14px;font-weight:700;color:#D1D5DB">' + año + '</span>'
      + '<span style="font-size:10px;color:#6B7280">Plan <b style="color:#D1D5DB">$' + fmt(totalP) + '</b>'
      + ' · Real <b style="color:' + dc + '">$' + fmt(totalR) + '</b>'
      + ' · <b style="color:' + dc + '">' + ds + '</b></span>'
      + '</div>'
      + '<div style="overflow-x:auto"><div style="min-width:' + minW + 'px">'
      + '<div style="font-size:8px;color:#6B7280;margin-bottom:2px">▲ Sobregasto</div>'
      + '<div class="spark-year-wrap" style="position:relative;height:' + (HALF_H*2+2) + 'px">'
      + '<div style="position:absolute;top:' + HALF_H + 'px;left:0;right:0;height:2px;background:' + C_EJE + ';z-index:2"></div>'
      + '<div class="spark-bars-row" style="position:absolute;inset:0;display:flex;gap:2px">';

    yd.r.forEach(function(rv, i) {
      var pv    = yd.p[i] || 0;
      var dev   = rv - pv;
      var absD  = Math.abs(dev);
      var sobre = dev >= 0;
      var cl    = claseIdx[yd.m[i]];

      var domFrac = 0.6;
      if (cl && cl.top3 && cl.top3.length) {
        var p0  = Math.abs(cl.top3[0].p || 0);
        var tot = cl.top3.reduce(function(s,x){return s+Math.abs(x.p||0);},0);
        if (tot > 0) domFrac = p0 / tot;
      }

      var hTotal = Math.max(2, Math.round((absD / maxDesv) * HALF_H));
      var hDom   = Math.round(hTotal * domFrac);
      var hRest  = Math.max(0, hTotal - hDom);
      var cDom   = sobre ? C_SOBRE_DOM  : C_AHORRO_DOM;
      var cRest  = sobre ? C_SOBRE_REST : C_AHORRO_REST;
      var mes    = parseInt(yd.m[i].split('-')[1]);
      var mesNom = MESES[mes] || '';
      var tip    = mesNom + ' ' + año + ': ' + (dev>=0?'+':'') + '$' + fmt(dev) + ' · clic derecho para desglose';

      // data-* attributes para el evento
      var top3str = cl && cl.top3 ? JSON.stringify(cl.top3) : '[]';

      html += '<div class="spark-bar-col" style="flex:1;min-width:' + BAR_W + 'px;position:relative;cursor:context-menu" '
        + 'title="' + tip + '" '
        + 'data-sobre="' + (sobre?1:0) + '" '
        + 'data-mes="' + mesNom + ' ' + año + '" '
        + 'data-dev="' + dev.toFixed(0) + '" '
        + 'data-top3=\'' + top3str.replace(/'/g,'&apos;') + '\'>';

      if (sobre) {
        html += '<div style="position:absolute;bottom:' + (HALF_H+1) + 'px;left:15%;right:15%;height:' + hTotal + 'px;border-radius:2px 2px 0 0;overflow:hidden;display:flex;flex-direction:column">'
          + '<div style="flex:none;height:' + hDom  + 'px;background:' + cDom  + '"></div>'
          + '<div style="flex:none;height:' + hRest + 'px;background:' + cRest + '"></div>'
          + '</div>';
      } else {
        html += '<div style="position:absolute;top:' + (HALF_H+1) + 'px;left:15%;right:15%;height:' + hTotal + 'px;border-radius:0 0 2px 2px;overflow:hidden;display:flex;flex-direction:column">'
          + '<div style="flex:none;height:' + hRest + 'px;background:' + cRest + '"></div>'
          + '<div style="flex:none;height:' + hDom  + 'px;background:' + cDom  + '"></div>'
          + '</div>';
      }

      html += '</div>'; // spark-bar-col
    });

    html += '</div></div>'; // spark-bars-row / spark-year-wrap
    html += '<div style="font-size:8px;color:#6B7280;margin-top:2px">▼ Ahorro</div>';
    html += '<div style="display:flex;gap:2px;margin-top:4px">';
    yd.m.forEach(function(m) {
      var mes = parseInt(m.split('-')[1]);
      html += '<div style="flex:1;min-width:' + BAR_W + 'px;font-size:8px;color:#4B5563;text-align:center">' + (MESES[mes]||'') + '</div>';
    });
    html += '</div></div></div></div>'; // mes-labels / min-width / overflow / año
  });

  body.innerHTML = html;

  // ── Adjuntar eventos contextmenu DESPUÉS de inyectar el HTML ──────────
  body.querySelectorAll('.spark-bar-col').forEach(function(col) {
    col.addEventListener('contextmenu', function(e) {
      e.preventDefault();
      e.stopPropagation();
      var sobre  = col.dataset.sobre === '1';
      var mesLbl = col.dataset.mes + ' · ' + (sobre ? 'Sobregasto' : 'Ahorro') + ': $' + fmt(Math.abs(parseFloat(col.dataset.dev||0)));
      var top3   = [];
      try { top3 = JSON.parse(col.dataset.top3 || '[]'); } catch(err) {}
      window._showPiePopup(e, mesLbl, top3, sobre);
    });
  });
}
// ── Tab 2: Líneas mensual con filtro de años ─────────────────────────
// Estado del filtro de años (persiste mientras el panel está abierto)
let _lineasAños = null;
let _lineasD    = null;

function renderHistLineas(d, body) {
  body.className = 'hist-body single-col';

  if (!d.sparkM || !d.sparkM.length) {
    body.innerHTML = '<div class="no-data">Sin datos mensuales históricos.</div>';
    return;
  }

  const allM = d.sparkM.map((m,i) => ({ m, r: d.sparkR[i]||0, p: d.sparkP[i]||0 }));
  allM.sort((a,b) => a.m.localeCompare(b.m));

  const todosAños = [...new Set(allM.map(x => parseInt(x.m.split('-')[0])))].sort((a,b)=>a-b);
  const añoMin = todosAños[0], añoMax = todosAños[todosAños.length-1];
  const PAL = ['#5AA3E8','#CF8D3F','#40B870','#E05555','#9C27B0','#2DC8BE','#FFC107','#FF5722'];
  const MESES_ABR = ['','Ene','Feb','Mar','Abr','May','Jun','Jul','Ago','Sep','Oct','Nov','Dic'];

  if (_lineasD !== d) {
    _lineasD = d;
    window._lineasYearMin = añoMin;
    window._lineasYearMax = añoMax;
  }
  window._lineasYearMin = Math.max(añoMin, window._lineasYearMin||añoMin);
  window._lineasYearMax = Math.min(añoMax, window._lineasYearMax||añoMax);

  body.innerHTML = `
    <div style="display:flex;flex-direction:column;gap:10px">
      <!-- Slider rango años -->
      <div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:10px 14px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <span style="font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em">Rango de años</span>
          <span id="ll-label" style="font-size:12px;font-weight:600;color:#E8EAF0"></span>
        </div>
        <div style="position:relative;height:26px;margin:0 6px">
          <div id="ll-tbg" style="position:absolute;top:50%;left:0;right:0;height:3px;background:#1E2A3C;border-radius:2px;transform:translateY(-50%)"></div>
          <div id="ll-tfill" style="position:absolute;top:50%;height:3px;background:#5AA3E8;border-radius:2px;transform:translateY(-50%)"></div>
          ${todosAños.map((a,i)=>{
            const pct = todosAños.length>1 ? i/(todosAños.length-1)*100 : 50;
            return `<div id="ll-dot-${a}" style="position:absolute;top:50%;left:${pct}%;transform:translate(-50%,-50%);width:5px;height:5px;border-radius:50%;background:#2A3348;border:1px solid #4B5563;pointer-events:none"></div>
                    <div style="position:absolute;top:calc(50% + 10px);left:${pct}%;transform:translateX(-50%);font-size:9px;color:#4B5563;pointer-events:none">${a}</div>`;
          }).join('')}
          <div id="ll-tl" draggable="false" style="position:absolute;top:50%;width:14px;height:14px;border-radius:50%;background:#0E1117;border:2px solid #5AA3E8;transform:translate(-50%,-50%);cursor:grab;z-index:3;box-shadow:0 0 0 2px rgba(90,163,232,.2)"></div>
          <div id="ll-tr" draggable="false" style="position:absolute;top:50%;width:14px;height:14px;border-radius:50%;background:#0E1117;border:2px solid #CF8D3F;transform:translate(-50%,-50%);cursor:grab;z-index:3;box-shadow:0 0 0 2px rgba(207,141,63,.2)"></div>
        </div>
        <div style="height:12px"></div>
      </div>

      <!-- Gráfico: un solo canvas que incluye eje Y + área + scrollbar custom -->
      <div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:8px;overflow:hidden">
        <canvas id="ll-canvas" style="display:block;width:100%"></canvas>
      </div>

      <div id="ll-tip" style="position:fixed;display:none;background:#111827;border:0.5px solid #2A3348;border-radius:7px;padding:8px 11px;font-size:10px;color:#D1D5DB;pointer-events:none;z-index:9999;box-shadow:0 6px 20px rgba(0,0,0,.6)"></div>

      <!-- Leyenda -->
      <div id="ll-legend" style="display:flex;gap:14px;flex-wrap:wrap;font-size:10px;color:#9CA3AF;padding:0 4px"></div>
    </div>`;

  // ── Slider lógica ─────────────────────────────────────────────────
  const tbg   = document.getElementById('ll-tbg');
  const tfill = document.getElementById('ll-tfill');
  const tl    = document.getElementById('ll-tl');
  const tr    = document.getElementById('ll-tr');
  const label = document.getElementById('ll-label');
  const cv    = document.getElementById('ll-canvas');
  const tip   = document.getElementById('ll-tip');

  function idxOf(a) { return todosAños.indexOf(a); }
  function pctOf(i) { return todosAños.length>1 ? i/(todosAños.length-1)*100 : 50; }

  // Estado de scroll del gráfico (en píxeles, desde la izquierda)
  let scrollX = Number.MAX_SAFE_INTEGER;  // empieza al final

  function updateSlider() {
    const pL = pctOf(idxOf(window._lineasYearMin));
    const pR = pctOf(idxOf(window._lineasYearMax));
    tl.style.left = pL+'%'; tr.style.left = pR+'%';
    tfill.style.left = pL+'%'; tfill.style.width = (pR-pL)+'%';
    label.textContent = window._lineasYearMin===window._lineasYearMax
      ? String(window._lineasYearMin)
      : window._lineasYearMin+' → '+window._lineasYearMax;
    todosAños.forEach(a=>{
      const dot=document.getElementById('ll-dot-'+a);
      if(dot) dot.style.background=(a>=window._lineasYearMin&&a<=window._lineasYearMax)?'#5AA3E8':'#2A3348';
    });
    scrollX = Number.MAX_SAFE_INTEGER;  // ir al final (más reciente) al cambiar rango
    dibujar();
  }

  function makeDrag(thumb, isLeft) {
    let drag=false;
    thumb.addEventListener('mousedown',e=>{drag=true;thumb.style.cursor='grabbing';e.preventDefault();});
    document.addEventListener('mousemove',e=>{
      if(!drag) return;
      const r=tbg.getBoundingClientRect();
      const idx=Math.round(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*(todosAños.length-1));
      if(isLeft) window._lineasYearMin=Math.min(todosAños[idx],window._lineasYearMax);
      else       window._lineasYearMax=Math.max(todosAños[idx],window._lineasYearMin);
      updateSlider();
    });
    document.addEventListener('mouseup',()=>{if(drag){drag=false;thumb.style.cursor='grab';}});
    thumb.addEventListener('touchstart',e=>{drag=true;e.preventDefault();},{passive:false});
    document.addEventListener('touchmove',e=>{
      if(!drag) return;
      const t=e.touches[0],r=tbg.getBoundingClientRect();
      const idx=Math.round(Math.max(0,Math.min(1,(t.clientX-r.left)/r.width))*(todosAños.length-1));
      if(isLeft) window._lineasYearMin=Math.min(todosAños[idx],window._lineasYearMax);
      else       window._lineasYearMax=Math.max(todosAños[idx],window._lineasYearMin);
      updateSlider();
    },{passive:true});
    document.addEventListener('touchend',()=>{drag=false;});
  }
  makeDrag(tl,true); makeDrag(tr,false);
  tbg.parentElement.addEventListener('click',e=>{
    if(e.target===tl||e.target===tr) return;
    const r=tbg.getBoundingClientRect();
    const idx=Math.round(Math.max(0,Math.min(1,(e.clientX-r.left)/r.width))*(todosAños.length-1));
    const a=todosAños[idx];
    const dL=Math.abs(idxOf(window._lineasYearMin)-idx),dR=Math.abs(idxOf(window._lineasYearMax)-idx);
    if(dL<=dR) window._lineasYearMin=Math.min(a,window._lineasYearMax);
    else       window._lineasYearMax=Math.max(a,window._lineasYearMin);
    updateSlider();
  });

  // ── Medir ancho UNA sola vez — evita que el canvas expanda el contenedor ──
  cv.style.width = '100%';
  const _W_VIEW_FIXED = Math.floor(cv.parentElement.offsetWidth) - 16 - 60;
  cv.style.width = '';

  // ── Dibujar ───────────────────────────────────────────────────────
  function dibujar() {
    const serie = allM.filter(x=>{
      const a=parseInt(x.m.split('-')[0]);
      return a>=window._lineasYearMin && a<=window._lineasYearMax;
    });
    const añosRango = todosAños.filter(a=>a>=window._lineasYearMin&&a<=window._lineasYearMax);

    // Leyenda
    document.getElementById('ll-legend').innerHTML = añosRango.map(a=>{
      const pts=serie.filter(x=>parseInt(x.m.split('-')[0])===a);
      const totR=pts.reduce((s,x)=>s+x.r,0), totP=pts.reduce((s,x)=>s+x.p,0);
      const desv=totP>0?((totR/totP-1)*100):0;
      const col=PAL[todosAños.indexOf(a)%PAL.length];
      const dc=desv>5?'#E05555':desv<-5?'#40B870':'#9CA3AF';
      return `<span style="display:flex;align-items:center;gap:5px">
        <span style="display:inline-block;width:20px;height:2.5px;background:${col};border-radius:2px"></span>
        <span style="color:${col};font-weight:600">${a}</span>
        <span style="color:${dc}">${desv>=0?'+':''}${desv.toFixed(1)}%</span>
      </span>`;
    }).concat([`<span style="display:flex;align-items:center;gap:5px;opacity:.65">`
      +`<span style="display:inline-block;width:20px;height:0;border-top:1.5px dashed #9CA3AF;vertical-align:middle"></span>`
      +`<span style="color:#9CA3AF">--- Plan (discontinua)</span>`
      +`</span>`]).join('');

    if(!serie.length){cv.width=0;cv.height=0;return;}

    // Dimensiones
    const PX_MES  = 48;
    const Y_W     = 60;   // ancho zona eje Y dentro del canvas
    const SB_H    = 8;   // altura scrollbar custom
    const SB_PAD  = 3;    // padding scrollbar
    const PAD_T   = 10, PAD_B = 22, PAD_R = 12;
    const N       = serie.length;
    const W_DATA  = N * PX_MES;        // ancho total de los datos
    const W_VIEW  = _W_VIEW_FIXED;  // ancho fijo medido antes de dibujar
    const W_TOTAL = Y_W + W_VIEW;  // sin PAD_R — exactamente el ancho del contenedor
    const H       = 210 + SB_H + SB_PAD*2;
    const CHART_H = H - SB_H - SB_PAD*2;
    const gH      = CHART_H - PAD_T - PAD_B;

    const DPR = (window.devicePixelRatio || 1) * UI_SCALE;
    cv.width  = Math.round(W_TOTAL * DPR);
    cv.height = Math.round(H * DPR);
    cv.style.width  = '100%';
    cv.style.height = H + 'px';

    // Clampear scrollX
    const maxScroll = Math.max(0, W_DATA - W_VIEW);
    scrollX = Math.max(0, Math.min(scrollX, maxScroll));

    const ctx = cv.getContext('2d');
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.clearRect(0,0,W_TOTAL,H);

    // Fondo general
    ctx.fillStyle='#141924'; ctx.fillRect(0,0,W_TOTAL,H);
    // Fondo área gráfico
    ctx.fillStyle='#0E1117'; ctx.fillRect(Y_W,PAD_T,W_VIEW,gH);

    // Rango Y
    let yMin=Infinity, yMax=-Infinity;
    serie.forEach(x=>{
      if(x.r<yMin)yMin=x.r; if(x.r>yMax)yMax=x.r;
      if(x.p<yMin)yMin=x.p; if(x.p>yMax)yMax=x.p;
    });
    const yPad=(yMax-yMin)*0.12||1; yMin-=yPad; yMax+=yPad;

    // Funciones de escala — xS convierte índice global a px en el canvas (con offset scroll)
    const xS = i => Y_W + (i+0.5)*PX_MES - scrollX;
    const yS = v => PAD_T + (1-(v-yMin)/(yMax-yMin))*gH;

    // ── Eje Y ─────────────────────────────────────────────────────────
    const NG=5;
    for(let g=0;g<=NG;g++){
      const v=yMin+(yMax-yMin)*(g/NG), y=yS(v);
      ctx.strokeStyle='#1A2030'; ctx.lineWidth=1;
      ctx.beginPath(); ctx.moveTo(Y_W,y); ctx.lineTo(W_TOTAL,y); ctx.stroke();
      ctx.fillStyle='#6B7280'; ctx.font='9px Segoe UI,system-ui,sans-serif';
      ctx.textAlign='right'; ctx.textBaseline='middle';
      ctx.fillText('$'+fmt(v), Y_W-5, y);
    }

    // ── Clip al área de datos (nada pasa fuera) ────────────────────────
    ctx.save();
    ctx.rect(Y_W, PAD_T, W_VIEW, gH + PAD_B);
    ctx.clip();

    // Separadores mes + etiquetas
    let prevAño=null;
    serie.forEach((x,i)=>{
      const xPos=xS(i);
      if(xPos < Y_W-PX_MES || xPos > W_TOTAL+PX_MES) return; // fuera de vista
      const año=parseInt(x.m.split('-')[0]);
      const mes=parseInt(x.m.split('-')[1]);
      const xLeft=i*PX_MES-scrollX+Y_W;

      ctx.strokeStyle='#1A2030'; ctx.lineWidth=1;
      ctx.beginPath(); ctx.moveTo(xLeft,PAD_T); ctx.lineTo(xLeft,PAD_T+gH); ctx.stroke();

      ctx.fillStyle='#374151'; ctx.font='8px Segoe UI,system-ui,sans-serif';
      ctx.textAlign='center'; ctx.textBaseline='top';
      ctx.fillText(MESES_ABR[mes]||'', xPos, PAD_T+gH+4);

      if(año!==prevAño){
        ctx.strokeStyle='#2A3348'; ctx.lineWidth=1.5;
        ctx.beginPath(); ctx.moveTo(xLeft,PAD_T); ctx.lineTo(xLeft,PAD_T+gH+22); ctx.stroke();
        ctx.fillStyle='#9CA3AF'; ctx.font='bold 9px Segoe UI,system-ui,sans-serif';
        ctx.textAlign='left'; ctx.textBaseline='top';
        ctx.fillText(String(año), xLeft+3, PAD_T+gH+16);
        prevAño=año;
      }
    });

    // Área sombreada
    for(let i=0;i<N-1;i++){
      const x0=xS(i),x1=xS(i+1);
      if(x1<Y_W||x0>W_TOTAL) continue;
      ctx.beginPath();
      ctx.moveTo(x0,yS(serie[i].r)); ctx.lineTo(x1,yS(serie[i+1].r));
      ctx.lineTo(x1,yS(serie[i+1].p)); ctx.lineTo(x0,yS(serie[i].p));
      ctx.closePath();
      ctx.fillStyle=serie[i].r>serie[i].p?'rgba(224,85,85,0.18)':'rgba(64,184,112,0.15)';
      ctx.fill();
    }

    // Plan por año (discontinua)
    añosRango.forEach(a=>{
      const pts=serie.map((x,i)=>({x,i})).filter(({x})=>parseInt(x.m.split('-')[0])===a);
      if(!pts.length) return;
      const col=PAL[todosAños.indexOf(a)%PAL.length];
      ctx.strokeStyle=col; ctx.globalAlpha=0.35; ctx.lineWidth=1.5; ctx.setLineDash([5,4]);
      ctx.beginPath();
      pts.forEach(({x,i},j)=>j===0?ctx.moveTo(xS(i),yS(x.p)):ctx.lineTo(xS(i),yS(x.p)));
      ctx.stroke();
    });
    ctx.setLineDash([]); ctx.globalAlpha=1;

    // Real por año (sólida)
    añosRango.forEach(a=>{
      const pts=serie.map((x,i)=>({x,i})).filter(({x})=>parseInt(x.m.split('-')[0])===a);
      if(!pts.length) return;
      const col=PAL[todosAños.indexOf(a)%PAL.length];
      ctx.strokeStyle=col; ctx.lineWidth=2.2; ctx.lineJoin='round';
      ctx.beginPath();
      pts.forEach(({x,i},j)=>j===0?ctx.moveTo(xS(i),yS(x.r)):ctx.lineTo(xS(i),yS(x.r)));
      ctx.stroke();
      pts.forEach(({x,i})=>{
        ctx.beginPath(); ctx.arc(xS(i),yS(x.r),2.5,0,2*Math.PI);
        ctx.fillStyle=col; ctx.fill();
        ctx.strokeStyle='#0E1117'; ctx.lineWidth=1; ctx.stroke();
      });
    });

    ctx.restore();

    // ── Scrollbar custom en la parte inferior del canvas ──────────────
    if(W_DATA > W_VIEW) {
      const SB_Y    = CHART_H + SB_PAD;
      const SB_X    = Y_W;
      const SB_W    = W_VIEW;
      const ratio   = W_VIEW / W_DATA;
      const thumbW  = Math.max(30, SB_W * ratio);
      const thumbX  = SB_X + (scrollX / maxScroll) * (SB_W - thumbW);

      // Track
      ctx.fillStyle='#1E2A3C';
      ctx.beginPath();
      ctx.roundRect(SB_X, SB_Y, SB_W, SB_H, 5);
      ctx.fill();

      // Thumb
      ctx.fillStyle='#3A4D68';
      ctx.beginPath();
      ctx.roundRect(thumbX, SB_Y, thumbW, SB_H, 5);
      ctx.fill();
    }

    // ── Interacción: drag en el gráfico + scrollbar ───────────────────
    cv._th && cv.removeEventListener('mousemove', cv._th);
    cv._td && cv.removeEventListener('mousedown', cv._td);
    cv._to && cv.removeEventListener('mouseout',  cv._to);
    cv._mw && cv.removeEventListener('wheel',     cv._mw);

    let dragging=false, dragStartX=0, dragStartScroll=0, dragOnSB=false;

    const SB_Y_START = CHART_H + SB_PAD;
    const ratio2     = W_VIEW / Math.max(W_DATA, 1);
    const thumbW2    = Math.max(30, W_VIEW * ratio2);

    function getThumbX() { return Y_W + (scrollX/Math.max(maxScroll,1))*(W_VIEW-thumbW2); }

    function hitSB(e) {
      const r=cv.getBoundingClientRect();
      const cy2=(e.clientY-r.top)*(H/r.height);
      return cy2>=SB_Y_START && cy2<=SB_Y_START+SB_H;
    }

    cv._td = e => {
      const r=cv.getBoundingClientRect();
      const cx=(e.clientX-r.left)*(W_TOTAL/r.width);
      dragging=true; dragStartX=e.clientX; dragStartScroll=scrollX;
      dragOnSB = hitSB(e);
      if(dragOnSB){
        // Click directo en el track (fuera del thumb) → saltar
        const tx=getThumbX();
        if(cx<tx||cx>tx+thumbW2){
          scrollX=Math.max(0,Math.min(maxScroll,((cx-Y_W-thumbW2/2)/(W_VIEW-thumbW2))*maxScroll));
          dibujar();
        }
      }
      cv.style.cursor='grabbing';
      e.preventDefault();
    };

    cv._th = e => {
      if(dragging){
        const dx=e.clientX-dragStartX;
        if(dragOnSB){
          scrollX=Math.max(0,Math.min(maxScroll,dragStartScroll+dx*(W_DATA/W_VIEW)));
        } else {
          scrollX=Math.max(0,Math.min(maxScroll,dragStartScroll-dx));
        }
        dibujar();
        return;
      }
      // Tooltip
      if(hitSB(e)){tip.style.display='none';cv.style.cursor='pointer';return;}
      cv.style.cursor='grab';
      const r=cv.getBoundingClientRect();
      const mx=(e.clientX-r.left)*(W_TOTAL/r.width);
      const dataX=mx-Y_W+scrollX;
      const idx=Math.floor(dataX/PX_MES);
      if(idx<0||idx>=N){tip.style.display='none';return;}
      const x=serie[idx];
      const año=parseInt(x.m.split('-')[0]);
      const mes=parseInt(x.m.split('-')[1]);
      const dev=x.r-x.p;
      const col=PAL[todosAños.indexOf(año)%PAL.length];
      const dc=dev>=0?'#E05555':'#40B870';
      tip.innerHTML=`<div style="font-size:10px;font-weight:600;color:${col};margin-bottom:4px">${MESES_ABR[mes]||''} ${año}</div>
        <div style="font-size:10px">Real <b style="color:#D1D5DB">$${fmt(x.r)}</b></div>
        <div style="font-size:10px">Plan <b style="color:#9CA3AF">$${fmt(x.p)}</b></div>
        <div style="font-size:10px;margin-top:2px">Desv <b style="color:${dc}">${dev>=0?'+':''}$${fmt(dev)}</b></div>`;
      tip.style.display='block';
      const pr = document.getElementById('hist-panel').getBoundingClientRect();
      tip.style.left = ((e.clientX - pr.left) / UI_SCALE + 14) + 'px';
      tip.style.top  = ((e.clientY - pr.top)  / UI_SCALE - 14) + 'px';
    };

    cv._to = () => { tip.style.display='none'; if(!dragging) cv.style.cursor='grab'; };

    cv._mw = e => {
      e.preventDefault();
      scrollX=Math.max(0,Math.min(maxScroll,scrollX+e.deltaY*1.5));
      dibujar();
    };

    document.addEventListener('mouseup',()=>{
      if(dragging){dragging=false;dragOnSB=false;cv.style.cursor='grab';}
    },{once:false});

    cv.addEventListener('mousedown', cv._td);
    cv.addEventListener('mousemove', cv._th);
    cv.addEventListener('mouseout',  cv._to);
    cv.addEventListener('wheel',     cv._mw, {passive:false});
  }

  updateSlider();
}

// ── Tab 3 (antes Tab 2): Evolución cluster ────────────────────────────
function renderHistCluster(d, body) {
  body.className = 'hist-body single-col';
  const tray = d.trayectoria;
  if(!tray||!tray.length){ body.innerHTML='<div class="no-data">Sin datos de clustering para este CeCo.</div>'; return; }

  const cl = d._cl || {};

  function getRYear(año) { return +(cl[`R${año}`] ?? cl[`r${año}`] ?? 0); }
  function getPYear(año) { return +(cl[`P${año}`] ?? cl[`p${año}`] ?? 0); }

  let html = '<div class="hist-section">';
  html += '<div class="hist-sec-title">Evolución del patrón presupuestario</div>';
  html += '<div class="tl">';

  tray.forEach((t,i) => {
    const col    = PCOL[t.pat] || '#6B7280';
    const isLast = i===tray.length-1;
    const R      = getRYear(t.año);
    const P      = getPYear(t.año);
    const desv   = P>0?((R/P-1)*100):null;
    const dc     = desv!=null?(desv>10?'#E05555':desv<-10?'#40B870':'#9CA3AF'):'#6B7280';
    const desvStr = desv!=null?(desv>0?'+':'')+desv.toFixed(1)+'%':'—';
    const label  = t.ytd ? `${t.año} · YTD` : String(t.año);

    html += `<div class="tl-row">`;
    html += `<div class="tl-left">
      <div class="tl-year">${label}</div>
      <div class="tl-dot" style="background:${col}"></div>
      ${!isLast?'<div class="tl-line"></div>':''}
    </div>`;
    html += `<div class="tl-card">
      <div class="tl-pat" style="color:${col}">${t.pat}</div>
      <div class="tl-stats">
        <span>sesgo <span>${t.sesgo!=null ? (t.sesgo>=0?'+':'')+t.sesgo.toFixed(3) : '—'}</span></span>
        <span>volat <span>${t.volat!=null ? t.volat.toFixed(3) : '—'}</span></span>
        <span>desv <span style="color:${dc}">${desvStr}</span></span>
      </div>
      <div style="margin-top:6px;display:flex;gap:10px;font-size:10px;color:#6B7280">
        <span>Real <span style="color:#D1D5DB;font-weight:500">$${fmt(R)}</span></span>
        <span>Plan <span style="color:#D1D5DB;font-weight:500">$${fmt(P)}</span></span>
      </div>
    </div>`;
    html += `</div>`;
  });

  html += '</div>';

  // Análisis de trayectoria
  if(tray.length>=2) {
    const primero = tray[0].pat;
    const ultimo  = tray[tray.length-1].pat;
    const cambia  = primero!==ultimo;
    const empeoró = (['sobregastador','sobregastador volátil'].includes(ultimo) && !['sobregastador','sobregastador volátil'].includes(primero));
    const mejora  = (['ahorrador','neutral'].includes(ultimo) && ['sobregastador','sobregastador volátil'].includes(primero));

    html += `<div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:8px;padding:10px;margin-top:12px">`;
    html += `<div style="font-size:10px;font-weight:600;color:#6B7280;margin-bottom:6px">Lectura del patrón</div>`;
    if(!cambia)    html += `<div style="font-size:11px;color:#9CA3AF">Patrón <b style="color:${PCOL[ultimo]||'#D1D5DB'}">${ultimo}</b> estable en todos los años analizados. Comportamiento estructural.</div>`;
    else if(empeoró) html += `<div style="font-size:11px;color:#E05555">Transición de <b>${primero}</b> a <b>${ultimo}</b>. Deterioro progresivo — requiere atención.</div>`;
    else if(mejora)  html += `<div style="font-size:11px;color:#40B870">Mejora desde <b>${primero}</b> a <b>${ultimo}</b>. Tendencia positiva en control presupuestario.</div>`;
    else             html += `<div style="font-size:11px;color:#9CA3AF">Transición de <b>${primero}</b> a <b>${ultimo}</b>.</div>`;
    html += `</div>`;
  }

  html += '</div>';
  body.innerHTML = html;
}

// ── Tab 3: Clases de costo con slider de rango de años ───────────────
// Estado del slider (persiste entre aperturas del mismo CeCo)
let _clasesYearMin = null;
let _clasesYearMax = null;
let _clasesD       = null;   // datos actuales para re-render sin re-armar el DOM

function renderHistClases(d, body) {
  body.className = 'hist-body single-col';
  if(!d.topClases||!d.topClases.length){
    body.innerHTML='<div class="no-data">Sin datos de clases de costo.<br>Asegúrate de haber ejecutado la celda de exportación actualizada.</div>';
    return;
  }

  // Años disponibles en los datos de este CeCo
  const añosDisp = [...new Set(
    d.topClases.flatMap(c => Object.keys(c.by_year||{}))
  )].map(Number).sort();

  if(!añosDisp.length){
    // Fallback: sin by_year → mostrar tabla simple con totales
    _renderClasesSimple(d, body);
    return;
  }

  const añoMin = añosDisp[0];
  const añoMax = añosDisp[añosDisp.length-1];

  // Inicializar rango solo la primera vez para este CeCo
  if(_clasesD !== d) {
    _clasesD = d;
    _clasesYearMin = añoMin;
    _clasesYearMax = añoMax;
  }
  // Clampear por si acaso
  _clasesYearMin = Math.max(añoMin, _clasesYearMin);
  _clasesYearMax = Math.min(añoMax, _clasesYearMax);
  if(_clasesYearMin > _clasesYearMax) _clasesYearMin = _clasesYearMax;

  // ── Construir HTML del contenedor (slider + tabla) ────────────────
  body.innerHTML = `
    <div id="clases-container" style="display:flex;flex-direction:column;gap:16px">

      <!-- Slider de rango -->
      <div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;padding:16px 20px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <span style="font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em">Rango de años</span>
          <span id="range-label" style="font-size:12px;font-weight:600;color:#E8EAF0"></span>
        </div>
        <!-- Track visual con los años como puntos -->
        <div style="position:relative;height:36px;margin:0 8px">
          <div id="track-bg" style="position:absolute;top:50%;left:0;right:0;height:3px;background:#1E2A3C;border-radius:2px;transform:translateY(-50%)"></div>
          <div id="track-fill" style="position:absolute;top:50%;height:3px;background:#5AA3E8;border-radius:2px;transform:translateY(-50%)"></div>
          <!-- Puntos de año -->
          ${añosDisp.map((a,i) => {
            const pct = añosDisp.length>1 ? i/(añosDisp.length-1)*100 : 50;
            return `<div style="position:absolute;top:50%;transform:translate(-50%,-50%);width:6px;height:6px;border-radius:50%;background:#2A3348;border:1px solid #4B5563;pointer-events:none" data-año="${a}" id="dot-${a}" style="left:${pct}%"></div>
                    <div style="position:absolute;top:calc(50% + 10px);transform:translateX(-50%);font-size:9px;color:#4B5563;pointer-events:none;left:${pct}%">${a}</div>`;
          }).join('')}
          <!-- Thumb izquierdo (año inicio) -->
          <div id="thumb-l" draggable="false" style="position:absolute;top:50%;width:18px;height:18px;border-radius:50%;background:#0E1117;border:2px solid #5AA3E8;transform:translate(-50%,-50%);cursor:grab;z-index:3;box-shadow:0 0 0 3px rgba(90,163,232,.2);transition:box-shadow .15s"></div>
          <!-- Thumb derecho (año fin) -->
          <div id="thumb-r" draggable="false" style="position:absolute;top:50%;width:18px;height:18px;border-radius:50%;background:#0E1117;border:2px solid #CF8D3F;transform:translate(-50%,-50%);cursor:grab;z-index:3;box-shadow:0 0 0 3px rgba(207,141,63,.2);transition:box-shadow .15s"></div>
        </div>
        <div style="height:18px"></div>
      </div>

      <!-- Tabla de clases -->
      <div id="clases-tabla"></div>

    </div>`;

  // ── Lógica del slider ─────────────────────────────────────────────
  const trackBg   = document.getElementById('track-bg');
  const trackFill = document.getElementById('track-fill');
  const thumbL    = document.getElementById('thumb-l');
  const thumbR    = document.getElementById('thumb-r');
  const label     = document.getElementById('range-label');

  function idxOf(año) {
    return añosDisp.indexOf(año);
  }
  function pctOf(idx) {
    return añosDisp.length>1 ? idx/(añosDisp.length-1)*100 : 50;
  }

  function updateUI() {
    const pL = pctOf(idxOf(_clasesYearMin));
    const pR = pctOf(idxOf(_clasesYearMax));
    thumbL.style.left = pL+'%';
    thumbR.style.left = pR+'%';
    trackFill.style.left  = pL+'%';
    trackFill.style.width = (pR-pL)+'%';
    label.textContent = _clasesYearMin===_clasesYearMax
      ? String(_clasesYearMin)
      : _clasesYearMin+' → '+_clasesYearMax;
    // color de puntos
    añosDisp.forEach((a,i) => {
      const dot = document.getElementById('dot-'+a);
      if(dot) dot.style.background = (a>=_clasesYearMin && a<=_clasesYearMax) ? '#5AA3E8' : '#2A3348';
    });
    renderTablaClases(d, _clasesYearMin, _clasesYearMax);
  }

  function makeDrag(thumb, isLeft) {
    let dragging = false;
    thumb.addEventListener('mousedown', e => {
      dragging = true;
      thumb.style.cursor = 'grabbing';
      e.preventDefault();
    });
    document.addEventListener('mousemove', e => {
      if(!dragging) return;
      const rect = trackBg.getBoundingClientRect();
      const raw  = (e.clientX - rect.left) / rect.width;
      const clamped = Math.max(0, Math.min(1, raw));
      const idx  = Math.round(clamped * (añosDisp.length-1));
      const año  = añosDisp[idx];
      if(isLeft) {
        _clasesYearMin = Math.min(año, _clasesYearMax);
      } else {
        _clasesYearMax = Math.max(año, _clasesYearMin);
      }
      updateUI();
    });
    document.addEventListener('mouseup', () => {
      if(dragging) { dragging=false; thumb.style.cursor='grab'; }
    });
    // Touch
    thumb.addEventListener('touchstart', e => { dragging=true; e.preventDefault(); }, {passive:false});
    document.addEventListener('touchmove', e => {
      if(!dragging) return;
      const t    = e.touches[0];
      const rect = trackBg.getBoundingClientRect();
      const raw  = (t.clientX - rect.left) / rect.width;
      const clamped = Math.max(0, Math.min(1, raw));
      const idx  = Math.round(clamped * (añosDisp.length-1));
      const año  = añosDisp[idx];
      if(isLeft) _clasesYearMin = Math.min(año, _clasesYearMax);
      else       _clasesYearMax = Math.max(año, _clasesYearMin);
      updateUI();
    }, {passive:true});
    document.addEventListener('touchend', () => { dragging=false; });
  }

  makeDrag(thumbL, true);
  makeDrag(thumbR, false);

  // Click en el track o en los puntos para saltar
  trackBg.parentElement.addEventListener('click', e => {
    if(e.target === thumbL || e.target === thumbR) return;
    const rect = trackBg.getBoundingClientRect();
    const raw  = (e.clientX - rect.left) / rect.width;
    const idx  = Math.round(Math.max(0,Math.min(1,raw)) * (añosDisp.length-1));
    const año  = añosDisp[idx];
    // Mover el thumb más cercano
    const distL = Math.abs(idxOf(_clasesYearMin) - idx);
    const distR = Math.abs(idxOf(_clasesYearMax) - idx);
    if(distL <= distR) _clasesYearMin = Math.min(año, _clasesYearMax);
    else               _clasesYearMax = Math.max(año, _clasesYearMin);
    updateUI();
  });

  updateUI();
}

// ── Tabla de clases filtrada por rango de años ────────────────────────
function renderTablaClases(d, añoIni, añoFin) {
  const tabla = document.getElementById('clases-tabla');
  if(!tabla) return;

  const años = Array.from(
    {length: añoFin - añoIni + 1},
    (_, i) => añoIni + i
  );

  // Agregar datos del rango para cada clase
  const clasesAgregadas = d.topClases.map(c => {
    let R=0, P=0, V=0;
    años.forEach(a => {
      const y = (c.by_year||{})[String(a)];
      if(y) { R += y.r||0; P += y.p||0; V += y.v||0; }
    });
    // Si no hay by_year para el rango, usar totales como fallback
    if(R===0 && P===0 && !Object.keys(c.by_year||{}).length) {
      R = c.real_total || c.real || 0;
      P = c.plan_total || c.plan || 0;
      V = c.desv_total || c.desv || 0;
    }
    return { ...c, R, P, V, by_year_range: años.map(a => (c.by_year||{})[String(a)] || null) };
  }).filter(c => Math.abs(c.R) > 0 || Math.abs(c.P) > 0 || Math.abs(c.V) > 0)
    .sort((a,b) => b.V - a.V);

  if(!clasesAgregadas.length) {
    tabla.innerHTML = '<div style="color:#4B5563;font-size:11px;text-align:center;padding:20px">Sin datos para el rango seleccionado.</div>';
    return;
  }

  const maxAbsV = Math.max(...clasesAgregadas.map(c => Math.abs(c.V)), 1);
  const totalV  = clasesAgregadas.reduce((s,c) => s + Math.abs(c.V), 0);

  // Columnas de años (mostrar solo si el rango es <= 5 años)
  const mostrarAños = años.length <= 5;

  let html = `
    <div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;overflow:hidden">
      <div style="padding:10px 14px;border-bottom:0.5px solid #1E2A3C;background:#111827;display:flex;justify-content:space-between;align-items:center">
        <span style="font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em">Clases de costo</span>
        <span style="font-size:10px;color:#6B7280">${añoIni===añoFin?String(añoIni):añoIni+' — '+añoFin} · ${clasesAgregadas.length} clases</span>
      </div>
      <table style="width:100%;border-collapse:collapse">
        <thead>
          <tr style="background:#0F1623">
            <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 12px;text-align:left;border-bottom:0.5px solid #1E2A3C">Clase de costo</th>
            <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">Real</th>
            <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">Plan</th>
            <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">Desviación</th>
            <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">% total desv.</th>
            ${mostrarAños ? años.map(a=>`<th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">${a}</th>`).join('') : ''}
          </tr>
        </thead>
        <tbody>`;

  clasesAgregadas.forEach((c, ci) => {
    const pos     = c.V > 0;
    const pct     = totalV>0?(Math.abs(c.V)/totalV*100).toFixed(0):'0';
    const bw      = Math.round((Math.abs(c.V)/maxAbsV)*90);
    const dc      = pos ? '#E05555' : '#40B870';
    const nombre  = c.clase.length > 34 ? c.clase.slice(0,32)+'…' : c.clase;
    const bgRow   = ci%2===0 ? '#141924' : '#111827';

    html += `<tr style="background:${bgRow};border-bottom:0.5px solid #151D2B">
      <td style="padding:8px 12px">
        <div style="font-size:11px;color:#D1D5DB;margin-bottom:3px" title="${c.clase}">${codHTML(c.clase, d.codigo)}${nombre}</div>
        <div style="height:3px;border-radius:2px;width:${bw}%;background:${pos?'rgba(224,85,85,.35)':'rgba(64,184,112,.35)'}"></div>
      </td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#9CA3AF">$${fmt(c.R)}</td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#9CA3AF">$${fmt(c.P)}</td>
      <td style="padding:8px;text-align:right;font-size:12px;font-weight:700;color:${dc}">
        ${pos?'+':''}$${fmt(c.V)}
      </td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#6B7280">${pct}%</td>
      ${mostrarAños ? c.by_year_range.map(y => {
        if(!y) return `<td style="padding:8px;text-align:right;font-size:10px;color:#374151">—</td>`;
        const ypos  = y.v>0;
        const ydc   = ypos?'#E05555':'#40B870';
        return `<td style="padding:8px;text-align:right">
          <div style="font-size:9px;color:#6B7280">R $${fmt(y.r)}</div>
          <div style="font-size:10px;font-weight:600;color:${ydc}">${ypos?'+':''}$${fmt(y.v)}</div>
        </td>`;
      }).join('') : ''}
    </tr>`;
  });

  // Fila total de clases visibles
  const totR = clasesAgregadas.reduce((s,c)=>s+c.R,0);
  const totP = clasesAgregadas.reduce((s,c)=>s+c.P,0);
  const totV = clasesAgregadas.reduce((s,c)=>s+c.V,0);
  const totDc = totV>0?'#E05555':'#40B870';

  // Fila 'Otras clases' — gasto del CeCo no incluido en el top 6
  // El real/plan total del CeCo viene de sparkR/sparkP filtrado por el rango de años
  let cecoR_rango = 0, cecoP_rango = 0;
  if(d.sparkM && d.sparkM.length) {
    d.sparkM.forEach((m, i) => {
      const a = parseInt(m.split('-')[0]);
      if(a >= añoIni && a <= añoFin) {
        cecoR_rango += (d.sparkR[i] || 0);
        cecoP_rango += (d.sparkP[i] || 0);
      }
    });
  }
  const otrasR = cecoR_rango - totR;
  const otrasP = cecoP_rango - totP;
  const otrasV = otrasR - otrasP;
  const hayOtras = Math.abs(otrasR) > 1 || Math.abs(otrasP) > 1;

  if(hayOtras) {
    const oDc = otrasV>0?'#E05555':'#40B870';
    const oPct = (Math.abs(otrasV)/(Math.abs(totV)+Math.abs(otrasV))||0);
    html += `<tr style="background:#111827;border-top:0.5px solid #1E2A3C">
      <td style="padding:8px 12px">
        <div style="font-size:11px;color:#6B7280;font-style:italic">Otras clases</div>
        <div style="font-size:9px;color:#374151;margin-top:2px">Resto no incluido en el top</div>
      </td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#6B7280">$${fmt(otrasR)}</td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#6B7280">$${fmt(otrasP)}</td>
      <td style="padding:8px;text-align:right;font-size:11px;color:${oDc}">${otrasV>0?'+':''}$${fmt(otrasV)}</td>
      <td style="padding:8px;text-align:right;font-size:10px;color:#374151">—</td>
      ${mostrarAños ? años.map(()=>'<td></td>').join('') : ''}
    </tr>`;
  }

  // Fila TOTAL real del CeCo (clases top + otras)
  const grandR  = hayOtras ? cecoR_rango : totR;
  const grandP  = hayOtras ? cecoP_rango : totP;
  const grandV  = grandR - grandP;
  const grandDc = grandV>0?'#E05555':'#40B870';
  const grandLabel = hayOtras ? 'TOTAL CeCo (real)' : `TOTAL (${clasesAgregadas.length} clases)`;

  html += `<tr style="background:#0F1623;border-top:0.5px solid #2A3348">
    <td style="padding:8px 12px;font-size:11px;font-weight:600;color:#9CA3AF">${grandLabel}</td>
    <td style="padding:8px;text-align:right;font-size:11px;font-weight:600;color:#D1D5DB">$${fmt(grandR)}</td>
    <td style="padding:8px;text-align:right;font-size:11px;font-weight:600;color:#D1D5DB">$${fmt(grandP)}</td>
    <td style="padding:8px;text-align:right;font-size:13px;font-weight:700;color:${grandDc}">${grandV>0?'+':''}$${fmt(grandV)}</td>
    <td style="padding:8px;text-align:right;font-size:11px;color:#6B7280">100%</td>
    ${mostrarAños ? años.map(()=>'<td></td>').join('') : ''}
  </tr>`;

  html += `</tbody></table>`;
  if(!mostrarAños && años.length>5) {
    html += `<div style="padding:8px 12px;font-size:9px;color:#374151;border-top:0.5px solid #151D2B">
      Desglose por año disponible al seleccionar ≤ 5 años con el slider.
    </div>`;
  }
  html += `</div>`;
  tabla.innerHTML = html;
}

// Fallback tabla simple cuando no hay by_year
function _renderClasesSimple(d, body) {
  const maxDesv = Math.max(...d.topClases.map(c=>Math.abs(c.desv_total||c.desv||0)), 1);
  const total   = d.topClases.reduce((s,c)=>s+Math.abs(c.desv_total||c.desv||0), 0);
  let html = `<div style="background:#141924;border:0.5px solid #1E2A3C;border-radius:10px;overflow:hidden">
    <div style="padding:10px 14px;border-bottom:0.5px solid #1E2A3C;background:#111827">
      <span style="font-size:9px;font-weight:600;color:#4B5563;text-transform:uppercase;letter-spacing:.07em">Clases de costo — acumulado histórico</span>
    </div>
    <table style="width:100%;border-collapse:collapse"><thead>
      <tr style="background:#0F1623">
        <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 12px;text-align:left;border-bottom:0.5px solid #1E2A3C">Clase</th>
        <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">Real</th>
        <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">Plan</th>
        <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">Desviación</th>
        <th style="font-size:9px;font-weight:600;color:#4B5563;padding:7px 8px;text-align:right;border-bottom:0.5px solid #1E2A3C">%</th>
      </tr>
    </thead><tbody>`;
  d.topClases.forEach((c,ci) => {
    const v   = c.desv_total ?? c.desv ?? 0;
    const r   = c.real_total ?? c.real ?? 0;
    const p   = c.plan_total ?? c.plan ?? 0;
    const pos = v>0;
    const dc  = pos?'#E05555':'#40B870';
    const pct = total>0?(Math.abs(v)/total*100).toFixed(0):'0';
    const bw  = Math.round((Math.abs(v)/maxDesv)*90);
    html += `<tr style="background:${ci%2===0?'#141924':'#111827'};border-bottom:0.5px solid #151D2B">
      <td style="padding:8px 12px">
        <div style="font-size:11px;color:#D1D5DB;margin-bottom:3px" title="${c.clase||''}">${codHTML(c.clase, d.codigo)}${(c.clase||'').slice(0,34)}</div>
        <div style="height:3px;border-radius:2px;width:${bw}%;background:${pos?'rgba(224,85,85,.35)':'rgba(64,184,112,.35)'}"></div>
      </td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#9CA3AF">$${fmt(r)}</td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#9CA3AF">$${fmt(p)}</td>
      <td style="padding:8px;text-align:right;font-size:12px;font-weight:700;color:${dc}">${pos?'+':''}$${fmt(v)}</td>
      <td style="padding:8px;text-align:right;font-size:11px;color:#6B7280">${pct}%</td>
    </tr>`;
  });
  html += '</tbody></table></div>';
  body.innerHTML = html;
}

// ══════════════════════════════════════════════════════════════
// RENDER PRINCIPAL
// ══════════════════════════════════════════════════════════════
function render() {
  if(vista==='ger') renderGerencias();
  else              renderTable(sorted(filteredMapa()));
  renderRank();
  if(selId){ const d=DATA.find(x=>x.codigo===selId); if(d) renderDetail(d); }
}

render();
</script>
</body>
</html>
"""

# ── Tema de colores ───────────────────────────────────────────────────
# True = tema claro con color de acento · False = tema oscuro original
USAR_TEMA_CLARO = True

COLOR_ACENTO = '#2B6CB0'   # color de acento del tema claro
COLOR_SUAVE   = '#EAF2FB'   # fondo de selección / botón activo

TEMA_CLARO = {
    # Fondos
    '#0E1117': '#F4F5F7',   # fondo general
    '#0C1018': '#FFFFFF',   # panel histórico
    '#141924': '#FFFFFF',   # tarjetas y paneles
    '#111827': '#F8F9FA',   # encabezados de panel
    '#0F1623': '#F1F3F5',   # barras de pestañas / encabezados de tabla
    '#1A2130': '#FAFBFC',   # tarjetas de alerta
    '#172035': COLOR_SUAVE, # fila / tarjeta seleccionada
    '#1A2435': '#F5F7FA',   # hover de fila
    '#1C2230': '#F1F3F5',   # chips y botones
    '#1A1610': COLOR_SUAVE, # botón histórico activo
    # Bordes
    '#1E2A3C': '#E2E5EA',
    '#2A3348': '#D5D9E0',
    '#1A2030': '#E5E7EB',
    '#121923': '#EEF0F3',
    '#151D2B': '#EEF0F3',
    '#222E42': '#E2E5EA',
    '#3A4D68': '#B8C0CC',
    # Texto
    '#E8EAF0': '#1C2430',   # títulos
    '#D1D5DB': '#333B47',   # texto principal
    '#9CA3AF': '#545C69',   # texto secundario
    '#4B5563': '#7A828E',   # etiquetas
    '#374151': '#9AA1AB',   # texto tenue / placeholders
    # Acentos
    '#CF8D3F': COLOR_ACENTO,  # ámbar → color de acento (logo, alertas medias)
    '#5AA3E8': '#2F7FC9',      # azul informativo / ahorro (más oscuro)
    '#40B870': '#2E9E5B',      # verde ahorro
    '#E05555': '#D93F3F',      # rojo sobregasto
    '#2DC8BE': '#1A9E95',      # turquesa (badge clustering)
    '#FFC107': '#D9A300',      # amarillo "ahorrador volátil" (legible sobre blanco)
}

HTML_TEMA = HTML
if USAR_TEMA_CLARO:
    for oscuro, claro in TEMA_CLARO.items():
        HTML_TEMA = HTML_TEMA.replace(oscuro, claro)

HTML_FINAL = (HTML_TEMA
    .replace('__DATA_PROD__',    JS_PROD    if data_prod    else '[]')
    .replace('__BT_PROD__',      json.dumps(bt_prod,  ensure_ascii=False, separators=(',',':')))
    .replace('__BT_STAFF__',     json.dumps(bt_staff, ensure_ascii=False, separators=(',',':')))
    .replace('__DATA_STAFF__',   JS_STAFF   if data_staff   else '[]')
    .replace('__DATA_CLUSTER__', JS_CLUSTER if data_cluster else '[]')
    .replace('__GENERADO__',     GENERADO)
    .replace('__CLASE_COD__',    JS_CLASE_COD)
    .replace('__CECO_CLASES__',  JS_CECO_CLASES)
    .replace('__ELEM_SERIE__',   JS_ELEM_SERIE)
)

with open(HTML_OUT, 'w', encoding='utf-8') as f:
    f.write(HTML_FINAL)

size_kb = HTML_OUT.stat().st_size / 1024
print(f'\n✓ Dashboard generado: {HTML_OUT.name}')
print(f'  Tamaño : {size_kb:.0f} KB')
print(f'  Mapa (clustering): {len(data_cluster)} CeCos')
print(f'  Scoring LightGBM : {len(data_prod)+len(data_staff)} CeCos (prod: {len(data_prod)}, staff: {len(data_staff)})')
print(f'  Alertas activas  : {sum(1 for r in data_prod+data_staff if r.get("alerta") == 1)}')
print(f'  Ruta   : {HTML_OUT}')

try:
    import webbrowser
    webbrowser.open(HTML_OUT.as_uri())
    print('  ✓ Abierto en el navegador')
except Exception:
    pass