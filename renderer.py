"""
Moteur de rendu de l'éditeur de skins Minecraft.

Convertit une configuration JSON (grilles de couleurs par couche) en image
PNG 64×64 au patron UV Minecraft. Ce module ne dépend pas de Tkinter : il peut
être utilisé en ligne de commande ou importé par d'autres outils.

Usage en ligne de commande :
    python renderer.py skin.json skin.png
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PIL import Image

SKIN_SIZE = 64
LAYERS = ("base", "overlay")
COLOR_RE = re.compile(r"^#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")

# Modèles disponibles. Pour ajouter un modèle, ajoutez une entrée ici
# (ex. un futur modèle avec des paramètres supplémentaires).
MODELS = {
    "classic": {"label": "Classic (bras de 4 px)", "arm_width": 4},
    "slim": {"label": "Slim (bras de 3 px)", "arm_width": 3},
}

# Parties du corps.
#   size  : (largeur, hauteur, profondeur) en pixels
#   arm   : True si la largeur dépend du modèle (bras Classic / Slim)
#   base  : origine UV (u, v) de la couche de base
#   overlay : origine UV (u, v) de la couche extérieure
PARTS = {
    "head":      {"label": "Tête",          "size": (8, 8, 8),  "arm": False, "base": (0, 0),   "overlay": (32, 0)},
    "torso":     {"label": "Torse",         "size": (8, 12, 4), "arm": False, "base": (16, 16), "overlay": (16, 32)},
    "right_arm": {"label": "Bras droit",    "size": (4, 12, 4), "arm": True,  "base": (40, 16), "overlay": (40, 32)},
    "left_arm":  {"label": "Bras gauche",   "size": (4, 12, 4), "arm": True,  "base": (32, 48), "overlay": (48, 48)},
    "right_leg": {"label": "Jambe droite",  "size": (4, 12, 4), "arm": False, "base": (0, 16),  "overlay": (0, 32)},
    "left_leg":  {"label": "Jambe gauche",  "size": (4, 12, 4), "arm": False, "base": (16, 48), "overlay": (0, 48)},
}

# Réduction de luminosité appliquée à chaque face (multipliée par l'intensité).
# Le dessus reste lumineux, le dessous est le plus sombre.
SHADE_FACTORS = {"top": 0.0, "front": 0.10, "right": 0.20, "left": 0.20, "back": 0.25, "bottom": 0.40}


# ---------------------------------------------------------------------------
# Géométrie UV
# ---------------------------------------------------------------------------

def box_faces(u: int, v: int, w: int, h: int, d: int) -> dict[str, tuple[int, int, int, int]]:
    """
    Calcule les six faces d'une boîte dépliée dans le patron UV.

    Retourne, pour chaque face, un rectangle (x, y, largeur, hauteur).
    Disposition standard Minecraft :

                 [ top ][bottom]
        [right][front ][left  ][back]
    """
    return {
        "top":    (u + d,         v,         w, d),
        "bottom": (u + d + w,     v,         w, d),
        "right":  (u,             v + d,     d, h),
        "front":  (u + d,         v + d,     w, h),
        "left":   (u + d + w,     v + d,     d, h),
        "back":   (u + 2 * d + w, v + d,     w, h),
    }


def part_size(part: str, model: str) -> tuple[int, int, int]:
    """Dimensions (w, h, d) d'une partie selon le modèle choisi."""
    spec = PARTS[part]
    w, h, d = spec["size"]
    if spec["arm"]:
        w = MODELS[model]["arm_width"]
    return w, h, d


def part_faces(part: str, layer: str, model: str = "classic") -> dict[str, tuple[int, int, int, int]]:
    """Rectangles UV des faces d'une partie pour une couche donnée."""
    w, h, d = part_size(part, model)
    u, v = PARTS[part][layer]
    return box_faces(u, v, w, h, d)


def build_uv_map(model: str = "classic") -> list[list[tuple[str, str, str] | None]]:
    """
    Grille 64×64 indiquant, pour chaque pixel, (partie, face, couche).
    Les pixels hors de toute zone utile valent None.
    """
    grid: list[list[tuple[str, str, str] | None]] = [[None] * SKIN_SIZE for _ in range(SKIN_SIZE)]
    for part in PARTS:
        for layer in LAYERS:
            for face, (x, y, w, h) in part_faces(part, layer, model).items():
                for yy in range(y, y + h):
                    for xx in range(x, x + w):
                        grid[yy][xx] = (part, face, layer)
    return grid


# ---------------------------------------------------------------------------
# Couleurs
# ---------------------------------------------------------------------------

