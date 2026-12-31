"""Review a detected map boundary and correct it without changing the saved screenshot."""
import tkinter as tk

import cv2 as cv
import numpy as np
from PIL import Image, ImageTk

from .render import AQUA, BG, GOLD, PAPER, View, fit, map_image
from .terrain import Terrain


class TerrainEditor:
    def __init__(self, win, survey, route, radius, apply, button, label):
        self.win, self.survey, self.route = win, survey, route
        self.apply = apply
        self.layer = survey.terrain.copy() if survey.terrain else self.scan()
        self.history = []
        self.view = self.back = self.stroke = None
        self.size = 14
        try:
            self.radius = min(400, max(1, float(radius)))
        except ValueError:
            self.radius = 40
        self.message = label(win, color=GOLD, anchor="w", bold=True)
        self.message.pack(fill="x")
        label(win, "Drag to block. Right-drag to allow. Scroll to zoom. Middle-drag to pan.",
              anchor="w").pack(fill="x", pady=(3, 10))
        bar = tk.Frame(win, bg=win["bg"])
        bar.pack(side="bottom", fill="x", pady=(9, 0))
        button(bar, "Apply", self.commit, AQUA).pack(side="right")
        button(bar, "Cancel", win.destroy).pack(side="right", padx=6)
        for text, action in [("Undo", self.undo), ("Fit", self.fit), ("Scan again", self.rescan),
                             ("Clear blocks", self.clear), ("Brush 14", self.brush)]:
            control = button(bar, text, action)
            control.pack(side="left", padx=(0, 5))
            if text == "Scan again" and survey.background is None:
                control.configure(state="disabled")
            if text == "Brush 14":
                self.brush_button = control
        self.canvas = tk.Canvas(win, bg=BG, cursor="crosshair", highlightthickness=0,
                                width=min(win.winfo_screenwidth()-120, 1320),
                                height=min(win.winfo_screenheight()-250, 830))
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.fit)
        self.canvas.bind("<MouseWheel>", self.zoom)
        self.canvas.bind("<Button-2>", self.pan_start)
        self.canvas.bind("<B2-Motion>", self.pan)
        self.canvas.bind("<Motion>", self.preview)
        for key in (1, 3):
            self.canvas.bind(f"<Button-{key}>", self.begin)
            self.canvas.bind(f"<B{key}-Motion>", self.paint)
            self.canvas.bind(f"<ButtonRelease-{key}>", self.finish)
        win.bind("<Control-z>", self.undo)
        win.bind("<Escape>", lambda e: win.destroy())

    def scan(self):
        s = self.survey
        layer = Terrain.scan(s.background, s.origin, s.markers, s.start)
        return layer.with_walls(s.terrain.walls) if s.terrain else layer

    def commit(self):
        if self.survey.start and not self.layer.allows(self.survey.start):
            self.message.config(text="START is blocked. Right-drag to clear it, or cancel and move the detonator.")
            return
        if self.history:
            self.apply(self.layer)
        self.win.destroy()

    def remember(self):
        self.history = self.history[-7:] + [self.layer.copy()]

    def undo(self, event=None):
        if self.history:
            self.layer = self.history.pop()
            self.stroke = None
            self.render()

    def rescan(self):
        self.remember()
        self.layer = self.scan()
        self.render()

    def clear(self):
        self.remember()
        self.layer.clear_blocks()
        self.render()

    def brush(self):
        self.size = {14: 28, 28: 48, 48: 6, 6: 14}[self.size]
        self.brush_button.config(text=f"Brush {self.size}")

    def begin(self, e):
        self.remember()
        self.stroke = self.view.world(e.x, e.y)
        self.allow = e.num == 3
        self.paint(e)

    def paint(self, e):
        if self.stroke is None:
            return
        p = self.view.world(e.x, e.y)
        self.layer.paint(self.stroke, p, self.size, self.allow)
        self.stroke = p
        self.render()
        self.preview(e)

    def finish(self, e):
        self.paint(e)
        self.stroke = None

    def preview(self, e):
        if self.view:
            self.canvas.delete("brush")
            r = self.size*self.view.scale
            self.canvas.create_oval(e.x-r, e.y-r, e.x+r, e.y+r, outline=PAPER, width=2, tags="brush")

    def fit(self, event=None):
        self.view = fit((self.canvas.winfo_width(), self.canvas.winfo_height()),
                        self.survey, self.route, self.radius, full_image=True)
        self.render(rebuild=True)

    def zoom(self, e):
        x, y = self.view.world(e.x, e.y)
        scale = max(.08, min(8, self.view.scale * 1.18**(1 if e.delta > 0 else -1)))
        self.view = View(scale, e.x-x*scale, e.y-y*scale)
        self.render(rebuild=True)
        self.preview(e)

    def pan_start(self, e):
        self.anchor = (e.x, e.y, self.view)

    def pan(self, e):
        x, y, v = self.anchor
        self.view = View(v.scale, v.left+e.x-x, v.top+e.y-y)
        self.render(rebuild=True)

    def render(self, rebuild=False):
        note = {"Auto": "Detected map outline", "Manual": "Edited terrain", "Sketch": "Map without a screenshot",
                "Bounds": "Outline unclear. Mark obstacles and the map edges by hand."}[self.layer.source]
        hint = "Use Draw walls on the main map to remove wall lines." if self.layer.walls else (
            "Red blocks charge centers and connecting lines.")
        self.message.config(text=note + "     •     " + hint)
        size = self.canvas.winfo_width(), self.canvas.winfo_height()
        if rebuild or self.back is None:
            self.back = np.asarray(map_image(size, self.survey, self.route, self.radius, self.view,
                                             circles=False))
            self.shade = cv.addWeighted(self.back, .48, np.full_like(self.back, (166, 25, 45)), .52, 0)
        x, y = self.view.screen(self.layer.origin)
        transform = np.float32([[self.view.scale, 0, x], [0, self.view.scale, y]])
        allowed = cv.warpAffine(self.layer.ground, transform, size, flags=cv.INTER_NEAREST)
        pixels = self.shade.copy()
        cv.copyTo(self.back, allowed, pixels)
        border = cv.morphologyEx(allowed, cv.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
        pixels[border != 0] = (255, 112, 99)
        self.photo = ImageTk.PhotoImage(Image.fromarray(pixels))
        self.canvas.delete("map")
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw", tags="map")
