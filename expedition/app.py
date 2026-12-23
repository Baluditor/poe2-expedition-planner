import math
import queue
import threading
import tkinter as tk
from copy import copy
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageGrab, ImageTk

from . import updates
from .overlay import GameOverlay
from .planner import (CHESTS, CURRENCY, HIGH, MID, LOW, PROFIT, KINDS, MODES, MONEY_MODES, RUNE_WEIGHT, Marker,
                      Profit, Settings, count_bound, evaluate_placements, pick, plan)
from .preferences import Preferences
from .render import (AQUA, BG, GOLD, LILAC, MUTED, PAPER, View, chest_points, currency_text, description,
                     export_map, export_screenshot, fit, map_image, names, rune_note, step_text,
                     step_value, strategy_text)
from .rewards import ROOT, market_prices, possibilities, read_reward
from .scout import Survey, file_frames
from .vision import tesseract


PANEL = "#192431"
BUTTON = "#2b3c4d"
RULE = "#334355"


def label(parent, text="", color=PAPER, size=10, bold=False, **kw):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                    font=("Segoe UI", size, "bold" if bold else "normal"), **kw)


def button(parent, text, action, color=BUTTON):
    return tk.Button(parent, text=text, command=action, bg=color, cursor="hand2",
                     fg=BG if color in (AQUA, GOLD) else PAPER, bd=0, padx=13, pady=7,
                     activebackground="#94eed6", activeforeground=BG, relief="flat",
                     disabledforeground="#708193", font=("Segoe UI", 10, "bold"))


def entry(parent, value, width):
    return tk.Entry(parent, textvariable=value, width=width, bg=BG, fg=PAPER,
                    insertbackground=PAPER, relief="flat", font=("Segoe UI", 11),
                    highlightthickness=1, highlightbackground=RULE, highlightcolor=AQUA)


def check(parent, title, var, command=None):
    return tk.Checkbutton(parent, text=title, variable=var, command=command,
                          bg=parent["bg"], fg=PAPER, selectcolor=BG,
                          activebackground=parent["bg"], activeforeground=AQUA,
                          font=("Segoe UI", 10), cursor="hand2")


def slot_text(marker, choice=None):
    slots = marker.runes_for(choice.offer if choice else None)
    return " · ".join(("★ " if str(j+1) in marker.marked else "")+(s or "?")
                      for j, s in enumerate(slots))


