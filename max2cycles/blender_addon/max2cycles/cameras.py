# -*- coding: utf-8 -*-
"""Kameralar ve pozlama (Max Physical, VRayPhysicalCamera, CoronaCam, standart kameralar)."""

import math

import bpy

from . import calibration as cal
from .lights import unscaled
from .package import Props


def _exposure_from_camera(pkg, cam_rec, report):
    """Kamera kaydından fiziksel pozlama ölçeği (None = kamera pozlama yapmıyor)."""
    if cam_rec is None:
        return None
    p = Props(pkg, cam_rec.get("props"))
    cls = (cam_rec.get("class") or "").lower()
    if cls == "physical" or cls == "physical_camera" or p.has("exposure_gain_type"):
        if p.int("exposure_gain_type", default=0) == 1:
            ev = p.num("exposure_value", default=6.0)
            return 100.0 * cal.K_CAMERA / (2.0 ** ev)
        t = p.num("shutter_length_seconds", default=1.0 / 30.0)
        return cal.camera_scale(t, p.num("iso", default=100.0), p.num("f_number", default=8.0))
    if cls == "vrayphysicalcamera":
        mode = p.raw("exposure")
        if mode is False or mode == 0:
            return None
        if mode == 2 and p.has("exposure_value"):
            return 100.0 * cal.K_CAMERA / (2.0 ** p.num("exposure_value", default=14.0))
        sp = p.num("shutter_speed", default=200.0)
        return cal.camera_scale(1.0 / max(1e-6, sp), p.num("iso", default=100.0),
                                p.num("f_number", default=8.0))
    if cls == "coronacam" and p.bool("overrideexposure", "exposureoverride", default=False):
        if p.has("ev", "exposureev", "evoverride"):
            return 2.0 ** p.num("ev", "exposureev", "evoverride", default=0.0)
        return cal.camera_scale(1.0 / max(1e-6, p.num("shutterspeed", default=50.0)),
                                p.num("iso", default=100.0), p.num("fstop", "f_number", default=16.0))
    return None


def scene_exposure(pkg, cam_rec, report):
    """Blender Film Exposure (stop)."""
    env = pkg.data.get("environment", {})
    ec = env.get("exposure_control") or {}
    ecls = (ec.get("class") or "").lower()
    rend = pkg.data.get("render", {})
    rcls = (rend.get("renderer_class") or "").lower()
    rp = Props(pkg, rend.get("renderer_props"))

    # Corona: renderer içindeki tonlama
    if "corona" in rcls:
        cam = _exposure_from_camera(pkg, cam_rec, report)
        if cam is not None:
            return cal.stops(cam)
        if rp.bool("colormap_usephotographic", default=False):
            return cal.stops(cal.camera_scale(1.0 / max(1e-6, rp.num("colormap_shutter", default=50.0)),
                                              rp.num("colormap_iso", default=100.0),
                                              rp.num("colormap_fstop", default=16.0)))
        return rp.num("colormap_simpleexposure", "colormap_exposure", default=0.0)

    # Max Physical Camera Exposure Control (V-Ray 6+ bunu kullanır)
    if "physical_camera_exposure_control" in ecls or "physicalcameraexposure" in ecls:
        ep = Props(pkg, ec.get("props"))
        if ep.bool("use_physical_camera_controls", default=True):
            cam = _exposure_from_camera(pkg, cam_rec, report)
            if cam is not None:
                return cal.stops(cam)
        ev = ep.num("global_ev", default=6.0)
        return cal.stops(100.0 * cal.K_CAMERA / (2.0 ** ev))
    if ecls and ecls not in ("undefinedclass",):
        report.approximate("Exposure control %s -> pozlama 0" % ec.get("class"))
    cam = _exposure_from_camera(pkg, cam_rec, report)
    if cam is not None and (cam_rec.get("class") or "").lower() == "vrayphysicalcamera":
        return cal.stops(cam)
    return 0.0


def convert_cameras(pkg, report, settings, collection, scene):
    u2m = pkg.units_to_m
    rend = pkg.data.get("render", {})
    W = max(1, int(rend.get("width", 1920)))
    H = max(1, int(rend.get("height", 1080)))
    active_name = pkg.data.get("active_camera")
    active_obj, active_rec = None, None
    for rec in pkg.data.get("cameras", []):
        report.context(rec.get("name"))
        p = Props(pkg, rec.get("props"))
        cls = (rec.get("class") or "").lower()
        m, _ = unscaled(rec["transform"])
        cam = bpy.data.cameras.new(rec["name"])
        obj = bpy.data.objects.new(rec["name"], cam)
        collection.objects.link(obj)
        obj.matrix_world = m
        sw = p.num("film_width_mm", "film_width", "filmwidth", default=36.0)
        if sw <= 0:
            sw = 36.0
        cam.sensor_fit = "HORIZONTAL"
        cam.sensor_width = sw
        fov = rec.get("fov")
        if cls in ("physical",) and p.has("focal_length_mm") and not p.bool("specify_fov", default=False):
            cam.lens = p.num("focal_length_mm", default=40.0)
        elif fov:
            # Max FOV görüntü genişliğine göre (yatay)
            cam.lens = sw / (2.0 * math.tan(math.radians(float(fov)) / 2.0))
        # Clip
        if p.bool("clip_on", "clipmanually", "clip_manually", default=False):
            cam.clip_start = max(1e-4, p.num("near_clip", "nearclip", "clip_near", default=1.0) * u2m)
            cam.clip_end = max(cam.clip_start + 1e-3, p.num("far_clip", "farclip", "clip_far",
                                                            default=1e5) * u2m)
        else:
            cam.clip_start = 0.01
            cam.clip_end = 10000.0
        # Lens kaydırma (yüzde)
        hs = p.num("horizontal_shift", "lens_horizontal_shift", default=0.0)
        vs = p.num("vertical_shift", "lens_shift", "lens_vertical_shift", default=0.0)
        if cls == "physical":
            hs, vs = hs / 100.0, vs / 100.0
        aspect = W / H
        cam.shift_x = hs
        cam.shift_y = vs / aspect if aspect >= 1 else vs
        # Alan derinliği
        dof = p.bool("use_dof", "dofon", "dof_on", "enabledof", default=False)
        if dof:
            cam.dof.use_dof = True
            cam.dof.aperture_fstop = p.num("f_number", "fstop", default=8.0)
            if p.bool("specify_focus", "focusdistanceoverride", default=False) or not rec.get("target_distance_m"):
                fd = p.num("focus_distance", "focusdistance", "focus_dist", default=0.0) * u2m
            else:
                fd = rec.get("target_distance_m")
            cam.dof.focus_distance = max(0.01, fd or rec.get("target_distance_m") or 5.0)
            blades = p.int("bokeh_blades_number", "bladescount", default=0)
            if blades >= 3 and p.bool("bokeh_blades", "useblades", default=False):
                cam.dof.aperture_blades = blades
        report.count("kamera")
        if rec["name"] == active_name:
            active_obj, active_rec = obj, rec
    report.context("")
    if active_obj is not None:
        scene.camera = active_obj
    return active_obj, active_rec
