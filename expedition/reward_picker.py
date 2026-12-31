"""Choose one reward without discarding the other offers at a remnant."""
import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from .render import AQUA, GOLD, MUTED, PAPER, reward_row
from .rewards import RECIPES, key, possibilities


def reward_list(marker):
    """Keep the game order, then show matching recipes and the remaining catalog."""
    offered = list(marker.offers)
    chosen = marker.selected_reward
    for offer in offered:
        yield reward_row(marker, offer) or "Known", offer
    if chosen and not any(o == chosen and o.row == chosen.row for o in offered):
        yield "Manual", chosen
    seen = {*offered, chosen}
    matching = set(possibilities(marker.slots)) if marker.slots else set()
    for offer in sorted(RECIPES, key=lambda o: (o not in matching, o.name, o.count)):
        if offer not in seen:
            yield "Match" if offer in matching else "Catalog", offer


class RewardPicker:
    def __init__(self, win, marker, name, choice, prices, apply, button, label, entry):
        self.win, self.marker, self.apply = win, marker, apply
        self.offers = list(reward_list(marker))
        self.prices = prices
        self.current = marker.selected_reward or choice.offer
        self.search, self.row = tk.StringVar(), tk.StringVar()
        label(win, f"{name}   Select a reward", AQUA, 15, True).pack(anchor="w")
        label(win, "Scanned rewards appear first. Search by item or rune to find a missing reward.",
              MUTED).pack(anchor="w", pady=(3, 10))
        field = entry(win, self.search, 36)
        field.pack(fill="x", ipady=5)
        panel = tk.Frame(win, bg=win["bg"])
        panel.pack(fill="both", expand=True, pady=8)
        self.table = ttk.Treeview(panel, columns=("row", "reward", "size", "price"), show="headings",
                                  height=9, selectmode="browse")
        for column, title, width in (("row", "Game row", 94), ("reward", "Reward", 330),
                                     ("size", "Runes", 66), ("price", "Value", 105)):
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=width, stretch=column == "reward")
        self.table.tag_configure("scanned", foreground=AQUA)
        self.table.tag_configure("match", foreground=GOLD)
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self.detail = label(win, color=PAPER, wraplength=600, height=2, justify="left", anchor="w")
        self.detail.pack(fill="x")
        controls = tk.Frame(win, bg=win["bg"])
        controls.pack(fill="x", pady=6)
        label(controls, "Game row (optional)").pack(side="left")
        entry(controls, self.row, 4).pack(side="left", padx=(8, 24), ipady=3)
        label(controls, "Gold slots").pack(side="left")
        self.borders = []
        defaults = list(marker.marked) if marker.frames != () else ["None"]
        for n in range(2):
            values = ["", *(["None"] if n == 0 else []), *map(str, range(1, 11))]
            box = ttk.Combobox(controls, state="readonly", width=10, values=values)
            box.set(defaults[n] if n < len(defaults) else "")
            box.pack(side="left", padx=(8, 0))
            self.borders.append(box)
        self.original = self.slots()
        self.message = label(win, color=GOLD, anchor="w")
        self.message.pack(fill="x", pady=(0, 7))
        actions = tk.Frame(win, bg=win["bg"])
        actions.pack(fill="x")
        self.auto = button(actions, "Use automatic", lambda: self.finish(None, marker.frames))
        self.auto.pack(side="left")
        self.auto.configure(state="normal" if marker.selected_reward else "disabled")
        self.confirm = button(actions, "Use reward", self.commit, AQUA)
        self.confirm.pack(side="right")
        button(actions, "Cancel", win.destroy).pack(side="right", padx=6)
        self.table.bind("<<TreeviewSelect>>", self.show)
        self.table.bind("<Double-1>", self.double)
        win.bind("<Return>", lambda e: self.commit())
        win.bind("<Escape>", lambda e: win.destroy())
        self.search.trace_add("write", self.filter)
        self.filter()
        field.focus_set()

    def slots(self):
        return tuple(box.get() for box in self.borders)

    def filter(self, *_):
        query = [key(word) for word in self.search.get().split()]
        self.table.delete(*self.table.get_children())
        selected = None
        for i, (origin, offer) in enumerate(self.offers):
            text = key(offer.label + " " + " ".join(offer.runes))
            if not all(word in text for word in query):
                continue
            price = offer.value(self.prices)
            value = "Unpriced" if price is None else f"{price:,.2f} ex"
            tag = "match" if origin == "Match" else "other" if origin == "Catalog" else "scanned"
            self.table.insert("", "end", iid=str(i), tags=(tag,),
                              values=(origin, offer.label, len(offer.runes) or "?", value))
            if self.current == offer and self.current.row == offer.row:
                selected = str(i)
        rows = self.table.get_children()
        if rows and (selected or query or len(rows) == 1):
            row = selected or rows[0]
            self.table.selection_set(row)
            self.table.focus(row)
            self.table.see(row)
        self.show()

    def show(self, event=None):
        selection = self.table.selection()
        self.confirm.configure(state="normal" if selection else "disabled")
        self.row.set("")
        self.message.configure(text="")
        if not selection:
            prompt = "Choose a reward above." if self.table.get_children() else "No matching rewards."
            self.detail.configure(text=prompt)
            return
        offer = self.offers[int(selection[0])][1]
        self.row.set(str(offer.row or ""))
        self.detail.configure(text="   ".join(f"{n} {r}" for n, r in enumerate(offer.runes, 1))
                              or "No rune sequence available.")
        if self.marker.value_ex is not None:
            self.message.configure(text="Your fixed value still overrides the price and rune bonus. Clear it in Edit.")
        elif not offer.row:
            self.message.configure(text="Enter the row shown in game, or leave it blank if you don't know it.")

    def double(self, event):
        row = self.table.identify_row(event.y)
        if row and row in self.table.selection():
            self.commit()

    def commit(self):
        selection = self.table.selection()
        if not selection:
            return
        number = self.row.get().strip()
        if number and (not number.isdecimal() or len(number) > 2 or int(number) < 1):
            self.message.configure(text="Enter a game row from 1 to 99 or leave it blank.")
            return
        frames = self.marker.frames
        if self.slots() != self.original:
            slots = tuple(s for s in self.slots() if s)
            if len(set(slots)) != len(slots) or ("None" in slots and len(slots) > 1):
                self.message.configure(text="Choose distinct gold slots or select None and clear the second slot.")
                return
            frames = () if slots == ("None",) else slots or None
        offer = self.offers[int(selection[0])][1]
        self.finish(replace(offer, row=int(number) if number else None), frames)

    def finish(self, offer, frames):
        if self.apply(offer, frames):
            self.win.destroy()
