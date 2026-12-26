"""The Radio tab of the Settings window: the QMX menus as one collapsible outline."""
import threading
import tkinter as tk
from tkinter import ttk

from tkinter import simpledialog

from . import menu_edit
from .menu_model import Node


class RadioMenuView(ttk.Frame):
    def __init__(self, master, read_callback=None, edit_callback=None, saved_callback=None, **kw):
        super().__init__(master, **kw)
        self.read_callback = read_callback      # (progress) -> (firmware, Node); runs in a thread
        self.edit_callback = edit_callback      # (path, name, target) -> (old, new, read_back); runs in a thread
        self.saved_callback = saved_callback    # () called after an edit so the cache can be rewritten
        self.firmware = None
        self.nodes = {}                         # tree item id -> (Node, group names above it)
        self.root_node = None
        self.filter_var = tk.StringVar()
        self.status_var = tk.StringVar(value="No menu read yet: press Read from radio")

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=6, pady=6)
        ttk.Button(bar, text="Expand all", command=lambda: self.set_open(True)).pack(side="left")
        ttk.Button(bar, text="Collapse all", command=lambda: self.set_open(False)).pack(side="left", padx=4)
        ttk.Label(bar, text="Filter").pack(side="left", padx=(12, 2))
        e = ttk.Entry(bar, textvariable=self.filter_var, width=18)
        e.pack(side="left")
        self.filter_var.trace_add("write", lambda *_: self.refill())
        self.read_btn = ttk.Button(bar, text="Read from radio", command=self.read_radio)
        self.read_btn.pack(side="right")
        if read_callback is None:
            self.read_btn.state(["disabled"])

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, padx=6)
        self.tree = ttk.Treeview(frame, columns=("value",), selectmode="browse")
        self.tree.heading("#0", text="Menu")
        self.tree.heading("value", text="Value")
        self.tree.column("#0", width=300)
        self.tree.column("value", width=200)
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        ttk.Label(self, textvariable=self.status_var).pack(anchor="w", padx=6, pady=6)
        self.tree.bind("<Double-1>", self.edit_selected)
        self.tree.bind("<Return>", self.edit_selected)

    # ---- content
    def load(self, root, firmware=None, note=""):
        self.root_node, self.firmware = root, firmware
        self.status_var.set(f"Firmware {firmware or '?'}  {note}".strip())
        self.refill()

    def refill(self):
        self.tree.delete(*self.tree.get_children())
        self.nodes = {}
        if not self.root_node:
            return
        pat = self.filter_var.get().strip().lower()
        for child in self.root_node.children:
            self._add("", child, pat, ())
        if pat:
            self.set_open(True)

    def _matches(self, node, pat):
        return (not pat or pat in node.name.lower()
                or pat in (node.value or "").lower()
                or any(self._matches(c, pat) for c in node.children))

    def _add(self, parent, node, pat, path):
        if not self._matches(node, pat):
            return
        iid = self.tree.insert(parent, "end", text=node.name, values=(node.value or "",),
                               open=False)
        self.nodes[iid] = (node, path)
        for c in node.children:
            self._add(iid, c, pat, path + (node.name,))

    def set_open(self, state, parent=""):
        for iid in self.tree.get_children(parent):
            self.tree.item(iid, open=state)
            self.set_open(state, iid)

    # ---- reading from the radio, off the UI thread
    def read_radio(self):
        self.read_btn.state(["disabled"])
        self.status_var.set("Reading the radio's menus... CAT is paused")

        def work():
            try:
                fw, root = self.read_callback(
                    lambda name: self.after(0, self.status_var.set,
                                            f"Reading the radio's menus... {name}"))
                self.after(0, lambda: self._done(fw, root, None))
            except Exception as e:                       # shown, never raised into Tk
                err = e
                self.after(0, lambda: self._done(None, None, err))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, fw, root, err):
        self.read_btn.state(["!disabled"])
        if err:
            self.status_var.set(f"Read failed: {type(err).__name__}: {err}")
        else:
            self.load(root, fw, "(read from the radio)")

    # ---- editing, off the UI thread
    def edit_selected(self, _event=None):
        sel = self.tree.selection()
        if not sel or sel[0] not in self.nodes:
            return
        node, path = self.nodes[sel[0]]
        if node.kind != "item" or node.value is None:
            return                                   # a menu, or a row that was not read
        if self.edit_callback is None:
            return
        why = menu_edit.edit_denied(list(path), node.name)
        if why or not node.value.strip():
            self.status_var.set(f"{node.name} is read-only here: "
                                + (why or "it is a text entry; use the Terminal tab"))
            return
        target = simpledialog.askstring(
            "Set value", f"{' > '.join(path)} > {node.name}\n\nNow: {node.value}\n"
            "New value (a list value as the radio shows it; a number in the row's own steps):",
            initialvalue=node.value, parent=self)
        if target is None or not target.strip():
            return
        self.read_btn.state(["disabled"])
        self.status_var.set(f"Setting {node.name} to {target.strip()}... CAT is paused")

        def work():
            try:
                res = self.edit_callback(list(path), node.name, target.strip())
                self.after(0, lambda: self._edited(node, res, None))
            except Exception as e:
                err = e
                self.after(0, lambda: self._edited(node, None, err))

        threading.Thread(target=work, daemon=True).start()

    def _edited(self, node, res, err):
        self.read_btn.state(["!disabled"])
        if err:
            self.status_var.set(f"Not changed: {type(err).__name__}: {err}")
            return
        old, _shown, back = res
        node.value = back
        self.refill()
        if self.saved_callback:
            self.saved_callback()
        self.status_var.set(f"{node.name}: {old} -> {back} (read back from the radio)")
