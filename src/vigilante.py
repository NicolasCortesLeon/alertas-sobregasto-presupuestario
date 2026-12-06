"""
Vigilante de avisos de SAP / Analysis for Office (pywinauto, UI Automation).

Mientras Excel trabaja, revisa cada medio segundo las ventanas del proceso de Excel y:
  · acepta los avisos (Aceptar / OK / Continuar, en ese orden de prioridad), por ejemplo
    "Conexión no segura al sistema …" → Continuar;
  · cierra el cuadro de errores de AfO y anota su mensaje como advertencia;
  · cancela la ventana de login de SAP si aparece durante el login (contraseña rechazada);
  · en cualquier otra ventana con campos de texto no hace nada.

Corre en un PROCESO APARTE, nuevo en cada actualización. pywinauto crea su conexión con
UI Automation una sola vez por proceso; si el vigilante corría en un hilo del programa,
la segunda actualización de la misma sesión reutilizaba la conexión del primer vigilante
(ya cerrada) y no veía ninguna ventana, sin dar error. En un proceso nuevo parte siempre
desde cero. Si el proceso no puede iniciar, se usa un hilo como antes (y se avisa en el log).
"""
import time
import threading
import traceback
import queue as _queue

BOTONES_BARRA_TITULO = {"minimizar", "maximizar", "restaurar", "minimize", "maximize", "restore"}
METODOS_PRESIONAR = ("UI Automation", "acción por defecto", "mensaje de clic", "foco + espacio")


def _norm(texto):
    return (texto or "").replace("&", "").strip().lower()


# ============================================================
# Funciones que usan UI Automation (corren dentro del vigilante)
# ============================================================
def _dialogos(Desktop, pid):
    encontrados = []
    for w in Desktop(backend="uia").windows(process=pid):
        if w.element_info.class_name == "XLMAIN":
            encontrados += w.children(control_type="Window")   # diálogos dentro de Excel
        else:
            encontrados.append(w)
    return encontrados


def _texto(dlg):
    textos = []
    for tipo in ("Text", "Edit", "Document"):
        try:
            elementos = dlg.descendants(control_type=tipo)
        except Exception:
            continue
        for el in elementos:
            v = ""
            if tipo != "Text":
                try:
                    v = el.get_value()
                except Exception:
                    pass
            if not v:
                try:
                    v = el.window_text()
                except Exception:
                    v = ""
            if v:
                textos.append(" ".join(str(v).split()))
    return " | ".join(textos)[:500]


def _presionar(boton, dlg=None, desde=0):
    """Presiona un botón sin depender de su posición en pantalla (sirve con 2 pantallas,
    distinta escala o la ventana fuera de la vista). Prueba 4 formas, de la más limpia a la
    menos, empezando por la número 'desde'. Devuelve el número de la forma que se usó."""
    for i in range(desde, len(METODOS_PRESIONAR)):
        try:
            if i == 0:
                boton.invoke()                                     # 1) UI Automation
            elif i == 1:
                boton.iface_legacy_iaccessible.DoDefaultAction()   # 2) acción por defecto
            elif i == 2:                                           # 3) BM_CLICK al botón:
                h = boton.element_info.handle                      #    no necesita el foco
                if not h:
                    continue
                import win32gui
                win32gui.PostMessage(h, 0x00F5, 0, 0)              #    BM_CLICK
            else:                                                  # 4) foco + barra espaciadora
                from pywinauto import keyboard
                if dlg is not None:
                    try:
                        dlg.set_focus()
                    except Exception:
                        pass
                boton.set_focus()
                keyboard.send_keys("{SPACE}")
            return i
        except Exception:
            continue
    return len(METODOS_PRESIONAR) - 1


def _es_login_sap(dlg):
    """La ventana de login de SAP tiene un campo de contraseña. Un aviso que solo muestra
    su mensaje en un cuadro de texto NO es un login y no debe cancelarse."""
    for e in dlg.descendants(control_type="Edit"):
        try:
            if e.element_info.element.CurrentIsPassword:
                return True
        except Exception:
            pass
    texto = _texto(dlg).lower()
    return "contraseña" in texto or "password" in texto or "clave" in texto