def parse_color(value) -> tuple[int, int, int, int] | None:
    """Convertit '#RRGGBB' ou '#RRGGBBAA' en tuple RGBA. None reste None (transparent)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Couleur invalide (chaîne attendue) : {value!r}")
    match = COLOR_RE.match(value.strip())
    if not match:
        raise ValueError(f"Couleur invalide : {value!r}")
    rgb, alpha = match.group(1), match.group(2) or "ff"
    return (int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16), int(alpha, 16))


def format_color(rgba: tuple[int, int, int, int]) -> str:
    """Tuple RGBA → '#RRGGBBAA'."""
    r, g, b, a = rgba
    return f"#{r:02X}{g:02X}{b:02X}{a:02X}"


def _as_rgba(value) -> tuple[int, int, int, int] | None:
    """
    Normalise une couleur reçue : tuple RGBA, chaîne '#RRGGBB[AA]' ou None.
    Garantit que les couches ne contiennent que des tuples ou None.
    """
    if value is None or isinstance(value, tuple):
        return value
    return parse_color(value)


def _shade(rgba: tuple[int, int, int, int], amount: float) -> tuple[int, int, int, int]:
    """Assombrit une couleur de la fraction `amount` (0 = aucun changement)."""
    k = 1 - amount
    r, g, b, a = rgba
    return (round(r * k), round(g * k), round(b * k), a)


# ---------------------------------------------------------------------------
# Modèle de skin
# ---------------------------------------------------------------------------

class Skin:
    """
    Skin Minecraft 64×64 composé de deux couches de pixels :
      - "base"    : couche interne (peau de base)
      - "overlay" : couche externe (second calque, vêtements)
    Chaque couche est une grille 64×64 de tuples RGBA ou de None (transparent).
    """

    def __init__(self, model: str = "classic", shading: dict | None = None):
        if model not in MODELS:
            raise ValueError(f"Modèle inconnu : {model!r}")
        shading = shading or {}
        self.model = model
        self.shading = {
            "enabled": bool(shading.get("enabled", False)),
            "intensity": min(1.0, max(0.0, float(shading.get("intensity", 0.3)))),
        }
        self.layers: dict[str, list[list]] = {
            layer: [[None] * SKIN_SIZE for _ in range(SKIN_SIZE)] for layer in LAYERS
        }
        self.uv_map = build_uv_map(model)

    # -- Accès aux pixels ---------------------------------------------------

    @staticmethod
    def _in_bounds(x: int, y: int) -> bool:
        return 0 <= x < SKIN_SIZE and 0 <= y < SKIN_SIZE

    def set_pixel(self, layer: str, x: int, y: int, color) -> None:
        if self._in_bounds(x, y):
            self.layers[layer][y][x] = _as_rgba(color)

    def get_pixel(self, layer: str, x: int, y: int):
        return self.layers[layer][y][x] if self._in_bounds(x, y) else None

    def part_at(self, x: int, y: int):
        """(partie, face, couche) situés sous le pixel, ou None."""
        return self.uv_map[y][x] if self._in_bounds(x, y) else None

    def region(self, part: str, layer: str) -> list[tuple[int, int]]:
        """Liste des coordonnées (x, y) de toutes les faces d'une partie pour une couche."""
        coords = []
        for x, y, w, h in part_faces(part, layer, self.model).values():
            coords.extend((xx, yy) for yy in range(y, y + h) for xx in range(x, x + w))
        return coords

    def fill_part(self, part: str, layer: str, color) -> None:
        """Remplit toutes les faces d'une partie. color=None vide la partie."""
        rgba = _as_rgba(color)
        for x, y in self.region(part, layer):
            self.layers[layer][y][x] = rgba

    def set_model(self, model: str) -> None:
        """Change de modèle (Classic ↔ Slim). Les pixels hors zone utile sont effacés."""
        if model not in MODELS:
            raise ValueError(f"Modèle inconnu : {model!r}")
        self.model = model
        self.uv_map = build_uv_map(model)
        for layer in LAYERS:
            for y in range(SKIN_SIZE):
                for x in range(SKIN_SIZE):
                    if self.uv_map[y][x] is None:
                        self.layers[layer][y][x] = None

    # -- Rendu --------------------------------------------------------------

    def _layer_image(self, layer: str, shaded: bool) -> Image.Image:
        img = Image.new("RGBA", (SKIN_SIZE, SKIN_SIZE), (0, 0, 0, 0))
        px = img.load()
        strength = self.shading["intensity"] if shaded and self.shading["enabled"] else 0.0
        for y in range(SKIN_SIZE):
            for x in range(SKIN_SIZE):
                color = self.layers[layer][y][x]
                if color is None:
                    continue
                if strength:
                    info = self.uv_map[y][x]
                    if info:
                        color = _shade(color, SHADE_FACTORS[info[1]] * strength)
                px[x, y] = color
        return img

    def render(self, shaded: bool = True) -> Image.Image:
        """
        Compose les couches en une image RGBA 64×64.
        shaded=False renvoie les couleurs brutes (utile à l'édition).
        """
        base = self._layer_image("base", shaded)
        overlay = self._layer_image("overlay", shaded)
        return Image.alpha_composite(base, overlay)

    def save_png(self, path: str | Path) -> None:
        self.render(shaded=True).save(path, "PNG")

    @classmethod
    def from_png(cls, path: str | Path, model: str = "classic") -> "Skin":
        """Importe un PNG 64×64 (format moderne) dans les couches du skin."""
        img = Image.open(path).convert("RGBA")
        if img.size != (SKIN_SIZE, SKIN_SIZE):
            raise ValueError("Le PNG doit faire 64×64 pixels (les anciens skins 64×32 ne sont pas gérés).")
        skin = cls(model)
        for y in range(SKIN_SIZE):
            for x in range(SKIN_SIZE):
                info = skin.uv_map[y][x]
                if info is None:
                    continue
                r, g, b, a = img.getpixel((x, y))
                if a > 0:
                    skin.layers[info[2]][y][x] = (r, g, b, a)
        return skin

    # -- Sérialisation JSON -------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "format": "minecraft-skin-editor",
            "version": 1,
            "model": self.model,
            "size": [SKIN_SIZE, SKIN_SIZE],
            "shading": dict(self.shading),
            "layers": {
                layer: [[format_color(c) if c else None for c in row] for row in self.layers[layer]]
                for layer in LAYERS
            },
        }

    def to_json_text(self) -> str:
        """JSON lisible : une ligne par rangée de pixels."""
        data = self.to_dict()
        head = json.dumps({k: v for k, v in data.items() if k != "layers"}, indent=2)[:-1].rstrip()
        blocks = []
        for name, grid in data["layers"].items():
            rows = ",\n".join("      " + json.dumps(row) for row in grid)
            blocks.append(f'    "{name}": [\n{rows}\n    ]')
        return head + ',\n  "layers": {\n' + ",\n".join(blocks) + "\n  }\n}\n"

    @classmethod
    def from_dict(cls, data: dict) -> "Skin":
        if not isinstance(data, dict):
            raise ValueError("Le JSON doit contenir un objet.")
        if data.get("size", [SKIN_SIZE, SKIN_SIZE]) != [SKIN_SIZE, SKIN_SIZE]:
            raise ValueError("Seules les dimensions 64×64 sont prises en charge.")
        skin = cls(data.get("model", "classic"), data.get("shading"))
        layers = data.get("layers", {})
        for layer in LAYERS:
            grid = layers.get(layer)
            if grid is None:  # couche absente = couche vide
                continue
            if len(grid) != SKIN_SIZE or any(len(row) != SKIN_SIZE for row in grid):
                raise ValueError(f"Couche '{layer}' : dimensions 64×64 attendues.")
            skin.layers[layer] = [[parse_color(c) for c in row] for row in grid]
        return skin

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_json_text(), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Skin":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


