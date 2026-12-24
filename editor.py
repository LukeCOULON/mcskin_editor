"""
Éditeur 3D de skins Minecraft.

Le skin est affiché sur un modèle 3D qui reproduit le rendu du jeu :
  - mode « Tourner la vue » : glisser pour tourner, molette pour zoomer ;
  - mode « Peindre sur le modèle » : cliquer ou glisser directement sur les faces visibles.

Skin de départ : steve_perso.png (dans le dossier du projet) s'il existe,
sinon le skin Steve-like intégré.

Lancement : python editor.py
"""
from __future__ import annotations

import copy
import json
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

from PIL import Image, ImageTk

from renderer import MODELS, PARTS, SKIN_SIZE, Skin, make_steve_skin
from view3d import pick, render_scene

VIEW_W, VIEW_H = 380, 500
BASE_SCALE = 10.0          # pixels par unité de modèle, à zoom 1
UV_SCALE = 6
UNDO_LIMIT = 100
BACKGROUND = (52, 54, 66, 255)
BACKGROUND_HEX = "#343642"

# Skin de départ personnalisé (optionnel).
DEFAULT_SKIN_PNG = Path(__file__).with_name("steve_perso.png")

PALETTE = [
    "#FFFFFF", "#000000", "#C68642", "#8D5524", "#F1C27D", "#FFDBAC", "#3B2F2F", "#D7A74A",
    "#E0301E", "#2E86C1", "#1E8449", "#7D3C98", "#F39C12", "#5D6D7E", "#AAB7B8", "#2C3E50",
]


def new_skin(model: str = "classic") -> Skin:
    """Skin de départ : votre PNG s'il existe, sinon le skin Steve-like intégré."""
    if DEFAULT_SKIN_PNG.exists():
        try:
            skin = Skin.from_png(DEFAULT_SKIN_PNG, model)
            skin.shading = {"enabled": True, "intensity": 1.0}
            return skin
        except (OSError, ValueError) as exc:
            print(f"PNG par défaut ignoré : {exc}")
    return make_steve_skin(model)


