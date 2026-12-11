"""v0.54.0: Oturum kaydı — denemeler boyunca her şeyi diske yazar, bitince tek zip verir.

Kullanıcı hataları tek tek anlatmak zorunda kalmasın diye: kayıt açıkken
  * BlendCAD'in bütün günlüğü (hesaplar, araç eylemleri, konsola düşen her satır ve hata)
  * tuş basışları / tıklar (hangi alanda), çalışan operatörler (adı ve ayarları)
  * gövde / yüzey / işlem durumlarının değişimleri
  * başarısız yüzey ve işlemlerin GİRDİ GEOMETRİSİ (yeniden üretmek için JSON)
  * hata anlarında ekran görüntüsü (sınırlı sayıda)
satır satır, hemen diske yazılır (Blender çökse de kayıt kalır). Dosya açılınca kayıt yeni
dosyada sürer. "Bitir" ile: son durum, Blender raporları, sahnenin bir kopyası (.blend)
eklenir ve hepsi tek bir zip olur; yol panoya kopyalanır, klasör açılır. Zip sohbete eklenir.
"""
import json
import os
import platform
import shutil
import sys
import time
import traceback
import zipfile

import bpy

from . import recorder

_S = {"on": False, "dir": None, "file": None, "t0": 0.0, "op": None, "shots": 0,
      "last_shot": 0.0, "geo": 0, "geo_keys": set(), "lines": 0, "ops_seen": 0,
      "last_state": None, "errors": 0, "bytes": 0, "zip": None}
MAX_SHOTS = 40
MAX_GEO = 200
MAX_BYTES = 40 * 1024 * 1024
ERR_WORDS = ("Traceback", "Error", "HATA", "Hata", "hata:", "başarısız", "kurulamadı",
             "eklenemedi", "yapılamadı", "Exception")
KEY_SKIP = recorder.KEY_SKIP | {"MOUSEMOVE", "WINDOW_DEACTIVATE", "TRACKPADPAN",
                                "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM"}


def active():
    return _S["on"]


def folder():
    return _S["dir"]


def elapsed():
    return time.time() - _S["t0"] if _S["on"] else 0.0


# ---------------------------------------------------------------- yazma

def write(cat, msg):
    """Kayıt dosyasına bir satır (recorder.log da buraya yazar)."""
    f = _S["file"]
    if f is None or _S["bytes"] > MAX_BYTES:
        return
    try:
        line = f"{time.time() - _S['t0']:9.2f}  [{cat}] {msg}\n"
        f.write(line)
        f.flush()
        _S["bytes"] += len(line)
        _S["lines"] += 1
        if cat in ("HATA", "hata") or (cat in ("konsol", "hesap", "seç", "çizim", "sonuç") and
                                       any(w in msg for w in ERR_WORDS)):
            _S["errors"] += 1
            _want_shot(msg)
    except Exception:
        pass


def _block(title, lines):
    write("----", f"{title}")
    for ln in lines:
        write("    ", ln)


def _want_shot(msg):
    now = time.time()
    if _S["shots"] >= MAX_SHOTS or now - _S["last_shot"] < 4.0:
        return
    _S["last_shot"] = now
    try:
        bpy.app.timers.register(_shot, first_interval=0.3)
    except Exception:
        pass


def _shot():
    if not _S["on"]:
        return None
    try:
        win = bpy.context.window_manager.windows[0]
        d = os.path.join(_S["dir"], "goruntuler")
        os.makedirs(d, exist_ok=True)
        _S["shots"] += 1
        path = os.path.join(d, f"{_S['shots']:02d}_{time.time() - _S['t0']:07.1f}s.png")
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.screen.screenshot(filepath=path)
        write("görüntü", os.path.basename(path))
    except Exception as e:
        write("görüntü", f"alınamadı: {e}")
    return None


# ---------------------------------------------------------------- hesap sonuçları

def _plain(v):
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if hasattr(v, "tolist"):
        return v.tolist()
    if hasattr(v, "__len__") and hasattr(v, "__getitem__") and not isinstance(v, str):
        try:
            return [float(x) for x in v]
        except Exception:
            pass
    if isinstance(v, (int, float, str, bool)) or v is None:
        return v
    return str(v)


