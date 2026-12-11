"""BlendCAD (eski adı Mini CAD; v0.40.0'dan beri paket / eklenti kimliği blendcad): Blender
içinde OpenCASCADE
tabanlı, eğri güdümlü hard-surface modelleme.

Tel kafes -> yüzeyler (ortak topoloji) -> katı gövde -> bevel.
"""

from . import (analysis, blendcad, bool_overlay, compat, constraints, core, draw, extrude, fair, health, icon_edit, overlay, hole, kernel,
               links, opacity, panels, pick, recorder, session_rec,
               split, thread, ui, wire)


def register():
    recorder.register()
    session_rec.register()
    kernel.cleanup_old_sites()
    kernel.ensure_path()
    core.register()
    overlay.register()
    constraints.register()
    links.register()
    ui.register()
    panels.register()
    blendcad.register()
    health.register()
    hole.register()
    thread.register()
    extrude.register()
    opacity.register()
    pick.register()
    draw.register()
    split.register()
    wire.register()
    bool_overlay.register()
    analysis.register()
    fair.register()
    compat.register()
    icon_edit.register()


def unregister():
    icon_edit.unregister()
    compat.unregister()
    fair.unregister()
    analysis.unregister()
    bool_overlay.unregister()
    wire.unregister()
    split.unregister()
    draw.unregister()
    pick.unregister()
    opacity.unregister()
    extrude.unregister()
    thread.unregister()
    hole.unregister()
    health.unregister()
    blendcad.unregister()
    panels.unregister()
    ui.unregister()
    links.unregister()
    constraints.unregister()
    overlay.unregister()
    core.unregister()
    session_rec.unregister()
    recorder.unregister()
