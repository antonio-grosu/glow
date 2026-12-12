"""GLOW's mascot: a small Black Sea rock crab ("crabul de piatră"), built from nothing with bpy.

Everything is made here so the model is reproducible and reviewable as text:
  - mesh: about 2.5k triangles, flat colours (no textures), pink marble streaks on the shell, one emissive sea glow;
  - rig: 26 bones (root, body, eye stalks + eyes, two claws, six two-bone legs, the phone's flash);
  - actions at 30 fps: Walk (26 frames, sideways, in place), Idle (90 frames), Celebrate (54 frames, one shot);
  - export: one .glb for the web app, plus a transparent 256 px PNG still (and bigger stills on request).

Run from the repo root (Blender 5.2 LTS, CPU only):
    blender -b --factory-startup -P art/mascot/build_crab.py -- [--out web/public/mascot] [--stills DIR] [--blend FILE]

Axes (Blender): the crab faces -Y (the viewer), +Z is up, +X is the viewer's right, so the crab's own right claw
(the one with the phone) is on -X. Bone suffixes _l / _r are the crab's own left / right. 1 unit is about the crab's
height. glTF turns -Y into +Z (towards three's camera).
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Quaternion, Vector

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
NAME = 'glow-crab'
FPS = 30
WALK_FRAMES, IDLE_FRAMES, CELEBRATE_FRAMES = 26, 90, 54   # walk = 2 beats at 140 BPM; idle loops; celebrate once
STRIDE, LIFT = 0.24, 0.08                                # how far a foot travels on the ground per step, how high it lifts
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))

# Palette from the research brief (section 3). Teal body, never red or orange.
PALETTE = {
    'teal': '#19B9A8',   # shell, claws, legs
    'pink': '#FF5FA8',   # marble streaks on the shell, claw tips
    'lime': '#B6FF3B',   # the phone's case
    'cyan': '#5CF0FF',   # sea glow: rim and underside (emissive)
    'ink': '#140C26',    # eyes, leg tips, the phone's camera
    'white': '#FFF7E6',  # eye highlights, the flashlight
}
# name, colour, emissive?
MATERIALS = [('teal', PALETTE['teal'], False), ('pink', PALETTE['pink'], False),
             ('ink', PALETTE['ink'], False), ('white', PALETTE['white'], False), ('lime', PALETTE['lime'], False),
             ('glow', PALETTE['cyan'], True), ('flash', PALETTE['white'], True)]

# ----------------------------------------------------------------------------- shape
SHELL_C, SHELL_R, SHELL_POWER = Vector((0, 0, 0.45)), (0.34, 0.27, 0.23), 3.0   # rounded square, ~1.4x wider than tall
GLOW_BELOW = -0.45                                                               # shell rows below this latitude glow
EYE_R = 0.095                                                                    # each eye ~19% of the height
# pink marble streaks on the shell: (azimuth, elevation) from -> to in degrees (front = -90), wiggle, width
STREAKS = [((-162, 16), (-96, 50), 6, 0.05), ((-118, 4), (-40, 28), 7, 0.045), ((-74, 64), (8, 38), 5, 0.042),
           ((-28, 2), (36, 22), 6, 0.04), ((150, 58), (60, 48), 6, 0.045), ((-178, -8), (-140, 20), 4, 0.032)]


def dome(d):
    """Shell profile: a little narrower at the top (a dome, never a downward triangle), flatter underneath."""
    k = 1 - 0.10 * max(d.z, 0)
    return Vector((d.x * k, d.y * k, d.z * (1.0 if d.z > 0 else 0.85)))


def superellipse(d, power):
    return d / (abs(d.x) ** power + abs(d.y) ** power + abs(d.z) ** power) ** (1 / power)


def shell_point(d):
    """The point of the shell's surface in direction d, and the surface's outward normal there."""
    q = dome(superellipse(d.normalized(), SHELL_POWER))
    p = SHELL_C + Vector((q.x * SHELL_R[0], q.y * SHELL_R[1], q.z * SHELL_R[2]))
    g = p - SHELL_C
    n = Vector((g.x / SHELL_R[0] ** 2, g.y / SHELL_R[1] ** 2, g.z / SHELL_R[2] ** 2)).normalized()
    return p, n


def eye(s):
    """Stalk base, stalk top and eyeball centre of the eye on side s (+1 = the crab's left, the viewer's right)."""
    return Vector((0.10 * s, -0.06, 0.62)), Vector((0.12 * s, -0.08, 0.81)), Vector((0.125 * s, -0.085, 0.885))


def claw(s):
    """Shoulder, elbow, wrist and size of a claw. The crab's right claw (s = -1) is bigger and holds the phone."""
    if s > 0:
        return Vector((0.24, -0.15, 0.42)), Vector((0.44, -0.22, 0.46)), Vector((0.49, -0.25, 0.66)), 1.0
    return Vector((-0.24, -0.15, 0.42)), Vector((-0.45, -0.23, 0.46)), Vector((-0.51, -0.27, 0.66)), 1.15


