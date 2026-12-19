"""Shared shop branding for native UI and thermal receipts."""
import base64
from pathlib import Path
import tkinter as tk

def png(data, sample_limit=1600):
    if len(data)<33 or data[:16]!=b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR':
        raise ValueError('Choose a valid PNG logo.')
    dims=[int.from_bytes(data[k:k+4],'big') for k in (16,20)]
    if any(not 1<=n<=sample_limit for n in dims):
        raise ValueError('Use a PNG logo up to 1,600 × 1,600 pixels.')
    return dims

def thumbnail(root, value='', limit=96):
    if value.startswith('data:image/png;base64,'):
        try:
            raw=base64.b64decode(value.split(',',1)[1],validate=True)
            png(raw)
            photo=tk.PhotoImage(master=root,data=value.split(',',1)[1],format='png')
        except (ValueError,tk.TclError):photo=None
    else:photo=None
    if photo is None:
        photo=tk.PhotoImage(master=root,file=str(Path(__file__).with_name('fox.png')))
    n=max(1,(max(photo.width(),photo.height())+limit-1)//limit)
    return photo.subsample(n,n) if n>1 else photo

def thermal(root,value):
    if not value.startswith('data:image/png;base64,'):return None
    photo=thumbnail(root,value)
    w,h=photo.width(),photo.height()
    pixels=bytearray()
    for y in range(h):
        for x in range(w):
            if photo.transparency_get(x,y):pixels.append(255)
            else:
                r,g,b=photo.get(x,y)
                pixels.append((54*r+183*g+19*b)//256)
    return w,h,bytes(pixels)
