"""Hesap motoru: bütün OpenCASCADE işleri burada yapılır.

Bu modül bpy KULLANMAZ. Ya ayrı bir Python sürecinde (engine_host.py, varsayılan) ya da
yedek olarak doğrudan Blender içinde çalışır. Girdi/çıktılar düz Python + numpy verisidir;
OCC şekilleri bu modülün dışına hiç çıkmaz. Böylece:
  * ağır fillet/boolean hesabı sırasında Blender donmaz,
  * OCC içinde bir çökme olursa Blender değil sadece hesap süreci kapanır.
"""

import math
import time
import traceback

import numpy as np

from .errors import CadError

_builders = {}      # gövde adı -> Builder (ortak köşe/kenar/yüz kayıtları)
_bevel_cache = {}   # gövde adı -> (anahtar, şekil, sonuçlar, boolean kenarları)
_final = {}         # gövde adı -> {"shape", "solid", "info"} son tam kalite
_stage_base = {}    # gövde adı -> {aşama anahtarı: fillet öncesi şekil} (hayalet önizleme)
_bool_new = {}      # gövde adı -> {boolean uid: [kenar kaydı]} son tam kalite
_tool_cache = {}    # araç adı -> (anahtar, katı)
_prim_cache = {}    # v0.36.0: parça (vida / somun) adı -> (anahtar, katı)
_tool_good = {}     # araç adı -> son başarıyla okunan katı
_sweep_lines = {}   # gövde adı -> {süpürme uid: [araç kenar çizgileri]} (önizleme çizimi)


def _geo():
    from . import geometry
    return geometry


# ---------------------------------------------------------------- yardımcılar

def _desc_dist(a_s, a_len, b_s, b_len):
    """İki kenar tanımlayıcısı arasındaki fark (yönden bağımsız)."""
    A, B = np.asarray(a_s, dtype=np.float64), np.asarray(b_s, dtype=np.float64)
    if A.shape != B.shape:
        return float("inf")
    d1 = np.linalg.norm(A - B, axis=1).mean()
    d2 = np.linalg.norm(A - B[::-1], axis=1).mean()
    dc = np.linalg.norm(A.mean(axis=0) - B.mean(axis=0))
    return float(0.5 * min(d1, d2) + dc + 0.5 * abs(a_len - b_len))


def resolve_ref(desc, cands):
    """Kayıtlı kenar tanımını aday kenarlar arasında eşler. Tam eşleşme ya da açık ara en
    yakın tek aday kabul edilir; iki aday neredeyse eşit yakınsa (belirsiz) reddedilir.
    (aday indeksi | None, sebep)"""
    if not cands:
        return None, "kaynak boolean yeni kenar üretmedi"
    sc = sorted((_desc_dist(desc["s"], desc["len"], c["s"], c["len"]), i)
                for i, c in enumerate(cands))
    best, i = sc[0]
    if len(sc) == 1 or best <= 1e-7:
        return i, ""
    second = sc[1][0]
    if second <= best * 1.5 + 1e-9:
        return None, "kenar belirsizleşti (iki aday eşit yakın); kenarı yeniden seç"
    return i, ""


def _mirror_polys(polys, mirrors):
    geometry = _geo()
    out = list(polys)
    for origin, normal in mirrors:
        out += [geometry._reflect(q, origin, normal) for q in out]
    return out


def _tool_shape(spec):
    geometry = _geo()
    name = spec["name"]
    if spec["kind"] == "cad":
        f = _final.get(name)
        if f is None:
            raise CadError(f"'{name}' gövdesi hesaplanamadı")
        if not f["solid"]:
            raise CadError(f"Araç '{name}' kapalı katı değil ({f['info']}); "
                           "aracın bütün yüzeylerini tamamla")
        return f["shape"]
    hit = _tool_cache.get(name)
    if hit is not None and hit[0] == spec["key"]:
        return hit[1]
    if spec.get("verts") is None:
        last = _tool_good.get(name)
        if last is None:
            raise CadError(f"İkincil parça okunamadı: {spec.get('read_error') or 'veri yok'}")
        print("[BlendCAD] ikincil parça okunamadı, son çalışan şekil kullanılıyor")
        return last
    sh = geometry.mesh_to_solid(spec["verts"], spec["polys"])
    _tool_cache[name] = (spec["key"], sh)
    _tool_good[name] = sh
    return sh


