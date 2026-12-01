# -*- coding: utf-8 -*-
"""Blender eklentisini kurulabilir zip'e paketler: dist/max2cycles.zip"""
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "blender_addon", "max2cycles")
OUT = os.path.join(ROOT, "dist", "max2cycles.zip")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(os.listdir(SRC)):
        if f.endswith((".py", ".toml")):
            z.write(os.path.join(SRC, f), "max2cycles/" + f)
print(OUT)
