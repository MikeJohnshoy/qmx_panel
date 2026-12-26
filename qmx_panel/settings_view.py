"""The Radio tab of the Settings window: the QMX menus as one collapsible outline."""
import threading
import tkinter as tk
from tkinter import ttk

from .menu_model import Node


class RadioMenuView(ttk.Frame):
    def __init__(self, master, read_callback=None, **kw):
        super().__init__(master, **kw)
        self.read_callback = read_callback      # (progress) -> (firmware, Node); runs in a thread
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

    # ---- content
    def load(self, root, firmware=None, note=""):
        self.root_node = root
        self.status_var.set(f"Firmware {firmware or '?'}  {note}".strip())
        self.refill()

    def refill(self):
        self.tree.delete(*self.tree.get_children())
        if not self.root_node:
            return
        pat = self.filter_var.get().strip().lower()
        for child in self.root_node.children:
            self._add("", child, pat)
        if pat:
            self.set_open(True)

    def _matches(self, node, pat):
        return (not pat or pat in node.name.lower()
                or pat in (node.value or "").lower()
                or any(self._matches(c, pat) for c in node.children))

    def _add(self, parent, node, pat):
        if not self._matches(node, pat):
            return
        iid = self.tree.insert(parent, "end", text=node.name, values=(node.value or "",),
                               open=False)
        for c in node.children:
            self._add(iid, c, pat)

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
