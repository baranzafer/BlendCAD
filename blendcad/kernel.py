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
# v0.43.3: pip, açık (DLL'leri kilitli) klasörün üstüne yazamaz ve yarıda bırakıp bozar. Kurulum
# önce boş hazırlık klasörüne yapılır, sonra asıl klasörle takas edilir (olmazsa sonraki açılışta).
STAGE_SUFFIX = ".new"
OLD_SUFFIX = ".old"
COMPLETE_MARK = ".blendcad_complete"

REQUIRED_MODULES = ("gp", "TopAbs", "TopoDS", "TopExp", "TopLoc", "TColgp", "Geom", "GeomAbs",
                    "BRep", "BRepBuilderAPI", "BRepOffsetAPI", "BRepMesh")

_state = {"running": False, "last": "", "log_path": "", "line": "", "t0": 0.0, "result": None,
          "error": "", "announced": True, "swapped": False}
NOTIFY = []   # v0.43.1: fn(metin) — kurulum bitince ana iş parçacığında çağrılır (şerit bildirimi)
_occ = {"ok": None, "error": "", "first": ""}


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


def stage_dir(create=False):
    return _ext_dir(SITE_NAME + STAGE_SUFFIX, create=create)


def _ocp_loaded(d):
    """OCP bu süreçte d klasöründen yüklü mü? Başka klasörden (başka eklentiden) yüklü OCP
    takası engellemez (v0.43.4)."""
    f = getattr(sys.modules.get("OCP"), "__file__", None)
    return bool(f and _inside(f, d)) or _pyd_loaded(d)


def _swap_in():
    """Tamamlanmış hazırlık kurulumunu asıl klasöre geçirir. Asıl klasördeki OCP bu oturumda
    yüklüyse dokunulmaz (Windows klasörü taşıtır ama açık DLL'lerin yanını silmek oturumu
    bozar): False döner, takas sonraki açılışta yapılır."""
    import shutil
    new = stage_dir()
    if not (new and os.path.isfile(os.path.join(new, COMPLETE_MARK))):
        return False
    cur = _ext_dir(SITE_NAME)
    if _ocp_loaded(cur):
        return False
    old = cur + OLD_SUFFIX
    shutil.rmtree(old, ignore_errors=True)
    try:
        if os.path.isdir(cur):
            os.rename(cur, old)
    except OSError:
        return False
    try:
        os.rename(new, cur)
    except OSError:
        try:
            os.rename(old, cur)
        except OSError:
            pass
        return False
    try:
        os.remove(os.path.join(cur, COMPLETE_MARK))
    except OSError:
        pass
    shutil.rmtree(old, ignore_errors=True)
    return True


def cleanup_old_sites():
    """Blender açılışında, OCP henüz yüklenmemişken eski kurulum klasörlerini siler ve bekleyen
    hazırlık kurulumunu (v0.43.3) asıl klasöre geçirir."""
    import shutil
    # v0.43.4: takas yalnız kendi klasörümüz açıksa beklenir (başka eklenti OCP'yi önce açabilir).
    _swap_in()
    cur = _ext_dir(SITE_NAME)
    if cur and os.path.isdir(cur + OLD_SUFFIX):
        shutil.rmtree(cur + OLD_SUFFIX, ignore_errors=True)
    if "OCP" in sys.modules:
        return
    for name in OLD_SITE_NAMES:
        d = _ext_dir(name)
        if d and os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)


def ensure_path():
    """Çekirdek klasörünü sys.path'in en başına koyar: başka bir yerde (ör. Blender'ın
    extensions/.local wheel klasöründe) yarım kalmış bir OCP kopyası bizimkini gölgelemesin.
    Başka bir eklenti OCP'yi zaten açtıysa kernel_available onu kullanır."""
    d = site_dir(create=False)
    if not (d and os.path.isdir(d)):
        return
    norm = os.path.normcase(os.path.normpath(d))
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.normpath(p)) != norm]
    sys.path.insert(0, d)


