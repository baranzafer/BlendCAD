# -*- coding: utf-8 -*-
"""Dönüşüm raporu: neyin birebir, neyin yaklaşık çevrildiğini ve neyin desteklenmediğini kaydeder."""

import os
import time


class Report(object):

    def __init__(self):
        self.lines = []
        self.warnings = []
        self.approx = {}       # sınıf/özellik -> materyal listesi
        self.unsupported = {}  # sınıf -> materyal listesi
        self.stats = {}
        self._ctx = ""

    def context(self, name):
        self._ctx = name

    def info(self, msg):
        self.lines.append(msg)
        print("[Max2Cycles] " + msg)

    def warn(self, msg):
        m = "%s: %s" % (self._ctx, msg) if self._ctx else msg
        self.warnings.append(m)
        print("[Max2Cycles] UYARI " + m)

    def approximate(self, what):
        self.approx.setdefault(what, set()).add(self._ctx or "-")

    def unsupported_class(self, cls):
        self.unsupported.setdefault(cls, set()).add(self._ctx or "-")

    def count(self, key, n=1):
        self.stats[key] = self.stats.get(key, 0) + n

    def text(self):
        out = ["Max2Cycles dönüşüm raporu - %s" % time.strftime("%Y-%m-%d %H:%M:%S"), ""]
        if self.stats:
            out.append("== Özet ==")
            for k in sorted(self.stats):
                out.append("  %-34s %d" % (k, self.stats[k]))
            out.append("")
        if self.unsupported:
            out.append("== Desteklenmeyen sınıflar (yedek yöntemle çevrildi) ==")
            for k in sorted(self.unsupported):
                users = sorted(self.unsupported[k])
                out.append("  %s  <- %s" % (k, ", ".join(users[:12]) + (" ..." if len(users) > 12 else "")))
            out.append("")
        if self.approx:
            out.append("== Yaklaşık çevrilen özellikler ==")
            for k in sorted(self.approx):
                users = sorted(self.approx[k])
                out.append("  %s  <- %s" % (k, ", ".join(users[:12]) + (" ..." if len(users) > 12 else "")))
            out.append("")
        if self.warnings:
            out.append("== Uyarılar ==")
            out.extend("  " + w for w in self.warnings)
            out.append("")
        out.append("== Günlük ==")
        out.extend("  " + l for l in self.lines)
        return "\n".join(out)

    def write(self, folder):
        path = os.path.join(folder, "import_report.txt")
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text())
        except OSError:
            path = None
        return path
