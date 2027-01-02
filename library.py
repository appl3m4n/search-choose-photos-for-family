"""Gallery toolbar, filter tabs, feedback and persistent selection actions."""
import tkinter as tk
from tkinter import font

from PIL import Image, ImageDraw, ImageTk

from photo_grid import PhotoGrid
from theme import BLUE, CATEGORY_ICONS, INK, LINE, MUTED, PANEL, SOFT, WHITE, Button, clipped, icon, rounded, ui_font


class SortMenu(tk.Frame):
    """A small keyboard-navigable menu anchored to the date control."""

    OPTIONS = {"newest": "Newest first", "oldest": "Oldest first", "scan": "Scan order"}
    ICONS = {}

    def __init__(self, parent, anchor, current, on_select):
        super().__init__(parent, bg=WHITE, padx=5, pady=5, highlightthickness=1,
                         highlightbackground=LINE)
        self.anchor, self.on_select = anchor, on_select
        self.rows = []
        self.check = icon("check", 16, BLUE)
        for index, (order, label) in enumerate(self.OPTIONS.items()):
            row = tk.Label(self, text=label, bg=WHITE, cursor="hand2", anchor="w", padx=12,
                           pady=8, font=ui_font(14, True), fg=BLUE if order == current else INK)
            row.pack(fill="x")
            if order in self.ICONS:
                row.symbol = icon(self.ICONS[order], 18, BLUE if order == current else MUTED)
                row.configure(image=row.symbol, compound="left", text="  " + label,
                              font=ui_font(14, order == current), pady=6)
            elif order == current:
                row.configure(image=self.check, compound="right", text=label + "    ")
            row.bind("<Enter>", lambda e, i=index: self.highlight(i))
            row.bind("<Button-1>", lambda e, i=index: self.close(i))
            self.rows.append(row)
        self.highlight(list(self.OPTIONS).index(current))
        self.place(in_=anchor, relx=1, rely=1, y=4, anchor="ne", width=172)
        self.lift()
        self.bindtags((str(self), "Frame"))
        self.bind("<Up>", lambda e: self.highlight(self.index - 1))
        self.bind("<Down>", lambda e: self.highlight(self.index + 1))
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.close(self.index))
        for key in ("<Escape>", "<Tab>", "<Button-1>", "<FocusOut>"):
            self.bind(key, lambda e: self.close())
        self.grab_set()
        self.focus_set()

    def highlight(self, index):
        self.index = index % len(self.rows)
        for i, row in enumerate(self.rows):
            row.configure(bg=SOFT if self.index == i else WHITE)

    def close(self, index=None):
        self.grab_release()
        self.destroy()
        self.anchor.focus_set()
        if index is not None:
            self.on_select(list(self.OPTIONS)[index])


class CategoryMenu(SortMenu):
    ICONS = CATEGORY_ICONS
    OPTIONS = {name: name for name in CATEGORY_ICONS}


def tab_background(width, fill, accent):
    # Draw oversized rounded rectangles so only the top corners curve.
    w, h = width * 3, 38 * 3
    image = Image.new("RGB", (w, h), WHITE)
    draw = ImageDraw.Draw(image)
    border = "#c5cfdd"
    draw.rounded_rectangle((0, 0, w-1, h+30), 24, fill=fill, outline=border, width=3)
    if accent:
        draw.rounded_rectangle((3, 0, w-4, 48), 22, fill=accent)
        draw.rounded_rectangle((3, 9, w-4, 60), 16, fill=fill)
    else:
        draw.rectangle((0, h-3, w-1, h-1), fill=border)
    return ImageTk.PhotoImage(image.resize((width, 38), Image.Resampling.LANCZOS))