class SkinEditor3D(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Éditeur 3D de skins Minecraft")
        self.resizable(False, False)

        self.skin = new_skin()
        self.current_file: str | None = None
        self.undo_stack: list = []
        self.rgb = (198, 134, 66)
        self.yaw = 0.0
        self.pitch = 0.0
        self.faces = []
        self.drag_last: tuple[int, int] | None = None
        self.stroking = False
        self.stroke_last: tuple[int, int] | None = None
        self.photo = None
        self.uv_photo = None

        self.mode_var = tk.StringVar(value="rotate")
        self.tool_var = tk.StringVar(value="brush")
        self.layer_var = tk.StringVar(value="base")
        self.brush_var = tk.IntVar(value=1)
        self.alpha_var = tk.IntVar(value=255)
        self.show_base = tk.BooleanVar(value=True)
        self.show_overlay = tk.BooleanVar(value=True)
        self.pose_var = tk.IntVar(value=0)
        self.zoom_var = tk.DoubleVar(value=1.0)
        self.model_var = tk.StringVar(value=self.skin.model)
        self.shade_var = tk.BooleanVar(value=True)
        self.intensity_var = tk.IntVar(value=100)
        self.part_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Prêt")

        self._build_menu()
        self._build_ui()
        self.bind_all("<Control-z>", lambda _e: self.undo())
        self.bind_all("<Control-s>", lambda _e: self.save_json())
        self.refresh_all()

    # ------------------------------------------------------------------
    # Interface
    # ------------------------------------------------------------------

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Nouveau", command=self.new_skin)
        file_menu.add_command(label="Ouvrir un JSON…", command=self.open_json)
        file_menu.add_command(label="Enregistrer", accelerator="Ctrl+S", command=self.save_json)
        file_menu.add_command(label="Enregistrer sous…", command=self.save_as)
        file_menu.add_separator()
        file_menu.add_command(label="Importer un PNG…", command=self.import_png)
        file_menu.add_command(label="Exporter en PNG…", command=self.export_png)
        file_menu.add_separator()
        file_menu.add_command(label="Quitter", command=self.destroy)
        menubar.add_cascade(label="Fichier", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Annuler", accelerator="Ctrl+Z", command=self.undo)
        menubar.add_cascade(label="Édition", menu=edit_menu)

        self.config(menu=menubar)

    def _build_ui(self) -> None:
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)

        view_tab = ttk.Frame(self.notebook)
        uv_tab = ttk.Frame(self.notebook)
        json_tab = ttk.Frame(self.notebook)
        self.notebook.add(view_tab, text="Éditeur 3D")
        self.notebook.add(uv_tab, text="Texture UV")
        self.notebook.add(json_tab, text="JSON")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self._build_view_tab(view_tab)
        self._build_uv_tab(uv_tab)
        self._build_json_tab(json_tab)

        ttk.Label(self, textvariable=self.status_var, anchor="w").pack(fill="x", padx=8, pady=(0, 6))

    def _build_view_tab(self, parent: ttk.Frame) -> None:
        left = ttk.Frame(parent)
        left.pack(side="left", padx=8, pady=8)

        self.view_canvas = tk.Canvas(
            left, width=VIEW_W, height=VIEW_H, bg=BACKGROUND_HEX, highlightthickness=0, cursor="crosshair",
        )
        self.view_canvas.pack()
        self.view_item = self.view_canvas.create_image(0, 0, anchor="nw")
        self.view_canvas.bind("<Button-1>", self._on_press)
        self.view_canvas.bind("<B1-Motion>", self._on_motion)
        self.view_canvas.bind("<ButtonRelease-1>", self._on_release)
        self.view_canvas.bind("<Motion>", self._on_hover)
        self.view_canvas.bind("<MouseWheel>", self._on_wheel)             # Windows / macOS
        self.view_canvas.bind("<Button-4>", lambda _e: self._zoom(0.1))   # Linux
        self.view_canvas.bind("<Button-5>", lambda _e: self._zoom(-0.1))

        ttk.Label(
            left, wraplength=VIEW_W, justify="center",
            text="Mode « Tourner » : glisser pour orienter le modèle.\n"
                 "Mode « Peindre » : cliquer ou glisser sur les faces visibles.\n"
                 "Molette : zoom.",
        ).pack(pady=(6, 0))

        right = ttk.Frame(parent)
        right.pack(side="left", fill="y", padx=8, pady=8)

        mode = ttk.LabelFrame(right, text="Mode")
        ttk.Radiobutton(mode, text="Tourner la vue", value="rotate", variable=self.mode_var).pack(anchor="w")
        ttk.Radiobutton(mode, text="Peindre sur le modèle", value="paint", variable=self.mode_var).pack(anchor="w")
        mode.pack(fill="x", pady=4)

        tools = ttk.LabelFrame(right, text="Outils (mode Peindre)")
        for value, label in [
            ("brush", "Pinceau"), ("eraser", "Gomme"),
            ("picker", "Pipette"), ("fill", "Remplir la partie visée"),
        ]:
            ttk.Radiobutton(tools, text=label, value=value, variable=self.tool_var).pack(anchor="w")
        row = ttk.Frame(tools)
        row.pack(anchor="w", pady=(4, 0))
        ttk.Label(row, text="Taille du pinceau (texels) :").pack(side="left")
        ttk.Spinbox(row, from_=1, to=4, width=4, textvariable=self.brush_var).pack(side="left", padx=4)
        tools.pack(fill="x", pady=4)

        layers = ttk.LabelFrame(right, text="Couches")
        ttk.Radiobutton(layers, text="Base (couche interne)", value="base", variable=self.layer_var).pack(anchor="w")
        ttk.Radiobutton(layers, text="Overlay (couche externe)", value="overlay", variable=self.layer_var).pack(anchor="w")
        ttk.Checkbutton(layers, text="Afficher la base", variable=self.show_base, command=self.redraw).pack(anchor="w", pady=(4, 0))
        ttk.Checkbutton(layers, text="Afficher l'overlay", variable=self.show_overlay, command=self.redraw).pack(anchor="w")
        layers.pack(fill="x", pady=4)

        views = ttk.LabelFrame(right, text="Vue et pose")
        btns = ttk.Frame(views)
        btns.pack(fill="x", padx=4, pady=4)
        for label, yaw, pitch in [("Face", 0, 0), ("Dos", 180, 0), ("Profil", 90, 0), ("Dessus", 0, 70)]:
            ttk.Button(btns, text=label, width=8, command=lambda y=yaw, p=pitch: self.set_view(y, p)).pack(side="left", padx=1)
        tk.Scale(
            views, from_=0.5, to=2.5, resolution=0.1, orient="horizontal", label="Zoom",
            variable=self.zoom_var, command=lambda _v: self.redraw(),
        ).pack(fill="x", padx=4)
        tk.Scale(
            views, from_=-60, to=60, orient="horizontal", label="Balancement des membres (°)",
            variable=self.pose_var, command=lambda _v: self.redraw(),
        ).pack(fill="x", padx=4, pady=(0, 4))
        views.pack(fill="x", pady=4)

        parts = ttk.LabelFrame(right, text="Parties du corps (couche active)")
        self.part_labels = {spec["label"]: key for key, spec in PARTS.items()}
        self.part_var.set(next(iter(self.part_labels)))
        ttk.Combobox(parts, values=list(self.part_labels), textvariable=self.part_var, state="readonly").pack(fill="x", padx=4, pady=4)
        ttk.Button(parts, text="Remplir la partie", command=self.fill_selected_part).pack(fill="x", padx=4)
        ttk.Button(parts, text="Vider la partie", command=self.clear_selected_part).pack(fill="x", padx=4, pady=4)
        parts.pack(fill="x", pady=4)

        colors = ttk.LabelFrame(right, text="Couleur et transparence")
        row = ttk.Frame(colors)
        row.pack(fill="x", padx=4, pady=4)
        self.color_preview = tk.Label(row, width=6, relief="solid")
        self.color_preview.pack(side="left")
        ttk.Button(row, text="Choisir…", command=self.choose_color).pack(side="left", padx=6)

        pal = ttk.Frame(colors)
        pal.pack(padx=4, pady=2)
        for i, hex_color in enumerate(PALETTE):
            tk.Button(
                pal, bg=hex_color, width=2, relief="raised",
                command=lambda c=hex_color: self.set_palette_color(c),
            ).grid(row=i // 8, column=i % 8, padx=1, pady=1)

        tk.Scale(
            colors, from_=0, to=255, orient="horizontal", label="Alpha (0 = transparent)",
            variable=self.alpha_var, command=lambda _v: self._update_color_preview(),
        ).pack(fill="x", padx=4, pady=(4, 4))
        colors.pack(fill="x", pady=4)

        shade = ttk.LabelFrame(right, text="Éclairage et ombres")
        ttk.Checkbutton(shade, text="Ombres directionnelles", variable=self.shade_var,
                        command=self._on_shading_change).pack(anchor="w", padx=4)
        tk.Scale(
            shade, from_=0, to=100, orient="horizontal", label="Intensité (%)",
            variable=self.intensity_var, command=self._on_shading_change,
        ).pack(fill="x", padx=4, pady=4)
        shade.pack(fill="x", pady=4)

        model = ttk.LabelFrame(right, text="Modèle")
        combo = ttk.Combobox(model, values=list(MODELS), textvariable=self.model_var, state="readonly")
        combo.pack(fill="x", padx=4, pady=4)
        combo.bind("<<ComboboxSelected>>", self.change_model)
        ttk.Label(model, text="classic : bras 4 px\nslim : bras 3 px", justify="left").pack(anchor="w", padx=4, pady=(0, 4))
        model.pack(fill="x", pady=4)

        ttk.Button(right, text="Annuler (Ctrl+Z)", command=self.undo).pack(fill="x", pady=(8, 0))

    def _build_uv_tab(self, parent: ttk.Frame) -> None:
        size = SKIN_SIZE * UV_SCALE
        self.uv_canvas = tk.Canvas(parent, width=size, height=size, bg=BACKGROUND_HEX, highlightthickness=0)
        self.uv_canvas.pack(padx=8, pady=8)
        self.uv_item = self.uv_canvas.create_image(0, 0, anchor="nw")
        ttk.Label(parent, text="Patron UV 64×64 (lecture seule). Éditez le skin dans l'onglet 3D.").pack(pady=(0, 8))

    def _build_json_tab(self, parent: ttk.Frame) -> None:
        self.json_text = scrolledtext.ScrolledText(parent, width=100, height=40, font=("Courier", 9), wrap="none")
        self.json_text.pack(fill="both", expand=True, padx=8, pady=8)
        buttons = ttk.Frame(parent)
        buttons.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(buttons, text="Appliquer le JSON au skin", command=self.apply_json_text).pack(side="left")
        ttk.Button(buttons, text="Recharger depuis le skin", command=self.refresh_json_text).pack(side="left", padx=6)

    # ------------------------------------------------------------------
    # Rafraîchissement
    # ------------------------------------------------------------------

    @property
    def color(self) -> tuple[int, int, int, int]:
        return (*self.rgb, self.alpha_var.get())

    def refresh_all(self) -> None:
        self.redraw()
        self._update_color_preview()
        self._update_title()

    def redraw(self) -> None:
        layers = tuple(name for name, var in (("base", self.show_base), ("overlay", self.show_overlay)) if var.get())
        scene, self.faces = render_scene(
            self.skin,
            size=(VIEW_W, VIEW_H),
            scale=BASE_SCALE * self.zoom_var.get(),
            yaw=self.yaw,
            pitch=self.pitch,
            pose=self.pose_var.get(),
            layers=layers,
            shading=self.skin.shading["enabled"],
            intensity=self.skin.shading["intensity"],
        )
        bg = Image.new("RGBA", (VIEW_W, VIEW_H), BACKGROUND)
        self.photo = ImageTk.PhotoImage(Image.alpha_composite(bg, scene))
        self.view_canvas.itemconfig(self.view_item, image=self.photo)
        self._redraw_uv()

    def _redraw_uv(self) -> None:
        size = SKIN_SIZE * UV_SCALE
        tex = self.skin.render(shaded=False)
        bg = Image.new("RGBA", (SKIN_SIZE, SKIN_SIZE), BACKGROUND)
        tex = Image.alpha_composite(bg, tex).resize((size, size), Image.Resampling.NEAREST)
        self.uv_photo = ImageTk.PhotoImage(tex)
        self.uv_canvas.itemconfig(self.uv_item, image=self.uv_photo)

    def _update_color_preview(self) -> None:
        r, g, b = self.rgb
        self.color_preview.configure(bg=f"#{r:02x}{g:02x}{b:02x}")

    def _sync_ui_from_skin(self) -> None:
        self.model_var.set(self.skin.model)
        self.shade_var.set(self.skin.shading["enabled"])
        self.intensity_var.set(round(self.skin.shading["intensity"] * 100))

    def _update_title(self) -> None:
        self.title(f"Éditeur 3D de skins Minecraft — {self.current_file or 'sans titre'}")

    def brush_size(self) -> int:
        try:
            return min(4, max(1, int(self.brush_var.get())))
        except (tk.TclError, ValueError):
            return 1

    # ------------------------------------------------------------------
    # Vue
    # ------------------------------------------------------------------

    def set_view(self, yaw: float, pitch: float) -> None:
        self.yaw, self.pitch = yaw, pitch
        self.redraw()

    def _zoom(self, delta: float) -> None:
        self.zoom_var.set(round(min(2.5, max(0.5, self.zoom_var.get() + delta)), 2))
        self.redraw()

    def _on_wheel(self, event) -> None:
        self._zoom(0.1 if event.delta > 0 else -0.1)

    # ------------------------------------------------------------------
    # Souris sur le modèle 3D
    # ------------------------------------------------------------------

    def _hit(self, x: int, y: int):
        return pick(self.faces, x, y, self.layer_var.get())

    def _on_press(self, event) -> None:
        self.drag_last = (event.x, event.y)
        if self.mode_var.get() == "rotate":
            return

        hit = self._hit(event.x, event.y)
        if hit is None:
            self.status_var.set("Aucune face visible de la couche active sous le curseur.")
            return

        tool = self.tool_var.get()
        if tool in ("brush", "eraser"):
            self.push_undo()
            self.stroking = True
            self.stroke_last = (event.x, event.y)
            self._paint_at(hit)
            self.redraw()
        elif tool == "picker":
            self._pick_color(hit)
        elif tool == "fill":
            face, _tx, _ty = hit
            self.push_undo()
            self.skin.fill_part(face.part, face.layer, self.color)
            self.refresh_all()
            self.status_var.set(f"{PARTS[face.part]['label']} rempli(e) ({face.face})")

    def _on_motion(self, event) -> None:
        if self.mode_var.get() == "rotate":
            if self.drag_last is not None:
                dx = event.x - self.drag_last[0]
                dy = event.y - self.drag_last[1]
                self.yaw = (self.yaw + dx * 0.5) % 360
                self.pitch = max(-89.0, min(89.0, self.pitch + dy * 0.5))
                self.drag_last = (event.x, event.y)
                self.redraw()
            return

        if self.stroking and self.stroke_last is not None:
            x0, y0 = self.stroke_last
            steps = max(1, max(abs(event.x - x0), abs(event.y - y0)) // 2)
            for i in range(1, steps + 1):
                x = round(x0 + (event.x - x0) * i / steps)
                y = round(y0 + (event.y - y0) * i / steps)
                hit = self._hit(x, y)
                if hit is not None:
                    self._paint_at(hit)
            self.stroke_last = (event.x, event.y)
            self.redraw()

    def _on_release(self, _event) -> None:
        self.drag_last = None
        if self.stroking:
            self.stroking = False
            self.stroke_last = None
            self.redraw()

    def _on_hover(self, event) -> None:
        if self.drag_last is not None:
            return
        hit = self._hit(event.x, event.y)
        if hit is None:
            self.status_var.set("Survolez une face visible du modèle.")
            return
        face, tx, ty = hit
        self.status_var.set(
            f"{PARTS[face.part]['label']} / {face.face} / couche {face.layer} — texel ({tx}, {ty})"
        )

    # ------------------------------------------------------------------
    # Peinture
    # ------------------------------------------------------------------

    def _paint_at(self, hit) -> None:
        """Peint le texel visé, avec la taille du pinceau, sans sortir de la face."""
        face, tx, ty = hit
        color = None if self.tool_var.get() == "eraser" else self.color
        size = self.brush_size()
        start = -(size // 2)
        target = (face.part, face.face, face.layer)
        for dy in range(start, start + size):
            for dx in range(start, start + size):
                px, py = tx + dx, ty + dy
                if self.skin.part_at(px, py) == target:
                    self.skin.set_pixel(face.layer, px, py, color)

    def _pick_color(self, hit) -> None:
        face, tx, ty = hit
        color = self.skin.get_pixel(face.layer, tx, ty)
        if color is None:
            self.status_var.set("Pipette : texel transparent")
            return
        self.rgb = color[:3]
        self.alpha_var.set(color[3])
        self._update_color_preview()
        self.status_var.set(f"Couleur prélevée : #{color[0]:02X}{color[1]:02X}{color[2]:02X} (alpha {color[3]})")

    def fill_selected_part(self) -> None:
        self.push_undo()
        self.skin.fill_part(self.part_labels[self.part_var.get()], self.layer_var.get(), self.color)
        self.refresh_all()

    def clear_selected_part(self) -> None:
        self.push_undo()
        self.skin.fill_part(self.part_labels[self.part_var.get()], self.layer_var.get(), None)
        self.refresh_all()

    def push_undo(self) -> None:
        self.undo_stack.append(copy.deepcopy(self.skin.layers))
        del self.undo_stack[:-UNDO_LIMIT]

    def undo(self) -> None:
        if not self.undo_stack:
            self.status_var.set("Rien à annuler")
            return
        self.skin.layers = self.undo_stack.pop()
        self.refresh_all()

    # ------------------------------------------------------------------
    # Couleurs, éclairage, modèle
    # ------------------------------------------------------------------

    def set_palette_color(self, hex_color: str) -> None:
        self.rgb = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
        self._update_color_preview()

    def choose_color(self) -> None:
        _rgb, hex_color = colorchooser.askcolor(
            color=f"#{self.rgb[0]:02x}{self.rgb[1]:02x}{self.rgb[2]:02x}", parent=self,
        )
        if hex_color:
            self.set_palette_color(hex_color)

    def _on_shading_change(self, _value=None) -> None:
        self.skin.shading = {
            "enabled": bool(self.shade_var.get()),
            "intensity": self.intensity_var.get() / 100,
        }
        self.redraw()

    def change_model(self, _event=None) -> None:
        new_model = self.model_var.get()
        if new_model == self.skin.model:
            return
        self.push_undo()
        self.skin.set_model(new_model)
        self.refresh_all()

    # ------------------------------------------------------------------
    # Onglet JSON
    # ------------------------------------------------------------------

    def _on_tab_changed(self, _event) -> None:
        if self.notebook.index("current") == 2:
            self.refresh_json_text()

    def refresh_json_text(self) -> None:
        self.json_text.delete("1.0", "end")
        self.json_text.insert("1.0", self.skin.to_json_text())

    def apply_json_text(self) -> None:
        text = self.json_text.get("1.0", "end-1c")
        try:
            new_skin_obj = Skin.from_dict(json.loads(text))
        except (ValueError, TypeError) as exc:
            messagebox.showerror("JSON invalide", str(exc), parent=self)
            return
        self.push_undo()
        self.skin = new_skin_obj
        self._sync_ui_from_skin()
        self.refresh_all()
        self.status_var.set("JSON appliqué au skin")

    # ------------------------------------------------------------------
    # Fichiers
    # ------------------------------------------------------------------

    def _set_skin(self, skin: Skin, path: str | None) -> None:
        self.skin = skin
        self.current_file = path
        self.undo_stack.clear()
        self._sync_ui_from_skin()
        self.refresh_all()

    def new_skin(self) -> None:
        self._set_skin(new_skin(self.skin.model), None)
        if DEFAULT_SKIN_PNG.exists():
            self.status_var.set(f"Nouveau skin ({DEFAULT_SKIN_PNG.name})")
        else:
            self.status_var.set("Nouveau skin (Steve)")

    def open_json(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, filetypes=[("Configuration JSON", "*.json"), ("Tous les fichiers", "*.*")],
        )
        if not path:
            return
        try:
            skin = Skin.load(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Erreur", f"Impossible d'ouvrir le fichier :\n{exc}", parent=self)
            return
        self._set_skin(skin, path)
        self.status_var.set(f"Ouvert : {path}")

    def save_json(self) -> None:
        if self.current_file is None:
            self.save_as()
            return
        self._write_json(self.current_file)

    def save_as(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".json", filetypes=[("Configuration JSON", "*.json")],
        )
        if path:
            self.current_file = path
            self._write_json(path)

    def _write_json(self, path: str) -> None:
        try:
            self.skin.save(path)
        except OSError as exc:
            messagebox.showerror("Erreur", f"Enregistrement impossible :\n{exc}", parent=self)
            return
        self._update_title()
        self.status_var.set(f"Enregistré : {path}")

    def import_png(self) -> None:
        path = filedialog.askopenfilename(parent=self, filetypes=[("Image PNG", "*.png")])
        if not path:
            return
        try:
            skin = Skin.from_png(path, model=self.skin.model)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Erreur", str(exc), parent=self)
            return
        skin.shading = dict(self.skin.shading)
        self._set_skin(skin, None)
        self.status_var.set(f"PNG importé : {path}")

    def export_png(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".png", filetypes=[("Image PNG", "*.png")])
        if not path:
            return
        try:
            # Le jeu applique lui-même l'éclairage : le PNG exporté est la texture brute.
            self.skin.render(shaded=False).save(path, "PNG")
        except OSError as exc:
            messagebox.showerror("Erreur", f"Export impossible :\n{exc}", parent=self)
            return
        self.status_var.set(f"Skin exporté : {path}")


if __name__ == "__main__":
    SkinEditor3D().mainloop()
