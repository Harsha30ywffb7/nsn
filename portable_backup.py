"""Manual encrypted portable backup and safe restore."""
import os
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
import device_crypto as crypto
import device_sync as sync

def save_snapshot(source, destination, phrase):
    raw = sync.snapshot(source)
    blob = crypto.encrypt(raw, phrase)
    dest = Path(destination).resolve()
    if dest == Path(source).resolve():
        raise ValueError("Choose a different backup file.")
    created = False
    try:
        with dest.open("x+b") as out:
            created = True
            out.write(blob)
            out.flush()
            os.fsync(out.fileno())
            out.seek(0)
            if crypto.decrypt(out.read(), phrase) != raw:
                raise ValueError("Backup verification failed.")
    except BaseException:
        if created:
            dest.unlink(missing_ok=True)
        raise
def restore_snapshot(filename, root, key, test, phrase):
    with Path(filename).open("rb") as src:
        blob = src.read(crypto.MAX + len(crypto.MAGIC) + 45)
    raw = crypto.decrypt(blob, phrase)
    return sync.restore_copy(root, key, test, raw, "", "", 0)
        
def add_buttons(desk, parent):
    row = ttk.Frame(parent)
    row.pack(fill="x")
    def backup():
        if not messagebox.askokcancel("Encrypted backup", "Save a copy on a separate drive or private storage. This is manual, not live sync. Keep the passphrase separately; it cannot be recovered if lost.", parent=desk.root): return
        phrase = simpledialog.askstring("Encrypted backup", "Create a separate passphrase (14-128 characters):", show="*", parent=desk.root)
        if phrase is None: return
        repeat = simpledialog.askstring("Encrypted backup", "Repeat the passphrase:", show="*", parent=desk.root)
        if repeat is None: return
        if phrase != repeat: messagebox.showerror("Encrypted backup", "Passphrases do not match.", parent=desk.root); return
        filename = filedialog.asksaveasfilename(parent=desk.root, title="Save encrypted backup on separate storage", initialfile=datetime.now().strftime("NSN-encrypted-backup-%Y%m%d-%H%M%S.nsnbak"), defaultextension=".nsnbak", filetypes=[("Encrypted backup", "*.nsnbak")])
        if not filename: return
        try: save_snapshot(desk.path, filename, phrase)
        except Exception as exc: messagebox.showerror("Backup failed", str(exc), parent=desk.root)
        else: messagebox.showinfo("Backup saved", "Encrypted copy saved and read back. Keep it off this computer and test a restore. Changes after this snapshot are not included.", parent=desk.root)
    def restore():
        filename = filedialog.askopenfilename(parent=desk.root, title="Open encrypted backup", filetypes=[("Encrypted backup", "*.nsnbak")])
        if not filename: return
        key = simpledialog.askstring("Restore encrypted backup", "New business key (lowercase letters, digits or hyphens):", parent=desk.root)
        if key is None: return
        phrase = simpledialog.askstring("Restore encrypted backup", "Backup passphrase:", show="*", parent=desk.root)
        if phrase is None: return
        if not messagebox.askyesno("Restore encrypted backup", "Create a separate business file from this snapshot? Current data will not be overwritten. This is not live sync.", parent=desk.root): return
        try: restore_snapshot(filename, desk.family_home, key.strip().lower(), desk.test, phrase)
        except Exception as exc: messagebox.showerror("Restore failed", str(exc), parent=desk.root)
        else: messagebox.showinfo("Restored", "Sign out and select the new business key. Use the restored owner password. Reconnect integrations as needed.", parent=desk.root)
    ttk.Button(row, text="Save encrypted backup...", command=backup).pack(side="left", padx=5)
    ttk.Button(row, text="Restore encrypted backup...", command=restore).pack(side="left", padx=5)