def on_result(obj, job, res, cmd):
    """core._apply'dan: hesap sonucunu ve başarısız girdilerin geometrisini kaydeder."""
    if not _S["on"] or cmd == "ghost":
        return
    try:
        name = obj.name
        bad_p = {idx: info for idx, (ok, info) in res.get("patches", {}).items() if not ok}
        bad_f = {uid: info for uid, (ok, info) in res.get("features", {}).items() if not ok}
        write("sonuç", f"{name}: {'OK' if res.get('ok') else 'HATA'} · "
                       f"{res.get('shape_info') or res.get('error') or ''} · "
                       f"{res.get('ms', 0):.0f} ms · önizleme={bool(job.get('preview'))}")
        for idx, info in bad_p.items():
            pn = next((p["name"] for p in job.get("patches", ()) if p["idx"] == idx), idx)
            write("hata", f"{name} yüzey '{pn}': {info}")
        for uid, info in bad_f.items():
            write("hata", f"{name} işlem '{job.get('feature_names', {}).get(uid, uid)}': {info}")
        if not res.get("ok") and res.get("error"):
            write("hata", f"{name}: {res.get('error')}")
        if (bad_p or bad_f or not res.get("ok")) and _S["geo"] < MAX_GEO:
            key = (name, job.get("sig"), tuple(sorted(bad_p)), tuple(sorted(bad_f)))
            if key in _S["geo_keys"]:
                return
            _S["geo_keys"].add(key)
            _S["geo"] += 1
            d = os.path.join(_S["dir"], "geometri")
            os.makedirs(d, exist_ok=True)
            pats = [p for p in job.get("patches", ()) if p["idx"] in bad_p] or \
                list(job.get("patches", ()))
            data = {"body": name, "error": res.get("error"), "patch_errors": bad_p,
                    "feature_errors": bad_f, "tol": job.get("tol"),
                    "sew_tol": job.get("sew_tol"), "mirrors": job.get("mirrors"),
                    "make_solid": job.get("make_solid"), "preview": job.get("preview"),
                    "patches": [{k: _plain(v) for k, v in p.items()} for p in pats],
                    "stages": [{k: _plain(v) for k, v in st.items()
                                if k in ("op", "uid", "key", "kind", "bool_type", "items",
                                         "holes", "p")}
                               for st in job.get("stages", ())]}
            path = os.path.join(d, f"{_S['geo']:03d}_{name}.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, default=str)
            write("geometri", f"{os.path.basename(path)} (başarısız girdiler)")
    except Exception as e:
        write("kayıt", f"sonuç kaydedilemedi: {e}")


# ---------------------------------------------------------------- başlat / bitir

def _reports_text(context):
    """Bilgi editöründeki raporlar (metin). Blender 5'te ui.reports_to_textblock kalktı
    (v0.55.0, oturum kaydı: "could not be found"); yerine Bilgi alanında hepsini seçip
    info.report_copy ile panoya alınır, pano eski hâline döner. Ekranda Bilgi alanı yoksa
    bir alan geçici olarak Bilgi'ye çevrilir."""
    wm = context.window_manager
    win = wm.windows[0]
    if "reports_to_textblock" in dir(bpy.ops.ui):          # Blender 4.x
        with context.temp_override(window=win):
            bpy.ops.ui.reports_to_textblock()
        txt = next((t for t in bpy.data.texts if t.name.startswith("Recent Reports")), None)
        if txt is None:
            return ""
        text = txt.as_string()
        bpy.data.texts.remove(txt)
        return text
    areas = list(win.screen.areas)
    area = next((a for a in areas if a.type == "INFO"), None)
    old = None
    if area is None:
        area = next((a for a in areas if a.type != "VIEW_3D"), None) or areas[0]
        old = area.ui_type
        area.ui_type = "INFO"
    clip = wm.clipboard
    try:
        region = next(r for r in area.regions if r.type == "WINDOW")
        with context.temp_override(window=win, area=area, region=region):
            bpy.ops.info.select_all(action="SELECT")
            bpy.ops.info.report_copy()
            bpy.ops.info.select_all(action="DESELECT")
        return wm.clipboard
    finally:
        wm.clipboard = clip
        if old is not None:
            area.ui_type = old


def start(context):
    if _S["on"]:
        return _S["dir"]
    base = recorder._report_dir()
    d = os.path.join(base, time.strftime("oturum_%Y%m%d_%H%M%S"))
    os.makedirs(d, exist_ok=True)
    _S.update(on=True, dir=d, t0=time.time(), shots=0, last_shot=0.0, geo=0,
              geo_keys=set(), lines=0, last_state=None, errors=0, bytes=0, zip=None,
              ops_seen=len(context.window_manager.operators))
    _S["file"] = open(os.path.join(d, "kayit.txt"), "a", encoding="utf-8", buffering=1)
    write("oturum", f"=== BlendCAD oturum kaydı · {time.strftime('%Y-%m-%d %H:%M:%S')} ===")
    write("oturum", f"BlendCAD {recorder._version()} · Blender {bpy.app.version_string} · "
                    f"{platform.system()} {platform.release()} · Python "
                    f"{sys.version.split()[0]}")
    write("oturum", f"dosya: {bpy.data.filepath or '(kaydedilmemiş)'}")
    try:
        _block("başlangıç durumu", recorder.snapshot(context))
    except Exception as e:
        write("oturum", f"durum okunamadı: {e}")
    return d


def stop(context):
    """Kaydı bitirir, zip yapar. Zip yolu."""
    if not _S["on"]:
        return _S.get("zip")
    try:
        _block("son durum", recorder.snapshot(context))
    except Exception as e:
        write("oturum", f"son durum okunamadı: {e}")
    try:
        log_path = __import__(__package__ + ".core", fromlist=["core"])._client().log_path
        if log_path and os.path.isfile(log_path):
            shutil.copy(log_path, os.path.join(_S["dir"], "hesap_sureci.log"))
    except Exception:
        pass
    try:                                         # Blender'ın Bilgi raporları
        text = _reports_text(context)
        if text:
            with open(os.path.join(_S["dir"], "blender_raporlari.txt"), "w",
                      encoding="utf-8") as f:
                f.write(text)
    except Exception as e:
        write("oturum", f"Blender raporları alınamadı: {e}")
    try:                                         # sahnenin kopyası (açık dosya değişmez)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(_S["dir"], "sahne.blend"),
                                    copy=True, compress=True)
        write("oturum", "sahne.blend kopyası alındı")
    except Exception as e:
        write("oturum", f"sahne kopyası alınamadı: {e}")
    write("oturum", f"=== kayıt bitti · {elapsed():.0f} sn · {_S['lines']} satır · "
                    f"{_S['errors']} hata satırı · {_S['geo']} geometri · {_S['shots']} görüntü")
    try:
        _S["file"].close()
    except Exception:
        pass
    _S["file"] = None
    _S["on"] = False
    op = _S["op"]
    if op is not None:
        try:
            op.stop_now = True
        except Exception:
            pass
        _S["op"] = None
    d = _S["dir"]
    zpath = d + ".zip"
    try:
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _dirs, files in os.walk(d):
                for fn in files:
                    full = os.path.join(root, fn)
                    z.write(full, os.path.join(os.path.basename(d),
                                               os.path.relpath(full, d)))
    except Exception:
        traceback.print_exc()
        zpath = d
    _S["zip"] = zpath
    return zpath


