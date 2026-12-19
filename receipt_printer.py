# Printer queue helpers for receipt PDFs
import os, subprocess
def printers():
    if os.name != "nt":
        p = subprocess.run(["lpstat", "-p"], capture_output=True, text=True, check=True)
        return sorted(line.split()[1] for line in p.stdout.splitlines() if line.startswith("printer ") and len(line.split()) > 1)
    import ctypes
    from ctypes import wintypes as w
    Info = type("Info", (ctypes.Structure,), {"_fields_": [("name", w.LPWSTR), ("server", w.LPWSTR), ("attributes", w.DWORD)]})
    enum = ctypes.WinDLL("winspool.drv", use_last_error=True).EnumPrintersW
    enum.argtypes = [w.DWORD, w.LPWSTR, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD)]
    enum.restype = w.BOOL
    needed, count = w.DWORD(), w.DWORD()
    ok = enum(6, None, 4, None, 0, ctypes.byref(needed), ctypes.byref(count))
    if not needed.value:
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        return []
    buf = ctypes.create_string_buffer(needed.value)
    if not enum(6, None, 4, buf, needed.value, ctypes.byref(needed), ctypes.byref(count)):
        raise ctypes.WinError(ctypes.get_last_error())
    items = ctypes.cast(buf, ctypes.POINTER(Info))
    return sorted({items[i].name for i in range(count.value) if items[i].name})

def print_pdf(path, printer):
    if not printer:
        raise ValueError("Select a printer first.")
    if printer not in printers():
        raise ValueError("The selected printer is not installed.")
    if os.name != "nt":
        subprocess.run(["lp", "-d", printer, os.fspath(path)], check=True, capture_output=True, text=True)
        return
    import ctypes
    from ctypes import wintypes as w
    shell = ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteW
    shell.argtypes = [w.HWND, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ctypes.c_int]
    shell.restype = ctypes.c_void_p
    result = shell(None, "printto", os.path.abspath(os.fspath(path)), '"' + printer + '"', None, 0)
    if not result or result <= 32:
        raise OSError(f"PDF print-to failed (code {result}). Set a PDF app that supports print-to.")
    