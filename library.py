"""Gallery toolbar, filter tabs, feedback and persistent selection actions."""
import tkinter as tk
from tkinter import font

from PIL import Image, ImageTk

from photo_grid import PhotoGrid
from theme import BLUE, CARD_COLORS, INK, LINE, MUTED, PANEL, SOFT, WHITE, Button, clipped, icon, rounded, ui_font


class Library(tk.Frame):
    def __init__(self, parent, gallery):
        super().__init__(parent, bg=WHITE)
        self.gallery = gallery
        header = tk.Frame(self, bg=WHITE)
        header.pack(fill="x", padx=32, pady=(13, 6))
        tk.Label(header, text="Photos", font=ui_font(39, True), fg=BLUE, bg=WHITE).pack(side="left")
        self.density = Button(header, "", self.change_size, height=38, icon="compact")
        self.density.pack(side="right")
        search_box = tk.Canvas(header, bg=WHITE, width=228, height=40, bd=0, highlightthickness=0)
        search_box.pack(side="right", padx=(8, 12))
        self.search_bg = ImageTk.PhotoImage(rounded(Image.new("RGB", (228, 40), PANEL), 20), master=self)
        search_box.create_image(0, 0, image=self.search_bg, anchor="nw")
        self.search_icon = icon("search", 18, MUTED)
        search_box.create_image(22, 20, image=self.search_icon)
        search_box.bind("<Button-1>", lambda e: self.field.focus_set())
        self.field = tk.Entry(search_box, bg=PANEL, fg=INK, font=ui_font(15), bd=0, width=19,
                              highlightthickness=0, textvariable=gallery.search, insertbackground=BLUE)
        self.field.place(x=40, rely=.5, anchor="w", width=170)
        self.placeholder = tk.Label(search_box, text="Search photos", font=ui_font(14), bg=PANEL,
                                    fg=MUTED, cursor="xterm", padx=0, pady=0)
        self.placeholder.bind("<Button-1>", lambda e: self.field.focus_set())
        self.clear = Button(search_box, "", self.clear_search, icon="close", height=28)
        self.clear.configure(bg=PANEL)
        self.field.bind("<FocusIn>", self.hint)
        self.field.bind("<FocusOut>", self.hint)
        self.field.bind("<Escape>", lambda e: self.clear_search())
        self.field.bind("<Return>", lambda e: self.grid_view.focus_set())
        self.hint()
        self.source = tk.Label(header, bg=WHITE, fg=MUTED, anchor="w", font=ui_font(15))
        self.source.pack(side="left", expand=True, fill="x", padx=(18, 8))
        self.source.bind("<Configure>", self.set_folder)

        tabs = tk.Frame(self, bg=WHITE)
        tabs.pack(fill="x", padx=32, pady=(2, 12))
        self.tabs = {}
        for state in ("All Photos", *CARD_COLORS):
            name = tk.Label(tabs, padx=1, pady=7, bg=WHITE, cursor="hand2", font=ui_font(15, True),
                            takefocus=True, highlightthickness=1, highlightbackground=WHITE, highlightcolor=BLUE)
            name.pack(side="left", padx=(0, 24))
            for event in ("<Button-1>", "<space>", "<Return>"):
                name.bind(event, lambda e, s=state: self.switch(s))
            self.tabs[state] = name
        self.underline = tk.Frame(tabs, height=3, bg=BLUE)
        self.rescan = Button(tabs, "Rescan", gallery.rescan, icon="rescan", kind="ghost", height=36)
        self.rescan.pack(side="right")
        self.exit_demo = Button(tabs, "Exit sample", gallery.leave_samples, icon="back", kind="ghost", height=36)

        footer = tk.Frame(self, bg=WHITE, padx=32, pady=16)
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, bg=LINE, height=1).pack(side="bottom", fill="x")
        self.selection = Button(footer, "0 selected", lambda: self.switch("Selected"),
                                icon="check", kind="link", pad=10)
        self.selection.pack(side="left")
        self.copy = Button(footer, "Copy selected", gallery.start_export, icon="copy",
                           kind="primary", height=46, size=15)
        self.copy.pack(side="right")
        self.people = Button(footer, "Exclude people", gallery.start_people, icon="people", kind="ghost")
        self.people.pack(side="right", padx=(8, 18))
        self.undo = Button(footer, "Undo", gallery.undo, icon="undo", kind="ghost")
        self.undo.pack(side="right")

        self.notice = tk.Frame(self, bg=SOFT, padx=12, pady=6)
        self.dismiss = Button(self.notice, "", lambda: gallery.status.set(""), icon="close", height=30)
        self.dismiss.pack(side="right")
        self.open = Button(footer, "Open folder", gallery.open_output, icon="folder", height=36)
        self.message = tk.Label(self.notice, bg=SOFT, fg=INK, font=ui_font(14), justify="left", anchor="w")
        self.message.pack(side="left", expand=True, fill="x")
        self.message.bind("<Configure>", lambda e: self.message.configure(wraplength=max(1, e.width-6)))
        self.viewport = tk.Frame(self, bg=WHITE)
        self.viewport.pack(fill="both", expand=True)
        self.grid_view = PhotoGrid(self.viewport, gallery)

    def set_folder(self, event=None):
        path = self.gallery.source
        name = "Sample gallery" if self.gallery.demo else str(path or "")
        width = max(1, self.source.winfo_width()-6)
        self.source.configure(text=clipped(name, font.Font(self, font=ui_font(15)), width))

    def change_size(self):
        grid = self.grid_view
        grid.compact = not grid.compact
        self.density.configure(icon="grid" if grid.compact else "compact")
        grid.layout()

    def hint(self, event=None):
        searching = bool(self.gallery.search.get())
        if searching:
            self.clear.place(relx=1, x=-8, rely=.5, anchor="e")
        else:
            self.clear.place_forget()
        self.field.place_configure(width=146 if searching else 170)
        if searching or self.field.focus_get() == self.field:
            self.placeholder.place_forget()
        else:
            self.placeholder.place(in_=self.field, x=0, rely=.5, anchor="w")

    def clear_search(self):
        self.gallery.search.set("")
        self.grid_view.focus_set()

    def switch(self, state):
        self.gallery.view.set(state)
        self.gallery.reset_view()

    def feedback(self, message):
        if self.gallery.output:
            self.open.pack(side="left", padx=6)
        else:
            self.open.pack_forget()
        if not message:
            self.notice.pack_forget()
            return
        self.message.configure(text=message)
        self.notice.pack(fill="x", before=self.viewport, padx=32, pady=(0, 12))

    def refresh(self, reset=False):
        app = self.gallery
        counts = {"All Photos": len(app.photos), "Selected": len(app.selected),
                  "Needs Review": len(app.review),
                  "Excluded": len(app.photos)-len(app.selected)-len(app.review)}
        self.set_folder()
        self.hint()
        for state, tab in self.tabs.items():
            active = app.view.get() == state
            name = {"All Photos": "All photos", "Needs Review": "Needs review"}.get(state, state)
            tab.configure(text=f"{name}   {counts[state]:,}", fg=INK if active else MUTED)
            if active:
                self.underline.place(in_=tab, x=1, rely=1, width=32, anchor="sw")
        if app.demo:
            self.rescan.pack_forget()
            self.exit_demo.pack(side="right")
        else:
            self.exit_demo.pack_forget()
            self.rescan.pack(side="right")
        self.selection.configure(text=f"{len(app.selected):,} selected")
        for control, enabled in ((self.undo, app.history), (self.copy, app.selected), (self.people, app.selected)):
            control.configure(state="normal" if enabled else "disabled")
        self.feedback(app.status.get())
        self.grid_view.layout(reset)