def _resolve_geo(name, item, bool_new, tol):
    """Fillet'in gövde kenarı referanslarını o anki boolean kenarlarına çözer.
    (sık örnekli çizgiler, {ref id: güncel tanım}, [hata], {uid: kullanılan aday indeksleri})"""
    geometry = _geo()
    polys, updates, errs, used = [], {}, [], {}
    for g in item.get("geo", ()):
        cands = bool_new.get(g["src"])
        if cands is None:
            errs.append("kaynak boolean bulunamadı ya da bu fillet'ten sonra geliyor")
            continue
        k, why = resolve_ref(g["desc"], cands)
        if k is None:
            errs.append(why)
            continue
        c = cands[k]
        try:
            polys.append(geometry.edge_dense(c["edge"], tol))
        except Exception as e:
            errs.append(f"kenar örneklenemedi: {e}")
            continue
        used.setdefault(g["src"], set()).add(k)
        updates[g["id"]] = {"s": c["s"].tolist(), "len": c["len"]}
    return polys, updates, errs, used


def _ghost_for(shape, item, polys, mirrors, tol):
    geometry = _geo()
    try:
        edges = geometry.match_edges(shape, _mirror_polys(polys, mirrors), tol)
        okf = geometry.two_face_filter(shape)
        edges = [e for e in edges if okf(e)]
        return geometry.fillet_ghost(shape, edges, item["kind"], float(item["size"]))
    except Exception:
        traceback.print_exc()
        return None


def _merge_ghosts(parts):
    parts = [g for g in parts if g is not None]
    if not parts:
        return None
    V, T, L, off = [], [], [], 0
    for v, t, l in parts:
        V.append(v)
        T.append(t + off)
        L.append(l)
        off += len(v)
    return {"verts": np.vstack(V), "tris": np.vstack(T),
            "lines": np.vstack(L) if L else np.zeros((0, 3), np.float32)}


# ---------------------------------------------------------------- gövde hesabı

def _sweep_stage(name, st, shape, bool_new, tol, mirrors, run_bevels, job, preview, deep,
                 bevel_done, results, upd, used, sweep_lines):
    """Profil Süpürme (v0.26.0): profil yol boyunca süpürülür, araç gövdeye boolean olarak
    uygulanır. Yol tel kafes segmentleri ve / veya boolean'ın oluşturduğu gövde kenarlarıdır.
    Sonuç gövde st["_out"]'a yazılır."""
    geometry = _geo()
    from . import sweep
    uid = st["uid"]
    try:
        gp, gu, ge, gused = _resolve_geo(name, st, bool_new, tol)
        for src, ks in gused.items():
            used.setdefault(src, set()).update(ks)
        if gu:
            upd[uid] = gu
        if ge and not gp and not st["path"]:
            raise CadError("Model kaynaklı: yolun gövde kenarı bulunamadı: " + ge[0])
        pieces = [("bez", p) for p in st["path"]] + [("pts", P) for P in gp]
        tools, tinfo = sweep.make_tool(shape, pieces, st["profile"], st["params"], tol)
        try:
            sweep_lines[uid] = [np.asarray(p, dtype=np.float32) for t in tools
                                for p in geometry.shape_edge_polylines(t)]
        except Exception:
            traceback.print_exc()
        if st["mirror_tool"] and mirrors:
            tools = [m for t in tools for m in geometry.mirror_copies(t, mirrors)]
        if st["bool_type"] == "INTERSECT" and len(tools) > 1:
            tl = tools[0]
            for t in tools[1:]:
                tl = geometry.safe_boolean("UNION", tl, t)
            tools = [tl]
        before = shape
        out, ok, info = geometry.apply_boolean(
            shape, tools, st["bool_type"], st["edge_size"] if run_bevels else 0.0,
            st["edge_mode"], tol, job["smooth"], preview=preview, deep=uid in deep,
            after_bevel=bevel_done)
        results[uid] = (ok, f"{info} · {tinfo}")
        st["_out"] = out
        if st.get("want_edges"):
            try:
                bool_new[uid] = geometry.edge_records(
                    geometry.boolean_new_edges(out, before, tools, "ALL", tol))
            except Exception:
                traceback.print_exc()
    except CadError as e:
        results[uid] = (False, str(e))
    except Exception as e:
        traceback.print_exc()
        results[uid] = (False, f"Hata: {e}")


