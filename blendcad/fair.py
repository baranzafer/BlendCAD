"""Telleri Düzgünleştir (v0.47.1): tel kafes eğrilerini birleşimlerde eğrilik sürekli (G2)
yapar. Matematik curvemath.py'de.

Düğüm noktaları yerinde kalır, yalnız tutamaçlar değişir. Sabit (çapa) düğümler:
  - açık spline uçları,
  - köşeler (gelen / giden tutamaç aynı doğrultuda değil),
  - düz segmentin uçları (düz parça düz kalır),
  - bir kısıtın referans verdiği noktalar / segment uçları.
İki çapa arasındaki zincire (en az iki segment) kenetli kübik spline geçirilir; çapalardaki
tutamaçlar değişmez. Sapma sınırını aşan zincire dokunulmaz (kullanıcının bilerek verdiği
biçim bozulmasın). Desen / yansıtma kopyası olan spline'lar atlanır (kaynaktan üretilirler).
"""
import bpy
import numpy as np

from . import core
from . import curvemath as cm


def _locked_points():
    """Kısıtların referans verdiği noktalar: {(obje adı, spline, nokta)}."""
    out = set()
    try:
        from .constraints_refs import all_constraints, ref_points
    except Exception:
        return out
    for _ob, _i, c in all_constraints(bpy.context.scene):
        for r in c.refs:
            pts = ref_points(r.obj, r.spline, r.index, r.point)
            for ob, si, k in pts or ():
                out.add((ob.name, si, k))
    return out


def _link_copies():
    """Desen / yansıtma kopyası spline'lar: {(obje adı, spline)}."""
    out = set()
    for ob in bpy.context.scene.objects:
        if ob.type != "CURVE":
            continue
        for lk in getattr(ob.cad, "links", ()):
            for x in str(lk.dst).replace(" ", "").split(","):
                if x.isdigit():
                    out.add((ob.name, int(x)))
    return out


def _read(sp):
    bp = sp.bezier_points
    n = len(bp)
    co, hl, hr = (np.empty(n * 3) for _ in range(3))
    bp.foreach_get("co", co)
    bp.foreach_get("handle_left", hl)
    bp.foreach_get("handle_right", hr)
    return co.reshape(-1, 3), hl.reshape(-1, 3), hr.reshape(-1, 3)


def _seg(co, hl, hr, k, n):
    j = (k + 1) % n
    return np.array([co[k], hr[k], hl[j], co[j]])


