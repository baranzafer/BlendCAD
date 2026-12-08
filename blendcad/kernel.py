"""OpenCASCADE (OCP) çekirdeğinin kurulumu ve yüklenmesi."""

import importlib
import os
import subprocess
import sys
import threading
import time

import bpy

# OCP 8 (OCCT 8) eski TColgp_* dizi adlarını kaldırdı; build123d/CadQuery gibi 7.9'a sabitliyoruz.
PACKAGES = ("cadquery-ocp-novtk>=7.9.3,<8", "cadquery-ocp>=7.9.3,<8")
REQUIRED_MAJOR = "7."

# Kütüphane klasörü sürüm adıyla: eski (uyumsuz) kurulumlar yeni klasörü kirletmez.
SITE_NAME = "site-ocp79"
OLD_SITE_NAMES = ("site-packages",)

REQUIRED_MODULES = ("gp", "TopAbs", "TopoDS", "TopExp", "TopLoc", "TColgp", "Geom", "GeomAbs",
                    "BRep", "BRepBuilderAPI", "BRepOffsetAPI", "BRepMesh")

_state = {"running": False, "last": "", "log_path": "", "line": "", "t0": 0.0, "result": None,
          "error": "", "announced": True}
NOTIFY = []   # v0.43.1: fn(metin) — kurulum bitince ana iş parçacığında çağrılır (şerit bildirimi)
_occ = {"ok": None, "error": ""}


def _ext_dir(name, create=False):
    try:
        return bpy.utils.extension_path_user(__package__, path=name, create=create)
    except Exception:
        return bpy.utils.user_resource("SCRIPTS", path="blendcad_" + name, create=create)


def _old_site_dir():
    """v0.40.0: eski adla (Mini CAD, kimlik mini_cad) indirilmiş çekirdek klasörü ya da None.
    OpenCASCADE yeniden indirilmesin diye yeni klasör yokken bu kullanılır."""
    d = _ext_dir(SITE_NAME)
    if not d:
        return None
    parts = os.path.normpath(d).split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] == __package__.rsplit(".", 1)[-1]:
            parts[i] = "mini_cad"
            old = os.sep.join(parts)
            return old if os.path.isdir(old) else None
        if parts[i].startswith("blendcad_"):
            parts[i] = "mini_cad_" + parts[i][len("blendcad_"):]
            old = os.sep.join(parts)
            return old if os.path.isdir(old) else None
    return None


def site_dir(create=False):
    d = _ext_dir(SITE_NAME, create=create)
    if not create and not (d and os.path.isdir(d)):
        old = _old_site_dir()
        if old:
            return old
    return d


def cleanup_old_sites():
    """Blender açılışında, OCP henüz yüklenmemişken eski kurulum klasörlerini siler."""
    import shutil
    if "OCP" in sys.modules:
        return
    for name in OLD_SITE_NAMES:
        d = _ext_dir(name)
        if d and os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)


def ensure_path():
    d = site_dir(create=False)
    if d and os.path.isdir(d) and d not in sys.path:
        sys.path.append(d)


def kernel_available(force=False):
    if _occ["ok"] is not None and not force:
        return _occ["ok"]
    ensure_path()
    importlib.invalidate_caches()
    try:
        import OCP
        ver = str(getattr(OCP, "__version__", ""))
        if ver and not ver.startswith(REQUIRED_MAJOR):
            _occ["ok"] = False
            _occ["error"] = (f"Uyumsuz OCP {ver} yüklü. Kur'a bas, bitince Blender'ı "
                             "yeniden başlat")
            return False
        for mod in REQUIRED_MODULES:
            importlib.import_module("OCP." + mod)
        _occ["ok"] = True
        _occ["error"] = ""
    except Exception as e:  # ImportError, DLL hataları vb.
        _occ["ok"] = False
        _occ["error"] = str(e)
    return _occ["ok"]


def last_error():
    return _occ["error"]


def install_state():
    return _state