PROGRESS = None        # v0.35.0: ilerleme bildirimi (süreçte engine_host bağlar): fn(metin)
WAITING = "Bekliyor — hesap süre sınırında durdu (devam etmek için: Devam et)"


def _progress(text):
    fn = PROGRESS
    if fn is not None:
        try:
            fn(text)
        except Exception:
            pass


def _stage_label(st, names):
    """Aşamanın kullanıcıya görünen adı (fillet aşamasında birden çok kenar özelliği)."""
    if st["op"] == "BEVEL":
        nm = [names.get(it["uid"], "Fillet") for it in st["items"]]
        return nm[0] if len(nm) == 1 else f"{nm[0]} +{len(nm) - 1}"
    return names.get(st.get("uid"), st["op"])


def _stage_uids(st):
    return [it["uid"] for it in st["items"]] if st["op"] == "BEVEL" else [st.get("uid")]


def build(job):
    geometry = _geo()
    t0 = time.perf_counter()
    name, preview = job["name"], job["preview"]
    res = {"ok": False, "error": "", "patches": {}, "features": {}, "geo_updates": {},
           "errors": list(job.get("errors", ()))}
    job["_t_engine"] = t0
    _progress("yüzeyler kuruluyor")
    try:
        _build(job, res, geometry)
    except CadError as e:
        res["error"] = str(e)
    except Exception as e:
        traceback.print_exc()
        res["error"] = f"Hata: {e}"
    res["ms"] = (time.perf_counter() - t0) * 1000.0
    return res


