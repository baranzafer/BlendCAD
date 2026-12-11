"""v0.55.0: oturum kaydındaki başarısız yüzeyleri GERÇEK OCC ile yeniden oynatır.
    python devkit/tools/occ_replay.py <eklenti klasörü> <geometri/*.json | oturum klasörü | zip> [yöntem]

Oturum kaydı (Ctrl+Alt+Shift+R) başarısız her hesapta girdileri `geometri/NNN_<gövde>.json`
olarak yazar (session_rec.on_result). Bu araç her JSON'daki yamaları motorun kurduğu gibi
(`Builder.face` / `network_faces`) yeniden kurar ve sonucu yazdırır. İsteğe bağlı üçüncü
argüman yöntemi zorlar (ör. QUAD, COONS, AUTO, NETWORK) — aynı döngüyü başka yöntemle denemek
için. Çıkış kodu: herhangi bir yama hâlâ başarısızsa 1."""
import glob, json, os, shutil, sys, tempfile, zipfile

_src = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/blendcad")
_pkg = tempfile.mkdtemp()
os.makedirs(os.path.join(_pkg, "mc"))
open(os.path.join(_pkg, "mc", "__init__.py"), "w").close()
for _f in os.listdir(_src):
    if _f.endswith(".py") and _f != "__init__.py":
        shutil.copy(os.path.join(_src, _f), os.path.join(_pkg, "mc", _f))
sys.path.insert(0, _pkg)
from mc import geometry as g            # noqa: E402
from mc.errors import CadError          # noqa: E402


def _inputs(arg):
    if arg.lower().endswith(".zip"):
        d = tempfile.mkdtemp()
        with zipfile.ZipFile(arg) as z:
            z.extractall(d)
        arg = d
    if os.path.isdir(arg):
        return sorted(glob.glob(os.path.join(arg, "**", "geometri", "*.json"), recursive=True))
    return [arg]


def replay(path, force=None):
    d = json.load(open(path, encoding="utf-8"))
    tol = d.get("tol") or 1e-3
    bad = 0
    print(f"== {os.path.basename(path)} · {d.get('body')}")
    for p in d["patches"]:
        method = force or p["method"]
        was = d.get("patch_errors", {}).get(str(p["idx"]), "")
        try:
            if method == "NETWORK" or (force == "NETWORK"):
                segs = p.get("segs") or p.get("chain")
                _f, label, _l = g.network_faces(segs, p.get("net") or {}, False, tol)
            else:
                if not p.get("chain"):
                    print(f"   {p['name']}: {method} için döngü (chain) yok, atlandı")
                    continue
                b = g.Builder()
                kw = {"blend": p["blend"]} if p.get("blend", "SHARP") != "SHARP" else {}
                if kw and p.get("weight") is not None:
                    kw["weight"] = p["weight"]
                _f, label = b.face(p["chain"], p["sides"], method, False, **kw)
            print(f"   ok    {p['name']} [{method}] {label}")
        except CadError as e:
            bad += 1
            print(f"   HATA  {p['name']} [{method}] {e}")
        if was:
            print(f"         (kayıttaki hata: {was})")
    return bad


if __name__ == "__main__":
    force = sys.argv[3].upper() if len(sys.argv) > 3 else None
    total = 0
    for f in _inputs(sys.argv[2]):
        total += replay(f, force)
    print("SONUÇ:", "tamam" if not total else f"{total} yama başarısız")
    sys.exit(1 if total else 0)