def fair_spline(sp, locked, max_rel):
    """Bir bezier spline'ı düzgünleştirir. (değişen düğüm, en büyük sapma, atlanan zincir,
    önce / sonra en büyük eğrilik sıçraması)"""
    co, hl, hr = _read(sp)
    n = len(co)
    closed = bool(sp.use_cyclic_u)
    nseg = n if closed else n - 1
    if nseg < 2:
        return 0, 0.0, 0, (0.0, 0.0)
    segs = [_seg(co, hl, hr, k, n) for k in range(nseg)]
    anchors = set(locked)
    if not closed:
        anchors |= {0, n - 1}
    for k in range(n):
        if (closed or 0 < k < n - 1) and cm.is_corner(hl[k], co[k], hr[k]):
            anchors.add(k)
    for k, P in enumerate(segs):
        if cm.is_straight(P):
            anchors |= {k, (k + 1) % n}

    def jump(sg):
        # yalnız düzgün (çapa olmayan) düğümlerde: köşede sıçrama zaten beklenir
        ks = [k for k in range(n) if k not in anchors and (closed or 0 < k < n - 1)]
        return max([cm.joint_jumps([sg[(k - 1) % len(sg)], sg[k % len(sg)]])[0]
                    for k in ks] or [0.0])
    before = jump(segs)
    new_hl, new_hr = hl.copy(), hr.copy()
    changed, dev_max, skipped = 0, 0.0, 0
    runs = []
    if closed and not anchors:
        runs.append(("P", list(range(n))))
    else:
        a = sorted(anchors)
        for i in range(len(a) - 1):
            runs.append(("C", list(range(a[i], a[i + 1] + 1))))
        if closed:
            runs.append(("C", list(range(a[-1], n)) + list(range(0, a[0] + 1))))
    for kind, idx in runs:
        if len(idx) < 3:                       # tek segmentlik zincirde değişecek düğüm yok
            continue
        P = co[idx]
        if kind == "P":
            D = cm.periodic_spline(P)
            H = cm.handles_from(P, D, closed=True)
            inner = range(len(idx))
            old = [segs[k] for k in idx]
        else:
            h0 = max(float(np.linalg.norm(P[1] - P[0])), 1e-12)
            h1 = max(float(np.linalg.norm(P[-1] - P[-2])), 1e-12)
            D0 = 3.0 * (hr[idx[0]] - co[idx[0]]) / h0
            D1 = 3.0 * (co[idx[-1]] - hl[idx[-1]]) / h1
            D = cm.clamped_spline(P, D0, D1)
            H = cm.handles_from(P, D)
            H[0][1], H[-1][0] = hr[idx[0]], hl[idx[-1]]       # çapa tutamaçları aynen
            inner = range(1, len(idx) - 1)
            old = [segs[k] for k in idx[:-1]]
        tl, tr = new_hl.copy(), new_hr.copy()
        for r in inner:
            tl[idx[r]], tr[idx[r]] = H[r][0], H[r][1]
        new = [_seg(co, tl, tr, k, n) for k in (idx if kind == "P" else idx[:-1])]
        length = float(sum(np.linalg.norm(np.diff(cm.chain_samples([s], 9), axis=0),
                                          axis=1).sum() for s in old))
        dev = cm.max_deviation(new, old)
        if dev > max_rel * length:
            skipped += 1
            continue
        dev_max = max(dev_max, dev)
        new_hl, new_hr = tl, tr
        changed += len(inner)
    if changed:
        bp = sp.bezier_points
        for k in range(n):
            if np.allclose(new_hl[k], hl[k]) and np.allclose(new_hr[k], hr[k]):
                continue
            p = bp[k]
            p.handle_left_type = "FREE"
            p.handle_right_type = "FREE"
            p.handle_left = new_hl[k]
            p.handle_right = new_hr[k]
            p.handle_left_type = "ALIGNED"
            p.handle_right_type = "ALIGNED"
    segs2 = [_seg(co, new_hl, new_hr, k, n) for k in range(nseg)]
    after = jump(segs2)
    return changed, dev_max, skipped, (before, after)


# ---------------------------------------------------------------- köşe teğet düzlemi (v0.47.3)
# İki yama bir kenarda teğet (G1) birleşecekse, o kenarın ucundaki köşede buluşan BÜTÜN
# tellerin teğetleri aynı düzlemde olmalı; değilse iki yüzey o köşede teğet olamaz ve kırılma
# kenar boyunca yayılır (tampon: üç tel ortak düzlemden 18-19° sapıyordu, ortak kenarda 38°
# kırılma, gölgede koyu bant). Köşedeki tutamaçlar en uygun ortak düzleme döndürülür (nokta
# ve tutamaç boyu aynı); düz segmentin yönü sabittir (düzlemi o belirler).
VERTEX_TOL_DEG = 1.0      # bundan az sapan köşeye dokunulmaz
FIXED_WEIGHT = 100.0      # düz segment yönünün düzlem uydurmadaki ağırlığı


def _tangent_seams(body):
    """Teğet birleşen yamaların ortak segment uçları (dünya) ve bu yamaların segment
    referansları: (köşe noktaları [np], {(obje adı, spline, segment)})."""
    p = body.cad
    use = {}
    refs = set()
    for patch in p.patches:
        if not patch.enabled:
            continue
        blend = patch.blend if patch.blend != "BODY" else p.surface_blend
        try:
            segs = core.patch_segments(patch)
        except Exception:
            continue
        for s in segs:
            r = s.get("ref")
            if r is None:
                continue
            key = (getattr(r[0], "name", r[0]), int(r[1]), int(r[2]))
            refs.add(key)
            if blend in ("TANGENT", "TANGENT_FREE"):
                use.setdefault(key, [0, s])[0] += 1
    verts = []
    for _k, (n, s) in use.items():
        if n >= 2:
            verts += [np.array(tuple(s["p"][0])), np.array(tuple(s["p"][-1]))]
    return verts, refs