def correr(pid, cfg, cola, parar, fase_login, login_rechazado):
    """Bucle del vigilante. Se comunica con el programa solo por:
       cola            → ('log', texto) y ('aviso', texto) hacia el programa
       parar           → Event: el programa pide terminar
       fase_login      → Event: el programa está en el paso de login
       login_rechazado → Event: el vigilante canceló la ventana de login de SAP"""
    log = lambda m: cola.put(("log", m))
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        from pywinauto import Desktop
        Desktop(backend="uia")            # fuerza la carga de UI Automation ahora
    except Exception as e:
        log(f"   ATENCIÓN: el vigilante de avisos no pudo iniciar -> {type(e).__name__}: {e}")
        log(traceback.format_exc())
        log("   Los avisos de SAP/AfO deberán aceptarse a mano.")
        return
    cola.put(("listo", None))
    errores_vistos = set()
    botones_ok   = [_norm(b) for b in cfg["botones_aceptar"]]          # en orden de prioridad
    cerrar_unico = {_norm(b) for b in cfg["botones_cerrar_si_unico"]}
    firmas_error = [_norm(f) for f in cfg["firmas_dialogo_error"]]
    vistos = set()
    intentos = {}        # (ventana, botón) → (intentos hechos, próxima forma de presionar)

    def presionar(boton, dlg, titulo, primero=None):
        """Si el mismo aviso sigue abierto en la siguiente revisión, la próxima vez prueba
        con la forma siguiente (y vuelve a empezar después de la última)."""
        try:
            clave = (dlg.element_info.handle or id(dlg), boton.window_text())
        except Exception:
            clave = (titulo, "")
        n, desde = intentos.get(clave, (0, 0))
        if n == 0 and primero:
            log(primero)
        usado = _presionar(boton, dlg, desde)
        intentos[clave] = (n + 1, (usado + 1) % len(METODOS_PRESIONAR))
        if n:
            log(f"   » '{titulo}' seguía abierto: reintento {n} con {METODOS_PRESIONAR[usado]}")

    while not parar.is_set():
        try:
            for dlg in _dialogos(Desktop, pid):
                titulo  = dlg.window_text()
                botones = dlg.descendants(control_type="Button")
                nombres = [b.window_text() for b in botones]
                clave   = (titulo, tuple(nombres))
                if clave not in vistos:
                    vistos.add(clave)
                    try:
                        links = [h.window_text() for h in dlg.descendants(control_type="Hyperlink")]
                    except Exception:
                        links = []
                    log(f"   » Aviso detectado: '{titulo}' | botones: {nombres} | "
                        f"enlaces: {links} | texto: {_texto(dlg)}")

                # Cuadro de errores de AfO (enlaces "Copiar en el portapapeles" /
                # "Abrir carpeta del fichero de log" + botón Cerrar). Va antes de la regla
                # de campos de texto porque el mensaje viene en un cuadro de texto.
                try:
                    enlaces = [h.window_text() for h in dlg.descendants(control_type="Hyperlink")]
                except Exception:
                    enlaces = []
                firmas_vistas = [_norm(n) for n in nombres + enlaces]
                if any(f in n for n in firmas_vistas for f in firmas_error):
                    cerrar = next((b for b in reversed(botones)
                                   if _norm(b.window_text()) in cerrar_unico), None)
                    if cerrar:
                        texto = _texto(dlg)
                        log(f"   » ADVERTENCIA de AfO: '{titulo}' | {texto}")
                        cola.put(("aviso", f"{titulo}: {texto}" if texto else titulo))
                        presionar(cerrar, dlg, titulo)
                        time.sleep(1)
                    continue

                if dlg.descendants(control_type="Edit"):
                    # Ventana con campos: solo se cancela si es el login de SAP
                    # (tiene campo de contraseña), y solo durante el paso de login
                    if fase_login.is_set() and _es_login_sap(dlg):
                        cancelar = next((b for b in botones
                                         if _norm(b.window_text()) in ("cancelar", "cancel")), None)
                        if cancelar:
                            log("   » SAP abrió su ventana de login (contraseña rechazada). Se cancela.")
                            login_rechazado.set()
                            presionar(cancelar, dlg, titulo)
                            time.sleep(1)
                    continue

                # 1) OK / Aceptar / Continuar, en orden de prioridad
                objetivo = next((b for pref in botones_ok for b in botones
                                 if _norm(b.window_text()) == pref), None)
                # 2) "Cerrar" solo si es la única opción real del aviso
                if objetivo is None:
                    reales = [b for b in botones
                              if _norm(b.window_text())
                              and _norm(b.window_text()) not in BOTONES_BARRA_TITULO]
                    if reales and {_norm(b.window_text()) for b in reales} <= cerrar_unico:
                        objetivo = reales[-1]   # el del cuerpo del aviso, no el de la barra de título
                if objetivo:
                    presionar(objetivo, dlg, titulo, primero=f"   » Aceptando '{titulo}'")
                    time.sleep(1)
        except Exception as e:
            clave_err = f"{type(e).__name__}: {e}"[:200]
            if clave_err not in errores_vistos:
                errores_vistos.add(clave_err)
                log(f"   (vigilante) error revisando ventanas: {clave_err}")
        parar.wait(0.5)
    try:
        import pythoncom
        pythoncom.CoUninitialize()
    except Exception:
        pass


