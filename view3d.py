"""
Rendu 3D logiciel du skin Minecraft, sans OpenGL.

Principe :
  1. chaque partie du corps est une boîte en unités de modèle (1 unité = 1 pixel de texture) ;
  2. chaque face est orientée selon le patron officiel, puis posée (balancement des membres)
     et tournée (yaw / pitch de la caméra) ;
  3. les faces visibles sont projetées en perspective, puis dessinées du fond vers l'avant
     (algorithme du peintre) ;
  4. chaque face reçoit la texture par une homographie (Image.transform en mode PERSPECTIVE).

Le même calcul sert au picking : un point de l'écran est ramené sur la texture,
ce qui permet de peindre directement sur le modèle.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw

from renderer import LAYERS, PARTS, SKIN_SIZE, Skin, part_faces, part_size

CAMERA_DISTANCE = 120.0   # distance de la caméra, en unités de modèle
MODEL_CENTER_Y = 16.0     # le modèle est centré verticalement (pieds à 0, tête à 32)
OVERLAY_INFLATE = 0.25    # l'overlay est gonflé de 0,25 px par côté, comme en jeu

# Pour chaque face : normale, vecteur « droite » et vecteur « haut », vus depuis l'extérieur.
# Ces vecteurs garantissent que la texture n'est pas miroir et que les faces suivent
# le patron UV de Minecraft (« right » = côté droit du joueur, à -X).
FACE_AXES = {
    "front":  ((0, 0, 1),  (1, 0, 0),  (0, 1, 0)),
    "back":   ((0, 0, -1), (-1, 0, 0), (0, 1, 0)),
    "left":   ((1, 0, 0),  (0, 0, -1), (0, 1, 0)),
    "right":  ((-1, 0, 0), (0, 0, 1),  (0, 1, 0)),
    "top":    ((0, 1, 0),  (1, 0, 0),  (0, 0, -1)),
    "bottom": ((0, -1, 0), (1, 0, 0),  (0, 0, 1)),
}

# Éclairage directionnel de Minecraft, à pleine intensité.
FACE_LIGHT = {"top": 1.0, "bottom": 0.5, "front": 0.8, "back": 0.8, "left": 0.6, "right": 0.6}

# Sens de balancement pendant la pose : bras et jambes opposés.
SWING = {"right_arm": 1, "left_arm": -1, "right_leg": -1, "left_leg": 1}


@dataclass
class Face:
    """Une face visible, prête à être dessinée ou testée au clic."""
    part: str
    face: str
    layer: str
    rect: tuple[int, int, int, int]   # rectangle UV (x, y, w, h)
    pts: list[tuple[float, float]]    # sommets écran : TL, TR, BR, BL
    coeffs: list[float]               # homographie écran -> texture (picking)
    light: float                      # facteur de luminosité
    depth: float                      # profondeur moyenne (pour le tri)


# ---------------------------------------------------------------------------
# Géométrie
# ---------------------------------------------------------------------------

def _box(part: str, model: str):
    """Boîte (min, max) et pivot de pose d'une partie, en coordonnées modèle (pieds à y=0)."""
    arm = part_size(part, model)[0]
    boxes = {
        "head":      ((-4, 24, -4), (4, 32, 4), None),
        "torso":     ((-4, 12, -2), (4, 24, 2), None),
        "right_arm": ((-4 - arm, 12, -2), (-4, 24, 2), (-4, 24, 0)),
        "left_arm":  ((4, 12, -2), (4 + arm, 24, 2), (4, 24, 0)),
        "right_leg": ((-4, 0, -2), (0, 12, 2), (-2, 12, 0)),
        "left_leg":  ((0, 0, -2), (4, 12, 2), (2, 12, 0)),
    }
    return boxes[part]