def vertex_planes(body, tol):
    """Teğet kenar uçlarındaki köşelerde tel teğetlerini ortak düzleme alır.
    (düzeltilen köşe, en büyük ilk sapma °, kilitlenecek düğümler {(obje, spline, nokta)})"""
    verts, refs = _tangent_seams(body)
    if not verts:
        return 0, 0.0, set()
    uniq = []
    for v in verts:
        if all(np.linalg.norm(v - u) > tol for u in uniq):
            uniq.append(v)
    wires = [w for w in core.wire_objects(body.cad) if w.type == "CURVE"]
    fixed_n, worst, lock = 0, 0.0, set()
    for V in uniq:
        hs = []           # (obje, spline, nokta, taraf, dünya yönü, düz mü)
        for w in wires:
            M = w.matrix_world
            for si, sp in enumerate(w.data.splines):
                if sp.type != "BEZIER":
                    continue
                n = len(sp.bezier_points)
                for k, bp in enumerate(sp.bezier_points):
                    co = np.array(M @ bp.co)
                    if np.linalg.norm(co - V) > tol:
                        continue
                    closed = sp.use_cyclic_u
                    for side, seg in (("L", (k - 1) % n), ("R", k)):
                        if not closed and ((side == "L" and k == 0) or
                                           (side == "R" and k == n - 1)):
                            continue
                        if (w.name, si, seg) not in refs:
                            continue          # bu köşedeki yüzey kenarı olmayan tel
                        h = bp.handle_left if side == "L" else bp.handle_right
                        d = np.array(M @ h) - co
                        if np.linalg.norm(d) < 1e-12:
                            continue
                        j = (k - 1) % n if side == "L" else (k + 1) % n
                        q = sp.bezier_points[j]
                        P = np.array([M @ bp.co, M @ (bp.handle_left if side == "L" else
                                                      bp.handle_right),
                                      M @ (q.handle_right if side == "L" else q.handle_left),
                                      M @ q.co])
                        hs.append((w, si, k, side, d, cm.is_straight(P)))
        if len(hs) < 3:
            continue
        D = np.array([h[4] / np.linalg.norm(h[4]) for h in hs])
        W = np.array([FIXED_WEIGHT if h[5] else 1.0 for h in hs])
        _u, _s, vt = np.linalg.svd(D * W[:, None])
        nrm = vt[-1]
        dev = max(float(np.degrees(np.arcsin(min(1.0, abs(float(np.dot(d, nrm))))))) for d in D)
        worst = max(worst, dev)
        if dev < VERTEX_TOL_DEG:
            continue
        fixed_n += 1
        for (w, si, k, side, d, straight) in hs:
            lock.add((w.name, si, k))
            if straight:
                continue
            L = float(np.linalg.norm(d))
            e = d - float(np.dot(d, nrm)) * nrm
            if np.linalg.norm(e) < 1e-12:
                continue
            e = e / np.linalg.norm(e) * L
            bp = w.data.splines[si].bezier_points[k]
            Mi = w.matrix_world.inverted()
            co = np.array(w.matrix_world @ bp.co)
            new = Mi @ __import__("mathutils").Vector(tuple(co + e))
            tl, tr = bp.handle_left_type, bp.handle_right_type
            bp.handle_left_type = "FREE"
            bp.handle_right_type = "FREE"
            if side == "L":
                bp.handle_left = new
            else:
                bp.handle_right = new
            # iki tutamaç önceden aynı doğrultudaysa (düzgün düğüm) öyle kalır: ikisi de aynı
            # düzleme izdüşer; türler yalnız serbest olmayanlarda geri konur
            bp.handle_left_type = "FREE" if tl in ("AUTO", "VECTOR") else tl
            bp.handle_right_type = "FREE" if tr in ("AUTO", "VECTOR") else tr
        for w in {h[0] for h in hs}:
            w.data.update_tag()
    return fixed_n, worst, lock