# ---------------------------------------------------------------------------
# Skin de départ « Steve-like »
# ---------------------------------------------------------------------------

def make_steve_skin(model: str = "classic") -> "Skin":
    """
    Skin de départ de style Steve (couleurs et répartition approximatives,
    dessinées à partir de zones de couleur, sans copier le skin officiel).

    Palette :
      peau      #C68B6A   cheveux  #3E2A1E   yeux      #3A6EA5
      chemise   #2BB5C9   pantalon #2C3E8C   chaussures #4A4A4A
    """
    skin = Skin(model)
    skin.shading = {"enabled": True, "intensity": 1.0}

    # Couleurs converties en tuples RGBA : seules ces valeurs entrent dans les couches.
    SKIN = parse_color("#C68B6AFF")
    HAIR = parse_color("#3E2A1EFF")
    EYE = parse_color("#3A6EA5FF")
    SHIRT = parse_color("#2BB5C9FF")
    PANTS = parse_color("#2C3E8CFF")
    SHOE = parse_color("#4A4A4AFF")

    # Tête : peau partout, cheveux sur le dessus et l'arrière.
    skin.fill_part("head", "base", SKIN)
    faces = part_faces("head", "base", model)
    for face in ("top", "back"):
        x, y, w, h = faces[face]
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                skin.set_pixel("base", xx, yy, HAIR)
    # Yeux sur la face avant (rangée 4 de la face « front »).
    fx, fy, _fw, _fh = faces["front"]
    for ex in (fx + 1, fx + 2, fx + 5, fx + 6):
        skin.set_pixel("base", ex, fy + 4, EYE)

    # Torse : chemise partout.
    skin.fill_part("torso", "base", SHIRT)

    # Bras : chemise (manche) partout, peau en bas (la main).
    for part in ("right_arm", "left_arm"):
        skin.fill_part(part, "base", SHIRT)
        x, y, w, h = part_faces(part, "base", model)["bottom"]
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                skin.set_pixel("base", xx, yy, SKIN)

    # Jambes : pantalon, chaussures en bas de la face avant.
    for part in ("right_leg", "left_leg"):
        skin.fill_part(part, "base", PANTS)
        fx, fy, fw, fh = part_faces(part, "base", model)["front"]
        for yy in range(fy + fh - 3, fy + fh):
            for xx in range(fx, fx + fw):
                skin.set_pixel("base", xx, yy, SHOE)

    return skin


# ---------------------------------------------------------------------------
# Ligne de commande
# ---------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("Usage : python renderer.py skin.json sortie.png")
        return 1
    skin = Skin.load(argv[1])
    skin.save_png(argv[2])
    print(f"Skin exporté : {argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
