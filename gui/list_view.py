"""A scrollable native canvas that paints only the rows on screen."""
import tkinter as tk
from tkinter.font import Font

import customtkinter as ctk

from .art import DETAIL, EDGE, INK, LINE, MUTED, PAPER


class TransferList(ctk.CTkFrame):
    def __init__(self, parent):
        super().__init__(parent, fg_color=PAPER, corner_radius=0)
        self.rows = []
        self.describe = self.action = None
        self.scrollbar = ctk.CTkScrollbar(self, command=self._scroll, button_color=EDGE,
                                         button_hover_color=MUTED, width=12)
        self.canvas = tk.Canvas(self, highlightthickness=0, width=1, height=1, takefocus=True,
                                yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", self._resize)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Motion>", self._hover)
        for key, step in (("Up", -1), ("Down", 1), ("Prior", -5), ("Next", 5)):
            self.canvas.bind("<" + key + ">", lambda e, n=step: self._scroll("scroll", n, "units"))
        self._resize()

    def _resize(self, event=None):
        self.scale = ctk.ScalingTracker.get_widget_scaling(self)
        self.height = round(76 * self.scale)
        self.canvas.configure(yscrollincrement=self.height // 4)
        self.title = Font(family="Segoe UI", size=-round(14*self.scale), weight="bold")
        self.small = Font(family="Segoe UI", size=-round(13*self.scale))
        self.paint()

    def show(self, rows, describe, action=None):
        self.rows, self.describe, self.action = rows, describe, action
        self.canvas.yview_moveto(0)
        self.paint()

    def _scroll(self, *args):
        self.canvas.yview(*args)
        self.paint()

    def _wheel(self, event):
        steps = int(event.delta / 120) or (1 if event.delta > 0 else -1)
        self._scroll("scroll", -steps * 3, "units")

    def _action_row(self, event):
        index = int(self.canvas.canvasy(event.y) // self.height)
        if (self.action and event.x > self.canvas.winfo_width() - 100 * self.scale
                and 0 <= index < len(self.rows)):
            return index
        return None

    def _click(self, event):
        self.canvas.focus_set()
        index = self._action_row(event)
        if index is not None:
            self.action(index)

    def _hover(self, event):
        self.canvas.configure(cursor="hand2" if self._action_row(event) is not None else "")

    @staticmethod
    def _fit(text, font, width):
        text = " ".join(text.split())[:500]
        if font.measure(text) <= width:
            return text
        low, high = 0, len(text)
        while low < high:
            mid = (low + high + 1) // 2
            if font.measure(text[:mid] + "…") <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low] + "…"

    def paint(self):
        canvas, scale = self.canvas, self.scale
        w, h = canvas.winfo_width(), canvas.winfo_height()
        dark = int(ctk.get_appearance_mode() == "Dark")
        extent = len(self.rows) * self.height
        canvas.configure(bg=PAPER[dark], scrollregion=(0, 0, w, extent))
        if extent > h:
            self.scrollbar.pack(side="right", fill="y")
        else:
            self.scrollbar.pack_forget()
        first = max(0, int(canvas.canvasy(0) // self.height))
        canvas.delete("all")
        pad, right = round(22 * scale), w - round(22 * scale)
        for i in range(first, min(len(self.rows), first + h // self.height + 2)):
            title, detail, status, color, fraction = self.describe(self.rows[i])
            top = i * self.height
            y = top + round(22 * scale)
            left = pad + round(44 * scale)
            width = right - left - self.small.measure(status) - 24 * scale
            canvas.create_text(pad, y, text=f"{i+1:02}", font=self.small, fill=MUTED[dark], anchor="w")
            canvas.create_text(left, y, text=self._fit(title, self.title, width),
                               font=self.title, fill=INK[dark], anchor="w")
            canvas.create_text(right, y, text=status, font=self.small, fill=color[dark], anchor="e")
            canvas.create_text(left, y+22*scale, text=self._fit(detail, self.small, right-left),
                               font=self.small, fill=DETAIL[dark], anchor="w")
            if fraction is not None:
                y = top + round(62*scale)
                canvas.create_line(left, y, right, y, width=4*scale, fill=LINE[dark], capstyle="round")
                if fraction > 0:
                    canvas.create_line(left, y, left + (right-left)*fraction, y,
                                       width=4*scale, fill=color[dark], capstyle="round")
            y = top + self.height - 1
            canvas.create_line(pad, y, right, y, fill=LINE[dark])
