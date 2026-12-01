# -*- coding: utf-8 -*-
"""Max2Cycles paketini (scene.m2c.json) okur ve parametrelere rahat erişim sağlar."""

import json
import os

from . import colors

FORMAT = "max2cycles"


class Props(object):
    """Bir materyal / map / ışığın parametre sözlüğü üzerinde yardımcılar.

    Max'teki parametre adları büyük-küçük harf duyarsızdır; dışa aktarıcı hepsini
    küçük harfe çevirir. Her erişim birden çok aday isim alır; V-Ray / Corona
    sürümleri arasında değişen isimler bu sayede tek yerde toplanır.
    """

    def __init__(self, pkg, props):
        self.pkg = pkg
        self.d = props or {}
        self.used = set()

    def has(self, *keys):
        return any(k.lower() in self.d and self.d[k.lower()] is not None for k in keys)

    def raw(self, *keys, default=None):
        for k in keys:
            k = k.lower()
            if k in self.d and self.d[k] is not None:
                self.used.add(k)
                return self.d[k]
        return default

    def num(self, *keys, default=0.0):
        v = self.raw(*keys)
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, dict) and v.get("t") in ("p3", "p4", "p2"):
            return float(v["v"][0])
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                pass
        return float(default)

    def int(self, *keys, default=0):
        return int(round(self.num(*keys, default=default)))

    def bool(self, *keys, default=False):
        v = self.raw(*keys)
        if v is None:
            return default
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return v != 0
        if isinstance(v, str):
            return v.lower() in ("true", "on", "1", "yes")
        return default

    def str(self, *keys, default=""):
        v = self.raw(*keys)
        if isinstance(v, str):
            return v
        return default

    def color(self, *keys, default=None):
        """Lineer RGB (0..1+) döndürür."""
        v = self.raw(*keys)
        if isinstance(v, dict):
            t = v.get("t")
            if t == "color":
                c = v["v"]
                if self.pkg.colors_srgb:
                    return tuple(colors.srgb_to_linear(x / 255.0) for x in c[:3])
                return tuple(x / 255.0 for x in c[:3])
            if t in ("p3", "p4"):          # HDR / float renkler zaten lineer
                return tuple(float(x) for x in v["v"][:3])
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return (float(v),) * 3
        return default

    def vec(self, *keys, default=None):
        v = self.raw(*keys)
        if isinstance(v, dict) and v.get("t") in ("p3", "p4", "p2", "color"):
            return tuple(float(x) for x in v["v"])
        return default

    def ref(self, *keys):
        """Bağlı map/materyal id'si (yoksa None)."""
        v = self.raw(*keys)
        if isinstance(v, dict) and v.get("t") == "ref":
            return v["id"]
        return None

    def arr(self, *keys):
        v = self.raw(*keys)
        if isinstance(v, dict) and v.get("t") == "arr":
            return v["v"]
        return []

    def obj(self, *keys):
        v = self.raw(*keys)
        if isinstance(v, dict) and v.get("t") == "obj":
            return Props(self.pkg, v.get("props"))
        return None

    def asset(self, *keys):
        v = self.raw(*keys)
        if isinstance(v, dict) and v.get("t") == "asset":
            return v
        return None

    def first_asset(self):
        """Bilinmeyen map'lerde: herhangi bir dosya parametresi."""
        for k, v in self.d.items():
            if isinstance(v, dict) and v.get("t") == "asset" and v.get("path"):
                return v
        return None

    def first_ref(self):
        for k, v in self.d.items():
            if isinstance(v, dict) and v.get("t") == "ref":
                return v["id"]
        return None


class Package(object):

    def __init__(self, path, colors_srgb=True):
        if os.path.isdir(path):
            path = os.path.join(path, "scene.m2c.json")
        self.path = os.path.abspath(path)
        self.base = os.path.dirname(self.path)
        with open(self.path, "r", encoding="utf-8") as f:
            self.data = json.load(f)
        if self.data.get("format") != FORMAT:
            raise ValueError("Bu bir Max2Cycles paketi değil: %s" % path)
        self.colors_srgb = colors_srgb
        self.nodes = self.data.get("nodes", {})
        self.units_to_m = float(self.data.get("source", {}).get("units_to_meters", 0.01))
        # isim -> materyal id (FBX slot isimleri ile eşleşme için)
        self.mtl_by_name = {}
        for nid, n in self.nodes.items():
            if n.get("kind") == "material" and n.get("name"):
                self.mtl_by_name.setdefault(n["name"].lower(), nid)

    def node(self, nid):
        return self.nodes.get(nid)

    def props(self, nid):
        n = self.nodes.get(nid)
        return Props(self, n.get("props") if n else {})

    def abspath(self, rel):
        if not rel:
            return None
        if os.path.isabs(rel):
            return rel
        return os.path.normpath(os.path.join(self.base, rel))

    @property
    def geometry_file(self):
        g = self.data.get("geometry") or {}
        f = g.get("file")
        return self.abspath(f) if f else None
