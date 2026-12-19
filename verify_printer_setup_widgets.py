"""Smoke test for printer choice and persistence (requires Tk)."""
import sqlite3, tempfile, tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch
import desk_sales

def walk(w):
    for child in w.winfo_children():
        yield child
        yield from walk(child)

with tempfile.TemporaryDirectory() as tmp:
    path=str(Path(tmp)/"test.db")
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)")
        c.executemany("INSERT INTO settings VALUES (?,?)",[("receipt_printer",""),("label_printer",""),("printer_setup_done","0")])
    root=tk.Tk(); root.withdraw(); errors=[]
    root.report_callback_exception=lambda t,v,b: errors.append(v)
    class Fake(desk_sales.ShopPages):
        role="owner"; user="owner"
        def __init__(self): self.root=root; self.path=path
        def db(self): return sqlite3.connect(path)
        def cfg(self,key):
            with self.db() as c: return c.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()[0]
    desk=Fake()
    with patch("receipt_printer.printers",return_value=["Receipt Queue","Label Queue"]), patch("desk_sales.st.audit",autospec=True) as audit:
        desk.printer_setup(); root.update_idletasks()
        win=next(x for x in walk(root) if isinstance(x,tk.Toplevel))
        boxes=[x for x in walk(win) if isinstance(x,ttk.Combobox)]
        assert len(boxes)==2
        boxes[0].set("Receipt Queue"); boxes[1].set("Label Queue")
        next(x for x in walk(win) if isinstance(x,ttk.Button) and x.cget("text")=="Save choices").invoke()
        assert not errors, errors
        assert desk.cfg("receipt_printer")=="Receipt Queue" and desk.cfg("label_printer")=="Label Queue" and desk.cfg("printer_setup_done")=="1"
        audit.assert_called_once()
    with patch("receipt_printer.printers",return_value=["Receipt Queue"]), patch("tkinter.messagebox.showerror") as error:
        desk.printer_setup(); root.update_idletasks()
        win=next(x for x in walk(root) if isinstance(x,tk.Toplevel))
        next(x for x in walk(win) if isinstance(x,ttk.Button) and x.cget("text")=="Save choices").invoke()
        error.assert_called_once()
        assert desk.cfg("label_printer")=="Label Queue" and win.winfo_exists()
        win.destroy()
    root.destroy()
print("Printer selection, persistence and unavailable queue checks passed.")