def _targets(context, scope):
    if scope == "SELECTED":
        return [o for o in context.selected_objects if o.type == "CURVE"]
    from .ui import get_target
    body = get_target(context)
    if body is None:
        return []
    return [o for o in core.wire_objects(body.cad) if o.type == "CURVE"]


class BLENDCAD_OT_fair_curves(bpy.types.Operator):
    """Tel kafes eğrilerini birleşimlerde eğrilik sürekli (G2) yapar: düğüm noktaları yerinde
    kalır, yalnızca tutamaçlar değişir. Köşeler, uçlar, düz parçalar ve kısıtlı noktalar
    korunur"""
    bl_idname = "blendcad.fair_curves"
    bl_label = "Telleri Düzgünleştir"
    bl_options = {"REGISTER", "UNDO"}

    scope: bpy.props.EnumProperty(
        name="Kapsam", items=[("BODY", "Gövdenin telleri", "Etkin gövdenin bütün tel kafesi"),
                              ("SELECTED", "Seçili eğriler", "Seçili eğri objeleri")],
        default="BODY")
    max_dev: bpy.props.FloatProperty(
        name="En Çok Sapma (%)", description="Bir zincir asıl biçiminden boyunun bu yüzdesinden "
        "fazla uzaklaşacaksa ona dokunulmaz", default=1.0, min=0.01, max=20.0, precision=2)
    vertex_fix: bpy.props.BoolProperty(
        name="Köşe Teğet Düzlemleri", description="Teğet birleşen yüzeylerin köşelerinde "
        "buluşan tellerin teğetlerini ortak düzleme al (yoksa yüzeyler o köşede teğet olamaz, "
        "kenar boyunca kırılma kalır). Yalnız Gövdenin telleri kapsamında", default=True)

    def execute(self, context):
        obs = _targets(context, self.scope)
        if not obs:
            self.report({"WARNING"}, "Düzgünleştirilecek eğri yok (gövde ya da eğri seç)")
            return {"CANCELLED"}
        mode = context.mode
        if mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        locked = _locked_points()
        copies = _link_copies()
        nv, vdev = 0, 0.0
        if self.scope == "BODY" and self.vertex_fix:
            from .ui import get_target
            body = get_target(context)
            if body is not None:
                nv, vdev, vlock = vertex_planes(body, max(body.cad.join_tol, 1e-6))
                locked |= vlock
        tot, dev, skip, jb, ja = 0, 0.0, 0, 0.0, 0.0
        for ob in obs:
            for si, sp in enumerate(ob.data.splines):
                if sp.type != "BEZIER" or (ob.name, si) in copies:
                    continue
                lk = {k for (o, s, k) in locked if o == ob.name and s == si}
                c, d, s, (b, a) = fair_spline(sp, lk, self.max_dev / 100.0)
                tot += c
                dev = max(dev, d)
                skip += s
                jb, ja = max(jb, b), max(ja, a)
            ob.data.update_tag()
        if mode == "EDIT_CURVE":
            bpy.ops.object.mode_set(mode="EDIT")
        try:
            dtxt = bpy.utils.units.to_string(context.scene.unit_settings.system, "LENGTH",
                                             dev, precision=3)
        except Exception:
            dtxt = f"{dev:.5f}"
        msg = (f"{tot} düğüm G2 yapıldı · en çok sapma {dtxt}"
               f" · en büyük eğrilik sıçraması {jb:.2f} → {ja:.2f}")
        if skip:
            msg += f" · {skip} zincir sapma sınırını aştığı için atlandı"
        if nv:
            msg += f" · {nv} köşede tel teğetleri ortak düzleme alındı (en çok {vdev:.1f}° sapma)"
        self.report({"INFO"}, msg)
        for area in context.screen.areas:
            area.tag_redraw()
        return {"FINISHED"}


classes = (BLENDCAD_OT_fair_curves,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
