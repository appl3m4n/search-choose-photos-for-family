"""Browse local folders inside the main application window."""

import os
import string
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import font, ttk

from overlay import Overlay
from PIL import Image, ImageTk

from theme import BLUE, INK, LINE, MUTED, SOFT, WHITE, Button, clipped, glyph, ui_font


def _locations():
    home = Path.home()
    places = {"Home": home, "Desktop": home / "Desktop", "Pictures": home / "Pictures"}
    if os.name == "nt":
        import ctypes
        import winreg

        # Windows can redirect these two folders to OneDrive or another disk.
        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        for label, value in (("Desktop", "Desktop"), ("Pictures", "My Pictures")):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as folders:
                    places[label] = Path(os.path.expandvars(winreg.QueryValueEx(folders, value)[0]))
            except OSError:
                pass
        # Enumerate mapped and removable drives without probing each device.
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if mask & (1 << i):
                places[f"{letter}:"] = Path(f"{letter}:/")
    else:
        places["File system"] = Path("/")
    return places


def _read_folder(path, confirm):
    with os.scandir(path) as entries:
        if confirm:
            return
        names = []
        for item in entries:
            try:
                if item.is_dir():
                    names.append(item.name)
            except OSError:
                continue
        return sorted(names, key=lambda s: (s.startswith((".", "$")), s.casefold()))


def choose_folder(parent, title, on_choose, *, initial=None, destination=False):
    panel = Overlay(parent, 760, 560)
    browser = _Browser(panel, title, on_choose, destination)
    browser.pack(fill="both", expand=True)
    browser.browse(Path(initial or Path.home()).absolute())
    browser.focus_path()
    return panel