def _proceso(pid, cfg, cola, parar, fase_login, login_rechazado):
    """Punto de entrada del proceso del vigilante (a nivel de módulo, para Windows)."""
    try:
        correr(pid, cfg, cola, parar, fase_login, login_rechazado)
    except Exception as e:
        cola.put(("log", f"   (vigilante) terminó con error: {type(e).__name__}: {e}"))
    finally:
        cola.put(("fin", None))


# ============================================================
# Lado del programa
# ============================================================
class Vigilante:
    """Inicia el vigilante para el Excel 'pid' y reenvía sus mensajes al log del programa."""
    CLAVES_CFG = ("botones_aceptar", "botones_cerrar_si_unico", "firmas_dialogo_error")

    def __init__(self, pid, cfg, log, al_aviso):
        self.pid, self.log, self.al_aviso = pid, log, al_aviso
        self.cfg = {k: list(cfg[k]) for k in self.CLAVES_CFG}
        self.modo = None
        self._proc = None
        self._hilo = None
        self._lector = None

    def iniciar(self, timeout_listo=20):
        try:
            import multiprocessing as mp
            ctx = mp.get_context("spawn")
            self._cola = ctx.Queue()
            self._parar, self._fase_login, self._login_rechazado = ctx.Event(), ctx.Event(), ctx.Event()
            self._proc = ctx.Process(target=_proceso, daemon=True, name="VigilanteAvisos",
                                     args=(self.pid, self.cfg, self._cola, self._parar,
                                           self._fase_login, self._login_rechazado))
            self._proc.start()
            self.modo = "proceso"
        except Exception as e:
            self.log(f"   (vigilante) no se pudo iniciar en un proceso aparte "
                     f"({type(e).__name__}: {e}); se usa un hilo.")
            self._cola = _queue.Queue()
            self._parar, self._fase_login, self._login_rechazado = (threading.Event(),
                                                                    threading.Event(),
                                                                    threading.Event())
            self._hilo = threading.Thread(target=_proceso, daemon=True, name="VigilanteAvisos",
                                          args=(self.pid, self.cfg, self._cola, self._parar,
                                                self._fase_login, self._login_rechazado))
            self._hilo.start()
            self.modo = "hilo"
        self._listo, self._fin = threading.Event(), threading.Event()
        self._lector = threading.Thread(target=self._leer, daemon=True)
        self._lector.start()
        # Espera a que UI Automation esté cargado antes de seguir (los avisos de SAP salen
        # pocos segundos después de abrir la plantilla)
        t0 = time.time()
        while not (self._listo.is_set() or self._fin.is_set()) and time.time() - t0 < timeout_listo:
            time.sleep(0.1)
        if self._fin.is_set() and not self._listo.is_set():
            return                                   # no pudo iniciar: ya quedó en el log
        if self._listo.is_set():
            self.log(f"   (vigilante de avisos activo · {self.modo} aparte)" if self.modo == "proceso"
                     else "   (vigilante de avisos activo · hilo)")
        else:
            self.log("   ATENCIÓN: el vigilante de avisos tarda en iniciar; si aparece un aviso "
                     "de SAP antes, acéptalo a mano.")

    def _leer(self):
        while True:
            try:
                tipo, dato = self._cola.get(timeout=1)
            except _queue.Empty:
                if self._proc is not None and not self._proc.is_alive():
                    self._fin.set()
                    if not self._parar.is_set():
                        self.log(f"   ATENCIÓN: el vigilante de avisos se detuvo "
                                 f"(código {self._proc.exitcode}). Acepta los avisos a mano.")
                    return
                continue
            except (EOFError, OSError):
                return
            if tipo == "log":
                self.log(dato)
            elif tipo == "aviso":
                self.al_aviso(dato)
            elif tipo == "listo":
                self._listo.set()
            elif tipo == "fin":
                self._fin.set()
                return

    def en_login(self, activo):
        (self._fase_login.set if activo else self._fase_login.clear)()

    def login_rechazado(self):
        return self._login_rechazado.is_set()

    def pedir_parada(self):
        try:
            self._parar.set()
        except Exception:
            pass

    def detener(self):
        self.pedir_parada()
        if self._proc is not None:
            self._proc.join(5)
            if self._proc.is_alive():
                self._proc.terminate()
                self._proc.join(2)
        if self._hilo is not None:
            self._hilo.join(5)
        if self._lector is not None:
            self._lector.join(3)