class Planner:
    def __init__(self, root):
        self.root = root
        root.title(f"Expedition Planner {updates.VERSION}  |  Path of Exile 2")
        self.updates = updates.Updates()
        self.manual_check = False
        root.configure(bg=BG)
        root.geometry(f"{min(1470, root.winfo_screenwidth()-60)}x{min(938, root.winfo_screenheight()-95)}")
        root.minsize(1100, 695)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=BG, foreground=PAPER,
                        background=BUTTON, arrowcolor=PAPER, bordercolor=RULE, padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", BG)], foreground=[("readonly", PAPER)])
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=PAPER, rowheight=27, font=("Segoe UI", 10), borderwidth=0)
        style.map("Treeview", background=[("selected", "#304e56")], foreground=[("selected", PAPER)])
        style.configure("Vertical.TScrollbar", troughcolor=PANEL, background=BUTTON,
                        bordercolor=PANEL, arrowcolor=MUTED)
        self.survey = Survey()
        self.overlay = GameOverlay()
        self.route = self.view = self.highlight = self.drag = None
        self.ruler = None
        self.events = queue.Queue()
        self.busy = ""
        self.stop = threading.Event()
        self.auto = tk.BooleanVar(value=False)
        self.terrain = tk.BooleanVar(value=True)
        self.circles = tk.BooleanVar(value=True)
        self.labels = tk.BooleanVar(value=False)
        self.placing = self.original = self.full = False
        self.start_action = None
        self.focus = self.charge_drag = None
        self.history = []
        self.charges = tk.StringVar(value=str(Settings().count))
        self.read_count = True
        self.charges.trace_add("write", self.count_set)
        self.radius = tk.StringVar(value="40")
        self.reach = tk.StringVar(value="112")
        self.defaults = Preferences.load()
        self.mode = tk.StringVar(value=self.defaults.mode)
        self.league = self.defaults.league
        self.profit = self.defaults.profit
        self.prices, self.missing = market_prices(self.league)
        self.tab = "Markers"
        self.make_controls()
        for value in (self.charges, self.reach, self.radius, self.mode):
            value.trace_add("write", self.invalidate)
        self.choice.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.refresh()
        self.root.after(70, self.poll)
        if updates.ENABLED:
            self.root.after(700, self.check_automatically)

    def make_controls(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=19, pady=(13, 10))
        label(header, "Expedition", size=18, bold=True).pack(side="left", padx=(0, 18))
        self.record = button(header, "Record new map", self.record_new, GOLD)
        self.record.pack(side="left", padx=4)
        self.add = button(header, "Add screenshots / clip", self.add_files)
        self.add.pack(side="left", padx=4)
        self.detonator = button(header, "Set detonator", self.choose_detonator)
        self.detonator.pack(side="left", padx=4)
        self.solve = button(header, "Calculate best route", self.calculate, AQUA)
        self.solve.pack(side="left", padx=4)
        self.menu = tk.Menu(self.root, tearoff=False)
        for title, action in [("New blank map", self.clear), ("Open saved map…", self.open_map),
                              ("Open 13-remnant example", self.screenshot_example),
                              ("Open Barren Atoll example", self.example),
                              ("Use map screenshot…", self.choose_map_image),
                              ("Rescan currency", self.rescan_currency),
                              ("Save map with screenshot…", lambda: self.save(True)),
                              ("Save map data only…", self.save),
                              ("Export placements on screenshot…", lambda: self.export(True)),
                              ("Export route sheet…", self.export),
                              ("Clear charges", self.clear_charges), ("Profit and prices…", self.price_dialog),
                              ("How to scout", self.help), ("Check for updates", self.check_updates)]:
            self.menu.add_command(label=title, command=action)
        self.more = button(header, "Map menu  ▾", self.popup)
        self.more.pack(side="right")
        self.toggle = check(header, "Auto capture (beta)", self.auto, self.capture_notice)
        self.toggle.pack(side="right", padx=8)
        tools = tk.Frame(self.root, bg=PANEL, padx=12, pady=8)
        tools.pack(fill="x", padx=20)
        self.inputs = []
        choice = ttk.Combobox(tools, textvariable=self.mode, values=MODES, state="readonly",
                              font=("Segoe UI", 10), width=21)
        choice.pack(side="left", padx=(0, 10))
        self.choice = choice
        for title, value in [("Charges", self.charges), ("Reach (px)", self.reach), ("Radius (px)", self.radius)]:
            label(tools, title, MUTED).pack(side="left", padx=(10, 4))
            e = entry(tools, value, 5)
            e.pack(side="left", ipady=3)
            self.inputs.append(e)
        button(tools, "Measure", self.measure).pack(side="left", padx=10)
        button(tools, "Fit map", self.fit_map).pack(side="right")
        for title, variable in [("Labels", self.labels), ("Circles", self.circles), ("Screenshot", self.terrain)]:
            check(tools, title, variable, self.draw).pack(side="right", padx=(0, 6))
        self.status = label(self.root, "Open the example, import screenshots or start a new map.",
                            MUTED, anchor="w", justify="left")
        self.status.pack(side="bottom", fill="x", padx=21, pady=(4, 10))
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=20, pady=12)
        side = tk.Frame(body, bg=PANEL, width=380, padx=15, pady=12)
        side.pack(side="right", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        self.summary = label(side, color=LILAC, size=15, bold=True, anchor="w", wraplength=342, justify="left")
        self.summary.pack(fill="x")
        self.tally = label(side, color=MUTED, anchor="w", justify="left", wraplength=342)
        self.tally.pack(fill="x", pady=(1, 3))
        self.currency_note = label(side, color=GOLD, anchor="w", bold=True)
        self.currency_note.pack(fill="x", pady=(0, 9))
        guide = tk.Frame(side, bg=PANEL)
        guide.pack(fill="x", pady=(0, 7))
        self.overlay_button = button(guide, "Show in game   F6", self.toggle_overlay)
        self.overlay_button.pack(side="left", fill="x", expand=True)
        button(guide, "Overlay keys", self.overlay_help).pack(side="right", padx=(6, 0))
        tabs = tk.Frame(side, bg=PANEL)
        tabs.pack(fill="x")
        self.tabs = {}
        for tab in ("Route", "Markers"):
            self.tabs[tab] = button(tabs, tab, lambda t=tab: self.show_tab(t))
            self.tabs[tab].pack(side="left", padx=(0, 6))
        button(tabs, "Edit", self.edit_selection).pack(side="right")
        self.pricing = button(tabs, "Profit & prices", self.price_dialog)
        self.pricing.configure(padx=7)
        self.pricing.pack(side="right", padx=(0, 6))
        self.price_note = label(side, color=MUTED, anchor="w", cursor="hand2", size=9, wraplength=342)
        self.price_note.pack(side="bottom", fill="x", pady=(7, 0))
        self.price_note.bind("<Button-1>", lambda e: self.price_dialog())
        self.detail = label(side, color=PAPER, anchor="nw", justify="left", size=10,
                            wraplength=345, height=5)
        self.detail.pack(side="bottom", fill="x", pady=(8, 0))
        listing = tk.Frame(side, bg=PANEL)
        listing.pack(fill="both", expand=True, pady=(7, 0))
        self.rows = ttk.Treeview(listing, columns=("number", "name", "price"), show="tree",
                                 selectmode="browse", displaycolumns=("number", "name", "price"))
        self.rows.column("#0", width=0, minwidth=0, stretch=False)
        self.rows.column("number", width=36, stretch=False)
        self.rows.column("name", width=202, minwidth=80)
        self.rows.column("price", width=94, anchor="e", stretch=False)
        self.rows.tag_configure("on", foreground=AQUA)
        self.rows.tag_configure("off", foreground=MUTED)
        self.rows.tag_configure("stone", foreground=LILAC)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=self.rows.yview)
        self.rows.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.rows.pack(side="left", fill="both", expand=True)
        self.rows.bind("<<TreeviewSelect>>", self.select_row)
        self.rows.bind("<Double-1>", lambda e: self.edit_selection())
        board = tk.Frame(body, bg=PANEL)
        board.pack(side="left", fill="both", expand=True)
        self.header, self.tools, self.body, self.side, self.board = header, tools, body, side, board
        footer = tk.Frame(board, bg=PANEL)
        footer.pack(side="bottom", fill="x", padx=6, pady=6)
        self.paste = button(footer, "Paste map", self.paste_map)
        self.place = button(footer, "Place charges", self.toggle_place)
        self.undo = button(footer, "Undo", self.undo_charge)
        self.overview = button(footer, "All steps", self.all_steps)
        self.reveal = button(footer, "Hold to peek", lambda: None)
        self.reveal.bind("<ButtonPress-1>", lambda e: self.peek(True))
        self.reveal.bind("<ButtonRelease-1>", lambda e: self.peek(False))
        for control in (self.paste, self.place, self.undo, self.overview, self.reveal):
            control.pack(side="left", padx=3)
        self.expand = button(footer, "F11  Expand", self.toggle_full)
        self.expand.pack(side="right", padx=3)
        self.canvas = tk.Canvas(board, bg=BG, highlightthickness=1, highlightbackground=RULE)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.fit_map())
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Double-1>", self.double)
        self.canvas.bind("<Button-3>", self.context)
        self.canvas.bind("<MouseWheel>", self.zoom)
        self.canvas.bind("<Motion>", self.preview)
        self.canvas.bind("<Leave>", lambda e: self.canvas.delete("preview"))
        self.root.bind("<Escape>", lambda e: self.cancel())
        self.root.bind("<F9>", lambda e: self.calculate())
        self.root.bind("<F11>", lambda e: self.toggle_full())
        self.root.bind("<Control-v>", self.paste_map)
        self.root.bind("<Control-z>", self.undo_charge)
        self.root.bind("<Left>", lambda e: self.advance(e, -1))
        self.root.bind("<Right>", lambda e: self.advance(e, 1))

    def toggle_full(self):
        self.full = not self.full
        self.root.attributes("-fullscreen", self.full)
        if self.full:
            for widget in (self.header, self.tools, self.side):
                widget.pack_forget()
        else:
            self.header.pack(before=self.status, fill="x", padx=19, pady=(13, 10))
            self.tools.pack(before=self.status, fill="x", padx=20)
            self.side.pack(before=self.board, side="right", fill="y", padx=(12, 0))
        self.expand.configure(text="F11  Restore" if self.full else "F11  Expand")
        self.canvas.focus_set()

    def peek(self, on):
        self.original = on
        self.draw()

    def all_steps(self):
        self.focus = self.highlight = None
        self.show_tab("Route" if self.route else "Markers")
        if self.route:
            self.tell("Showing all steps. Click a number or use the arrow keys to inspect a placement.")

    def focus_step(self, index):
        if self.tab != "Route":
            self.show_tab("Route")
        row = self.rows.get_children()[index]
        self.rows.focus(row)
        self.rows.selection_set(row)
        self.rows.see(row)

    def advance(self, event, change):
        if self.busy or not self.route or not self.route.steps or isinstance(event.widget, (tk.Entry, ttk.Combobox)):
            return
        last = len(self.route.steps)-1
        index = (0 if change > 0 else last) if self.focus is None else self.focus+change
        self.focus_step(max(0, min(index, last)))
        return "break"

    def popup(self):
        self.menu.tk_popup(self.more.winfo_rootx(), self.more.winfo_rooty()+self.more.winfo_height())

    def capture_notice(self):
        if self.auto.get():
            self.tell("Use automatic capture only for an authorized test. GGG's public rules limit reads to one per keypress.", GOLD)
        else:
            self.tell("While recording, tap F7 for each game view or import saved screenshots.")

    def settings(self):
        try:
            return Settings(int(self.charges.get()), float(self.reach.get()), float(self.radius.get()),
                            self.mode.get(), self.profit)
        except ValueError:
            raise ValueError("Check charges (1 to 40), reach (1 to 600) and radius (1 to 400).") from None

    def tell(self, text, color=MUTED):
        self.status.configure(text=text, fg=color)

    def invalidate(self, *_):
        self.focus = self.charge_drag = None
        self.history.clear()
        self.stop_placing()
        if self.route is not None:
            self.route = None
            self.highlight = None
            self.tab = "Markers"
            self.tell("Map changed. Calculate again to update the route.", GOLD)
            self.refresh()

    def fit_map(self):
        self.view = None
        self.draw()

    def draw(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if min(w, h) < 70:
            return
        self.canvas.delete("all")
        have_map = self.survey.markers or self.survey.start or self.survey.background is not None
        if not have_map:
            self.canvas.create_text(w/2, h/2-75, text="Scout a Grand Expedition",
                                    fill=PAPER, font=("Segoe UI", 19, "bold"))
            self.canvas.create_text(w/2, h/2-14, text="Open the centered map and keep the zoom fixed.\n"
                "Paste a map with Ctrl+V, add screenshots or record with F7.\n"
                "Capture reward lists to compare their value in Exalted Orbs.",
                font=("Segoe UI", 11), justify="center", fill=MUTED)
            self.canvas.create_text(w/2, h/2+68, text="Try a 13-remnant route  →",
                                    fill=AQUA, font=("Segoe UI", 11, "bold"), tags="example")
            self.canvas.tag_bind("example", "<Button-1>", lambda e: self.screenshot_example())
        try:
            radius = self.settings().radius
        except ValueError:
            radius = 40
        self.view = self.view or fit((w, h), self.survey, self.route, radius)
        if have_map:
            picking = self.start_action is not None
            img = map_image((w,h), self.survey, self.route, radius, self.view, self.highlight,
                            self.terrain.get() or self.original or picking, labels=self.labels.get(), focus=self.focus,
                            circles=self.circles.get(), original=self.original or picking)
            self.photo = ImageTk.PhotoImage(img)
            self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        if self.ruler:
            x, y = self.view.screen(self.ruler[0])
            self.canvas.create_oval(x-5, y-5, x+5, y+5, fill=GOLD)

    def show_tab(self, tab):
        self.tab = tab
        self.focus = None
        self.refresh()

    def refresh(self):
        survey, route = self.survey, self.route
        self.sync_overlay()
        ids = names(survey.markers)
        mode = self.mode.get()
        chests = mode == CHESTS
        self.currency_note.configure(text=currency_text(survey.markers, route, chest_only=chests))
        self.detonator_style()
        profit_mode = mode in MONEY_MODES
        known = sum(bool(m.offers or (m.value_ex if profit_mode else m.override) is not None)
                    for m in survey.markers if m.kind == "Remnant")
        if chests:
            total = sum(m.kind in CURRENCY for m in survey.markers)
            title = f"{len(route.choices)} / {total} chests" if route else CHESTS
            summary = (f"{chest_points(route.score)}   •   {len(route.steps)}/{self.charges.get()} charges\n"
                       if route else "")
            self.summary.config(text=title, fg=AQUA if route else LILAC)
            self.tally.config(text=summary + f"Regular = 1 point   •   Shiny = {self.profit.shiny_weight:g} points")
        elif route and profit_mode:
            self.summary.config(text=f"Est. profit   {route.net_profit:,.2f} ex", fg=AQUA if route.net_profit >= 0 else GOLD)
            focus = strategy_text(route, mode)
            self.tally.config(text=(focus + "\n" if focus else "")
                              + f"{route.priced_total:,.2f} quoted + {route.estimated_loot:,.2f} estimated"
                              f" − {route.cost:g} cost (ex)\n{len(route.steps)}/{self.charges.get()} charges"
                              f"    •    {route.remnants}/{len(ids)} remnants")
        elif route:
            self.summary.config(text=f"{route.remnants} / {len(ids)} remnants", fg=LILAC)
            self.tally.config(text=f"{len(route.steps)} / {self.charges.get()} charges   •   {route.priced_total:.2f} ex priced   •   {route.score:.1f} pts")
        else:
            self.summary.config(text=mode if profit_mode else f"{len(ids)} remnants", fg=LILAC)
            self.tally.config(text=f"{known}/{len(ids)} remnants with rewards or values   •   {len(survey.markers)} markers")
        if len(self.prices) == 1:
            quote_note = "No market quotes yet"
        else:
            quote_note = f"{len(self.prices)} quotes" + (" · partial" if self.missing else "")
        self.price_note.config(text="Change shiny chest weight  ↗" if chests else f"{self.league}   /   {quote_note}  ↗")
        for tab, widget in self.tabs.items():
            widget.configure(bg=BUTTON if tab == self.tab else PANEL, fg=AQUA if tab == self.tab else MUTED)
        self.rows.delete(*self.rows.get_children())
        self.targets = {}
        self.rows.configure(displaycolumns=("number", "name") if self.tab == "Route" and route
                            and not profit_mode and not chests and not route.priced_total else ("number", "name", "price"))
        if self.tab == "Route" and route:
            for j, step in enumerate(route.steps):
                text = step_text(step, survey, route, ids)
                row = self.rows.insert("", "end", values=(f"{j+1:02d}", text, step_value(step, route)),
                                       tags=("on" if step.hits else "off",))
                self.targets[row] = max(step.hits, key=lambda i: (i in ids, route.choices[i].bonus), default=None)
        elif self.tab == "Markers":
            order = list(ids) + [i for i in range(len(survey.markers)) if i not in ids]
            if chests:
                order.sort(key=lambda i: survey.markers[i].kind not in CURRENCY)
            for i in order:
                marker = survey.markers[i]
                chosen = route and i in route.choices
                p = route.choices[i] if chosen else pick(marker, self.prices, self.mode.get(), profit=self.profit)
                text = description(i, marker, p, ids)
                if i in ids:
                    text = text.removeprefix(ids[i]).strip()
                if marker.avoid:
                    value = "Avoid"
                elif chests:
                    value = chest_points(p.points) if marker.kind in CURRENCY else "Ignored"
                elif profit_mode:
                    value = ("~" if p.price is None or p.bonus else "") + f"{p.points:.2f} ex"
                else:
                    value = f"{p.price:.2f} ex" if p.price is not None else f"{p.points:g} pts"
                tag = "on" if chosen else "off" if route or i not in ids else "stone"
                row = self.rows.insert("", "end", values=(ids.get(i, ""), text, value), tags=(tag,))
                self.targets[row] = i
        note = ("Right-click to add a marker or set the detonator. Drag a marker to correct its position. "
                "Scroll to zoom. Double-click to edit.")
        if survey.start is None and (survey.markers or survey.background is not None):
            note = "No detonator found. Choose Set detonator, then click its position on the screenshot."
        elif chests:
            note = ("Only regular and shiny currency chests score. Stars mark shiny chests. "
                    "Double-click a chest to change its type. Adjust the shiny weight in Profit & prices.")
        elif survey.unmatched:
            note = f"{len(survey.unmatched)} unplaced reward lists. Double-click a remnant to attach one."
        elif profit_mode:
            unread = sum(not m.offers and m.value_ex is None and not m.avoid
                         for m in survey.markers if m.kind == "Remnant")
            unquoted = sum(o.value(self.prices) is None for m in survey.markers
                           if m.value_ex is None and not m.avoid for o in m.offers)
            note = f"{unread} unread remnants   •   {unquoted} unpriced offers\n" if survey.markers else ""
            if mode == LOW:
                note += "Collect the highest combined value of rare and regular currency chests. Other loot breaks ties."
            elif mode == MID:
                note += "Take the best stack at each remnant. Capture reward lists for prices. Rune bonuses are off."
            elif mode == HIGH:
                forgone = sum(p.forgone_quote for p in route.choices.values()) if route else 0
                if forgone:
                    note += (f"High gives up {forgone:,.2f} ex in quoted stacks for rune bonuses. "
                             "Choose Mid to prioritize stacks.")
                elif route:
                    note += "★ counts later packs at remnants and flags. Actual rarity varies. Check gold borders."
                else:
                    note += "Spread gold-bordered runes to later packs first. Capture gold borders and add runic flags."
            else:
                note += "Compare all loot by value. Choose High for rune bonuses, Mid for runic rewards or Low for chests."
            note += "\n~ includes estimates. Adjust in Profit & prices."
        elif mode == "Normal map":
            note = "Runic monster flags come first for tablets and logbooks. Right-click the map to add missing flags."
        elif route:
            note = ("Small rings mark currency. Mint means covered, orange means skipped. Stars mark rare chests. "
                    "Click a number to inspect a step. Drag it to move the charge.")
        self.detail.configure(text=note)
        self.draw()

    def select_row(self, event=None):
        selected = self.rows.selection()
        if selected and selected[0] in self.targets:
            if self.tab == "Route" and self.route:
                self.focus = self.rows.index(selected[0])
                step = self.route.steps[self.focus]
                step_label = step_text(step, self.survey, self.route, names(self.survey.markers))
                self.tell(f"Charge {self.focus+1} of {len(self.route.steps)}    •    " + step_label, GOLD)
                if len(step.hits) > 1:
                    self.highlight = self.targets[selected[0]]
                    self.detail.configure(text=f"Charge {self.focus+1} covers\n" + step_label.replace("  +  ", "\n"))
                    self.draw()
                    return
            self.highlight = self.targets[selected[0]]
            if self.highlight is not None:
                m = self.survey.markers[self.highlight]
                choice = self.route.choices.get(self.highlight) if self.route else None
                slots = slot_text(m, choice)
                text = f"{m.source}   {slots}\n" if slots else ""
                if m.offers:
                    if choice and choice.offer:
                        text += ("Unpriced " if choice.price is None and not choice.manual else "Take ") + choice.offer.label
                        if choice.price is not None:
                            text += f"   {choice.price:.2f} ex"
                    else:
                        text += "   /   ".join(o.label for o in m.offers[:2])
                        if len(m.offers) > 2:
                            text += f"  ·  Edit to see all {len(m.offers)} offers."
                elif m.slots:
                    text += f"{len(possibilities(m.slots))} potential recipes. Open the list to verify."
                else:
                    text += KINDS[m.kind] + ". Double-click to edit."
                if choice and m.kind == "Remnant":
                    if choice.inherited:
                        text += "\nInherits " + " + ".join(choice.inherited)
                    tip = rune_note(m, choice, self.mode.get())
                    if tip:
                        text += "\n" + tip
                    elif choice.bonus:
                        text += f"\n★ {choice.carry} → {choice.later} later remnants (+~{choice.bonus:.2f} ex)."
                elif choice and choice.inherited:
                    text = "Runic monster pack. Inherits " + " + ".join(choice.inherited)
                self.detail.configure(text=text)
            else:
                self.detail.configure(text="This link keeps the next marker within placement range.")
            self.draw()

    def hit(self, event):
        pos = event.x, event.y
        visible = [(math.dist(self.view.screen(m.pos), pos), i) for i,m in enumerate(self.survey.markers)]
        if self.survey.start:
            visible.append((math.dist(self.view.screen(self.survey.start), pos), -1))
        return min(visible)[1] if visible and min(visible)[0] < 16 else None

    def charge_at(self, event):
        if not self.route or self.tab != "Route":
            return None
        nearby = [(math.dist(self.view.screen(p), (event.x, event.y)), j)
                  for j,p in enumerate(self.route.centers) if self.focus is None or abs(self.focus-j) <= 1]
        if nearby and min(nearby)[0] < 18:
            return min(nearby)[1]
        return None

    def stop_placing(self):
        self.placing = False
        self.start_action = None
        self.detonator_style()
        self.charge_drag = None
        self.place.configure(text="Place charges", bg=BUTTON, fg=PAPER)
        self.canvas.configure(cursor="")
        self.canvas.delete("preview")

    def detonator_style(self):
        picking = self.start_action is not None
        missing = self.survey.start is None and (self.survey.markers or self.survey.background is not None)
        self.detonator.configure(text="Cancel start" if picking else "Set detonator",
                                 bg=GOLD if picking or missing else BUTTON, fg=BG if picking or missing else PAPER)

    def choose_detonator(self, action="manual"):
        if self.busy:
            return
        if self.start_action is not None and action == "manual":
            self.cancel()
            return
        self.stop_placing()
        self.ruler = self.drag = None
        self.start_action = action
        self.detonator_style()
        self.canvas.configure(cursor="crosshair")
        self.canvas.focus_set()
        if self.survey.background is not None:
            size = self.canvas.winfo_width(), self.canvas.winfo_height()
            self.view = fit(size, self.survey, self.route, 0, full_image=True)
        self.draw()
        self.tell("Click the detonator on the map. Scroll to zoom. Press Esc to cancel.", GOLD)

    def set_detonator(self, point):
        action = self.start_action
        self.survey.set_detonator(point)
        self.ruler = self.drag = None
        self.invalidate()
        self.refresh()
        self.tell("Detonator set. Check the gold START marker, then calculate a route.", AQUA)
        if action == "calculate":
            self.calculate()
        elif action == "place":
            self.toggle_place()

    def toggle_place(self):
        if self.busy:
            return
        if self.placing:
            self.stop_placing()
            self.tell("Finished placing charges.")
            return
        if not self.survey.start:
            self.choose_detonator("place")
            return
        self.stop_placing()
        self.placing = True
        self.ruler = None
        self.place.configure(text="Done placing", bg=AQUA, fg=BG)
        self.canvas.configure(cursor="crosshair")
        self.all_steps()
        self.tell("Click to add a charge. Drag a number to move it. Red means out of range or excluded. Ctrl+Z undoes an edit.", GOLD)

    def positions(self):
        return list(self.route.centers) if self.route else []

    def score_positions(self, positions):
        return evaluate_placements(self.survey.start, self.survey.markers,
                                   self.settings(), self.prices, positions)

    def change_positions(self, positions, remember=True):
        try:
            route = self.score_positions(positions) if positions else None
        except ValueError as exc:
            self.refresh()
            self.tell(str(exc), GOLD)
            return
        if remember:
            self.history.append(self.route)
        self.route = route
        self.all_steps()
        count = len(positions)
        if count:
            coverage = (f"{len(route.choices)} currency chests" if route.chest_only else f"{route.remnants} remnants")
            self.tell(f"{count} of {self.charges.get()} charges placed. {coverage} covered. Check the circles in game.", AQUA)
        else:
            self.tell("No charges placed. Use Place charges or calculate a route.")

    def undo_charge(self, event=None):
        if self.busy or (event and isinstance(event.widget, tk.Entry)):
            return
        if self.history:
            self.route = self.history.pop()
            self.all_steps()
            self.tell("Restored the previous placements.")
        else:
            self.tell("No placement edits to undo.")

    def clear_charges(self):
        if not self.busy and self.route:
            self.change_positions([])

    def preview(self, event):
        canvas = self.canvas
        canvas.delete("preview")
        if self.busy or not self.view or (not self.placing and self.charge_drag is None):
            return
        try:
            settings = self.settings()
        except ValueError:
            return
        pts = self.positions()
        p = self.view.world(event.x, event.y)
        if self.charge_drag is None:
            if self.charge_at(event) is not None:
                return
            index = len(pts)
            pts.append(p)
        else:
            index = self.charge_drag[0]
            pts[index] = p
        try:
            plan = self.score_positions(pts)
            color = AQUA
            caption = f"{index+1}   /   {len(plan.steps[index].hits)} new targets"
            if plan.net_profit is not None:
                caption += f"   /   Estimated profit {plan.net_profit:,.2f} ex"
            elif plan.chest_only:
                caption += f"   /   {chest_points(plan.score)}"
        except ValueError as exc:
            color = "#ff735f"
            caption = str(exc)
        self.tell(caption, color)
        for center in ([pts[index-1] if index else self.survey.start] + pts[index+1:index+2]):
            x, y = self.view.screen(center)
            r = settings.reach*self.view.scale
            canvas.create_oval(x-r,y-r,x+r,y+r,outline=PAPER,dash=(5,4),tags="preview")
            canvas.create_line(x,y,event.x,event.y,fill=color,width=3,tags="preview")
        r = settings.radius*self.view.scale
        x,y = event.x,event.y
        canvas.create_oval(x-r,y-r,x+r,y+r,outline=BG,width=5,tags="preview")
        canvas.create_oval(x-r,y-r,x+r,y+r,outline=color,width=2,tags="preview")
        canvas.create_oval(x-5,y-5,x+5,y+5,fill=color,outline=BG,width=2,tags="preview")

    def press(self, event):
        if self.busy or not self.view:
            return
        self.canvas.focus_set()
        if self.start_action is not None:
            self.set_detonator(self.view.world(event.x, event.y))
            return
        if self.ruler is not None:
            self.ruler.append(self.view.world(event.x, event.y))
            if len(self.ruler) == 2:
                distance = math.dist(*self.ruler)
                self.ruler = None
                self.tell(f"Measured {distance:.1f} map pixels. Enter this distance in Reach or Radius.")
            self.draw()
            return
        charge = self.charge_at(event)
        if charge is not None:
            self.charge_drag = (charge, event.x, event.y)
            return
        if self.placing:
            self.canvas.delete("preview")
            self.change_positions(self.positions() + [self.view.world(event.x, event.y)])
            return
        index = self.hit(event)
        self.drag = (index, event.x, event.y, self.view)
        if index is not None and index >= 0:
            self.highlight = index
            self.show_tab("Markers")
            row = next(r for r,j in self.targets.items() if j == index)
            self.rows.selection_set(row)
            self.rows.see(row)

    def move(self, event):
        if self.charge_drag is not None:
            self.preview(event)
            return
        if not self.drag or self.busy:
            return
        index, x, y, view = self.drag
        if math.hypot(event.x-x, event.y-y) < 3:
            return
        if index is None:
            self.view = View(view.scale, view.left+event.x-x, view.top+event.y-y)
        else:
            point = view.world(event.x, event.y)
            if index == -1:
                self.survey.set_detonator(point)
            else:
                self.survey.markers[index].pos = point
            self.invalidate()
        self.draw()

    def release(self, event):
        if self.charge_drag is not None:
            index, x, y = self.charge_drag
            self.charge_drag = None
            self.canvas.delete("preview")
            if math.hypot(event.x-x, event.y-y) < 4:
                if self.focus == index:
                    self.all_steps()
                else:
                    self.focus_step(index)
            else:
                updated = self.positions()
                updated[index] = self.view.world(event.x, event.y)
                self.change_positions(updated)
        self.drag = None

    def zoom(self, event):
        if self.view and not self.busy and self.charge_drag is None:
            x, y = self.view.world(event.x, event.y)
            scale = min(8, max(.08, self.view.scale * (1.18 if event.delta > 0 else 1/1.18)))
            self.view = View(scale, event.x-x*scale, event.y-y*scale)
            self.draw()

    def measure(self):
        if not self.busy:
            self.stop_placing()
            self.ruler = []
            self.tell("Click two points on the map. Press Esc to cancel.", GOLD)

    def cancel(self):
        if self.start_action is not None:
            self.stop_placing()
            self.draw()
            self.tell("Detonator unchanged.")
            return
        if self.full:
            self.toggle_full()
            return
        self.stop_placing()
        if self.focus is not None:
            self.all_steps()
        self.ruler = None
        if self.busy in ("Recording", "Importing"):
            self.stop.set()
            self.solve_after = False
        self.tell("Ready.")
        self.draw()

    def context(self, event):
        if self.busy or not self.view:
            return
        p = self.view.world(event.x, event.y)
        def place(kind):
            self.survey.markers.append(Marker(p, kind, source="Manual"))
            self.invalidate()
            self.refresh()
        menu = tk.Menu(self.root, tearoff=False)
        charge = self.charge_at(event)
        if charge is not None:
            pts = self.positions()
            menu.add_command(label=f"Remove charge {charge+1}", command=lambda: self.change_positions(
                pts[:charge]+pts[charge+1:]))
            menu.add_command(label=f"Keep through charge {charge+1}", command=lambda: self.change_positions(
                pts[:charge+1]))
            menu.add_separator()
        if self.survey.start:
            menu.add_command(label="Place next charge here", command=lambda: self.change_positions(self.positions()+[p]))
        menu.add_command(label="Set detonator here", command=lambda: self.set_detonator(p))
        for k, title in KINDS.items():
            menu.add_command(label="Add "+title.lower(), command=lambda kind=k: place(kind))
        menu.tk_popup(event.x_root, event.y_root)

    def double(self, event):
        if self.busy or not self.view or self.placing or self.charge_at(event) is not None:
            return
        self.highlight = self.hit(event)
        self.edit_selection()

    def dialog(self, title):
        window = tk.Toplevel(self.root)
        window.configure(bg=PANEL, padx=20, pady=16)
        window.title(title)
        window.transient(self.root)
        window.grab_set()
        def place():
            if window.winfo_exists():
                x = min(self.root.winfo_rootx()+70, window.winfo_screenwidth()-window.winfo_reqwidth()-20)
                y = min(self.root.winfo_rooty()+45, window.winfo_screenheight()-window.winfo_reqheight()-82)
                window.geometry(f"+{max(0,x)}+{max(0,y)}")
        window.after_idle(place)
        return window

    def edit_selection(self):
        if self.busy or self.highlight is None or self.highlight < 0:
            return
        i = self.highlight
        m = self.survey.markers[i]
        win = self.dialog("Edit marker")
        label(win, KINDS[m.kind], LILAC, 15, True).pack(anchor="w")
        offers = list(m.offers)
        choice = self.route.choices.get(i) if self.route else None
        borders = []
        if m.kind == "Remnant":
            label(win, slot_text(m, choice) or "No rune strip read yet", MUTED,
                  wraplength=525, justify="left").pack(anchor="w", pady=5)
            label(win, "Gold borders   ·   Select up to two slot numbers or known runes.", GOLD).pack(anchor="w")
            controls = tk.Frame(win, bg=PANEL)
            controls.pack(anchor="w", pady=5)
            def border_name(value):
                return "Slot " + value if value.isdecimal() else value
            for value in (m.marked + ("None", "None"))[:2]:
                box = ttk.Combobox(controls, width=12, state="readonly",
                                   values=["None", *[f"Slot {j}" for j in range(1,11)], *RUNE_WEIGHT])
                box.set(border_name(value))
                box.pack(side="left", padx=(0, 6))
                borders.append(box)
            def restore():
                for box, j in zip(borders, (m.crown, m.second_crown)):
                    box.set(f"Slot {j+1}" if j >= 0 else "None")
            button(controls, "Use scan", restore).pack(side="left")
            if choice:
                tip = rune_note(m, choice, self.mode.get())
                if tip:
                    label(win, tip, AQUA, wraplength=490, justify="left").pack(anchor="w", pady=(1, 4))
        if offers:
            table = tk.Frame(win, bg=PANEL)
            table.pack(fill="x", pady=3)
            listing = tk.Listbox(table, bg=BG, fg=PAPER, height=min(len(offers), 5), width=54,
                                 borderwidth=0, font=("Segoe UI", 10), selectbackground=BUTTON)
            scroll = ttk.Scrollbar(table, orient="vertical", command=listing.yview)
            listing.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            listing.pack(side="left", fill="x", expand=True)
            for o in offers:
                val = o.value(self.prices)
                selected = choice is not None and choice.offer == o
                price = "Unpriced" if val is None else f"{val:.2f} ex"
                transfer = " + ".join(m.transfers(o)) if self.mode.get() in (PROFIT, HIGH) else ""
                listing.insert("end", ("✓ " if selected else "  ") + f"{o.label}    {price}"
                               + (f"   ★ {transfer}" if transfer else ""))
                if selected:
                    listing.itemconfigure("end", fg=AQUA)
                    listing.see("end")
        attach = None
        if self.survey.unmatched and m.kind == "Remnant":
            label(win, "Attach a reward list", MUTED).pack(anchor="w", pady=(8, 2))
            attach = ttk.Combobox(win, width=58, state="readonly", values=[
                "Keep current choices", *[" / ".join(o.label for o in g) for g in self.survey.unmatched]])
            attach.current(0)
            attach.pack(anchor="w")
        custom = tk.StringVar()
        if m.kind == "Remnant":
            label(win, "Replace choices with one reward, e.g. 2x Chaos Orb", MUTED).pack(anchor="w", pady=(10,3))
            entry(win, custom, 44).pack(anchor="w", ipady=4)
        profit_mode = self.mode.get() in MONEY_MODES
        chest_only = self.mode.get() == CHESTS
        shiny = None
        if m.kind in CURRENCY:
            shiny = tk.BooleanVar(value=m.kind == "Gold")
            check(win, "Shiny currency chest", shiny).pack(anchor="w", pady=6)
        value = m.value_ex if profit_mode else m.override
        prompt = ("Total value in ex, including any rune bonus. Blank uses automatic pricing."
                  if profit_mode else "Fixed score in points. Leave blank for automatic scoring.")
        amount = tk.StringVar(value="" if value is None else f"{value:g}")
        if not chest_only:
            label(win, prompt, MUTED).pack(anchor="w", pady=(10,3))
            entry(win, amount, 20).pack(anchor="w", ipady=4)
        else:
            label(win, f"Only currency chests score. A shiny chest counts as {self.profit.shiny_weight:g} regular chests.",
                  MUTED).pack(anchor="w", pady=4)
        avoid = tk.BooleanVar(value=m.avoid)
        check(win, "Avoid this marker, including overlapping circles", avoid).pack(anchor="w", pady=8)
        def finish(remove=False, reset=False):
            if remove:
                del self.survey.markers[i]
            elif reset:
                self.survey.markers[i] = Marker(m.pos, avoid=m.avoid)
                self.survey._previous_panel = b""
                self.survey._last_offers = ()
            else:
                try:
                    value = float(amount.get().replace(",", ".")) if amount.get().strip() else None
                    if value is not None and not 0 <= value <= 1e9:
                        raise ValueError
                except ValueError:
                    messagebox.showerror("Score", "Use a nonnegative number.", parent=win)
                    return
                if custom.get():
                    reward = read_reward(custom.get())
                    if not reward:
                        messagebox.showerror("Reward", "Use a known recipe and quantity, or enter a fixed score.", parent=win)
                        return
                    m.offers, m.source = (reward,), "Manual"
                elif attach and attach.current() > 0:
                    m.offers = self.survey.unmatched.pop(attach.current()-1)
                    m.source = "Manual"
                if shiny is not None and shiny.get() != (m.kind == "Gold"):
                    m.kind = "Gold" if shiny.get() else "Chest"
                    m.source = "Manual"
                if profit_mode:
                    m.value_ex = value
                elif not chest_only:
                    m.override = value
                if borders:
                    selected = tuple(dict.fromkeys(box.get().removeprefix("Slot ") for box in borders
                                                    if box.get() != "None"))
                    detected = tuple(str(j+1) for j in (m.crown, m.second_crown) if j >= 0)
                    m.frames = None if selected == detected else selected
                m.avoid = avoid.get()
            self.survey.last_bar = None
            win.destroy()
            self.highlight = None
            self.invalidate()
            self.refresh()
        button(win, "Remove", lambda: finish(True)).pack(side="left")
        if m.kind == "Remnant":
            button(win, "Clear after reroll", lambda: finish(reset=True)).pack(side="left", padx=6)
        button(win, "Apply", finish, AQUA).pack(side="right")

    def sync_overlay(self):
        ready = not self.busy and self.route and self.route.steps and self.survey.start is not None
        self.overlay.set_route(self.route if ready else None)
        on = self.overlay.enabled
        self.overlay_button.configure(text="Hide in game   F6" if on else "Show in game   F6",
                                      state="normal" if ready else "disabled",
                                      bg=AQUA if on else BUTTON, fg=BG if on else PAPER)

    def toggle_overlay(self):
        self.overlay.toggle()
        self.sync_overlay()
        if self.overlay.enabled:
            self.tell("Return to PoE 2. Open the Tab map and press F7 to align the route. F6 hides it.", AQUA)
        else:
            self.tell("Game overlay off. Press F6 in PoE 2 to show the route again.")

    def overlay_help(self):
        messagebox.showinfo("Game overlay",
            "Calculate a route or place charges, then switch to PoE 2 in windowed or borderless mode. "
            "The guide hides when you switch apps. Clicks pass through to the game.\n\n"
            "F6 shows or hides the compact route.\n\n"
            "F7 reads one view of the open Tab map. Stand still and use the same zoom as your survey. "
            "The planner needs at least three matching icons. Crosshairs mark charge centers. "
            "Toggle Circles in the planner to show or hide blast radii.\n\n"
            "The guide stays fixed. Press F7 again after moving or panning. "
            "If matching fails, point at the detonator icon on the Tab map and press Shift+F7 to pin START. "
            "Manual alignment assumes a full game screenshot at the same map zoom.\n\n"
            "F9 shows the next charge. Shift+F9 goes back. Home shows the whole route. "
            "Check each blast in the game and place the charge yourself.", parent=self.root)

    def set_busy(self, task=""):
        self.busy = task
        self.sync_overlay()
        state = "disabled" if task else "normal"
        if task:
            self.stop_placing()
        for w in [self.record, self.add, self.detonator, self.more, self.toggle, self.place, self.undo,
                  self.paste, self.pricing, *self.inputs]:
            w.configure(state=state)
        self.choice.configure(state="disabled" if task else "readonly")
        self.solve.configure(state="disabled" if task in ("Calculating", "Pricing", "Screenshot", "Currency") else "normal")
        self.solve.configure(text="Stop and calculate" if task in ("Recording", "Importing") else "Calculate best route")

    def worker(self, task, function):
        self.set_busy(task)
        self.stop = threading.Event()
        def work():
            try:
                self.events.put((task, function()))
            except Exception as exc:
                self.events.put(("Error", str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def record_new(self):
        from .capture import live_frames
        self.clear(keep_count=not (self.survey.frames or self.survey.markers or self.survey.start))
        automatic = self.auto.get()
        self.tell("Return to PoE 2 and open the centered map. " +
                  ("Automatic capture is on." if automatic else "Tap F7 for each view.") +
                  " F9 stops and calculates.", GOLD)
        self.scan("Recording", lambda: live_frames(self.stop, automatic))

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Add overlapping map images or a scouting clip",
            filetypes=[("Screenshots and clips", "*.png *.jpg *.jpeg *.bmp *.webp *.mp4 *.mkv *.mov *.avi *.webm")])
        if paths:
            if (len(paths) == 1 and Path(paths[0]).suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp")
                    and not self.survey.markers and self.survey.start is None):
                # Preserve the image for manual placement even if the scan finds no icons.
                self.attach_screenshot(lambda: next(file_frames(paths, self.stop)))
                return
            self.tell("Reading screenshots and matching shared markers. Esc stops the import.", GOLD)
            self.scan("Importing", lambda: file_frames(paths, self.stop))

    def choose_map_image(self):
        path = filedialog.askopenfilename(title="Use a clear Tab map as the background",
            filetypes=[("Game screenshot", "*.png *.jpg *.jpeg *.bmp *.webp")])
        if path:
            self.attach_screenshot(lambda: next(file_frames([path], self.stop)))

    def rescan_currency(self):
        if self.busy:
            return
        survey = copy(self.survey)
        survey.markers = [copy(m) for m in survey.markers]
        self.tell("Checking the map for missed currency chests…")
        def work():
            survey.rescan_currency()
            return survey
        self.worker("Currency", work)

    def paste_map(self, event=None):
        if self.busy or (event and isinstance(event.widget, (tk.Entry, ttk.Combobox))):
            return
        try:
            image = ImageGrab.grabclipboard()
        except OSError as exc:
            self.tell(f"Cannot read the clipboard. {exc}", GOLD)
            return
        if not isinstance(image, Image.Image):
            self.tell("Copy a screenshot with Win+Shift+S or use Map menu → Use map screenshot.", GOLD)
            return
        self.attach_screenshot(lambda: np.asarray(image.convert("RGB"))[:, :, ::-1].copy(),
                               extend=bool(self.survey.markers and not self.route))
        return "break"

    def attach_screenshot(self, obtain, *, extend=False):
        existing = self.survey
        self.tell("Matching the screenshot to the map…")
        def work():
            survey = copy(existing)
            survey.markers = [copy(m) for m in existing.markers]
            survey.unmatched = list(existing.unmatched)
            if extend:
                survey.process(obtain())
                if survey.skipped > existing.skipped:
                    raise ValueError("Cannot join this view. Keep the same zoom and include three shared icons.")
            else:
                survey.set_map_image(obtain())
            return survey
        self.worker("Screenshot", work)

    def scan(self, task, stream):
        self.solve_after = False
        self.invalidate()
        self.view = self.highlight = self.ruler = None
        def work():
            survey = copy(self.survey)
            survey.markers = [copy(m) for m in survey.markers]
            survey.unmatched = list(survey.unmatched)
            def preview():
                snapshot = copy(survey)
                snapshot.markers = [copy(m) for m in survey.markers]
                snapshot.unmatched = list(survey.unmatched)
                self.events.put(("Frame", snapshot))
            for frame in stream():
                survey.process(frame)
                preview()
            return survey
        self.worker(task, work)

    def count_set(self, *_):
        # A manual entry, saved count or first successful read applies to this map.
        self.read_count = False

    def check_automatically(self):
        self.updates.start()
        self.root.after(60000, self.check_automatically)

    def check_updates(self):
        self.updates.start(manual=True)
        self.manual_check = self.updates.worker is not None
        if self.manual_check:
            self.tell(self.updates.message())
        else:
            messagebox.showinfo("Expedition Planner", self.updates.message(), parent=self.root)

    def poll(self):
        if self.updates.poll():
            if self.manual_check:
                self.manual_check = False
                messagebox.showinfo(f"Expedition Planner {updates.VERSION}", self.updates.message(),
                                    parent=self.root)
                if not self.busy:
                    self.tell(self.updates.message())
            elif not self.busy and self.updates.has_update():
                self.tell(self.updates.message(), AQUA)
        if self.busy == "Recording" and not self.stop.is_set():
            from .capture import foreground, held
            if held(0x78) and foreground():
                self.calculate()
        while not self.events.empty():
            kind, data = self.events.get()
            if kind in ("Frame", "Screenshot") and self.read_count and data.charges is not None:
                self.charges.set(str(data.charges))
            if kind == "Frame":
                self.survey = data
                self.view = None
                self.refresh()
                self.tell(f"{data.frames} views   /   {data.skipped} without alignment   /   "
                          f"{data.panels} lists read   /   F9 to calculate, Esc to finish without calculating.", GOLD)
                continue
            self.set_busy()
            if kind == "Error":
                self.tell(data, GOLD)
            elif kind == "Currency":
                if data.markers == self.survey.markers:
                    self.tell("No additional currency chests found.")
                    continue
                added = len(data.markers) - len(self.survey.markers)
                self.survey = data
                if self.route:
                    self.route = self.score_positions(self.route.centers)
                self.history = [self.score_positions(p.centers) if p else None for p in self.history]
                self.refresh()
                self.tell(f"Updated currency readings. Added {added} chests. Calculate again to compare routes.", AQUA)
            elif kind == "Screenshot":
                self.survey = data
                self.terrain.set(True)
                self.view = self.focus = self.highlight = self.ruler = None
                self.all_steps()
                if data.start_mismatch:
                    self.tell("The screenshot shows a different detonator. Check START or choose Set detonator to move it.", GOLD)
                elif not data.start:
                    self.tell("No detonator found. Choose Set detonator and click its position on the screenshot.", GOLD)
                elif self.route:
                    self.tell("Matched the screenshot. Your existing placements and offers were kept.", AQUA)
                else:
                    self.tell("Check the start and charge count. Calculate a route or use Place charges.", AQUA)
            elif kind in ("Importing", "Recording"):
                self.survey = data
                self.view = None
                self.refresh()
                counter = f"HUD shows {data.charges} charges." if data.charges else "Check charge count."
                self.tell(data.error or f"{data.frames} views   /   {data.skipped} without alignment   /   "
                          f"{data.panels} lists read. {counter} Verify the start, reach and radius.")
                if self.solve_after:
                    self.calculate()
            elif kind == "Calculating":
                candidate, bound, quotes = data
                self.reprice(quotes)
                kept = self.route and candidate.priority and self.route.priority > candidate.priority
                if self.route:
                    self.history.append(self.route)
                if not kept:
                    self.route = candidate
                self.highlight = self.view = self.focus = None
                self.show_tab("Route")
                if not self.route.steps:
                    self.tell("No scoring target in reach. Check the settings, exclusions and reward values.", GOLD)
                else:
                    if self.route.chest_only:
                        result = ("Kept your higher scoring route." if kept else "Best chest route found.")
                        result += f" Total of {chest_points(self.route.score)}."
                    elif self.mode.get() in MONEY_MODES:
                        if kept:
                            result = "Kept your previous route. It ranks higher for this strategy."
                        elif self.mode.get() == HIGH and not self.route.profit_rank[0]:
                            result = "No rune transfer found. Check gold borders and runic flags."
                        elif self.mode.get() == MID and not self.route.priced_total:
                            result = "No quoted rewards on this route. Capture the lists or enter values."
                        elif self.mode.get() in (HIGH, MID, LOW):
                            result = f"Best route found for {self.mode.get()}."
                        elif not self.route.priced_total:
                            result = "No quoted loot on this route. Check the estimates in Profit & prices."
                        else:
                            result = "Best estimated profit found. Review any unpriced offers."
                    elif self.mode.get() == "Most currency":
                        result = "Currency chests first. Rare chests break ties."
                    else:
                        result = ("Maximum remnant count at these settings." if bound == self.route.remnants
                                  else "Best route found in the search.")
                    self.tell(result+" Verify the start, distances and terrain in game.", AQUA)
            elif kind == "Pricing":
                self.reprice(data)
                self.refresh()
                self.tell("Some prices are missing or cached. Check the league, then calculate again." if self.missing
                          else f"Loaded {len(self.prices)} prices for {self.league}. Calculate again to compare routes.")
        if self.overlay.route and self.root.state() != "withdrawn":
            enabled = self.overlay.enabled
            try:
                self.overlay.poll(self.survey, float(self.radius.get()), self.circles.get())
            except Exception as exc:
                self.overlay.close()
                self.tell(f"Could not show the game overlay. {exc}", GOLD)
            if enabled != self.overlay.enabled:
                self.sync_overlay()
        self.root.after(25 if self.overlay.route else 55, self.poll)

    def reprice(self, quotes):
        self.prices, self.missing = quotes
        if self.route:
            self.route = self.score_positions(self.route.centers)
        self.history = [self.score_positions(p.centers) if p else None for p in self.history]

    def calculate(self):
        if self.busy in ("Recording", "Importing"):
            self.solve_after = True
            self.stop.set()
            self.tell("Finishing the current view before calculating.", GOLD)
            return
        if self.busy:
            return
        try:
            settings = self.settings()
        except ValueError as exc:
            self.tell(str(exc), GOLD)
            return
        s = self.survey
        if not s.markers:
            self.tell("No markers yet. Add a centered map screenshot, or right-click the map to add chests or remnants.", GOLD)
        elif settings.mode == CHESTS and not any(m.kind in CURRENCY and not m.avoid for m in s.markers):
            self.tell("No available currency chests. Right-click to add one, rescan currency or choose another strategy.", GOLD)
        elif not s.start:
            self.choose_detonator("calculate")
        else:
            refresh = (settings.mode in MONEY_MODES and self.defaults.auto_prices
                       and any(m.offers and not m.avoid and m.value_ex is None for m in s.markers))
            league = self.league
            quotes = (self.prices, self.missing)
            self.tell("Comparing currency chest routes…" if settings.mode == CHESTS else
                      "Checking poe.ninja and comparing routes…" if refresh else "Comparing routes and rewards…", AQUA)

            def solve():
                current = market_prices(league, refresh=refresh) if settings.mode in MONEY_MODES else quotes
                route = plan(s.start, s.markers, settings, current[0])
                bound = count_bound(s.start, s.markers, settings) if settings.mode == "Most remnants" else None
                return route, bound, current

            self.worker("Calculating", solve)

    def price_dialog(self):
        if self.busy:
            return
        win = self.dialog("Profit and prices")
        label(win, CHESTS, LILAC, 14, True).pack(anchor="w")
        weight = tk.Frame(win, bg=PANEL)
        weight.pack(anchor="w", pady=(3, 10))
        label(weight, "One shiny chest counts as").pack(side="left")
        multiplier = ttk.Combobox(weight, values=("3", "3.5", "4"), width=5, state="readonly")
        multiplier.set(f"{self.profit.shiny_weight:g}")
        multiplier.pack(side="left", padx=8)
        label(weight, "regular chests. This mode ignores prices.").pack(side="left")
        label(win, "Market prices", LILAC, 14, True).pack(anchor="w")
        label(win, "League on poe.ninja", MUTED).pack(anchor="w", pady=(6, 2))
        league = tk.StringVar(value=self.league)
        entry(win, league, 42).pack(ipady=4, anchor="w")
        auto = tk.BooleanVar(value=self.defaults.auto_prices)
        check(win, "Refresh quotes for all profit strategies", auto).pack(anchor="w", pady=(6, 0))
        label(win, "Only league and category go to poe.ninja. Quotes refresh hourly and expire after a day.",
              MUTED, justify="left").pack(anchor="w")
        label(win, "Estimates in Exalted Orbs", LILAC, 14, True).pack(anchor="w", pady=(14, 4))
        label(win, "Use your own averages. Set an estimate to zero to ignore it.",
              MUTED).pack(anchor="w", pady=(0, 7))
        grid = tk.Frame(win, bg=PANEL)
        grid.pack(fill="x")
        fields = {}
        for field, title in [("regular", "Regular currency chest"), ("rare", "Rare currency chest"),
                             ("unread", "Remnant with no priced offers"), ("mystery", "Mystery chest"),
                             ("monster", "Runic monster flag"), ("carry", "Max profit · Power per later remnant"),
                             ("juiced_base", "High · monster loot per remnant"),
                             ("juiced_carry", "High · Power per later pack"),
                             ("cost", "Total cost of one Expedition")]:
            col, row = divmod(len(fields), 5)
            label(grid, title).grid(row=row, column=col*2, sticky="w", padx=(22*col,8))
            fields[field] = tk.StringVar(value=f"{getattr(self.profit, field):g}")
            entry(grid, fields[field], 9).grid(row=row, column=col*2+1, pady=3, ipady=3)
        label(win, "Opulent uses 95% of Power. Other valued runes use 60%.\n"
              f"Save also makes {self.mode.get()} your starting mode.", MUTED,
              justify="left").pack(anchor="w", pady=7)

        def update(refresh=False):
            try:
                profit = Profit(shiny_weight=float(multiplier.get()),
                                **{k: float(v.get().replace(",", ".")) for k, v in fields.items()})
                defaults = Preferences(league.get().strip(), auto.get(), profit, self.mode.get())
                defaults.save()
            except ValueError:
                messagebox.showerror("Profit and prices", "Check the league and enter nonnegative amounts in ex.", parent=win)
                return
            except OSError as exc:
                messagebox.showerror("Cannot save preferences", str(exc), parent=win)
                return
            self.defaults, self.league, self.profit = defaults, defaults.league, profit
            win.destroy()
            self.reprice(market_prices(defaults.league))
            self.refresh()
            if refresh:
                self.tell("Checking poe.ninja prices…")
                self.worker("Pricing", lambda: market_prices(defaults.league, refresh=True))
            else:
                self.tell("Settings saved. Calculate again to compare routes.")
        actions = tk.Frame(win, bg=PANEL)
        actions.pack(fill="x")
        button(actions, "Cancel", win.destroy).pack(side="left")
        button(actions, "Save", update, AQUA).pack(side="right")
        button(actions, "Save & refresh prices", lambda: update(True)).pack(side="right", padx=8)

    def clear(self, *, keep_count=False):
        self.survey = Survey()
        self.stop_placing()
        self.history.clear()
        self.terrain.set(True)
        self.focus = None
        self.view = self.highlight = self.ruler = self.route = self.drag = None
        if not keep_count:
            self.mode.set(self.defaults.mode)
            self.profit = self.defaults.profit
            self.charges.set(str(Settings().count))
            self.read_count = True
        self.show_tab("Markers")
        self.tell("Add screenshots from one map. Use Set detonator to mark the start or right-click to add a marker.")

    def example(self):
        if not self.busy:
            self.open_map(ROOT / "barren_atoll.json")
            self.calculate()

    def screenshot_example(self):
        if not self.busy:
            self.open_map(ROOT / "example.json")

    def open_map(self, path=None):
        path = path or filedialog.askopenfilename(filetypes=[("Expedition map", "*.json")])
        if not path:
            return
        try:
            survey, settings = Survey.load(path, self.defaults.profit)
        except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
            self.tell(f"Cannot open this map. {exc}", GOLD)
            return
        self.clear()
        self.survey = survey
        self.charges.set(str(settings.count))
        self.reach.set(f"{settings.reach:g}")
        self.radius.set(f"{settings.radius:g}")
        self.profit = settings.profit
        self.mode.set(settings.mode)
        self.view = None
        if survey.saved_centers:
            self.change_positions(survey.saved_centers, remember=False)
            self.tell(f"Saved placements shown in {settings.mode}. Choose a strategy and calculate to compare routes.")
            return
        self.refresh()
        self.tell(f"Opened {Path(path).name}. Calculate to compare routes.")

    def save(self, include_image=False):
        path = filedialog.asksaveasfilename(filetypes=[("Expedition map", "*.json")], defaultextension=".json")
        if path:
            try:
                self.survey.save(path, self.settings(), self.route, include_image)
                self.tell("Saved the map and placements with the screenshot."
                          if include_image and self.survey.background is not None
                          else "Saved map data and placements without screen pixels.")
            except (OSError, ValueError) as exc:
                self.tell(str(exc), GOLD)

    def export(self, screenshot=False):
        if not self.route:
            self.tell("Calculate the route before exporting it.", GOLD)
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("Route image", "*.png")])
        if path:
            try:
                if screenshot:
                    export_screenshot(path, self.survey, self.route, self.settings(),
                                      self.labels.get(), self.circles.get())
                else:
                    export_map(path, self.survey, self.route, self.settings(), self.league, self.terrain.get())
                self.tell("Saved "+path)
            except (OSError, ValueError) as exc:
                self.tell(str(exc), GOLD)

    def help(self):
        messagebox.showinfo("How to scout",
            "Paste overlapping Tab maps with Ctrl+V to build one image. After calculation, a paste "
            "replaces the background and keeps your route. Use New blank map for a different expedition. "
            "F11 expands the map.\n\n"
            "Numbers mark charge centers. Select a step to see its neighbors, or use the arrow keys. "
            "Drag a number to move a charge. Choose Place charges to add steps. Ctrl+Z undoes an edit.\n\n"
            "Keep the centered Tab map at a fixed zoom. Include three shared icons between screenshots. "
            "If START is missing or misplaced, choose Set detonator and click the correct spot.\n\n"
            "Record new map starts a fresh survey. With PoE 2 in front, tap F7 for each snapshot. "
            "Automatic capture is for authorized testing. Stand near each stone and "
            "show its recipe list for a second. Press F9 to stop and calculate.\n\n"
            "Reach is the maximum distance between centers. Radius is the distance from a center "
            "to its edge. Both use map pixels scaled to a 1440 pixel display height. The defaults "
            "are estimates. Use Measure on known landmarks, then adjust the fields.\n\n"
            "Currency chests only counts a shiny chest as 3.5 regular chests by default. Change the weight "
            "in Profit & prices. Double-click a chest to correct its type.\n\n"
            "Low favors rare and regular currency chests. Mid favors the best reward stack at each remnant. "
            "Neither counts rune transfer. "
            "Normal map prioritizes runic flags. Right-click to add them.\n\n"
            "High favors rune bonuses over prices. Scout gold borders before opening the tooltip. "
            "Double-click a remnant to correct either border. ★ Power → 4 counts four later packs at "
            "remnants or runic flags. You won't know which monsters are rare until they spawn. "
            "Duplicates add nothing. Check valuable stacks before rerolling. Lucky maps and minimum "
            "rune counts on every remnant improve rerolls. Use Clear after reroll, then rescan.\n\n"
            "Max profit uses lower rune estimates. Set your own values in Profit & prices. "
            "A ~ marks an estimate. A fixed total overrides all estimates for that marker.\n\n"
            + ("English OCR is available." if tesseract() else "The OCR files are missing. Run setup again to restore them.")
            + "\nThis tool is independent of Grinding Gear Games.")

    def close(self):
        self.stop.set()
        self.overlay.close()
        self.root.destroy()
        if updates.ENABLED:
            updates.apply_on_close()