def _build(job, res, geometry):
    name, preview = job["name"], job["preview"]
    errors = res["errors"]
    tol = job["tol"]
    mirrors = [tuple(map(tuple, m)) for m in job["mirrors"]]

    if job.get("primitive"):                 # v0.36.0: vida / somun (ölçülerden)
        _progress("parça kuruluyor")
        prim = job["primitive"]
        hit = _prim_cache.get(name)
        if hit is not None and hit[0] == prim["key"]:
            shape = hit[1]
        else:
            shape = geometry.make_part(prim)
            _prim_cache[name] = (prim["key"], shape)
        shape_info = "Kapalı katı · " + prim.get("label", "parça")
        res["shape_info"] = shape_info
        builder = geometry.Builder(prev=None)
        builder.face_keys = [("PART",) + tuple(prim["key"])]
        _builders[name] = builder
        _after_faces(job, res, geometry, name, preview, errors, tol, mirrors, builder,
                     shape, shape_info, [], [])
        return

    # 1) Ortak köşe/kenar kayıtlarıyla yüzleri üret
    builder = geometry.Builder(prev=_builders.get(name))
    patches = list(job["patches"])
    blended = any(p.get("blend", "SHARP") != "SHARP" for p in patches)
    if blended and hasattr(geometry, "blend_order"):
        patches = geometry.blend_order(patches)    # kaynaşacak yamalar komşularından sonra
        if hasattr(geometry, "blend_prepare"):
            geometry.blend_prepare(builder, patches)   # kaynaşan komşular: ortak teğet şeridi
    built = {}
    lips = []                                  # v0.53.0: oyuk dudakları (birleştirmeden sonra)
    for p in patches:
        if p.get("method") == "NETWORK":       # v0.53.0: Ana Yüzey (eğri ağı) + oyuklar
            try:
                if not hasattr(geometry, "network_faces"):
                    raise CadError("Ana yüzey bu çekirdekte yok")
                nfaces, label, nlips = geometry.network_faces(p["segs"], p.get("net") or {},
                                                              preview, tol)
                builder.face_keys.append(("NET", p["idx"], p.get("key")))
                res["patches"][p["idx"]] = (True, label)
                built[(p["idx"], 0)] = nfaces
                lips += nlips
            except CadError as e:
                res["patches"][p["idx"]] = (False, str(e))
                errors.append(p["name"])
            continue
        try:
            kw = {"blend": p["blend"]} if p.get("blend", "SHARP") != "SHARP" else {}
            if p.get("holes"):
                kw["holes"] = p["holes"]
            if kw.get("blend") and p.get("weight") is not None:
                kw["weight"] = p["weight"]             # teğet ağırlığı (v0.24.0)
            face, label = builder.face(p["chain"], p["sides"], p["method"], preview, **kw)
            info = f"{label} · {len(p['sides'])} kenar · {len(p['chain'])} segment"
            if p.get("holes"):
                info += f" · {len(p['holes'])} delik"
            if p.get("sub"):
                prev = res["patches"].get(p["idx"])
                if prev and prev[0]:
                    info = prev[1] + " | " + info
            res["patches"][p["idx"]] = (True, info)
            built[(p["idx"], p.get("sub", 0))] = face
        except CadError as e:
            res["patches"][p["idx"]] = (False, str(e))
            errors.append(p["name"])
    faces, face_src = [], []
    for p in job["patches"]:
        f = built.get((p["idx"], p.get("sub", 0)))
        if f is None:
            continue
        for ff in (f if isinstance(f, list) else [f]):   # Ana yüzey: ana yüz + oyuk duvarları
            faces.append(ff)
            face_src.append(p["idx"])
    _builders[name] = builder
    if not faces:
        if errors:
            raise CadError(f"Hatalı yüzey: {', '.join(errors)}")
        raise CadError("Etkin yüzey yok")

    # 2) Birleştir, aynala, katı yap
    shape, shape_info = geometry.assemble(faces, mirrors, job["sew_tol"], job["make_solid"])
    if lips and job["run_bevels"] and hasattr(geometry, "apply_lips"):
        _progress("oyuk dudakları")
        shape, ok = geometry.apply_lips(shape, lips, mirrors, tol)
        if not ok:
            shape_info += " · oyuk dudağı yuvarlatılamadı (yarıçapı küçült)"
    res["shape_info"] = shape_info
    _after_faces(job, res, geometry, name, preview, errors, tol, mirrors, builder, shape,
                 shape_info, faces, face_src)