def _run(cmd, log):
    """Komutu çalıştırır; çıktının son satırı canlı olarak _state["line"]'a yazılır (v0.43.1:
    kurulum penceresi pip'in ne yaptığını gösterir: indirme, boyut, kurulum)."""
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    log.append("> " + " ".join(cmd))
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", creationflags=flags)
    except Exception as e:
        log.append(f"ÇALIŞTIRILAMADI: {e}")
        _state["error"] = f"Çalıştırılamadı: {e}"
        return -1
    out = []
    for ln in p.stdout:
        ln = ln.rstrip()
        if ln:
            out.append(ln)
            _state["line"] = ln[-140:]
    p.wait()
    text = "\n".join(out)
    log.append(text[-12000:])
    if p.returncode != 0:
        errs = [x for x in out if "ERROR" in x or "error:" in x.lower()]
        _state["error"] = (errs[-1] if errs else (out[-1] if out else f"çıkış kodu {p.returncode}"))[-200:]
    return p.returncode


def _worker(target):
    py = sys.executable
    log = [f"Python: {sys.version}", f"Hedef: {target}"]
    ok = False
    try:
        _state["last"] = "pip kontrol ediliyor..."
        if _run([py, "-m", "pip", "--version"], log) != 0:
            _state["last"] = "pip kuruluyor..."
            if _run([py, "-m", "ensurepip", "--upgrade"], log) != 0:
                _run([py, "-m", "ensurepip", "--user"], log)
        for pkg in PACKAGES:
            _state["last"] = f"{pkg} indiriliyor, birkaç dakika sürebilir..."
            rc = _run([py, "-m", "pip", "install", "--upgrade", "--no-warn-script-location",
                       "--target", target, pkg], log)
            if rc == 0:
                ok = True
                log.append(f"KURULDU: {pkg}")
                break
        _state["result"] = ok
        _state["last"] = "Kurulum tamamlandı." if ok else \
            "Kurulum başarısız. Günlüğü aç ve Claude'a gönder."
    except Exception as e:
        log.append(f"BEKLENMEYEN HATA: {e}")
        _state["last"] = f"Hata: {e}"
        _state["error"] = str(e)
        _state["result"] = False
    finally:
        try:
            path = os.path.join(os.path.dirname(target), "blendcad_install_log.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(log))
            _state["log_path"] = path
        except Exception:
            pass
        _occ["ok"] = None
        _state["line"] = ""
        _state["announced"] = False
        _state["running"] = False


def _announce():
    """Ana iş parçacığında: kurulum bittiyse çekirdeği yüklemeyi dener ve sonucu bildirir."""
    if _state["running"] or _state["announced"]:
        return
    _state["announced"] = True
    if _state["result"]:
        if kernel_available(force=True):
            _state["last"] = "Çekirdek kuruldu ve yüklendi: hazır."
        else:
            _state["last"] = ("Çekirdek kuruldu. Yüklemek için Blender'ı yeniden başlat "
                              f"({_occ['error'][:80]}).")
    msg = "BlendCAD: " + _state["last"] + (f" — {_state['error']}" if _state["error"]
                                           and not _state["result"] else "")
    for fn in NOTIFY:
        try:
            fn(msg)
        except Exception:
            pass


def elapsed():
    return time.time() - _state["t0"] if _state["t0"] else 0.0


def open_log():
    """Kurulum günlüğünü sistemin metin düzenleyicisinde açar."""
    path = _state.get("log_path")
    if path and os.path.isfile(path):
        try:
            bpy.ops.wm.path_open(filepath=path)
            return True
        except Exception:
            pass
    return False


def _redraw_tick():
    _announce()
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                area.tag_redraw()
    except Exception:
        pass
    return 0.5 if _state["running"] else None


def start_install():
    if _state["running"]:
        return
    target = site_dir(create=True)
    _state.update(running=True, last="Başlatılıyor...", line="", t0=time.time(), result=None,
                  error="", announced=True)
    threading.Thread(target=_worker, args=(target,), daemon=True).start()
    bpy.app.timers.register(_redraw_tick, first_interval=0.5)
