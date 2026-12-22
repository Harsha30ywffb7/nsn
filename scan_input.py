"""Reusable scanner burst and stock-safe unsaved-cart helpers."""
class ScannerBurst:
    def __init__(self, submit, prefix="98", length=12, gap_ms=80):
        self.submit, self.prefix, self.length, self.gap_ms = submit, prefix, length, gap_ms
        self.value=""; self.last_ms=None; self.pending=None
    def reset(self):
        self.value=""; self.last_ms=None
        if callable(self.pending): self.pending()
        self.pending=None
    def character(self, value, now_ms):
        if not value or (self.last_ms is not None and now_ms-self.last_ms>self.gap_ms): self.reset()
        self.value=value; self.last_ms=now_ms
        return len(value)==self.length and value.startswith(self.prefix)
    def idle(self, value):
        if value==self.value and len(value)==self.length and value.startswith(self.prefix): self.submit(value)

def normalize_scan(value): return str(value).strip()

def add_to_cart(cart, item, price, quantity=1):
    quantity=int(quantity)
    if quantity<1: raise ValueError("Quantity must be positive.")
    sku=item["sku"]; old=cart.get(sku); total=quantity+(old["qty"] if old else 0)
    if total>int(item["stock"]): raise ValueError("Not enough stock for this size or color.")
    if old: old["qty"]=total
    else: cart[sku]=dict(sku=sku,qty=quantity,price=price,discount=0,
        name=" / ".join(x for x in (item["name"],item["size"],item["color"]) if x))
    return cart[sku]