# ---------------------------------------------------------------- olay dinleyici

class BLENDCAD_OT_session_listen(bpy.types.Operator):
    """Kayıt açıkken tuş / tık / operatör / durum değişimlerini yazar (olayları geçirir)."""
    bl_idname = "blendcad.session_listen"
    bl_label = "Oturum kaydı dinleyicisi"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        if not _S["on"] or _S["op"] is not None:
            return {"CANCELLED"}
        self.stop_now = False
        self.next_sample = 0.0
        self._timer = context.window_manager.event_timer_add(0.5, window=context.window)
        context.window_manager.modal_handler_add(self)
        _S["op"] = self
        return {"RUNNING_MODAL"}

    def _end(self, context):
        try:
            context.window_manager.event_timer_remove(self._timer)
        except Exception:
            pass
        if _S["op"] is self:
            _S["op"] = None
        return {"CANCELLED"}

    def _sample(self, context):
        wm = context.window_manager
        ops = wm.operators
        n = len(ops)
        if n < _S["ops_seen"]:
            _S["ops_seen"] = 0
        for o in list(ops)[_S["ops_seen"]:]:
            try:
                props = []
                for p in o.bl_rna.properties:
                    if p.identifier == "rna_type":
                        continue
                    v = getattr(o.properties, p.identifier, None)
                    if v is not None and not hasattr(v, "bl_rna"):
                        props.append(f"{p.identifier}={_plain(v)}")
                write("operatör", f"{o.bl_idname} {' '.join(props)[:300]}")
            except Exception:
                pass
        _S["ops_seen"] = n
        try:
            st = recorder._short_state(context)
        except Exception as e:
            st = [f"durum okunamadı: {e}"]
        if st != _S["last_state"]:
            prev = set(_S["last_state"] or [])
            for s in st:
                if s not in prev:
                    write("durum", s)
            _S["last_state"] = st

    def modal(self, context, event):
        if self.stop_now or not _S["on"]:
            return self._end(context)
        if event.type == "TIMER":
            try:
                self._sample(context)
            except Exception:
                pass
            return {"PASS_THROUGH"}
        if event.type in KEY_SKIP or event.value not in ("PRESS", "CLICK", "DOUBLE_CLICK"):
            return {"PASS_THROUGH"}
        try:
            mods = "+".join(m for m, on in (("Ctrl", event.ctrl), ("Shift", event.shift),
                                            ("Alt", event.alt)) if on)
            key = f"{mods + '+' if mods else ''}{event.type}"
            uni = f" '{event.unicode}'" if event.unicode and event.unicode.isprintable() else ""
            write("girdi", f"{key}{uni} @ {recorder._area_at(context, event.mouse_x, event.mouse_y)}")
        except Exception:
            pass
        return {"PASS_THROUGH"}


