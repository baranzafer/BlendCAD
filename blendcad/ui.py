"""Operatörler, N paneli ve eklenti tercihleri."""

import os
import sys

import bpy
from bpy_extras.io_utils import ExportHelper

from . import core, kernel


def get_target(context):
    ob = context.active_object
    if ob is not None and ob.cad.is_cad:
        return ob
    t = context.scene.blendcad_target
    if t is not None and t.name in context.scene.objects:
        return t
    return None


def _selected_curves(context):
    return [o for o in context.selected_objects if o.type == "CURVE"]


def _edit_curve_objects(context):
    objs = list(getattr(context, "objects_in_mode", None) or [])
    if not objs and context.edit_object is not None:
        objs = [context.edit_object]
    return [o for o in objs if o.type == "CURVE"]


def gather_selection(context):
    """('segs', [(obj, spline, seg)]) edit modunda, ('curves', [obj]) obje modunda."""
    if context.mode == "EDIT_CURVE":
        return "segs", core.selected_segment_refs(_edit_curve_objects(context))
    if context.mode == "OBJECT":
        return "curves", _selected_curves(context)
    return None, []


# ================================================================ çekirdek

class BLENDCAD_OT_install_kernel(bpy.types.Operator):
    bl_idname = "blendcad.install_kernel"
    bl_label = "Çekirdeği Kur (OpenCASCADE)"
    bl_description = "OCP kütüphanesini internetten indirip kurar. Birkaç dakika sürebilir"

    def execute(self, context):
        kernel.start_install()
        self.report({"INFO"}, "Kurulum arka planda başladı")
        return {"FINISHED"}


class BLENDCAD_OT_check_kernel(bpy.types.Operator):
    bl_idname = "blendcad.check_kernel"
    bl_label = "Tekrar Kontrol Et"

    def execute(self, context):
        if kernel.kernel_available(force=True):
            self.report({"INFO"}, "Çekirdek yüklendi")
        else:
            self.report({"WARNING"}, f"Yüklenemedi: {kernel.last_error()}")
        return {"FINISHED"}


class BLENDCAD_OT_diag(bpy.types.Operator):
    bl_idname = "blendcad.diag"
    bl_label = "Tanı Raporu"
    bl_description = "Kurulum bilgisini toplar, panoya kopyalar ve 'BlendCAD_Tani' metnine yazar"

    def execute(self, context):
        from . import diag
        report = diag.build_report()
        print(report)
        context.window_manager.clipboard = report
        txt = bpy.data.texts.get("BlendCAD_Tani") or bpy.data.texts.new("BlendCAD_Tani")
        txt.clear()
        txt.write(report)
        self.report({"INFO"}, "Tanı raporu panoya kopyalandı (Ctrl+V ile yapıştır)")
        return {"FINISHED"}


# ================================================================ model

def _add_patch(cad_ob, kind, items, method="AUTO"):
    props = cad_ob.cad
    p = props.patches.add()
    p.name = f"{'Ana yüzey' if method == 'NETWORK' else 'Yüzey'} {len(props.patches)}"
    if method != "AUTO":
        p.method = method
    if kind == "segs":
        for ob, si, i in items:
            r = p.segs.add()
            r.obj, r.spline, r.seg = ob, si, i
    else:
        for c in items:
            p.curves.add().obj = c
    props.active_patch = len(props.patches) - 1
    return p