def _rot_x(v, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    x, y, z = v
    return (x, y * c - z * s, y * s + z * c)


def _rot_y(v, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    x, y, z = v
    return (x * c + z * s, y, -x * s + z * c)


def _place(p, pivot, swing, yaw, pitch):
    """Pose (balancement autour du pivot), puis rotation caméra."""
    x, y, z = p
    if pivot is not None and swing:
        px, py, pz = pivot
        rx, ry, rz = _rot_x((x - px, y - py, z - pz), swing)
        x, y, z = rx + px, ry + py, rz + pz
    y -= MODEL_CENTER_Y
    return _rot_x(_rot_y((x, y, z), yaw), pitch)


def _place_vec(v, swing, yaw, pitch):
    """Même transformation pour une direction (sans translation)."""
    if swing:
        v = _rot_x(v, swing)
    return _rot_x(_rot_y(v, yaw), pitch)


def _face_corners(lo, hi, normal, right, up):
    """Quatre sommets d'une face, dans l'ordre TL, TR, BR, BL vus depuis l'extérieur."""
    axis = next(i for i in range(3) if normal[i])
    side = normal[axis]
    r_ax = next(i for i in range(3) if right[i])
    u_ax = next(i for i in range(3) if up[i])
    r_s, u_s = right[r_ax], up[u_ax]

    center = [(lo[i] + hi[i]) / 2 for i in range(3)]
    center[axis] = hi[axis] if side > 0 else lo[axis]
    hr = (hi[r_ax] - lo[r_ax]) / 2
    hu = (hi[u_ax] - lo[u_ax]) / 2

    corners = []
    for sr, su in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
        p = list(center)
        p[r_ax] += sr * hr * r_s
        p[u_ax] += su * hu * u_s
        corners.append(tuple(p))
    return corners


def _tex_corners(rect):
    x, y, w, h = rect
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def _area(pts):
    s = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        s += x0 * y1 - x1 * y0
    return abs(s) / 2


def _homography(src, dst):
    """
    Coefficients (a..h) d'une transformation PERSPECTIVE de Pillow qui envoie
    chaque point de src sur le point correspondant de dst.
    Pillow lit : entrée = ((a x + b y + c) / (g x + h y + 1), (d x + e y + f) / (g x + h y + 1)).
    """
    rows = []
    for (x, y), (X, Y) in zip(src, dst):
        rows.append([x, y, 1, 0, 0, 0, -x * X, -y * X, X])
        rows.append([0, 0, 0, x, y, 1, -x * Y, -y * Y, Y])
    n = 8
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(rows[r][col]))
        if abs(rows[piv][col]) < 1e-9:
            raise ZeroDivisionError("Face dégénérée")
        rows[col], rows[piv] = rows[piv], rows[col]
        pv = rows[col][col]
        rows[col] = [v / pv for v in rows[col]]
        for r in range(n):
            if r != col and rows[r][col]:
                f = rows[r][col]
                rows[r] = [a - f * b for a, b in zip(rows[r], rows[col])]
    return [rows[i][8] for i in range(n)]


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------

def _layer_texture(skin: Skin, layer: str) -> Image.Image:
    img = Image.new("RGBA", (SKIN_SIZE, SKIN_SIZE), (0, 0, 0, 0))
    img.putdata([c if c else (0, 0, 0, 0) for row in skin.layers[layer] for c in row])
    return img


def _draw_face(canvas: Image.Image, texture: Image.Image, f: Face) -> None:
    """Déforme une face de la texture sur l'écran et la compose sur le canvas."""
    W, H = canvas.size
    xs = [p[0] for p in f.pts]
    ys = [p[1] for p in f.pts]
    x0, y0 = max(0, math.floor(min(xs))), max(0, math.floor(min(ys)))
    x1, y1 = min(W, math.ceil(max(xs)) + 1), min(H, math.ceil(max(ys)) + 1)
    if x1 <= x0 or y1 <= y0:
        return
    w, h = x1 - x0, y1 - y0
    local = [(x - x0, y - y0) for x, y in f.pts]
    try:
        coeffs = _homography(local, _tex_corners(f.rect))
    except ZeroDivisionError:
        return

    warped = texture.transform((w, h), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.NEAREST)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).polygon(local, fill=255)

    r, g, b, a = warped.split()
    a = ImageChops.multiply(a, mask)
    if f.light < 1.0:
        lut = [int(i * f.light) for i in range(256)] * 3
        r, g, b = Image.merge("RGB", (r, g, b)).point(lut).split()
    warped = Image.merge("RGBA", (r, g, b, a))

    region = canvas.crop((x0, y0, x1, y1))
    canvas.paste(Image.alpha_composite(region, warped), (x0, y0))