def _inside(f, d):
    f = os.path.normcase(os.path.abspath(f))
    d = os.path.normcase(os.path.abspath(d))
    return f.startswith(d.rstrip(os.sep) + os.sep)


def _pyd_loaded(d):
    """d/OCP içindeki native OCP modülü bu süreçte yüklü mü? sys.modules'dan düşse de bellekte
    kalır; Windows'a sorulur."""
    if os.name != "nt" or not (d and os.path.isdir(d)):
        return False
    import ctypes
    import glob
    k32 = ctypes.WinDLL("kernel32")
    k32.GetModuleHandleW.restype = ctypes.c_void_p
    k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    return any(k32.GetModuleHandleW(p) for p in glob.glob(os.path.join(d, "OCP", "OCP*.pyd")))


def kernel_available(force=False):
    """v0.43.4: başka bir eklenti (ör. STEPper Reborn, extensions/.local wheel'i) OCP'yi önce
    açtıysa sys.modules'taki o kopya kullanılır; aynı süreçte ikinci kopya açılamaz (pybind11
    "already registered"), o yüzden OCP modülleri asla sys.modules'tan atılmaz."""
    if _occ["ok"] is not None and not force:
        return _occ["ok"]
    ensure_path()
    importlib.invalidate_caches()
    try:
        import OCP
        ver = str(getattr(OCP, "__version__", ""))
        if ver and not ver.startswith(REQUIRED_MAJOR):
            _occ["ok"] = False
            _occ["error"] = (f"Uyumsuz OCP {ver} yüklü ({os.path.dirname(OCP.__file__)}). "
                             "Başka bir eklenti yüklüyorsa onu kapatıp Blender'ı yeniden başlat")
            return False
        for mod in REQUIRED_MODULES:
            importlib.import_module("OCP." + mod)
        _occ["ok"] = True
        _occ["error"] = ""
    except Exception as e:  # ImportError, DLL hataları vb.
        _occ["ok"] = False
        msg = str(e)
        if "already registered" in msg:
            # pybind11: OCP bu süreçte bir kez başlatılmış; aynı oturumda yeniden yüklenemez.
            msg = "OCP bu oturumda zaten açılmış, yeniden yüklenemiyor. Blender'ı yeniden başlat"
            if _occ["first"]:
                msg += f" (ilk hata: {_occ['first'][:120]})"
        elif not _occ["first"]:
            _occ["first"] = msg
        _occ["error"] = msg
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
        import shutil
        for pkg in PACKAGES:
            _state["last"] = f"{pkg} indiriliyor, birkaç dakika sürebilir..."
            shutil.rmtree(target, ignore_errors=True)   # önceki denemeden kalan yarım kurulum
            os.makedirs(target, exist_ok=True)
            rc = _run([py, "-m", "pip", "install", "--no-warn-script-location",
                       "--target", target, pkg], log)
            if rc == 0:
                ok = True
                log.append(f"KURULDU: {pkg}")
                break
        if ok:
            open(os.path.join(target, COMPLETE_MARK), "w").close()
            _state["swapped"] = _swap_in()
            log.append("Çekirdek klasörü güncellendi." if _state["swapped"] else
                       "Eski çekirdek bu oturumda açık: takas Blender yeniden açılınca yapılacak.")
        else:
            shutil.rmtree(target, ignore_errors=True)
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
        if not _state["swapped"]:
            _state["last"] = ("Çekirdek indirildi. Eski çekirdek bu oturumda açık olduğu için "
                              "yenisi Blender yeniden başlatılınca kullanılacak.")
        elif kernel_available(force=True):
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
    target = stage_dir(create=True)
    _state.update(running=True, last="Başlatılıyor...", line="", t0=time.time(), result=None,
                  error="", announced=True, swapped=False)
    threading.Thread(target=_worker, args=(target,), daemon=True).start()
    bpy.app.timers.register(_redraw_tick, first_interval=0.5)