class _Browser(tk.Frame):
    def __init__(self, panel, title, on_choose, destination):
        super().__init__(panel, bg=WHITE, padx=24, pady=18)
        self.on_choose = on_choose
        self.worker = ThreadPoolExecutor(max_workers=2)
        self.pending = self.timer = None
        self.places = _locations()
        folder = Image.new("RGBA", (26, 18))
        folder.alpha_composite(glyph("folder", 18, BLUE))
        self.folder = ImageTk.PhotoImage(folder, master=self)

        header = tk.Frame(self, bg=WHITE)
        header.pack(fill="x")
        tk.Label(header, text=title, bg=WHITE, fg=INK, font=ui_font(24, True)).pack(side="left")
        Button(header, "", panel.destroy, icon="close", height=34).pack(side="right")

        row = tk.Frame(self, bg=WHITE)
        row.pack(fill="x", pady=(14, 16))
        self.up = Button(row, "Up", self.go_up, icon="up", height=36)
        self.up.pack(side="left")
        self.path = tk.StringVar(self)
        self.entry = tk.Entry(row, font=ui_font(15), bg=WHITE, fg=INK, insertbackground=BLUE,
                              highlightbackground=LINE, highlightcolor=BLUE, highlightthickness=1,
                              bd=0, textvariable=self.path)
        self.entry.pack(side="left", fill="x", expand=True, ipady=7, padx=10)
        self.entry.bind("<Return>", self.open)
        Button(row, "Open", self.open, icon="arrow", height=36).pack(side="right")

        footer = tk.Frame(self, bg=WHITE)
        footer.pack(side="bottom", fill="x", pady=(14, 0))
        self.choose = Button(footer, "Choose folder", self.confirm, kind="primary", icon="check")
        self.choose.pack(side="right")
        Button(footer, "Cancel", panel.destroy, kind="ghost").pack(side="right", padx=8)
        caption = "A new folder will be created inside" if destination else "Selected folder"
        tk.Label(footer, text=caption, bg=WHITE, fg=MUTED, font=ui_font(13)).pack(anchor="w")
        self.face = font.Font(self, font=ui_font(14, True))
        self.selected = tk.Label(footer, bg=WHITE, fg=INK, font=self.face, anchor="w")
        self.selected.pack(fill="x")
        self.selected.bind("<Configure>", self.update_selection)

        style = ttk.Style(self)
        style.layout("Folders.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Folders.Treeview", font=ui_font(14), rowheight=34,
                        background=WHITE, fieldbackground=WHITE, foreground=INK)
        style.map("Folders.Treeview", background=[("selected", SOFT)], foreground=[("selected", BLUE)])
        sidebar = tk.Frame(self, bg=WHITE, width=158)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(self, bg=LINE, width=1).pack(side="left", fill="y", padx=(10, 14))
        main = tk.Frame(self, bg=WHITE)
        main.pack(fill="both", expand=True)
        tk.Label(main, text="Double-click to open", bg=WHITE, fg=MUTED,
                 font=ui_font(13)).place(relx=1, anchor="ne")
        self.shortcuts = self.tree(sidebar, "Locations")
        for label in self.places:
            self.shortcuts.insert("", "end", iid=label, text=label)
        self.shortcuts.bind("<<TreeviewSelect>>", self.quick_access)
        self.folders = self.tree(main, "Folders")
        self.folders.bind("<Double-1>", self.open)
        self.folders.bind("<Return>", self.open)
        self.folders.bind("<BackSpace>", self.go_up)
        self.folders.bind("<<TreeviewSelect>>", self.update_selection)
        self.message = tk.Label(main, bg=WHITE, fg=MUTED, font=ui_font(14), justify="center")
        self.trace_id = self.path.trace_add("write", self.edit_path)
        panel.on_key("<Control-l>", self.focus_path)
        panel.on_key("<Alt-Up>", self.go_up)
        for widget in (self.entry, self.folders, self.shortcuts):
            widget.bind("<Control-Return>", self.confirm)

    def tree(self, parent, title):
        tk.Label(parent, text=title, bg=WHITE, fg=INK, font=ui_font(14, True)).pack(anchor="w", pady=(0, 6))
        frame = tk.Frame(parent, bg=WHITE, highlightbackground=WHITE, highlightcolor=BLUE, highlightthickness=1)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, show="tree", height=1, selectmode="browse", style="Folders.Treeview")
        tree.column("#0", width=90, minwidth=60)
        bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)

        def scroll(first, last):
            bar.set(first, last)
            if float(first) > 0 or float(last) < 1:
                if not bar.winfo_manager():
                    bar.pack(side="right", fill="y", before=tree)
            else:
                bar.pack_forget()

        tree.configure(yscrollcommand=scroll)
        tree.pack(fill="both", expand=True)
        tree.bind("<FocusIn>", lambda e: frame.configure(highlightbackground=BLUE))
        tree.bind("<FocusOut>", lambda e: frame.configure(highlightbackground=WHITE))
        tree.bind("<Alt-Up>", self.go_up)
        for key in ("<Up>", "<Down>", "<Home>", "<End>"):
            tree.bind(key, self.navigate)
        return tree

    @staticmethod
    def navigate(event):
        # Tk's default Up/Down bindings need an item with keyboard focus.
        tree = event.widget
        if event.keysym in ("Home", "End") or not tree.selection():
            rows = tree.get_children()
            if rows:
                row = rows[-1] if event.keysym in ("End", "Up") else rows[0]
                tree.focus(row)
                tree.selection_set(row)
                tree.see(row)
            return "break"

    def focus_path(self, event=None):
        self.entry.focus_set()
        self.entry.select_range(0, "end")
        return "break"

    def edit_path(self, *_):
        self.folders.selection_set()
        if self.path.get() != str(self.current):
            self.shortcuts.selection_set()
        self.update_selection()

    def update_selection(self, event=None):
        rows = self.folders.selection()
        label = str(self.target()) if rows else self.path.get()
        self.selected.configure(text=clipped(label, self.face, max(1, self.selected.winfo_width()-6)))

    def target(self):
        rows = self.folders.selection()
        if rows:
            return self.current / self.folders.item(rows[0], "text")
        raw = self.path.get().strip().strip('"')
        if not raw:
            return None
        if raw == str(self.current):
            return self.current
        path = os.path.expandvars(os.path.expanduser(raw))
        return Path(os.path.abspath(self.current / path))

    def go_up(self, event=None):
        self.browse(self.current.parent)
        return "break"

    def quick_access(self, event):
        rows = self.shortcuts.selection()
        if rows and str(self.places[rows[0]]) != self.path.get():
            self.browse(self.places[rows[0]])

    def open(self, event=None):
        if event and event.widget == self.folders:
            if not self.folders.selection() or (event.num == 1 and not self.folders.identify_row(event.y)):
                return "break"
        self.browse(self.target())
        return "break"

    def confirm(self, event=None):
        self.browse(self.target(), confirm=True)
        return "break"

    def browse(self, path, confirm=False):
        if self.timer:
            self.after_cancel(self.timer)
            self.pending.cancel()
        self.timer = None
        self.folders.delete(*self.folders.get_children())
        self.entry.configure(state="normal")
        self.choose.configure(state="normal")
        self.message.place(relx=.5, rely=.54, anchor="center")
        if path is None:
            self.message.configure(text="Enter a folder path or choose a location.")
            self.focus_path()
            return
        self.current = path
        self.path.set(str(path))
        self.entry.xview_moveto(1)
        self.up.configure(state="normal" if path != path.parent else "disabled")
        if confirm:
            self.entry.configure(state="disabled")
            self.choose.configure(state="disabled")
        self.message.configure(text="Opening folder…")
        labels = [label for label, location in self.places.items() if location == path]
        self.shortcuts.selection_set(labels[:1])
        if labels:
            self.shortcuts.focus(labels[0])
            self.shortcuts.see(labels[0])
        self.pending = self.worker.submit(_read_folder, path, confirm)
        self.timer = self.after(15, self.poll)

    def poll(self):
        if not self.pending.done():
            self.timer = self.after(30, self.poll)
            return
        self.timer = None
        try:
            names = self.pending.result()
        except (OSError, ValueError):
            self.entry.configure(state="normal")
            self.choose.configure(state="normal")
            self.message.configure(text="Can’t open this folder.\nCheck the path and your access.")
            return
        if names is None:
            self.master.destroy()
            self.on_choose(self.current)
            return
        if not names:
            self.message.configure(text="No subfolders here.\nYou can still choose this folder.")
            return
        self.message.place_forget()
        for name in names:
            self.folders.insert("", "end", text=name, image=self.folder)
        self.folders.yview_moveto(0)

    def destroy(self):
        if self.timer:
            self.after_cancel(self.timer)
        self.path.trace_remove("write", self.trace_id)
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()
