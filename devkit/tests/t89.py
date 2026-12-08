# v0.43.1: Çekirdeği kur — kullanıcı: "Çekirdeği kur diyorum ama hiçbir şey olmuyor". Kurulum
# arka planda başlıyordu ama şerit penceresi ilerlemeyi / sonucu / hatayı göstermiyordu.
exec(open("t42.py").read().split("def tang():")[0])
import os, sys, tempfile, importlib, stat
import types as _t

def check(cond, msg):
    print(("  tamam  " if cond else "  HATA   ") + msg)
    if not cond:
        raise SystemExit(1)

kernel = _t.ModuleType("blendcad.kernel"); kernel.__package__ = "blendcad"
exec(compile(open("/home/claude/blendcad/kernel.py").read(), "kernel.py", "exec"), kernel.__dict__)
sys.modules["blendcad.kernel"] = kernel
root = tempfile.mkdtemp()
target = os.path.join(root, "ext", kernel.SITE_NAME); os.makedirs(target)

# sahte python: "-m pip --version" tamam; novtk paketi bulunamaz, ikinci paket kurulur (FAIL=1: ikisi de)
fake = os.path.join(root, "fakepy")
open(fake, "w").write("""#!/bin/sh
if [ "$3" = "--version" ]; then echo "pip 25.0"; exit 0; fi
for a in "$@"; do last="$a"; done
echo "Collecting $last"
echo "Downloading cadquery_ocp-7.9.3.1-cp313-win_amd64.whl (48.2 MB)"
case "$last" in *novtk*) echo "ERROR: No matching distribution found for $last"; exit 1;; esac
if [ -n "$FAIL" ]; then echo "ERROR: Could not install packages due to an OSError: erişim engellendi"; exit 1; fi
echo "Successfully installed cadquery-ocp"
""")
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
kernel.sys = _t.SimpleNamespace(executable=fake, version="3.13 (sahte)", path=sys.path, modules=sys.modules)
msgs = []
kernel.NOTIFY[:] = [msgs.append]
avail = {"v": True}
kernel.kernel_available = lambda force=False: avail["v"]

print("A) _run: çıktı satırı canlı, hata satırı yakalanır")
log = []
rc = kernel._run([fake, "-m", "pip", "install", "x-novtk"], log)
check(rc == 1, "çıkış kodu 1")
check(kernel._state["error"].startswith("ERROR: No matching"), f"hata satırı: {kernel._state['error']}")
check(kernel._state["line"].startswith("ERROR"), "son satır durumda")

print("B) Başarılı kurulum: ilk paket olmazsa ikincisi; sonuç bildirilir")
kernel._state.update(running=True, error="", result=None, announced=True, t0=1.0)
kernel._worker(target)
st = kernel._state
check(st["result"] is True and not st["running"], "kuruldu, iş bitti")
check(os.path.isfile(st["log_path"]) and "KURULDU: cadquery-ocp" in open(st["log_path"], encoding="utf-8").read(),
      "günlük yazıldı")
check(msgs == [], "bildirim ana iş parçacığında (tick) yapılır")
kernel._announce()
check(len(msgs) == 1 and "yüklendi" in msgs[0], f"bildirim: {msgs}")
kernel._announce()
check(len(msgs) == 1, "bir kez bildirilir")

print("C) Kuruldu ama bu oturumda yüklenemedi → yeniden başlat")
kernel._state.update(running=True, error="", result=None, announced=True)
kernel._worker(target); avail["v"] = False; kernel._occ["error"] = "DLL load failed"
kernel._announce()
check("yeniden başlat" in msgs[-1], msgs[-1])

print("D) Başarısız kurulum: hata ve günlük gösterilir")
os.environ["FAIL"] = "1"
kernel._state.update(running=True, error="", result=None, announced=True)
kernel._worker(target)
del os.environ["FAIL"]
kernel._announce()
check(kernel._state["result"] is False, "sonuç: başarısız")
check("OSError" in msgs[-1] and "başarısız" in msgs[-1], f"bildirimde hata: {msgs[-1]}")

print("E) Şerit penceresi: sürerken / sonra")
fs = importlib.import_module("blendcad.ribbon_formspecs")
class UI:
    def __init__(s): s.items = []
    def label(s, text, tone="", icon=None, **k): s.items.append(("L", text, tone))
    def button(s, text, fn, icon=None, primary=False, enabled=True, **k): s.items.append(("B", text, enabled, fn))
ui = UI()
kernel._state.update(running=True, line="Downloading cadquery_ocp (48.2 MB)", t0=__import__("time").time() - 75)
fs._kernel_install(ui)
txt = [x[1] for x in ui.items]
check(any("Kuruluyor… 1:1" in t for t in txt), f"süre gösterilir: {txt[0]}")
check("Downloading cadquery_ocp (48.2 MB)" in txt, "pip satırı gösterilir")
check([x[2] for x in ui.items if x[0] == "B"] == [False], "sürerken düğme pasif")
kernel._state.update(running=False)
ui = UI(); fs._kernel_install(ui)
labs = [(x[1], x[2]) for x in ui.items if x[0] == "L"]
btns = [x[1] for x in ui.items if x[0] == "B"]
check(any("başarısız" in t and tone == "err" for t, tone in labs), f"sonuç: {labs}")
check(any("OSError" in t for t, _ in labs), "hata satırı")
check(btns == ["Yeniden dene", "Günlüğü aç"], f"düğmeler: {btns}")
kernel._state.update(result=None, last="", error="", log_path="")
ui = UI(); fs._kernel_install(ui)
check([x[1] for x in ui.items] == ["Çekirdeği kur"], "ilk açılış: yalnız Kur")
print("SONUÇ: tamam")