def _listen_later():
    """Dinleyiciyi bir pencere bağlamında başlat (dosya açılınca da)."""
    if not _S["on"] or _S["op"] is not None:
        return None
    try:
        win = bpy.context.window_manager.windows[0]
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.blendcad.session_listen("INVOKE_DEFAULT")
    except Exception as e:
        write("oturum", f"dinleyici başlatılamadı: {e}")
    return None


class BLENDCAD_OT_session_rec(bpy.types.Operator):
    bl_idname = "blendcad.session_rec"
    bl_label = "Oturum kaydı"
    bl_description = ("Denemeler boyunca her şeyi (günlük, hatalar, tuşlar, işlemler, başarısız "
                      "yüzeylerin geometrisi, hata anlarında ekran görüntüsü) diske yazar. Tekrar "
                      "basınca biter: sahne kopyasıyla tek bir zip hazırlanır, yolu panoya "
                      "kopyalanır; zip'i sohbete ekle. Kısayol: Ctrl+Alt+Shift+R")
    bl_options = {"REGISTER"}

    def execute(self, context):
        if _S["on"]:
            z = stop(context)
            context.window_manager.clipboard = z
            try:
                bpy.ops.wm.path_open(filepath=os.path.dirname(z))
            except Exception:
                pass
            self.report({"INFO"}, f"Oturum kaydı bitti → {z} (yol panoya kopyalandı; zip'i "
                                  "sohbete ekle)")
        else:
            d = start(context)
            bpy.app.timers.register(_listen_later, first_interval=0.1)
            self.report({"INFO"}, f"Oturum kaydı başladı → {d} · denemelerini yap, bitince "
                                  "tekrar bas")
        _redraw()
        return {"FINISHED"}


def _redraw():
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                area.tag_redraw()
    except Exception:
        pass


@bpy.app.handlers.persistent
def _on_load_pre(*_a):
    if _S["on"]:
        write("oturum", f"dosya kapanıyor: {bpy.data.filepath or '(kaydedilmemiş)'}")
        if _S["op"] is not None:
            try:
                _S["op"].stop_now = True
            except Exception:
                pass
            _S["op"] = None


@bpy.app.handlers.persistent
def _on_load_post(*_a):
    if _S["on"]:
        write("oturum", f"dosya açıldı: {bpy.data.filepath or '(yeni)'}")
        bpy.app.timers.register(_listen_later, first_interval=0.5)


@bpy.app.handlers.persistent
def _on_save_post(*_a):
    if _S["on"]:
        write("oturum", f"dosya kaydedildi: {bpy.data.filepath}")


classes = (BLENDCAD_OT_session_listen, BLENDCAD_OT_session_rec)
_KEYMAPS = []


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.app.handlers.load_pre.append(_on_load_pre)
    bpy.app.handlers.load_post.append(_on_load_post)
    bpy.app.handlers.save_post.append(_on_save_post)
    recorder.SINKS.append(write)
    try:
        kc = bpy.context.window_manager.keyconfigs.addon
        if kc is not None:
            km = kc.keymaps.new(name="Window", space_type="EMPTY")
            kmi = km.keymap_items.new("blendcad.session_rec", "R", "PRESS", ctrl=True,
                                      alt=True, shift=True)
            _KEYMAPS.append((km, kmi))
    except Exception:
        traceback.print_exc()


def unregister():
    if _S["on"]:
        try:
            stop(bpy.context)
        except Exception:
            pass
    for km, kmi in _KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _KEYMAPS.clear()
    try:
        recorder.SINKS.remove(write)
    except ValueError:
        pass
    for lst, fn in ((bpy.app.handlers.load_pre, _on_load_pre),
                    (bpy.app.handlers.load_post, _on_load_post),
                    (bpy.app.handlers.save_post, _on_save_post)):
        try:
            lst.remove(fn)
        except ValueError:
            pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
