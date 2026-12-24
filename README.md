# Éditeur de skins Minecraft

Éditeur graphique de skins Minecraft 64×64 (Tkinter + Pillow), piloté par une configuration JSON.

## Installation

Prérequis : Python 3.10 ou plus récent.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
```

Tkinter est fourni avec Python sous Windows et macOS. Sous Linux, installez-le séparément :

```bash
sudo apt install python3-tk      # Debian / Ubuntu
```

## Utilisation

### Interface graphique

```bash
python editor.py
```

- **Outils** : pinceau, gomme, pipette, remplissage de la partie sous le curseur. Taille du pinceau de 1 à 4 px.
- **Couche active** : *Base* ou *Overlay*. Seuls les pixels de la couche active sont modifiés.
- **Parties du corps** : tête, torse, bras et jambes. « Remplir » ou « Vider » agit sur toutes les faces de la partie dans la couche active.
- **Couleur** : palette, sélecteur de couleur, et transparence (alpha, 0 = transparent).
- **Ombres** : activation et intensité (0 à 100 %). Les ombres sont appliquées au rendu et à l'export, pas aux pixels stockés.
- **Modèle** : Classic (bras 4 px) ou Slim (bras 3 px).
- **Onglet JSON** : visualiser et modifier la configuration, puis « Appliquer ».

Raccourcis : `Ctrl+Z` annuler, `Ctrl+S` enregistrer.

### Ligne de commande

```bash
python renderer.py skin.json skin.png
```

## Format JSON

```json
{
  "format": "minecraft-skin-editor",
  "version": 1,
  "model": "classic",
  "size": [64, 64],
  "shading": { "enabled": true, "intensity": 0.3 },
  "layers": {
    "base":    [ ["#C68642FF", null, ...], ... ],
    "overlay": [ ["#00000000", null, ...], ... ]
  }
}
```

- `layers.base` et `layers.overlay` : 64 lignes de 64 valeurs chacune.
- Une valeur est `null` (transparent) ou `"#RRGGBB"` / `"#RRGGBBAA"`.
- Une couche absente est considérée comme vide.

## Patron UV 64×64

Chaque partie possède une origine `(u, v)` pour la couche de base et pour l'overlay. Chaque boîte fournit six faces (top, bottom, right, front, left, back).

| Partie        | Base (u, v) | Overlay (u, v) | Taille (Classic)  | Taille (Slim)   |
|---------------|-------------|----------------|-------------------|-----------------|
| Tête          | (0, 0)      | (32, 0)        | 8 × 8 × 8         | identique       |
| Torse         | (16, 16)    | (16, 32)       | 8 × 12 × 4        | identique       |
| Bras droit    | (40, 16)    | (40, 32)       | 4 × 12 × 4        | 3 × 12 × 4      |
| Bras gauche   | (32, 48)    | (48, 48)       | 4 × 12 × 4        | 3 × 12 × 4      |
| Jambe droite  | (0, 16)     | (0, 32)        | 4 × 12 × 4        | identique       |
| Jambe gauche  | (16, 48)    | (0, 48)        | 4 × 12 × 4        | identique       |

Disposition des faces pour une boîte d'origine `(u, v)`, largeur `w`, hauteur `h`, profondeur `d` :

- top : `(u+d, v)`, taille `w×d`
- bottom : `(u+d+w, v)`, taille `w×d`
- right : `(u, v+d)`, taille `d×h`
- front : `(u+d, v+d)`, taille `w×h`
- left : `(u+d+w, v+d)`, taille `d×h`
- back : `(u+2d+w, v+d)`, taille `w×h`

## Limitations et extensions

- Seuls les skins 64×64 sont pris en charge. Les anciens skins 64×32 ne le sont pas.
- Le passage Classic ↔ Slim conserve les pixels. Les colonnes de bras qui n'existent plus dans le nouveau modèle sont effacées.
- Pour ajouter un modèle, ajoutez une entrée dans `MODELS` (dans `renderer.py`) avec ses paramètres (par exemple une largeur de bras différente). Pour une nouvelle partie du corps, ajoutez une entrée dans `PARTS`.
- Les ombres sont calculées par face à partir de `SHADE_FACTORS`. Modifiez ce dictionnaire pour changer leur style.