def tilt(s):
    """The free (left) pincer leans out a little, like a wave; the phone pincer stays upright."""
    return Quaternion(Y, math.radians(14)) if s > 0 else Quaternion()


def palm(s):
    wrist, k = claw(s)[2], claw(s)[3]
    return wrist + tilt(s) @ Vector((0, 0, 0.095 * k)), Vector((0.085, 0.062, 0.1)) * k


# hip, knee, tip of the three walking legs on the left (+X); the right side is the mirror image
LEGS = [(Vector((0.25, -0.12, 0.34)), Vector((0.47, -0.20, 0.42)), Vector((0.60, -0.28, 0.0))),
        (Vector((0.28, 0.00, 0.33)), Vector((0.53, 0.00, 0.45)), Vector((0.72, 0.01, 0.0))),
        (Vector((0.25, 0.12, 0.34)), Vector((0.48, 0.20, 0.43)), Vector((0.66, 0.28, 0.0)))]


def mirror(v, s):
    return Vector((v.x * s, v.y, v.z))


def leg(side, i):
    s = 1 if side == 'l' else -1
    return [mirror(p, s) for p in LEGS[i]]


def phone():
    """Centre and half size of the phone held up in the right claw; its back (lime, flashlight) faces the viewer."""
    c, _ = palm(-1)
    return c + Vector((0, -0.085, 0.13)), Vector((0.075, 0.015, 0.125))


def flash_pos():
    c, h = phone()
    return c + Vector((-0.038, -h.y - 0.006, 0.085))


def finger_base(s, movable):
    c, r = palm(s)
    k = claw(s)[3]
    return c + tilt(s) @ Vector(((-0.042 if movable else 0.042) * s * k, -0.005, 0.075 * k))


def finger_pts(s, movable):
    """A finger curves out then in, so the two fingers make the classic crab 'C'."""
    b, k = finger_base(s, movable), claw(s)[3]
    o = -1 if movable else 1
    return [b, b + tilt(s) @ Vector((0.03 * o * s * k, -0.005, 0.065 * k)), b + tilt(s) @ Vector((0.006 * o * s * k, -0.01, 0.125 * k))]


# ----------------------------------------------------------------------------- rig
def bones():
    """(name, head, tail, parent). Parents come before children."""
    out = [('root', Vector((0, 0, 0)), Vector((0, -0.2, 0)), None),
           ('body', SHELL_C, SHELL_C + Vector((0, -0.2, 0)), 'root')]
    for side, s in (('l', 1), ('r', -1)):
        base, top, ctr = eye(s)
        out += [(f'stalk_{side}', base, top, 'body'), (f'eye_{side}', ctr, ctr + Vector((0, 0, 0.1)), f'stalk_{side}')]
    for side, s in (('l', 1), ('r', -1)):
        sh, el, wr, k = claw(s)
        out += [(f'arm_{side}', sh, el, 'body'), (f'fore_{side}', el, wr, f'arm_{side}'),
                (f'pincer_{side}', wr, wr + Vector((0, 0, 0.18 * k)), f'fore_{side}')]
    fp = finger_pts(1, True)
    out += [('finger_l', fp[0], fp[-1], 'pincer_l'),
            ('flash', flash_pos(), flash_pos() + Vector((0, -0.06, 0)), 'pincer_r')]
    for side in 'lr':
        for i in range(3):
            hip, knee, tip = leg(side, i)
            out += [(f'leg_{side}{i + 1}_a', hip, knee, 'body'), (f'leg_{side}{i + 1}_b', knee, tip, f'leg_{side}{i + 1}_a')]
    return out