def _after_faces(job, res, geometry, name, preview, errors, tol, mirrors, builder, shape,
                 shape_info, faces, face_src):

    # 3) Sıralı işlemler. Liste sırası = geçmiş sırası.
    run_bevels = job["run_bevels"]
    want_ghost = job.get("ghost", False) and not run_bevels
    stages = job["stages"]
    ghosts, bool_new, used = [], {}, {}
    if stages:
        key = (tuple(builder.face_keys), tuple(mirrors), job["make_solid"],
               tuple(st["key"] for st in stages),
               # v0.25.13: sonuçlar uid'yle döner; silinip yeniden eklenen (aynı geometri ve
               # ölçüdeki) özellik eski uid'nin önbellek sonucunu alıp "başarılı" sanılıyordu
               tuple(st.get("skey") or (st.get("uid"),) for st in stages),
               job["corner_mode"],
               round(job["factor"], 4), job["smooth"], run_bevels, want_ghost,
               tuple(sorted(job.get("deep", ()))))
        hit = _bevel_cache.get(name)
        if hit is not None and hit[0] == key:
            shape, results, bool_new, ghosts, used, upd = hit[1:]
            res["geo_updates"] = upd
        else:
            results, upd, bases = {}, {}, {}
            sweep_lines = {}
            deep = set(job.get("deep", ()))
            bevel_done = False             # bu aşamadan önce fillet uygulandı mı (teşhis ipucu)
            # v0.35.0: süre sınırı — bir aşama bittiğinde süre aşıldıysa kalanlar hesaplanmaz,
            # o ana kadarki gövde gösterilir ve kullanıcıya devam edilsin mi diye sorulur
            budget = float(job.get("budget") or 0.0)
            names = job.get("feature_names", {})
            t_build = job.get("_t_engine") or time.perf_counter()
            stage_ms, partial = [], None
            n_st = len(stages)
            for si, st in enumerate(stages):
                el = time.perf_counter() - t_build
                if budget > 0 and si > 0 and el > budget and (st["op"] != "BEVEL" or run_bevels):
                    rest = [s2 for s2 in stages[si:] if s2["op"] != "BEVEL" or run_bevels]
                    partial = {"done": si, "total": n_st, "elapsed": el, "budget": budget,
                               "next": [_stage_label(s2, names) for s2 in rest],
                               "uids": [u for s2 in rest for u in _stage_uids(s2)]}
                    for u in partial["uids"]:
                        results[u] = (True, WAITING)
                    break
                _progress(f"{si + 1}/{n_st} · {_stage_label(st, names)}")
                ts = time.perf_counter()
                stage_ms.append([_stage_label(st, names), _stage_uids(st), 0.0])
                try:
                    shape, bevel_done = _run_stage(
                        st, shape, name, job, results, upd, bases, bool_new, used, ghosts,
                        sweep_lines, deep, bevel_done, tol, mirrors, run_bevels, want_ghost,
                        preview, geometry)
                finally:
                    stage_ms[-1][2] = (time.perf_counter() - ts) * 1000.0
            res["stage_ms"] = stage_ms
            res["partial"] = partial
            res["geo_updates"] = upd
            _sweep_lines[name] = sweep_lines
            if partial is None:
                _bevel_cache[name] = (key, shape, results, bool_new, ghosts, used, upd)
                if not preview:
                    _stage_base[name] = bases
        for uid, r in results.items():
            res["features"][uid] = r
            if not r[0]:
                errors.append(job["feature_names"].get(uid, uid))

    if not preview and not res.get("partial"):
        _final[name] = {"shape": shape, "solid": "Kapalı katı" in shape_info,
                        "info": shape_info}
        _bool_new[name] = bool_new
    _progress("görüntü hazırlanıyor")
    _rest_of_build(job, res, geometry, name, preview, shape, shape_info, faces, face_src,
                   mirrors, tol, errors, ghosts, want_ghost, stages, bool_new, used)