def render_scene(
    skin: Skin,
    *,
    size: tuple[int, int],
    scale: float,
    yaw: float = 0.0,
    pitch: float = 0.0,
    pose: float = 0.0,
    layers: tuple[str, ...] = LAYERS,
    shading: bool = True,
    intensity: float = 1.0,
) -> tuple[Image.Image, list[Face]]:
    """
    Rend le skin en 3D. Retourne l'image RGBA et la liste des faces visibles,
    dans l'ordre de dessin (de la plus lointaine à la plus proche).
    """
    width, height = size
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    textures = {layer: _layer_texture(skin, layer) for layer in layers}
    faces: list[Face] = []

    for part in PARTS:
        swing = SWING.get(part, 0) * pose
        for layer in layers:
            lo, hi, pivot = _box(part, skin.model)
            grow = OVERLAY_INFLATE if layer == "overlay" else 0.0
            lo = tuple(v - grow for v in lo)
            hi = tuple(v + grow for v in hi)

            for face, rect in part_faces(part, layer, skin.model).items():
                normal, right, up = FACE_AXES[face]
                corners = [_place(p, pivot, swing, yaw, pitch)
                           for p in _face_corners(lo, hi, normal, right, up)]
                normal_v = _place_vec(normal, swing, yaw, pitch)
                center = [sum(c[i] for c in corners) / 4 for i in range(3)]

                # Face-cull : on ne garde que les faces tournées vers la caméra.
                to_cam = (-center[0], -center[1], CAMERA_DISTANCE - center[2])
                if sum(n * t for n, t in zip(normal_v, to_cam)) <= 0:
                    continue

                pts = []
                for x, y, z in corners:
                    k = CAMERA_DISTANCE / (CAMERA_DISTANCE - z)
                    pts.append((width / 2 + x * k * scale, height / 2 - y * k * scale))
                if _area(pts) < 0.5:
                    continue
                try:
                    coeffs = _homography(pts, _tex_corners(rect))
                except ZeroDivisionError:
                    continue

                light = 1 - intensity * (1 - FACE_LIGHT[face]) if shading else 1.0
                faces.append(Face(part, face, layer, rect, pts, coeffs, light, center[2]))

    faces.sort(key=lambda f: f.depth)
    for f in faces:
        _draw_face(canvas, textures[f.layer], f)
    return canvas, faces


# ---------------------------------------------------------------------------
# Picking
# ---------------------------------------------------------------------------

def _in_quad(p, pts) -> bool:
    """Test point-dans-quadrilatère convexe (tous les produits vectoriels de même signe)."""
    sign = None
    for i in range(4):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % 4]
        cross = (bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)
        if abs(cross) < 1e-9:
            continue
        s = cross > 0
        if sign is None:
            sign = s
        elif sign != s:
            return False
    return sign is not None


def pick(faces: list[Face], x: float, y: float, layer: str):
    """
    Retourne (face, tx, ty) : la face la plus proche de la caméra, couche donnée,
    sous le point écran (x, y), et le texel correspondant. None si rien.
    """
    for f in reversed(faces):          # la dernière dessinée est la plus proche
        if f.layer != layer or not _in_quad((x, y), f.pts):
            continue
        a, b, c, d, e, g_, gg, hh = f.coeffs
        den = gg * x + hh * y + 1
        if abs(den) < 1e-12:
            continue
        u = (a * x + b * y + c) / den
        v = (d * x + e * y + g_) / den
        rx, ry, rw, rh = f.rect
        tx = min(max(math.floor(u), rx), rx + rw - 1)
        ty = min(max(math.floor(v), ry), ry + rh - 1)
        return f, tx, ty
    return None