def apply_surface(context, kind, items, new_body=False, offer_repair=True, method="AUTO"):
    """Hedef varsa yüzey ekler, yoksa (veya new_body ise) yeni CAD objesi oluşturur.
    (başarılı mı, mesaj). v0.31.0: olmazsa sebebi bulup onarım önerir (repair.offer)."""
    def fail(msg, tol):
        if offer_repair and kind == "segs" and method != "NETWORK":
            try:
                from . import repair
                msg += repair.offer(context, list(items), new_body, msg, tol)
            except Exception as e:
                print("[BlendCAD] onarım önerisi hazırlanamadı:", e)
        return False, msg
    target = None if new_body else get_target(context)
    if target is None:
        me = bpy.data.meshes.new("CAD_Govde")
        ob = bpy.data.objects.new("CAD_Govde", me)
        context.collection.objects.link(ob)
        ob.cad.is_cad = True
        core.forget_cache(ob.name)   # aynı adlı eski bir gövdenin önbelleği karışmasın
        _add_patch(ob, kind, items, method)
        if not core.rebuild(ob):
            # v0.46.2: hesap bekleme sınırını aştı (arka planda sürüyor) ya da sırada: gövde
            # silinmez, sonuç gelince yazılır. Önceden silindiği için yüzey hiç görünmüyordu.
            r = core.running()
            if (r is not None and r["name"] == ob.name) or \
                    ob.cad.status.startswith(("Sırada", "Hesap uzun sürüyor")):
                context.scene.blendcad_target = ob
                return True, (f"Yeni gövde '{ob.name}': hesap arka planda sürüyor, bitince "
                              "yüzey görünür (Blender kullanılabilir)")
            msg = ob.cad.status
            tol = ob.cad.join_tol
            bpy.data.objects.remove(ob)
            bpy.data.meshes.remove(me)
            return fail(f"Yüzey oluşturulamadı: {msg}", tol)
        context.scene.blendcad_target = ob
        if context.view_layer.objects.active is not None and \
                context.view_layer.objects.active.cad.is_cad and context.mode == "OBJECT":
            context.view_layer.objects.active = ob
        return True, f"Yeni gövde '{ob.name}' oluşturuldu ve hedef yapıldı"

    added = 0
    if kind == "segs" and method != "NETWORK":
        pool = [r for p in target.cad.patches for r in core.patch_refs(p)]
        try:
            items, added = core.complete_loop(items, pool, target.cad.join_tol)
        except core.CadError as e:
            return fail(str(e), target.cad.join_tol)
    patch = _add_patch(target, kind, items, method)
    core.rebuild(target)
    if not patch.ok:
        msg = patch.info
        target.cad.patches.remove(len(target.cad.patches) - 1)
        target.cad.active_patch = max(0, len(target.cad.patches) - 1)
        core.forget_cache(target.name)
        core.rebuild(target)
        return fail(f"Yüzey eklenemedi: {msg}", target.cad.join_tol)
    extra = f" ({added} kenar komşu yüzeyden tamamlandı)" if added else ""
    return True, f"{target.name}: {len(target.cad.patches)} yüzey{extra}"


def add_feature(context, refs):
    """Seçili kenarlara yeni bir bevel ekler ve hemen hesaplar. (başarılı mı, mesaj)."""
    target = get_target(context)
    if target is None:
        return False, "Önce yüzey oluştur (hedef CAD objesi yok)"
    props = target.cad
    f = props.features.add()
    props.active_bevel = len(props.features) - 1
    f.name = f"Fillet {len(props.features)}"
    f.size = props.default_bevel
    n_body = 0
    for ref in refs:
        if isinstance(ref, tuple) and len(ref) == 3 and ref[0] == "BODY":
            # gövde kenarı: ("BODY", boolean uid, kenar çizgisi)
            _, src, poly = ref
            g = f.geo_edges.add()
            g.id, g.src, g.data = core.new_uid(), src, core.geo_desc_json(poly)
            n_body += 1
            continue
        ob, si, i = ref
        r = f.segs.add()
        r.obj, r.spline, r.seg = ob, si, i
    core.rebuild(target)
    if not f.ok:
        msg = f.info
        props.features.remove(len(props.features) - 1)
        core.rebuild(target)
        return False, f"Bevel eklenemedi: {msg}"
    extra = f" · {n_body} gövde kenarı" if n_body else ""
    return True, f"{f.name}: {f.info}{extra} · ölçüyü panelden ayarla"


def _fill_path(f, refs):
    """Seçili kenarları işlemin yoluna yazar (tel kafes segmenti ya da gövde kenarı)."""
    f.segs.clear()
    f.geo_edges.clear()
    n_body = 0
    for ref in refs:
        if isinstance(ref, tuple) and len(ref) == 3 and ref[0] == "BODY":
            _, src, poly = ref
            g = f.geo_edges.add()
            g.id, g.src, g.data = core.new_uid(), src, core.geo_desc_json(poly)
            n_body += 1
            continue
        ob, si, i = ref
        r = f.segs.add()
        r.obj, r.spline, r.seg = ob, si, i
    return n_body


def pick_refs(context):
    """Kenar Seç modu açıksa seçili kenarlar, değilse None."""
    try:
        from . import pick
        op = pick._STATE.get("active")
        if op is None or not op.selected:
            return None
        op._ensure_scene(context)
        return op._refs()
    except Exception:
        return None