def _run_stage(st, shape, name, job, results, upd, bases, bool_new, used, ghosts, sweep_lines,
               deep, bevel_done, tol, mirrors, run_bevels, want_ghost, preview, geometry):
    """Tek aşama (v0.35.0: döngüden ayrıldı, süre ölçülsün diye). (gövde, fillet yapıldı mı)"""
    if True:
        if True:
                if st["op"] == "BEVEL":
                    items = st["items"]
                    if not run_bevels and not want_ghost:
                        return shape, bevel_done
                    feats = []
                    for it in items:
                        gp, gu, ge, gused = _resolve_geo(name, it, bool_new, tol)
                        for src, ks in gused.items():
                            used.setdefault(src, set()).update(ks)
                        if gu:
                            upd[it["uid"]] = gu
                        if ge and not gp and not it["polys"]:
                            results[it["uid"]] = (False, "Gövde kenarı: " + ge[0])
                        feats.append((it, gp, ge))
                    live = [(it, gp, ge) for it, gp, ge in feats
                            if it["uid"] not in results]
                    if not run_bevels:
                        for it, gp, _ in live:
                            ghosts.append(_ghost_for(shape, it, list(it["polys"]) + gp,
                                                     mirrors, tol))
                        return shape, bevel_done
                    bases[st["skey"]] = shape
                    if not live:
                        return shape, bevel_done
                    shape, rr = geometry.apply_features(
                        shape, [{"kind": it["kind"], "size": it["size"], "polys": it["polys"],
                                 "geo_polys": gp, "deep": it["uid"] in deep}
                                for it, gp, _ in live],
                        mirrors, tol, job["corner_mode"], job["factor"],
                        job["smooth"] and not preview, fast=preview)
                    bevel_done = bevel_done or any(r[0] for r in rr)
                    for (it, gp, ge), r in zip(live, rr):
                        ok, info = r
                        if ok and ge:
                            info += f" · {len(ge)} gövde kenarı çözülemedi: {ge[0]}"
                        results[it["uid"]] = (ok, info)
                elif st["op"] == "HOLE":            # v0.33.0: delik
                    try:
                        before = shape
                        shape, ok, info, htools = geometry.apply_holes(
                            shape, st["holes"], tol, job["smooth"], preview=preview)
                        results[st["uid"]] = (ok, info)
                        if st.get("want_edges"):
                            try:
                                bool_new[st["uid"]] = geometry.edge_records(
                                    geometry.boolean_new_edges(shape, before, htools, "ALL",
                                                               tol))
                            except Exception:
                                traceback.print_exc()
                    except CadError as e:
                        results[st["uid"]] = (False, str(e))
                    except Exception as e:
                        traceback.print_exc()
                        results[st["uid"]] = (False, f"Hata: {e}")
                elif st["op"] == "EXTRUDE":         # v0.34.0: ekstrüzyon
                    try:
                        before = shape
                        shape, ok, info, etools = geometry.apply_extrude(
                            shape, st["picks"], st["p"], tol, mirrors, job["smooth"],
                            preview=preview)
                        results[st["uid"]] = (ok, info)
                        if st.get("want_edges"):
                            try:
                                bool_new[st["uid"]] = geometry.edge_records(
                                    geometry.boolean_new_edges(shape, before, etools, "ALL",
                                                               tol))
                            except Exception:
                                traceback.print_exc()
                    except CadError as e:
                        results[st["uid"]] = (False, str(e))
                    except Exception as e:
                        traceback.print_exc()
                        results[st["uid"]] = (False, f"Hata: {e}")
                elif st["op"] == "SWEEP":
                    _sweep_stage(name, st, shape, bool_new, tol, mirrors, run_bevels, job,
                                 preview, deep, bevel_done, results, upd, used, sweep_lines)
                    shape = st.pop("_out", shape)
                else:
                    try:
                        tools = [_tool_shape(st["tool"])]
                        if st["mirror_tool"] and mirrors:
                            tools = geometry.mirror_copies(tools[0], mirrors)
                        before = shape
                        shape, ok, info = geometry.apply_boolean(
                            shape, tools, st["bool_type"],
                            st["edge_size"] if run_bevels else 0.0, st["edge_mode"], tol,
                            job["smooth"], preview=preview, deep=st["uid"] in deep,
                            after_bevel=bevel_done)
                        results[st["uid"]] = (ok, info)
                        if st.get("want_edges"):
                            try:
                                bool_new[st["uid"]] = geometry.edge_records(
                                    geometry.boolean_new_edges(shape, before, tools, "ALL",
                                                               tol))
                            except Exception:
                                traceback.print_exc()
                    except CadError as e:
                        results[st["uid"]] = (False, str(e))
                    except Exception as e:   # hiçbir hata boolean'ı sessizce yok etmesin
                        traceback.print_exc()
                        results[st["uid"]] = (False, f"Hata: {e}")
    return shape, bevel_done