# ----------------------------------------------------------------------------- mesh helpers
def srgb(hex_):
    c = [int(hex_[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


class Mesh:
    """One bmesh for the whole crab. Each part is rigid or blended between bones, with a material per face."""

    def __init__(self, groups, materials):
        self.bm = bmesh.new()
        self.deform = self.bm.verts.layers.deform.verify()
        self.group = {n: i for i, n in enumerate(groups)}
        self.mat = {n: i for i, n in enumerate(materials)}

    def _finish(self, verts, faces, mat_of, weight_of, smooth=True):
        bmesh.ops.recalc_face_normals(self.bm, faces=faces)
        for f in faces:
            f.material_index = self.mat[mat_of(f)]
            f.smooth = smooth
        for v in verts:
            for g, w in weight_of(v).items():
                v[self.deform][self.group[g]] = w
        return verts

    def blob(self, center, radii, mat, bone, segs=12, rings=8, power=2.0, shape=None):
        """Ellipsoid (power 2) or rounded box (power > 2). mat may be a function of a face's mean direction on
        the unit sphere it was made from (so a band can follow one row of the mesh exactly)."""
        verts = bmesh.ops.create_uvsphere(self.bm, u_segments=segs, v_segments=rings, radius=1.0)['verts']
        unit = {v: v.co.normalized() for v in verts}
        for v in verts:
            d = superellipse(unit[v], power) if power != 2.0 else unit[v].copy()
            if shape:
                d = shape(d)
            v.co = Vector(center) + Vector((d.x * radii[0], d.y * radii[1], d.z * radii[2]))
        faces = list(dict.fromkeys(f for v in verts for f in v.link_faces))   # ordered, unlike a set
        mat_of = (lambda f: mat(sum((unit[v] for v in f.verts), Vector()) / len(f.verts))) if callable(mat) else (lambda f: mat)
        return self._finish(verts, faces, mat_of, lambda v: {bone: 1.0})

    def ribbon(self, pts, normals, widths, mat, bone, lift=0.006):
        """A thin strip lying on a surface (a streak of paint), facing outwards along normals."""
        n = len(pts)
        left, right = [], []
        for i in range(n):
            t = (pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized()
            side = t.cross(normals[i]).normalized() * widths[i] / 2
            base = pts[i] + normals[i] * lift
            left.append(self.bm.verts.new(base - side))
            right.append(self.bm.verts.new(base + side))
        faces = []
        for i in range(n - 1):
            f = self.bm.faces.new((left[i], right[i], right[i + 1], left[i + 1]))
            f.normal_update()
            if f.normal.dot(normals[i]) < 0:
                f.normal_flip()
            faces.append(f)
        for f in faces:
            f.material_index = self.mat[mat]
            f.smooth = True
        for v in left + right:
            v[self.deform][self.group[bone]] = 1.0

    def box(self, center, half, mat, bone):
        verts = bmesh.ops.create_cube(self.bm, size=2.0)['verts']
        for v in verts:
            v.co = Vector(center) + Vector((v.co.x * half[0], v.co.y * half[1], v.co.z * half[2]))
        faces = list(dict.fromkeys(f for v in verts for f in v.link_faces))   # ordered, unlike a set
        self._finish(verts, faces, lambda f: mat, lambda v: {bone: 1.0}, smooth=False)

    def tube(self, pts, radii, mats, weights, sides=6, tip=None, ref=Z):
        """A tapered tube through pts, closed by a pole at each end (tip = the last pole's position).
        mats: one material per segment; weights: one {bone: w} per point."""
        pts = [Vector(p) for p in pts]
        n = len(pts)
        rings = []
        for i, p in enumerate(pts):
            d = (pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized()
            r0 = ref if abs(d.dot(ref)) < 0.9 else (Y if abs(d.dot(Y)) < 0.9 else X)
            a = d.cross(r0).normalized()
            b = d.cross(a).normalized()
            rings.append([self.bm.verts.new(p + (a * math.cos(2 * math.pi * k / sides) + b * math.sin(2 * math.pi * k / sides)) * radii[i])
                          for k in range(sides)])
        faces, mat_of_face = [], {}
        for i in range(n - 1):
            for k in range(sides):
                f = self.bm.faces.new((rings[i][k], rings[i][(k + 1) % sides], rings[i + 1][(k + 1) % sides], rings[i + 1][k]))
                faces.append(f)
                mat_of_face[f] = mats[i]
        start = self.bm.verts.new(pts[0] - (pts[1] - pts[0]).normalized() * radii[0] * 0.6)
        end = self.bm.verts.new(Vector(tip) if tip is not None else pts[-1] + (pts[-1] - pts[-2]).normalized() * radii[-1] * 0.6)
        for k in range(sides):
            f = self.bm.faces.new((start, rings[0][(k + 1) % sides], rings[0][k]))
            faces.append(f)
            mat_of_face[f] = mats[0]
            f = self.bm.faces.new((rings[-1][k], rings[-1][(k + 1) % sides], end))
            faces.append(f)
            mat_of_face[f] = mats[-1]
        weight = {}
        for i, ring in enumerate(rings):
            for v in ring:
                weight[v] = weights[i]
        weight[start], weight[end] = weights[0], weights[-1]
        verts = [v for r in rings for v in r] + [start, end]
        return self._finish(verts, faces, lambda f: mat_of_face[f], lambda v: weight[v])


def build_mesh():
    """The crab, part by part. Returns the bmesh ready to become a Mesh."""
    m = Mesh([b[0] for b in bones()], [name for name, _, _ in MATERIALS])

    # shell: a rounded box, its underside and lower rim glow like the sea at night; pink marble streaks on top
    m.blob(SHELL_C, SHELL_R, lambda d: 'glow' if d.z < GLOW_BELOW else 'teal', 'body', segs=28, rings=16,
           power=SHELL_POWER, shape=dome)
    for (a0, e0), (a1, e1), wiggle, width in STREAKS:
        pts, normals, widths = [], [], []
        for i in range(12):
            t = i / 11
            az = math.radians(a0 + (a1 - a0) * t)
            el = math.radians(e0 + (e1 - e0) * t + wiggle * math.sin(2 * math.pi * 1.3 * t))
            p_, n_ = shell_point(Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el))))
            pts.append(p_)
            normals.append(n_)
            widths.append(width * math.sin(math.pi * t) ** 0.7 + 0.002)
        m.ribbon(pts, normals, widths, 'pink', 'body')

    # eyes on stalks: big ink eyes with two highlights (upper left from the viewer, and a small one lower right)
    for side, s in (('l', 1), ('r', -1)):
        base, top, ctr = eye(s)
        m.tube([base, (base + top) / 2, top], [0.034, 0.031, 0.029], ['teal', 'teal'], [{f'stalk_{side}': 1}] * 3)
        m.blob(ctr, (EYE_R, EYE_R, EYE_R), 'ink', f'eye_{side}', segs=12, rings=8)
        m.blob(ctr + Vector((-0.036, -0.074, 0.036)), (0.031, 0.024, 0.031), 'white', f'eye_{side}', segs=6, rings=4)
        m.blob(ctr + Vector((0.03, -0.084, -0.024)), (0.014, 0.012, 0.014), 'white', f'eye_{side}', segs=6, rings=4)

    # claws: arm + forearm (blended at the elbow), a palm and two fingers with pink tips
    for side, s in (('l', 1), ('r', -1)):
        sh, el, wr, k = claw(s)
        a, f, p = f'arm_{side}', f'fore_{side}', f'pincer_{side}'
        m.tube([sh - (el - sh).normalized() * 0.04, sh, (sh + el) / 2, el, (el + wr) / 2, wr],
               [0.052 * k, 0.052 * k, 0.05 * k, 0.046 * k, 0.044 * k, 0.046 * k], ['teal'] * 5,
               [{a: 1}, {a: 1}, {a: 1}, {a: 0.5, f: 0.5}, {f: 1}, {f: 1}], sides=8)
        c, r = palm(s)
        m.blob(c, r, 'teal', p, segs=10, rings=6)
        for movable in (False, True):
            bone = 'finger_l' if (movable and side == 'l') else p
            r0 = 0.036 if movable else 0.044
            m.tube(finger_pts(s, movable), [r0 * k, r0 * 0.8 * k, r0 * 0.4 * k], ['teal', 'pink'], [{bone: 1}] * 3,
                   tip=finger_pts(s, movable)[-1] + tilt(s) @ Vector((0, 0, 0.022 * k)))

    # the phone in the right claw: lime case, ink camera, a flashlight that can flare
    c, h = phone()
    m.box(c, h, 'lime', 'pincer_r')
    m.box(c + Vector((0, h.y + 0.004, 0)), (h.x * 0.86, 0.004, h.z * 0.9), 'ink', 'pincer_r')        # screen, facing the crab
    m.box(c + Vector((0.03, -h.y - 0.005, 0.082)), (0.022, 0.006, 0.026), 'ink', 'pincer_r')         # camera
    m.blob(flash_pos(), (0.019, 0.012, 0.019), 'flash', 'flash', segs=8, rings=4)

    # six walking legs: thigh and shin blended at the knee, ink tips
    for side in 'lr':
        for i in range(3):
            hip, knee, tip = leg(side, i)
            a, b = f'leg_{side}{i + 1}_a', f'leg_{side}{i + 1}_b'
            m.tube([hip - (knee - hip).normalized() * 0.05, hip, knee.lerp(hip, 0.5), knee,
                    knee.lerp(tip, 0.35), knee.lerp(tip, 0.7), knee.lerp(tip, 0.92)],
                   [0.064, 0.064, 0.062, 0.057, 0.05, 0.038, 0.022], ['teal', 'teal', 'teal', 'teal', 'teal', 'ink'],
                   [{a: 1}, {a: 1}, {a: 1}, {a: 0.5, b: 0.5}, {b: 1}, {b: 1}, {b: 1}], tip=tip)
    return m


# ----------------------------------------------------------------------------- posing
class Rig:
    """Rest data of the armature, read back from Blender."""

    def __init__(self, arm):
        bs = arm.data.bones
        self.order = [b.name for b in bs]
        self.parent = {b.name: (b.parent.name if b.parent else None) for b in bs}
        self.head = {b.name: b.head_local.copy() for b in bs}
        self.tail = {b.name: b.tail_local.copy() for b in bs}
        self.B = {b.name: b.matrix_local.to_quaternion() for b in bs}

    def dir(self, n):
        return (self.tail[n] - self.head[n]).normalized()

    def length(self, n):
        return (self.tail[n] - self.head[n]).length


class Pose:
    """One frame, written in armature space: R = each bone's rotation from rest, T = extra translation of a bone's
    head, S = local scale. local() turns it into Blender pose-bone values."""

    def __init__(self, rig):
        self.rig, self.R, self.T, self.S = rig, {}, {}, {}

    def rot(self, n):
        if n is None:
            return Quaternion()
        return self.R[n] if n in self.R else self.rot(self.rig.parent[n])

    def head(self, n):
        p = self.rig.parent[n]
        base = self.point(p, self.rig.head[n]) if p else self.rig.head[n].copy()
        return base + self.T.get(n, Vector())

    def point(self, n, rest):
        """Where a rest-pose point carried by bone n is now."""
        return self.head(n) + self.rot(n) @ (rest - self.rig.head[n])

    def turn(self, n, q):
        """Rotate bone n by q (armature axes) relative to its parent."""
        self.R[n] = self.rot(self.rig.parent[n]) @ q

    def aim(self, n, direction):
        self.R[n] = self.rig.dir(n).rotation_difference(direction.normalized())

    def ik(self, upper, lower, target):
        """Two-bone IK. The joint bends the way it does at rest (pole from the rest pose, carried by the parent)."""
        r = self.rig
        root, l1, l2 = self.head(upper), r.length(upper), r.length(lower)
        rest_u = (r.tail[lower] - r.head[upper]).normalized()
        pole = (r.tail[upper] - r.head[upper]) - rest_u * rest_u.dot(r.tail[upper] - r.head[upper])
        pole = self.rot(r.parent[upper]) @ pole
        d = target - root
        dist = min(max(d.length, abs(l1 - l2) + 1e-4), (l1 + l2) * 0.999)
        u = d.normalized()
        a = math.acos(max(-1.0, min(1.0, (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist))))
        v = (pole - u * pole.dot(u)).normalized()
        joint = root + (u * math.cos(a) + v * math.sin(a)) * l1
        self.aim(upper, joint - root)
        self.aim(lower, root + u * dist - joint)

    def local(self):
        out = {}
        for n in self.rig.order:
            B, Rp = self.rig.B[n], self.rot(self.rig.parent[n])
            q = B.inverted() @ Rp.inverted() @ self.rot(n) @ B
            loc = B.inverted() @ (Rp.inverted() @ self.T.get(n, Vector()))
            out[n] = (q.normalized(), loc, self.S.get(n, (1.0, 1.0, 1.0)))
        return out


def keys(f, pts):
    """Piecewise eased curve through (frame, value) points."""
    if f <= pts[0][0]:
        return pts[0][1]
    for (f0, v0), (f1, v1) in zip(pts, pts[1:]):
        if f <= f1:
            return v0 + (v1 - v0) * ease((f - f0) / (f1 - f0))
    return pts[-1][1]


def rad(d):
    return math.radians(d)


def plant_legs(p, lift=lambda side, i: Vector()):
    """Feet on their rest spots (plus an offset), wherever the body is."""
    for side in 'lr':
        for i in range(3):
            p.ik(f'leg_{side}{i + 1}_a', f'leg_{side}{i + 1}_b', leg(side, i)[2] + p.T.get('root', Vector()) + lift(side, i))


def steady_phone(p, offset=Vector()):
    """The running joke: the phone claw is a gimbal. Wrist fixed in the world, pincer upright."""
    p.ik('arm_r', 'fore_r', claw(-1)[2] + p.T.get('root', Vector()) + offset)
    p.R['pincer_r'] = Quaternion()


def tripod(side, i):
    """Legs move in two alternating sets of three: l1 r2 l3, then r1 l2 r3."""
    return 0 if (i % 2 == 0) == (side == 'l') else 1


def walk(p, f):
    """Sideways to the viewer's right (+X), in place. Feet land on frames 0 and 13 (the beats); the web app moves
    the crab at glow_walk_speed and plays this backwards to go left."""
    t = f / WALK_FRAMES
    p.T['body'] = Vector((0, 0, -0.018 + 0.014 * math.cos(2 * math.pi * (2 * t - 0.5))))   # low on each landing
    p.turn('body', Quaternion(Y, rad(2.5) * math.sin(2 * math.pi * t)))

    def foot(side, i):
        u = (t + 0.5 * tripod(side, i)) % 1
        if u < 0.5:                                          # on the ground: slides back as the body moves on
            return Vector((STRIDE / 2 - STRIDE * u / 0.5, 0, 0))
        s = (u - 0.5) / 0.5                                  # in the air: swings forward
        return Vector((-STRIDE / 2 + STRIDE * ease(s), 0, LIFT * math.sin(math.pi * s)))

    plant_legs(p, foot)
    for side, s in (('l', 1), ('r', -1)):                    # eye stalks lag the bob and sway
        p.turn(f'stalk_{side}', Quaternion(X, rad(5) * math.sin(2 * math.pi * 2 * t - 1.0))
               @ Quaternion(Y, -rad(6) * math.sin(2 * math.pi * t - 0.7)))
    p.turn('arm_l', Quaternion(Y, rad(4) * math.sin(2 * math.pi * t - 0.5)))
    steady_phone(p)


def idle(p, f):
    """Breathing, a blink, a look right and left, a glance at the phone screen."""
    breath = math.sin(2 * math.pi * f / IDLE_FRAMES)
    p.T['body'] = Vector((0, 0, -0.006 + 0.009 * breath))
    plant_legs(p)
    look = keys(f, [(0, 0), (26, 0), (32, 1), (42, 1), (48, -1), (56, -1), (61, 0), (90, 0)])
    glance = keys(f, [(0, 0), (62, 0), (68, 1), (80, 1), (87, 0), (90, 0)])
    for side, s in (('l', 1), ('r', -1)):
        p.turn(f'stalk_{side}', Quaternion(Y, rad(10) * look - rad(16) * glance) @ Quaternion(X, rad(9) * glance)
               @ Quaternion(Z, rad(14) * look - rad(12) * glance))
        blink = keys(f, [(0, 1), (10, 1), (12, 0.1), (15, 1), (90, 1)])
        p.S[f'eye_{side}'] = (1.0, blink, 1.0)
    p.turn('arm_l', Quaternion(Y, rad(3) * breath))
    p.turn('finger_l', Quaternion(Y, -rad(10) * keys(f, [(0, 0), (40, 0), (46, 1), (52, 0), (90, 0)])))
    steady_phone(p)


def celebrate(p, f):
    """Crouch, hop with both claws up (phone held high, flash flaring), two clicks at the top, squash, shimmy."""
    s = (f - 10) / 18
    hop = 4 * 0.32 * s * (1 - s) if 10 < f < 28 else 0.0
    p.T['root'] = Vector((0, 0, hop))
    shimmy = keys(f, [(0, 0), (36, 0), (38, 1), (48, 1), (52, 0), (54, 0)]) * math.sin(2 * math.pi * (f - 36) / 7)
    p.T['body'] = Vector((0.02 * shimmy, 0, keys(f, [(0, -0.006), (7, -0.09), (10, 0.01), (26, 0.01), (31, -0.08),
                                                     (36, -0.01), (54, -0.006)])))
    p.turn('body', Quaternion(Y, rad(6) * shimmy))
    tuck = keys(f, [(0, 0), (10, 0), (14, 1), (24, 1), (28, 0), (54, 0)])
    plant_legs(p, lambda side, i: Vector(((-0.05 if side == 'l' else 0.05) * tuck, 0, 0.10 * tuck)))
    up = keys(f, [(0, 0), (6, -0.05), (10, 0.02), (14, 1), (30, 1), (38, 0.25), (46, 0), (54, 0)])
    p.ik('arm_l', 'fore_l', claw(1)[2] + p.T['root'] + Vector((0.05, 0, 0.2)) * up)
    p.turn('pincer_l', Quaternion(Y, -rad(18) * up))
    steady_phone(p, Vector((-0.04, 0, 0.18)) * up)
    clicks = keys(f, [(0, 0), (15, 0), (17, 1), (19, 0), (21, 1), (23, 0), (54, 0)])
    p.turn('finger_l', Quaternion(Y, -rad(28) * clicks))
    flare = keys(f, [(0, 0), (10, 0), (14, 1), (26, 1), (34, 0), (54, 0)])
    p.S['flash'] = (1 + 0.8 * flare,) * 3
    lean = keys(f, [(0, 0), (8, 6), (12, -10), (18, 4), (28, 0), (31, 10), (36, -4), (42, 0), (54, 0)])
    squint = keys(f, [(0, 1), (4, 0.7), (9, 0.7), (12, 1.1), (26, 1.1), (30, 0.8), (36, 1), (54, 1)])
    for side, s in (('l', 1), ('r', -1)):
        p.turn(f'stalk_{side}', Quaternion(X, rad(lean)) @ Quaternion(Y, -rad(8) * shimmy))
        p.S[f'eye_{side}'] = (1.0, squint, 1.0)


ACTIONS = [('Walk', WALK_FRAMES, walk, True), ('Idle', IDLE_FRAMES, idle, True), ('Celebrate', CELEBRATE_FRAMES, celebrate, False)]


def apply_pose(arm, rig, fn, f):
    p = Pose(rig)
    fn(p, f)
    for n, (q, loc, scale) in p.local().items():
        pb = arm.pose.bones[n]
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion, pb.location, pb.scale = q, loc, scale


def bake_actions(arm, rig):
    arm.animation_data_create()
    for name, frames, fn, cyclic in ACTIONS:
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        arm.animation_data.action = act
        last = {}
        for f in range(frames + 1):
            apply_pose(arm, rig, fn, f)
            for n in rig.order:
                pb = arm.pose.bones[n]
                q = pb.rotation_quaternion.copy()
                if n in last and q.dot(last[n]) < 0:          # keep quaternions on one side, so nothing flips
                    q.negate()
                    pb.rotation_quaternion = q
                last[n] = q
                for path in ('rotation_quaternion', 'location', 'scale'):
                    pb.keyframe_insert(path, frame=f, group=n)
        act.use_frame_range = True
        act.frame_start, act.frame_end = 0, frames
        act.use_cyclic = cyclic
    arm.animation_data.action = None


# ----------------------------------------------------------------------------- scene, export, stills
def make_material(name, hex_, emissive):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
    rgba = (*srgb(hex_), 1.0)
    bsdf.inputs['Base Color'].default_value = rgba
    bsdf.inputs['Roughness'].default_value = 0.7
    bsdf.inputs['Metallic'].default_value = 0.0
    if emissive:
        bsdf.inputs['Emission Color'].default_value = rgba
        bsdf.inputs['Emission Strength'].default_value = 1.0
    mat.diffuse_color = rgba
    mat.use_backface_culling = True
    return mat


def build_scene():
    scene = bpy.context.scene
    scene.render.fps = FPS
    scene.frame_start, scene.frame_end = 0, CELEBRATE_FRAMES

    arm_data = bpy.data.armatures.new('GlowCrabRig')
    arm = bpy.data.objects.new('GlowCrab', arm_data)
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    for name, head, tail, parent in bones():
        eb = arm_data.edit_bones.new(name)
        eb.head, eb.tail, eb.roll = head, tail, 0.0
        if parent:
            eb.parent = arm_data.edit_bones[parent]
    bpy.ops.object.mode_set(mode='OBJECT')

    m = build_mesh()
    me = bpy.data.meshes.new('GlowCrabMesh')
    m.bm.to_mesh(me)
    m.bm.free()
    obj = bpy.data.objects.new('GlowCrabBody', me)
    scene.collection.objects.link(obj)
    for name, _, _, _ in bones():
        obj.vertex_groups.new(name=name)
    for name, hex_, emissive in MATERIALS:
        me.materials.append(make_material(name, hex_, emissive))
    obj.parent = arm
    obj.modifiers.new('Armature', 'ARMATURE').object = arm

    rig = Rig(arm)
    bake_actions(arm, rig)
    height = max(v.co.z for v in me.vertices)
    # read by the web app: move at walk_speed (units/s at 1x) so the feet never slide
    arm['glow_walk_speed'] = STRIDE / (0.5 * WALK_FRAMES / FPS)
    arm['glow_walk_cycle_s'] = WALK_FRAMES / FPS
    arm['glow_stride'] = STRIDE
    arm['glow_height'] = height
    arm['glow_feet'] = json.dumps({f'{side}{i + 1}': [round(leg(side, i)[2].x, 4), round(-leg(side, i)[2].y, 4), tripod(side, i)]
                                   for side in 'lr' for i in range(3)})
    return scene, arm, obj, rig


def export_glb(path):
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format='GLB', export_yup=True, export_apply=False,
        export_animations=True, export_animation_mode='ACTIONS', export_force_sampling=True, export_frame_step=1,
        export_optimize_animation_size=True, export_anim_single_armature=True, export_reset_pose_bones=True,
        export_rest_position_armature=True, export_skins=True, export_def_bones=False, export_leaf_bone=False,
        export_extras=True, export_materials='EXPORT', export_vertex_color='NONE', export_all_vertex_colors=False,
        export_active_vertex_color_when_no_material=False, export_normals=True,
        export_image_format='NONE')


def setup_render(scene):
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.use_denoising = True
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'Standard'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    world = bpy.data.worlds.new('Night')
    if world.node_tree is None:
        world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
    bg.inputs['Color'].default_value = (0.32, 0.33, 0.42, 1)
    bg.inputs['Strength'].default_value = 1.0
    scene.world = world

    def sun(name, towards, energy, color):
        light = bpy.data.objects.new(name, bpy.data.lights.new(name, 'SUN'))
        light.data.energy, light.data.color, light.data.angle = energy, color, 0.2
        light.rotation_euler = Vector(towards).to_track_quat('-Z', 'Y').to_euler()
        scene.collection.objects.link(light)

    sun('key', (0.35, 0.55, -1.3), 3.2, (1.0, 0.97, 0.92))     # from above, a little left and in front
    sun('rim', (-0.3, -1.0, -0.6), 2.0, (0.55, 0.95, 1.0))     # cyan rim from behind
    cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))
    cam.data.type = 'ORTHO'
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam


def render_still(scene, cam, obj, path, size, samples, extra=()):
    """Front view from a little above, fitted to the posed crab."""
    bpy.context.view_layer.update()
    target, view = Vector((0, 0, 0.5)), Vector((0, -1.0, 0.22)).normalized()
    cam.location = target + view * 8
    cam.rotation_euler = (-view).to_track_quat('-Z', 'Y').to_euler()
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    inv = cam.matrix_world.inverted()
    pts = [inv @ (ev.matrix_world @ v.co) for v in me.vertices] + [inv @ Vector(e) for e in extra]
    ev.to_mesh_clear()
    x0, x1 = min(p.x for p in pts), max(p.x for p in pts)
    y0, y1 = min(p.y for p in pts), max(p.y for p in pts)
    cam.data.ortho_scale = max(x1 - x0, y1 - y0) * 1.12
    cam.data.shift_x = (x0 + x1) / 2 / cam.data.ortho_scale
    cam.data.shift_y = (y0 + y1) / 2 / cam.data.ortho_scale
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.cycles.samples = samples
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print(f'[crab] wrote {path}')


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    ap = argparse.ArgumentParser(prog='build_crab.py')
    ap.add_argument('--out', default=str(REPO / 'web' / 'public' / 'mascot'))
    ap.add_argument('--stills', help='also render 1024 px stills (idle, walk, mid-celebrate) into this folder')
    ap.add_argument('--blend', help='also save the .blend here, for looking around in Blender')
    ap.add_argument('--no-png', action='store_true')
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene, arm, obj, rig = build_scene()
    glb = out / f'{NAME}.glb'
    export_glb(glb)
    print(f'[crab] wrote {glb}')

    if not args.no_png or args.stills:
        cam = setup_render(scene)
        apply_pose(arm, rig, idle, 0)
        if not args.no_png:
            render_still(scene, cam, obj, out / f'{NAME}.png', 256, 96)
        if args.stills:
            d = Path(args.stills)
            d.mkdir(parents=True, exist_ok=True)
            render_still(scene, cam, obj, d / f'{NAME}-front-idle.png', 1024, 96)
            apply_pose(arm, rig, walk, 6)
            render_still(scene, cam, obj, d / f'{NAME}-walk.png', 1024, 96)
            apply_pose(arm, rig, celebrate, 19)
            render_still(scene, cam, obj, d / f'{NAME}-celebrate.png', 1024, 96, extra=[(-0.6, 0, 0), (0.6, 0, 0)])
            apply_pose(arm, rig, idle, 0)
    if args.blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.blend).resolve()), compress=True)

    sys.path.insert(0, str(HERE))
    import inspect_glb
    report = inspect_glb.inspect(glb)
    print('[crab] ' + json.dumps(report, indent=1))
    if report['problems']:
        sys.exit(1)


if __name__ == '__main__':
    main()
