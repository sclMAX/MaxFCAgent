# SPDX-License-Identifier: LGPL-3.0-only
"""JSON-ready conversions of FreeCAD values (lengths in mm, angles in degrees)."""

import math

DIGITS = 6


def num(value):
    value = round(float(value), DIGITS)
    return 0.0 if value == 0 else value  # no "-0.0"


def vec(v):
    return [num(v.x), num(v.y), num(v.z)]


def placement(pl):
    rot = pl.Rotation
    return {"position": vec(pl.Base), "axis": vec(rot.Axis), "angle": num(math.degrees(rot.Angle))}


def bbox(shape):
    if shape.isNull():
        return None
    box = shape.BoundBox
    return {"min": [num(box.XMin), num(box.YMin), num(box.ZMin)], "max": [num(box.XMax), num(box.YMax), num(box.ZMax)]}