def _rest_of_build(job, res, geometry, name, preview, shape, shape_info, faces, face_src,
                   mirrors, tol, errors, ghosts, want_ghost, stages, bool_new, used):
    """Görüntü verisi (tessellate, etiketler, kenar çizgileri) — v0.35.0: ayrıldı."""
    lin, ang = job["lin"], job["ang"]
    if preview:
        lin, ang = lin * 4.0, max(ang * 3.0, math.radians(20))
    verts, tris, normals = geometry.tessellate(shape, lin, ang)
    n_bad = getattr(geometry, "LAST_FAILED", 0)
    if n_bad:
        errors.append(f"{n_bad} yüz görüntülenemedi")
    res["verts"] = np.asarray(verts, dtype=np.float64).reshape(-1, 3)
    res["tris"] = np.asarray(tris, dtype=np.int32).reshape(-1, 3)
    res["normals"] = None if normals is None else \
        np.asarray(normals, dtype=np.float64).reshape(-1, 3)
    res["tri_patch"] = None
    if not preview and hasattr(geometry, "face_labels"):
        # v0.30.0: üçgen başına kaynak yama (görünümde yüzey üzerine gelme / sağ tık menüsü)
        try:
            pts = list(getattr(geometry, "LAST_FACE_PTS", ()))
            cnt = list(getattr(geometry, "LAST_FACE_TRIS", ()))
            if pts and len(pts) == len(cnt) and sum(cnt) == len(res["tris"]):
                lab = geometry.face_labels(pts, faces, mirrors, max(lin * 1.5, tol * 10.0))
                idx = np.asarray([face_src[i] if i >= 0 else -1 for i in lab], dtype=np.int32)
                res["tri_patch"] = np.repeat(idx, np.asarray(cnt, dtype=np.int64))
        except Exception:
            traceback.print_exc()
    res["ghost"] = _merge_ghosts(ghosts) if want_ghost else None
    res["sweep_lines"] = _sweep_lines.get(name, {}) if stages else {}
    if not preview:
        disp = {"edges": [], "bool_edges": [], "bool_draw": []}
        try:
            disp["edges"] = [np.asarray(p, dtype=np.float32)
                             for p in geometry.shape_edge_polylines(shape)]
        except Exception:
            traceback.print_exc()
        for uid, recs in bool_new.items():
            u = used.get(uid, set())
            for k, r in enumerate(recs):
                disp["bool_edges"].append((uid, r["poly"].astype(np.float32), k in u))
                try:                      # v0.32.0: çizim için pürüzsüz nokta dizisi
                    disp["bool_draw"].append(geometry.draw_poly(r["edge"]).astype(np.float32))
                except Exception:
                    disp["bool_draw"].append(r["poly"].astype(np.float32))
        res["display"] = disp
    res["solid"] = "Kapalı katı" in shape_info
    res["ok"] = True


def ghost(job):
    """Sadece fillet ölçüsü/türü değiştiyse: son tam kalite hesabın fillet öncesi
    şekilleri üzerinde hayalet şeritleri üretir (gövde yeniden hesaplanmaz)."""
    name = job["name"]
    bases = _stage_base.get(name)
    if bases is None:
        return {"ok": False, "need_preview": True, "error": ""}
    tol = job["tol"]
    mirrors = [tuple(map(tuple, m)) for m in job["mirrors"]]
    bool_new = _bool_new.get(name, {})
    parts = []
    for st in job["stages"]:
        if st["op"] != "BEVEL":
            continue
        base = bases.get(st["skey"])
        if base is None:
            return {"ok": False, "need_preview": True, "error": ""}
        for it in st["items"]:
            gp, _, _, _ = _resolve_geo(name, it, bool_new, tol)
            parts.append(_ghost_for(base, it, list(it["polys"]) + gp, mirrors, tol))
    return {"ok": True, "ghost": _merge_ghosts(parts)}


def write_step(data):
    f = _final.get(data["name"])
    if f is None:
        raise CadError("Gövde hesaplanamadı")
    _geo().write_step(f["shape"], data["path"], data["scale"])
    return {"ok": True}


def forget(data):
    name = data.get("name")
    tables = (_builders, _bevel_cache, _final, _stage_base, _bool_new, _sweep_lines,
              _prim_cache)
    if name is None:
        for t in tables + (_tool_cache,):
            t.clear()
    else:
        for t in tables:
            t.pop(name, None)
    return {"ok": True}


def forget_tool(data):
    _tool_cache.pop(data["name"], None)
    return {"ok": True}


def ping(data):
    import sys
    try:
        _geo()
        return {"ok": True, "python": sys.version.split()[0]}
    except Exception as e:
        return {"ok": False, "error": f"Çekirdek yüklenemedi: {e}"}


def test_sleep(data):
    """Test komutu (v0.35.0): uzun süren işi taklit eder (ilerleme bildirerek bekler)."""
    n = max(1, int(data.get("steps", 5)))
    for i in range(n):
        _progress(f"bekleme {i + 1}/{n}")
        time.sleep(float(data.get("dt", 0.2)))
    return {"ok": True, "slept": n}


COMMANDS = {"build": build, "ghost": ghost, "step": write_step, "forget": forget,
            "forget_tool": forget_tool, "ping": ping, "test_sleep": test_sleep}


def handle(cmd, data):
    try:
        return COMMANDS[cmd](data)
    except CadError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        traceback.print_exc()
        return {"ok": False, "error": f"Hata: {e}"}