class Library(tk.Frame):
    FILTERS = {
        "All Photos": ("grid", BLUE, BLUE),
        "Selected": ("check", "#00764b", "#00764b"),
        "Needs Review": ("clock", "#856300", "#efbd00"),
        "Excluded": ("close", "#c52b34", "#c52b34"),
    }

    def __init__(self, parent, gallery):
        super().__init__(parent, bg=WHITE)
        self.gallery = gallery
        header = tk.Frame(self, bg=WHITE)
        header.pack(fill="x", padx=32, pady=(10, 4))
        self.density = Button(header, "", self.change_size, height=38, icon="compact")
        self.density.pack(side="right")
        self.sort_button = Button(header, "Sort by date", self.open_sort, icon="calendar", height=38)
        self.sort_button.pack(side="right", padx=(0, 10))
        # Expand into the space between the brand and the folder actions.
        self.search_area = tk.Frame(gallery.header, bg=WHITE)
        self.search_button = Button(self.search_area, "", gallery.focus_search, icon="search")
        self.search_button.place(relx=1, rely=.5, anchor="e")
        search_box = self.search_box = tk.Canvas(self.search_area, bg=WHITE, height=40, bd=0, highlightthickness=0)
        self.search_area.bind("<Configure>", self.size_search)
        self.search_icon = icon("search", 18, MUTED)
        search_box.create_image(22, 20, image=self.search_icon)
        search_box.bind("<Button-1>", lambda e: self.field.focus_set())
        self.field = tk.Entry(search_box, bg=PANEL, fg=INK, font=ui_font(15), bd=0, width=19,
                              highlightthickness=0, textvariable=gallery.search, insertbackground=BLUE)
        self.field.place(x=40, rely=.5, anchor="w")
        self.placeholder = tk.Label(search_box, text="Search photos", font=ui_font(14), bg=PANEL,
                                    fg=MUTED, cursor="xterm", padx=0, pady=0)
        self.placeholder.bind("<Button-1>", lambda e: self.field.focus_set())
        self.clear = Button(search_box, "", self.clear_search, icon="close", height=28)
        self.clear.configure(bg=PANEL)
        self.clear.place(relx=1, x=-6, rely=.5, anchor="e")
        self.field.place_configure(relwidth=1, width=-76)
        self.field.bind("<FocusOut>", self.on_search_blur)
        self.clear.bind("<FocusOut>", self.on_search_blur, add=True)
        self.field.bind("<Escape>", lambda e: self.clear_search())
        self.field.bind("<Return>", lambda e: self.grid_view.focus_set())
        self.source = tk.Frame(header, bg=WHITE)
        self.source.pack(side="left", expand=True, fill="x", padx=(0, 10))
        self.folder_icon = icon("folder", 20, MUTED)
        self.arrow = icon("chevron", 14, MUTED)
        tk.Label(self.source, bg=WHITE, image=self.folder_icon).pack(side="left", padx=(0, 7))
        self.folder_face = font.Font(self, font=ui_font(16, True))
        self.parent_crumb = self.crumb(MUTED, parent=True)
        self.separator = tk.Label(self.source, bg=WHITE, image=self.arrow)
        self.current_crumb = self.crumb(INK, parent=False)
        self.current_crumb.pack(side="left")
        self.source.bind("<Configure>", self.set_folder)

        tabs = tk.Frame(self, bg=WHITE)
        tabs.pack(fill="x", pady=(0, 11))
        tk.Frame(tabs, bg="#c5cfdd").place(rely=1, anchor="sw", relwidth=1, height=1)
        self.category_button = Button(tabs, "All categories", self.open_categories, icon="grid",
                                      height=34, pad=10)
        self.category_button.pack(side="right", padx=(6, 32))
        tabs.bind("<Configure>", self.size_tabs)
        self.tabs = {}
        self.tab_faces = [(px, font.Font(self, font=ui_font(px, True))) for px in (15, 14, 13, 12, 11)]
        self.tab_icons = {}
        for state, (symbol, _, accent) in self.FILTERS.items():
            self.tab_icons[state] = (icon(symbol, 18, MUTED), icon(symbol, 18, accent))
            tab = tk.Canvas(tabs, width=1, height=38, bg=WHITE, bd=0, highlightthickness=0,
                            cursor="hand2", takefocus=True)
            tab.pack(side="left", padx=(32 if not self.tabs else 6, 0), pady=(5, 0))
            tab.create_image(0, 0, anchor="nw", tags="background")
            tab.create_image(23, 20, tags="icon")
            tab.create_text(39, 20, anchor="w", tags="name")
            tab.bind("<FocusIn>", lambda e: e.widget.itemconfigure("name", underline=0))
            tab.bind("<FocusOut>", lambda e: e.widget.itemconfigure("name", underline=-1))
            for event in ("<Button-1>", "<space>", "<Return>"):
                tab.bind(event, lambda e, s=state: self.switch(s))
            self.tabs[state] = tab
        self.rescan = Button(header, "Rescan", gallery.rescan, icon="rescan", kind="ghost", height=40)
        self.exit_demo = Button(header, "Exit sample", gallery.leave_samples, icon="back", kind="ghost", height=40)

        footer = tk.Frame(self, bg=WHITE, padx=32, pady=16)
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, bg=LINE, height=1).pack(side="bottom", fill="x")
        self.selection = Button(footer, "0 selected", lambda: self.switch("Selected"),
                                icon="check", kind="selected", pad=10)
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

    def crumb(self, color, parent):
        label = tk.Label(self.source, bg=WHITE, fg=color, font=self.folder_face, padx=1,
                         highlightthickness=1, highlightbackground=WHITE, highlightcolor=BLUE)

        def browse(event):
            path = self.gallery.source
            if path:
                self.gallery.choose(path.parent if parent else path)

        for event in ("<Button-1>", "<Return>", "<space>"):
            label.bind(event, browse)
        label.bind("<Enter>", lambda e: label.configure(fg=BLUE if self.gallery.source else color))
        label.bind("<Leave>", lambda e: label.configure(fg=color))
        return label

    def set_folder(self, event=None):
        path = self.gallery.source
        name = (path.name or str(path)) if path else "Sample gallery"
        width = max(1, self.source.winfo_width() - 38)
        # Prefer the last two components and give the current folder priority.
        if path and path.parent.name and width > 200:
            parent = clipped(path.parent.name, self.folder_face, width//3)
            self.parent_crumb.configure(text=parent, cursor="hand2", takefocus=True)
            self.parent_crumb.pack(side="left", before=self.current_crumb)
            self.separator.pack(side="left", before=self.current_crumb, padx=7)
            width -= self.folder_face.measure(parent) + 35
        else:
            self.parent_crumb.pack_forget()
            self.separator.pack_forget()
        self.current_crumb.configure(text=clipped(name, self.folder_face, width),
                                     cursor="hand2" if path else "", takefocus=bool(path))

    def change_size(self):
        grid = self.grid_view
        grid.compact = not grid.compact
        self.density.configure(icon="grid" if grid.compact else "compact")
        grid.layout()

    def size_search(self, event=None):
        if event and not self.search_box.winfo_manager():
            return
        # Make room for a useful query on smaller screens.
        help_text = "" if self.gallery.window.winfo_width() < 960 else "How it works"
        if self.gallery.help_button.text != help_text:
            self.gallery.help_button.configure(text=help_text)
        width = max(1, min(self.search_area.winfo_width(), 360))
        self.search_box.place(relx=1, rely=.5, anchor="e", width=width, height=40)
        self.search_bg = ImageTk.PhotoImage(rounded(Image.new("RGB", (width, 40), PANEL), 20), master=self)
        box = self.search_box
        box.delete("pill")
        box.create_image(0, 0, image=self.search_bg, anchor="nw", tags="pill")
        box.tag_lower("pill")

    def expand_search(self):
        self.search_button.place_forget()
        self.size_search()
        self.field.focus_set()
        self.field.select_range(0, "end")

    def collapse_search(self):
        self.search_box.place_forget()
        self.search_button.place(relx=1, rely=.5, anchor="e")
        if not self.gallery.help_button.text:
            self.gallery.help_button.configure(text="How it works")

    def on_search_blur(self, event):
        if not self.gallery.search.get() and self.focus_get() not in (self.field, self.clear):
            self.collapse_search()

    def clear_search(self):
        if self.gallery.search.get():
            self.gallery.search.set("")
        self.collapse_search()
        self.grid_view.focus_set()

    def size_tabs(self, event=None):
        available = self.category_button.master.winfo_width() - 88 - self.category_button.width
        labels = [tab.itemcget("name", "text") for tab in self.tabs.values()]
        for px, face in self.tab_faces:
            total = sum(face.measure(text) for text in labels)
            if total + 32 * len(labels) <= available:
                break
        compact = total + 52 * len(labels) > available
        for state, tab in self.tabs.items():
            text = tab.itemcget("name", "text")
            active = self.gallery.view.get() == state
            width = face.measure(text) + (32 if compact else 52)
            key = (width, active, compact, str(face))
            if getattr(tab, "style_key", None) != key:
                tab.itemconfigure("name", font=face if active else ui_font(px))
                tab.configure(width=width)
                tab.coords("icon", 15 if compact else 23, 20)
                tab.coords("name", 28 if compact else 39, 20)
                accent = self.FILTERS[state][2]
                tab.background = tab_background(width, WHITE if active else "#e5eaf1",
                                                accent if active else None)
                tab.itemconfigure("background", image=tab.background)
                tab.style_key = key

    def open_sort(self):
        SortMenu(self, self.sort_button, self.gallery.sort_order, self.set_sort)

    def open_categories(self):
        CategoryMenu(self, self.category_button, self.gallery.category, self.set_category)

    def set_category(self, category):
        self.gallery.category = category
        self.gallery.view.set("All Photos")
        self.gallery.reset_view()

    def set_sort(self, order):
        self.gallery.sort_order = order
        self.gallery.reset_view()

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
        counts = app.filter_counts
        self.category_button.configure(text=app.category, icon=CATEGORY_ICONS[app.category])
        self.set_folder()
        if app.search.get():
            self.placeholder.place_forget()
        else:
            self.placeholder.place(in_=self.field, x=2, rely=.5, anchor="w")
        self.sort_button.configure(text="Sort by date" if app.sort_order == "scan"
                                   else SortMenu.OPTIONS[app.sort_order])
        for state, tab in self.tabs.items():
            active = app.view.get() == state
            name = {"All Photos": "All photos", "Needs Review": "Needs review"}.get(state, state)
            _, color, _ = self.FILTERS[state]
            text = f"{name} ({counts[state]:,})"
            tab.itemconfigure("icon", image=self.tab_icons[state][active])
            tab.itemconfigure("name", text=text, fill=color if active else MUTED)
        self.size_tabs()
        if app.demo:
            self.rescan.pack_forget()
            self.exit_demo.pack(side="right", before=self.source, padx=10)
        else:
            self.exit_demo.pack_forget()
            self.rescan.pack(side="right", before=self.source, padx=10)
        self.selection.configure(text=f"{len(app.selected):,} selected")
        for control, enabled in ((self.undo, app.history), (self.copy, app.selected), (self.people, app.selected)):
            control.configure(state="normal" if enabled else "disabled")
        self.feedback(app.status.get())
        self.grid_view.layout(reset)
