# -*- coding: utf-8 -*-
"""Node ağacı kurucu.

Dönüştürücüler "değer" (Val) ile çalışır: bir Val ya sabit (float ya da RGB
tuple) ya da bir node çıkış soketidir. Sabitler mümkün olduğunca katlanır,
böylece ortaya çıkan Cycles ağaçları gereksiz node'larla dolmaz.
"""

import bpy

from . import colors


def is_sock(v):
    return isinstance(v, bpy.types.NodeSocket)


def as_color(v):
    if is_sock(v):
        return v
    if isinstance(v, (tuple, list)):
        return (float(v[0]), float(v[1]), float(v[2]))
    f = float(v)
    return (f, f, f)


def as_float(v):
    if is_sock(v):
        return v
    if isinstance(v, (tuple, list)):
        return colors.luminance(v)
    return float(v)


def find_socket(coll, *names):
    """Önce identifier, sonra isim; etkin soketler öncelikli."""
    for n in names:
        for s in coll:
            if s.identifier == n and s.enabled:
                return s
    for n in names:
        for s in coll:
            if s.name == n and s.enabled:
                return s
    for n in names:
        for s in coll:
            if s.identifier == n or s.name == n:
                return s
    return None


class NodeBuilder(object):

    def __init__(self, tree, report=None):
        self.tree = tree
        self.nodes = tree.nodes
        self.links = tree.links
        self.report = report
        self._consts = {}

    # ------------------------------------------------------------ temel
    def node(self, idname, label=None, **attrs):
        n = self.nodes.new(idname)
        for k, v in attrs.items():
            try:
                setattr(n, k, v)
            except (AttributeError, TypeError, ValueError):
                pass
        if label:
            n.label = label
        return n

    def inp(self, node, *names):
        return find_socket(node.inputs, *names)

    def out(self, node, *names):
        return find_socket(node.outputs, *names) if names else node.outputs[0]

    def link(self, out_sock, in_sock):
        if out_sock is None or in_sock is None:
            return
        self.links.new(out_sock, in_sock)

    def set(self, node, names, val, missing_ok=True):
        """Girişe sabit ya da soket bağla. names: str ya da tuple."""
        if isinstance(names, str):
            names = (names,)
        s = self.inp(node, *names)
        if s is None:
            if not missing_ok and self.report:
                self.report.warn("Soket bulunamadı: %s.%s" % (node.bl_idname, names[0]))
            return False
        if val is None:
            return True
        if is_sock(val):
            self.link(val, s)
            return True
        try:
            dv = s.default_value
            if s.type == "BOOLEAN":
                s.default_value = bool(val) if isinstance(val, bool) else as_float(val) > 0.5
            elif hasattr(dv, "__len__"):
                if isinstance(val, (tuple, list)):
                    vals = list(val)
                else:
                    vals = [float(val)] * 3
                n = len(dv)
                if n == 4 and len(vals) == 3:
                    vals = vals + [1.0]
                s.default_value = vals[:n] + [0.0] * (n - len(vals[:n]))
            else:
                s.default_value = as_float(val)
        except (TypeError, ValueError, AttributeError):
            return False
        return True

    # ------------------------------------------------------------ renk karıştırma
    def mix(self, fac, a, b, blend="MIX", clamp=False, label=None):
        """Renk karışımı: fac=0 -> a, fac=1 -> b."""
        if not is_sock(fac) and not is_sock(a) and not is_sock(b) and blend == "MIX":
            return colors.lerp(as_color(a), as_color(b), max(0.0, min(1.0, as_float(fac))))
        if not is_sock(fac) and blend == "MIX":
            f = as_float(fac)
            if f <= 0.0:
                return a
            if f >= 1.0:
                return b
        n = self.node("ShaderNodeMix", label=label, data_type="RGBA", blend_type=blend,
                      clamp_result=clamp)
        self.set(n, ("Factor_Float", "Factor"), as_float(fac))
        self.set(n, ("A_Color",), as_color(a))
        self.set(n, ("B_Color",), as_color(b))
        return self.out(n, "Result_Color")

    def mul_color(self, a, b):
        if not is_sock(a) and not is_sock(b):
            ca, cb = as_color(a), as_color(b)
            return tuple(ca[i] * cb[i] for i in range(3))
        if not is_sock(b) and as_color(b) == (1.0, 1.0, 1.0):
            return a
        if not is_sock(a) and as_color(a) == (1.0, 1.0, 1.0):
            return b
        return self.mix(1.0, a, b, blend="MULTIPLY")

    def scale_color(self, c, s):
        """Renk * skaler (s soket olabilir)."""
        if not is_sock(s):
            s = float(s)
            if s == 1.0:
                return c
            if not is_sock(c):
                cc = as_color(c)
                return tuple(x * s for x in cc)
            n = self.node("ShaderNodeVectorMath", operation="SCALE")
            self.link(c, n.inputs[0])
            self.set(n, ("Scale",), s)
            return n.outputs[0]
        n = self.node("ShaderNodeVectorMath", operation="SCALE")
        self.set(n, ("Vector",), as_color(c)) if not is_sock(c) else self.link(c, n.inputs[0])
        self.link(s, self.inp(n, "Scale"))
        return n.outputs[0]

    # ------------------------------------------------------------ skaler matematik
    _FOLD = {
        "ADD": lambda a, b: a + b,
        "SUBTRACT": lambda a, b: a - b,
        "MULTIPLY": lambda a, b: a * b,
        "DIVIDE": lambda a, b: a / b if b else 0.0,
        "POWER": lambda a, b: a ** b if a >= 0 else 0.0,
        "MINIMUM": min,
        "MAXIMUM": max,
        "LESS_THAN": lambda a, b: 1.0 if a < b else 0.0,
        "GREATER_THAN": lambda a, b: 1.0 if a > b else 0.0,
    }

    def math(self, op, a, b=0.0, clamp=False, label=None):
        if not is_sock(a) and not is_sock(b) and op in self._FOLD:
            r = self._FOLD[op](as_float(a), as_float(b))
            return max(0.0, min(1.0, r)) if clamp else r
        if op == "MULTIPLY":
            if not is_sock(b) and as_float(b) == 1.0 and not clamp:
                return a
            if not is_sock(a) and as_float(a) == 1.0 and not clamp:
                return b
        n = self.node("ShaderNodeMath", label=label, operation=op, use_clamp=clamp)
        for i, v in enumerate((a, b)):
            if is_sock(v):
                self.link(v, n.inputs[i])
            else:
                n.inputs[i].default_value = as_float(v)
        return n.outputs[0]

    def invert(self, v):
        """1 - v (skaler)."""
        return self.math("SUBTRACT", 1.0, as_float(v) if not is_sock(v) else v)

    def invert_color(self, c):
        if not is_sock(c):
            cc = as_color(c)
            return tuple(1.0 - x for x in cc)
        n = self.node("ShaderNodeInvert")
        self.set(n, ("Fac",), 1.0)
        self.link(c, self.inp(n, "Color"))
        return n.outputs[0]

    def to_bw(self, c):
        """Renk -> skaler (parlaklık)."""
        if not is_sock(c):
            return as_float(c)
        if c.type in ("VALUE", "INT"):
            return c
        n = self.node("ShaderNodeRGBToBW")
        self.link(c, n.inputs[0])
        return n.outputs[0]

    def separate(self, c):
        n = self.node("ShaderNodeSeparateColor")
        self.link(c, n.inputs[0]) if is_sock(c) else self.set(n, "Color", as_color(c))
        return n.outputs[0], n.outputs[1], n.outputs[2]

    def map_range(self, v, from_min, from_max, to_min, to_max, clamp=True):
        if not is_sock(v):
            x = as_float(v)
            t = (x - from_min) / (from_max - from_min) if from_max != from_min else 0.0
            if clamp:
                t = max(0.0, min(1.0, t))
            return to_min + (to_max - to_min) * t
        n = self.node("ShaderNodeMapRange", clamp=clamp)
        self.link(v, self.inp(n, "Value"))
        self.set(n, "From Min", from_min)
        self.set(n, "From Max", from_max)
        self.set(n, "To Min", to_min)
        self.set(n, "To Max", to_max)
        return self.out(n, "Result")

    # ------------------------------------------------------------ yerleşim
    def layout(self, root):
        """Çıkıştan geriye doğru derinliğe göre sütunlara yerleştir."""
        depth = {root: 0}
        order = [root]
        i = 0
        incoming = {}
        for l in self.links:
            incoming.setdefault(l.to_node, []).append(l.from_node)
        while i < len(order):
            n = order[i]
            i += 1
            for src in incoming.get(n, []):
                d = depth[n] + 1
                if depth.get(src, -1) < d and d < 60:
                    depth[src] = d
                    order.append(src)
        cols = {}
        for n in self.nodes:
            d = depth.get(n, max(depth.values() or [0]) + 1)
            cols.setdefault(d, []).append(n)
        for d, ns in cols.items():
            y = 0
            for n in ns:
                n.location = (-320 * d, -y)
                h = 140 + 22 * len([s for s in n.inputs if s.enabled and not s.hide])
                y += min(h, 700)