def add_sweep(context, refs):
    """Seçili kenarları yol, paneldeki eğriyi profil yapan Profil Süpürme ekler (v0.26.0).
    Başarısız olsa da silinmez: yerleşim panelden ayarlanır. (başarılı mı, mesaj)"""
    target = get_target(context)
    if target is None:
        return False, "Önce yüzey oluştur (hedef CAD objesi yok)"
    sc = context.scene
    prof = getattr(sc, "blendcad_sweep_profile", None)
    if prof is None:
        return False, ("Önce N panelde 'BlendCAD: Profil Süpürme' bölümünden profil eğrisini "
                       "seç")
    if not refs:
        return False, "Yol yok: Kenar Seç'te yol kenarlarını seç"
    props = target.cad
    f = props.features.add()
    f.op = "SWEEP"
    f.uid = core.new_uid()
    f.bool_type = sc.blendcad_sweep_type
    f.profile = prof
    f.name = f"Süpürme {len(props.features)}"
    n_body = _fill_path(f, refs)
    props.active_sweep = len(props.features) - 1
    core.rebuild(target, preview=False)
    extra = f" · yolda {n_body} gövde kenarı" if n_body else ""
    if not f.ok:
        return False, (f"{f.name} eklendi ama uygulanamadı: {f.info}{extra} · yerleşimi "
                       "panelden ayarla")
    return True, f"{f.name}: {f.info}{extra}"


class BLENDCAD_OT_add_sweep(bpy.types.Operator):
    bl_idname = "blendcad.add_sweep"
    bl_label = "Seçili Kenarlara Süpürme Ekle"
    bl_description = ("Kenar Seç'te seçili kenarları YOL, paneldeki eğriyi PROFİL yapar: profil "
                      "yol boyunca süpürülür ve gövdeye seçili işlemle uygulanır (Inventor "
                      "Süpür). Kenar Seç'te P tuşu da aynı işi yapar")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        refs = pick_refs(context)
        if refs is None:
            self.report({"WARNING"}, "Önce Kenar Seç'i açıp yol kenarlarını seç")
            return {"CANCELLED"}
        ok, msg = add_sweep(context, refs)
        self.report({"INFO"} if ok else {"WARNING"}, msg)
        return {"FINISHED"}


class BLENDCAD_OT_sweep_set_path(bpy.types.Operator):
    bl_idname = "blendcad.sweep_set_path"
    bl_label = "Seçimi Yol Yap"
    bl_description = "Kenar Seç'te seçili kenarlar bu süpürmenin yeni yolu olur"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        target = get_target(context)
        refs = pick_refs(context)
        if target is None or refs is None or not (0 <= self.index < len(target.cad.features)):
            self.report({"WARNING"}, "Önce Kenar Seç'i açıp yol kenarlarını seç")
            return {"CANCELLED"}
        f = target.cad.features[self.index]
        _fill_path(f, refs)
        core.rebuild(target, preview=False)
        self.report({"INFO"} if f.ok else {"WARNING"}, f"{f.name}: {f.info}")
        return {"FINISHED"}


class BLENDCAD_OT_diagnose_feature(bpy.types.Operator):
    bl_idname = "blendcad.diagnose_feature"
    bl_label = "Ayrıntılı Teşhis"
    bl_description = ("Başarısız işlemi derinlemesine inceler: yapılabilen en büyük ölçüyü arar, "
                      "kenarları tek tek dener; sebebin modelden mi, geometriden mi, çekirdekten "
                      "mi geldiğini söyler (birkaç saniye ile bir dakika sürebilir)")
    bl_options = {"REGISTER"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        target = get_target(context)
        if target is None or not (0 <= self.index < len(target.cad.features)):
            return {"CANCELLED"}
        props = target.cad
        f = props.features[self.index]
        props.diag_uid = f.uid
        try:
            core.rebuild(target, preview=False)
        finally:
            props.diag_uid = ""
        self.report({"INFO"} if f.ok else {"WARNING"}, f"{f.name}: {f.info}")
        return {"FINISHED"}


class BLENDCAD_OT_remove_patch(bpy.types.Operator):
    bl_idname = "blendcad.remove_patch"
    bl_label = "Yüzeyi Sil"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        target = get_target(context)
        if target is None or not (0 <= self.index < len(target.cad.patches)):
            return {"CANCELLED"}
        target.cad.patches.remove(self.index)
        core.forget_cache(target.name)
        if len(target.cad.patches):
            core.rebuild(target)
        else:
            target.data.clear_geometry()
            target.cad.status = "Yüzey yok"
        return {"FINISHED"}


class BLENDCAD_OT_select_patch_curves(bpy.types.Operator):
    bl_idname = "blendcad.select_patch_curves"
    bl_label = "Eğrilerini Seç"
    bl_description = "Bu yüzeyi tanımlayan eğrileri seçer"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        target = get_target(context)
        if target is None or not (0 <= self.index < len(target.cad.patches)):
            return {"CANCELLED"}
        context.scene.blendcad_target = target
        patch = target.cad.patches[self.index]
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in context.selected_objects:
            o.select_set(False)

        if len(patch.segs):
            objs = []
            for r in patch.segs:
                if r.obj is not None and r.obj not in objs:
                    objs.append(r.obj)
            if not objs:
                return {"CANCELLED"}
            for o in objs:
                o.select_set(True)
            context.view_layer.objects.active = objs[0]
            bpy.ops.object.mode_set(mode="EDIT")
            for o in objs:
                for sp in o.data.splines:
                    if sp.type == "BEZIER":
                        for p in sp.bezier_points:
                            p.select_control_point = False
                            p.select_left_handle = False
                            p.select_right_handle = False
                    else:
                        for p in sp.points:
                            p.select = False
            for r in patch.segs:
                if r.obj is None or r.spline >= len(r.obj.data.splines):
                    continue
                sp = r.obj.data.splines[r.spline]
                pts = sp.bezier_points if sp.type == "BEZIER" else sp.points
                n = len(pts)
                for j in (r.seg % n, (r.seg + 1) % n):
                    if sp.type == "BEZIER":
                        pts[j].select_control_point = True
                    else:
                        pts[j].select = True
            for o in objs:
                o.data.update_tag()
            context.area.tag_redraw() if context.area else None
            return {"FINISHED"}

        last = None
        for r in patch.curves:
            if r.obj is not None:
                r.obj.select_set(True)
                last = r.obj
        if last is not None:
            context.view_layer.objects.active = last
        return {"FINISHED"}


class BLENDCAD_OT_remove_feature(bpy.types.Operator):
    bl_idname = "blendcad.remove_feature"
    bl_label = "İşlemi Sil"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        target = get_target(context)
        if target is None or not (0 <= self.index < len(target.cad.features)):
            return {"CANCELLED"}
        f = target.cad.features[self.index]
        tool = f.tool if f.op == "BOOLEAN" else None
        target.cad.features.remove(self.index)
        if tool is not None and not any(x.op == "BOOLEAN" and x.tool == tool
                                        for x in target.cad.features):
            tool.display_type = "TEXTURED"
            tool.hide_render = False
        core.rebuild(target)
        return {"FINISHED"}


def _tool_candidates(context, target):
    out = [o for o in context.selected_objects if o.type == "MESH" and o != target]
    act = context.active_object
    if act in out:
        out.remove(act)
        out.insert(0, act)
    return out


BOOL_NAMES = {"CUT": "Kesim", "UNION": "Ekleme", "INTERSECT": "Kesişim"}


class BLENDCAD_OT_add_boolean(bpy.types.Operator):
    bl_idname = "blendcad.add_boolean"
    bl_label = "Boolean Ekle"
    bl_description = ("Paneldeki 'Araç' objesini 'Ana gövde'ye seçili işlemle uygular. Araç kapalı "
                      "bir hacim olmalı (mesh ya da kapalı CAD gövdesi); taşıdıkça sonuç güncellenir")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        sc = context.scene
        t, tool = sc.blendcad_target, sc.blendcad_bool_tool
        return t is not None and tool is not None and tool != t

    def execute(self, context):
        sc = context.scene
        target, tool = sc.blendcad_target, sc.blendcad_bool_tool
        props = target.cad
        if any(f.op == "BOOLEAN" and f.tool == tool for f in props.features):
            self.report({"WARNING"}, f"'{tool.name}' zaten bu gövdede araç olarak kullanılıyor")
            return {"CANCELLED"}
        f = props.features.add()
        props.active_bool = len(props.features) - 1
        f.op = "BOOLEAN"
        f.bool_type = sc.blendcad_bool_type
        f.tool = tool
        f.name = f"{BOOL_NAMES[f.bool_type]} {len(props.features)}"
        tool.display_type = "WIRE"
        tool.hide_render = True
        core.rebuild(target, preview=False)
        if f.ok:
            self.report({"INFO"}, f"{f.name}: {f.info}")
        else:
            self.report({"WARNING"}, f"{f.name}: {f.info}")
        sc.blendcad_bool_tool = None
        return {"FINISHED"}


class BLENDCAD_OT_pick_bool_tool(bpy.types.Operator):
    bl_idname = "blendcad.pick_bool_tool"
    bl_label = "Aktif Objeyi İkincil Yap"
    bl_description = "Viewport'ta aktif (son seçilen) objeyi boolean'ın ikincil parçası yapar"

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return (ob is not None and ob.type == "MESH"
                and ob != context.scene.blendcad_target)

    def execute(self, context):
        context.scene.blendcad_bool_tool = context.active_object
        return {"FINISHED"}


class BLENDCAD_OT_swap_bool(bpy.types.Operator):
    bl_idname = "blendcad.swap_bool"
    bl_label = "Gövde ⇄ İkincil"
    bl_description = "Gövde ile ikincil parçanın yerini değiştirir (ikisi de CAD gövdesi olmalı)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        sc = context.scene
        return sc.blendcad_target is not None and sc.blendcad_bool_tool is not None

    def execute(self, context):
        sc = context.scene
        body, other = sc.blendcad_target, sc.blendcad_bool_tool
        if not other.cad.is_cad:
            self.report({"WARNING"}, f"'{other.name}' bir CAD gövdesi değil, gövde yapılamaz "
                        "(gövde tel kafesten oluşturulmuş olmalı)")
            return {"CANCELLED"}
        sc.blendcad_bool_tool = None
        sc.blendcad_target = other
        sc.blendcad_bool_tool = body
        self.report({"INFO"}, f"Gövde: {other.name} · İkincil: {body.name}")
        return {"FINISHED"}


class BLENDCAD_OT_swap_existing_bool(bpy.types.Operator):
    bl_idname = "blendcad.swap_existing_bool"
    bl_label = "Gövde ⇄ İkincil (bu boolean)"
    bl_description = ("Uygulanmış boolean'ı diğer gövdeye taşır: ikincil parça gövde, gövde "
                      "ikincil olur. Her ikisi de CAD gövdesi olmalı")
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        body = get_target(context)
        if body is None or not (0 <= self.index < len(body.cad.features)):
            return {"CANCELLED"}
        f = body.cad.features[self.index]
        other = f.tool
        if f.op != "BOOLEAN" or other is None:
            return {"CANCELLED"}
        if not other.cad.is_cad:
            self.report({"WARNING"}, f"'{other.name}' bir CAD gövdesi değil, gövde yapılamaz")
            return {"CANCELLED"}
        if any(x.op == "BOOLEAN" and x.tool == body for x in other.cad.features):
            self.report({"WARNING"}, f"'{other.name}' zaten '{body.name}' ile boolean içeriyor")
            return {"CANCELLED"}
        data = dict(name=f.name, bool_type=f.bool_type, edge_size=f.edge_size,
                    edge_mode=f.edge_mode, mirror_tool=f.mirror_tool, enabled=f.enabled)
        body.cad.features.remove(self.index)
        g = other.cad.features.add()
        g.op = "BOOLEAN"
        for k, v in data.items():
            setattr(g, k, v)
        g.tool = body
        other.cad.active_bool = len(other.cad.features) - 1
        # görünürlük: yeni ikincil tel kafes, yeni gövde katı
        body.display_type = "WIRE"
        body.hide_render = True
        other.display_type = "TEXTURED"
        other.hide_render = False
        context.scene.blendcad_target = other
        core.forget_cache(body.name)
        core.forget_cache(other.name)
        core.rebuild(body, preview=False)
        core.rebuild(other, preview=False)
        self.report({"INFO"}, f"Gövde: {other.name} · İkincil: {body.name}")
        return {"FINISHED"}


class BLENDCAD_OT_set_target_active(bpy.types.Operator):
    bl_idname = "blendcad.set_target_active"
    bl_label = "Aktif Gövdeyi Ana Gövde Yap"

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.cad.is_cad

    def execute(self, context):
        sc = context.scene
        sc.blendcad_target = context.active_object
        if sc.blendcad_bool_tool == context.active_object:
            sc.blendcad_bool_tool = None
        return {"FINISHED"}


class BLENDCAD_OT_move_feature(bpy.types.Operator):
    bl_idname = "blendcad.move_feature"
    bl_label = "Sırayı Değiştir"
    bl_description = "İşlemler listedeki sırayla uygulanır (ör. bevel → kesim → yeni kenar bevel'i)"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()
    direction: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        target = get_target(context)
        if target is None:
            return {"CANCELLED"}
        n = len(target.cad.features)
        j = self.index + self.direction
        if not (0 <= self.index < n and 0 <= j < n):
            return {"CANCELLED"}
        target.cad.features.move(self.index, j)
        target.cad.active_order = j
        core.rebuild(target)
        return {"FINISHED"}


class BLENDCAD_OT_export_step(bpy.types.Operator, ExportHelper):
    bl_idname = "blendcad.export_step"
    bl_label = "STEP Olarak Dışa Aktar"
    bl_description = "Gövdeyi (bevel'ler dahil) STEP dosyası olarak kaydeder (birim: mm)"

    filename_ext = ".step"
    filter_glob: bpy.props.StringProperty(default="*.step;*.stp", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return get_target(context) is not None

    def invoke(self, context, event):
        t = get_target(context)
        folder = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else os.path.expanduser("~")
        self.filepath = os.path.join(folder, f"{t.name}.step")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        t = get_target(context)
        try:
            core.export_step(t, self.filepath)
        except core.CadError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"STEP kaydedildi: {self.filepath}")
        return {"FINISHED"}


class BLENDCAD_OT_rebuild(bpy.types.Operator):
    bl_idname = "blendcad.rebuild"
    bl_label = "Yeniden Hesapla"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return get_target(context) is not None

    def execute(self, context):
        target = get_target(context)
        if getattr(target.data, "is_editmode", False) is True:
            # gövde mesh'i düzenleme modundayken sonuç yazılamaz (v0.25.9)
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass
        core.forget_cache(target.name)
        for f in target.cad.features:            # ikincil parçaları da yeniden oku
            if f.op == "BOOLEAN" and f.tool is not None:
                core.forget_tool(f.tool.name)
        ok = core.rebuild(target, preview=False)
        self.report({"INFO"} if ok else {"WARNING"}, target.cad.status)
        return {"FINISHED"}


# ================================================================ arayüz

def draw_kernel_box(layout):
    st = kernel.install_state()
    box = layout.box()
    if st["running"]:
        t = int(kernel.elapsed())
        box.label(text=f"Kuruluyor... {t // 60}:{t % 60:02d}", icon="TIME")
        box.label(text=st["line"] or st["last"])
        return
    if kernel.kernel_available():
        row = box.row()
        row.label(text="Çekirdek: OpenCASCADE hazır", icon="CHECKMARK")
        row.operator(BLENDCAD_OT_diag.bl_idname, text="", icon="INFO")
        return
    box.label(text="Çekirdek yüklü değil", icon="ERROR")
    if kernel.last_error().startswith("Uyumsuz"):
        box.label(text=kernel.last_error())
    if st["last"]:
        box.label(text=st["last"])
    if st["error"] and not st["result"]:
        box.label(text=st["error"][:120], icon="ERROR")
    if st["log_path"]:
        box.label(text=st["log_path"])
    box.operator(BLENDCAD_OT_install_kernel.bl_idname, icon="IMPORT")
    box.operator(BLENDCAD_OT_check_kernel.bl_idname, icon="FILE_REFRESH")
    box.operator(BLENDCAD_OT_diag.bl_idname, icon="INFO")


def _status_icon(text):
    return "CHECKMARK" if text.startswith(("Tamam", "Önizleme")) else "ERROR"


def _on_background_pref(self, context):
    core.configure_engine()


class BLENDCAD_OT_surf_method(bpy.types.Operator):
    """v0.46.0: çizim metodu (eğri ile yüzeyin ilişkisi); seçim kalıcıdır."""
    bl_idname = "blendcad.surf_method"
    bl_label = "Çizim Metodu"

    method: bpy.props.EnumProperty(name="Metot", items=[
        ("OFF", "Serbest", ""), ("POINTS", "Yüzeyde noktalar", ""),
        ("MAGNET", "Mıknatıs tel", ""), ("FIT", "Tutamaçları uydur", "")])

    @classmethod
    def description(cls, context, props):
        from .draw_surface import METHODS
        return next((d for k, _n, d in METHODS if k == props.method), "")

    def execute(self, context):
        from . import draw, draw_surface
        msg = draw_surface.method_apply(context, self.method)
        op = draw._STATE.get("active")
        if op is not None:
            try:
                op._status(context, msg)
            except Exception:
                pass
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class BLENDCAD_MT_surf_method(bpy.types.Menu):
    """v0.46.0: çizime başlarken / Shift+F9 / panel / şerit: çizim metodu."""
    bl_label = "Çizim Metodu (eğri ve yüzey)"

    def draw(self, context):
        from .draw_surface import METHODS, method_current
        lay = self.layout
        cur = method_current(context)
        for k, n, _d in METHODS:
            lay.operator(BLENDCAD_OT_surf_method.bl_idname, text=n,
                         icon="RADIOBUT_ON" if k == cur else "RADIOBUT_OFF").method = k
        lay.separator()
        try:
            pr = context.preferences.addons[__package__].preferences
            lay.prop(pr, "surf_ask")
        except Exception:
            pass
        lay.label(text="Tutamaçlar hiçbir metotta yüzeye yapışmaz", icon="INFO")


def _on_icon_pref(self, context):
    from . import icon_edit
    icon_edit.sync_prefs()


class BLENDCAD_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    background: bpy.props.BoolProperty(
        name="Arka Planda Hesapla",
        description="Ağır OCC hesaplarını (fillet, boolean) ayrı bir süreçte yapar: Blender "
        "donmaz, OCC çökerse Blender kapanmaz. Kapalıysa her şey Blender içinde hesaplanır",
        default=True, update=_on_background_pref)
    calc_budget: bpy.props.FloatProperty(
        name="Hesap süre sınırı (sn)",
        description="Bir gövdenin hesabı bu süreyi aşınca kalan işlemler (fillet, boolean, "
        "delik...) hesaplanmaz, o ana kadarki gövde gösterilir ve devam edilsin mi diye "
        "sorulur. 0 = sınırsız (Blender uzun süre bekleyebilir)",
        default=8.0, min=0.0, soft_max=120.0, step=100, precision=0)
    show_launcher: bpy.props.BoolProperty(
        name="BlendCAD düğmesi (görünüm sağ üstü)",
        description="3D görünümün sağ üstünde, gezinme gizmosunun solunda BlendCAD başlatıcı "
        "düğmesini göster (görünümde Gizmo katmanı açık olmalı)",
        default=True)
    header_button: bpy.props.BoolProperty(
        name="Başlık çubuğunda da BlendCAD düğmesi",
        description="3D görünüm başlık çubuğunun sağ ucuna da BlendCAD düğmesi ekle",
        default=False)
    hide_view_text: bpy.props.BoolProperty(
        name="Şerit açıkken görünüm adı yazısını gizle",
        description="'User Perspective' / koleksiyon yazısı şeridin üstüne biner: şerit açıkken "
        "gizlenir, kapanınca geri gelir",
        default=True)
    surf_method: bpy.props.EnumProperty(
        name="Çizim metodu", description="Eğri ile yüzeyin ilişkisi (Shift+F9, yakalama "
        "çubuğu, şerit Seçenekler, N paneli); çizim aracı açılırken bu metotla başlar",
        items=[("OFF", "Serbest", "Yüzey izlenmez"),
               ("POINTS", "Yüzeyde noktalar", "Noktalar yüzeyde, tel ve tutamaçlar serbest"),
               ("MAGNET", "Mıknatıs tel", "Tel yüzeye yapışık, tutamaçlar serbest"),
               ("FIT", "Tutamaçları uydur", "Bırakınca tutamaçlar teli yüzeye oturtur")],
        default="MAGNET")
    surf_ask: bpy.props.BoolProperty(
        name="Çizime başlarken çizim metodunu sor",
        description="Çizim aracı açılınca çizim metodu menüsü gösterilir",
        default=True)
    legacy_panels: bpy.props.BoolProperty(
        name="Eski N panellerini göster (geçiş dönemi)",
        description="BlendCAD şeridine taşınan eski 'CAD' sekmesi panellerini N panelinde göster. "
        "Şerit işlevlere bağlanana kadar mevcut araçlara buradan ulaşılabilir",
        default=False)

    icon_stroke: bpy.props.FloatProperty(
        name="Simge çizgi kalınlığı",
        description="Bütün BlendCAD simgelerinin çizgi kalınlığı (çarpan). 0.8 varsayılan; "
        "1.0 eski kalınlık",
        default=0.8, min=0.4, max=1.6, step=5, precision=2, update=_on_icon_pref)
    def draw(self, context):
        layout = self.layout
        box = layout.box()
        box.label(text="BlendCAD arayüzü", icon="WINDOW")
        box.prop(self, "show_launcher")
        box.prop(self, "header_button")
        box.prop(self, "hide_view_text")
        box.prop(self, "legacy_panels")
        from . import icon_edit
        icon_edit.draw_prefs(layout, self)
        box = layout.box()
        box.label(text="Çizim metodu (eğri ve yüzey)", icon="SNAP_FACE")
        box.prop(self, "surf_method")
        box.prop(self, "surf_ask")
        layout.prop(self, "background")
        layout.prop(self, "calc_budget")
        layout.label(text="Hesap motoru: " + core._client().describe())
        layout.label(text=f"Blender Python: {sys.version.split()[0]}")
        layout.label(text=f"Kütüphane klasörü: {kernel.site_dir()}")
        draw_kernel_box(layout)
        if not kernel.kernel_available() and kernel.last_error():
            layout.label(text=f"Son hata: {kernel.last_error()[:200]}")


class BLENDCAD_OT_network_add(bpy.types.Operator):
    """v0.53.0: kenar seçimini etkin Ana yüzeye ekler (ör. yeni oyuk ağzı ya da ek kesit)."""
    bl_idname = "blendcad.network_add"
    bl_label = "Seçimi ana yüzeye ekle"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import pick
        pk = pick._STATE.get("active")
        t = get_target(context)
        if pk is None or not pk.selected:
            self.report({"WARNING"}, "Önce kenar seç (oyuk ağzı ya da ek kesit)")
            return {"CANCELLED"}
        if t is None or not (0 <= t.cad.active_patch < len(t.cad.patches)):
            self.report({"WARNING"}, "Hedef gövdede etkin yüzey yok")
            return {"CANCELLED"}
        patch = t.cad.patches[t.cad.active_patch]
        if patch.method != "NETWORK" or len(patch.curves):
            self.report({"WARNING"}, "Etkin yüzey kenar seçimiyle kurulmuş bir Ana yüzey değil")
            return {"CANCELLED"}
        have = {(r.obj.name if r.obj else None, r.spline, r.seg) for r in patch.segs}
        n = 0
        for ref in pk._refs():
            if not (isinstance(ref, tuple) and len(ref) == 3) or ref[0] == "BODY":
                continue
            ob, si, i = ref
            if (ob.name, si, i) in have:
                continue
            r = patch.segs.add()
            r.obj, r.spline, r.seg = ob, si, i
            n += 1
        core.rebuild(t)
        pk.selected.clear()
        self.report({"INFO"} if patch.ok else {"ERROR"},
                    f"{patch.name}: {n} kenar eklendi · {patch.info}")
        return {"FINISHED"}


classes = (
    BLENDCAD_OT_install_kernel,
    BLENDCAD_OT_check_kernel,
    BLENDCAD_OT_diag,
    BLENDCAD_OT_remove_patch,
    BLENDCAD_OT_select_patch_curves,
    BLENDCAD_OT_remove_feature,
    BLENDCAD_OT_add_boolean,
    BLENDCAD_OT_pick_bool_tool,
    BLENDCAD_OT_set_target_active,
    BLENDCAD_OT_swap_bool,
    BLENDCAD_OT_swap_existing_bool,
    BLENDCAD_OT_move_feature,
    BLENDCAD_OT_add_sweep,
    BLENDCAD_OT_sweep_set_path,
    BLENDCAD_OT_diagnose_feature,
    BLENDCAD_OT_export_step,
    BLENDCAD_OT_rebuild,
    BLENDCAD_OT_network_add,
    BLENDCAD_OT_surf_method,
    BLENDCAD_MT_surf_method,
    BLENDCAD_Preferences,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
