"""Editable digital adaptations of the 13 supplied two-sided loyalty cards."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Reference:
    slug:str
    front:str
    front_ink:str
    back:str
    ink:str
    fill:str
    blank:str
    edge:str
    shape:str='round'
    font:str='sans'

REFERENCES={
 '01 • Sage Scallop': Reference('sage','#627c52','#fbf3d7','#627c52','#fbf3d7','#fbf3d7','#f1e9ce','#fbf3d7','scalloped','serif'),
 '02 • Brick & Cream': Reference('brick','#a63938','#f9e3c8','#f1e5bd','#812a2f','#a53938','#f1e5bd','#a53938','round','sans'),
 '03 • Aqua & Orange': Reference('aqua','#a8e1e8','#0b333a','#a8e1e8','#0b333a','#ec842e','#fff8e8','#bc5c25','round','sans'),
 '04 • Tangerine Card': Reference('tangerine','#f36b16','#231208','#ed6718','#231208','#fff9ed','#fff9ed','#9f410e','round','serif'),
 '05 • Cream & Red Ink': Reference('red-ink','#fff8e9','#a11f28','#fff8e9','#a11f28','#ad222d','#fff8e9','#ad222d','round','serif'),
 '06 • Olive & Ivory': Reference('olive','#9a9e61','#1c2d10','#f7f6da','#253623','#a0a465','#d7d8a6','#78834f','scalloped','sans'),
 '07 • Matcha Dark Green': Reference('matcha','#f2f4e3','#324a16','#263415','#f2f4e3','#a4ca70','#a4ca70','#a4ca70','scalloped','sans'),
 '08 • Cobalt Stitch': Reference('cobalt','#424694','#fbf3d9','#e7e3d1','#3c448b','#505399','#f7f4df','#53579e','round','sans'),
 '09 • Red Awning': Reference('red-awning','#ab0818','#fff4df','#ab0818','#fff2d8','#f7c2c7','#ab0818','#f6aeb5','scalloped','sans'),
 '10 • Candy Pink': Reference('pink','#ec5587','#55162e','#fff9f9','#862244','#f59abd','#fbe3ed','#a93768','rounded','serif'),
 '11 • Scallop Cream': Reference('scallop','#fff5d9','#572617','#fff5d9','#572617','#f2a963','#f8d9a1','#b65b30','scalloped','serif'),
 '12 • Neon Night': Reference('neon','#15121a','#f9e996','#15121a','#fff8e9','#f7c9ef','#a1f3be','#ffd8f5','rounded','sans'),
 '13 • White & Ink Blue': Reference('ink-blue','#fcfbf5','#1c2670','#fcfbf5','#1c2670','#27317d','#fcfbf5','#27317d','square','sans'),
}
CSS="""
/* These variants have separate front and stamp faces, as in the supplied cards. */
.loyalty[data-reference]{background:none;border:0;box-shadow:none;padding:0;max-width:550px;border-radius:0}
.loyalty[data-reference] .lc-head,.loyalty[data-reference] .lc-part,.loyalty[data-reference] .lc-ref-tail{
 box-sizing:border-box;padding:clamp(14px,5vw,27px);box-shadow:0 6px 19px #161e1922;border-radius:12px
}
.loyalty[data-reference] .lc-head{position:relative;display:flex;align-items:center;min-height:162px;gap:14px;text-align:left;
 background:var(--lc-front);color:var(--lc-front-ink);border:0;margin-bottom:10px}
.loyalty[data-reference] .lc-head h1{margin:0 0 .23em;font-size:clamp(25px,7vw,43px);line-height:.99;font-weight:850;letter-spacing:-.035em}
.loyalty[data-reference] .lc-logo{width:clamp(55px,20vw,115px);height:clamp(55px,20vw,115px);margin:0;background:transparent;border:0;outline:0;padding:0}
.loyalty[data-reference] .lc-kicker{margin-bottom:6px;font-size:.65rem;letter-spacing:.19em}
.loyalty[data-reference] .lc-lead{font-size:.83rem;font-weight:650}
.loyalty[data-reference] .lc-part,.loyalty[data-reference] .lc-ref-tail{background:var(--lc-surface);color:var(--lc-ink);border:0;outline:0;margin:10px 0}
.loyalty[data-reference] .lc-part h3{text-align:center;margin:0 0 13px;font-size:clamp(16px,4.8vw,25px);letter-spacing:-.022em}
.loyalty[data-reference] .lc-marks.purchase{margin:auto;max-width:390px;grid-template-columns:repeat(4,minmax(0,1fr));gap:clamp(8px,3.5vw,17px)}
.loyalty[data-reference] .lc-stamp{position:relative;max-width:none;font-size:clamp(13px,3.5vw,18px)}
.loyalty[data-reference] .lc-stamp:not(.on){background:var(--lc-blank);color:var(--lc-blank-ink);border-color:var(--lc-edge)}
.loyalty[data-reference] .lc-stamp.logo-mark .lc-stamp-logo{position:absolute;inset:0;width:100%;height:100%;padding:0;object-fit:contain;border-radius:0;background:none}
.loyalty[data-reference] .lc-result,.loyalty[data-reference] .lc-next,.lc-store{text-align:center}
.loyalty[data-reference] .lc-result{margin:0 0 5px}
.loyalty[data-reference] .lc-next,.lc-store{margin:7px 0 0}
.lc-store{font-size:.74rem;white-space:pre-line}
.loyalty[data-reference=sage] .lc-head{display:flex;flex-direction:column;justify-content:center;text-align:center}
.loyalty[data-reference=sage] .lc-head h1,.loyalty[data-reference=sage] .lc-part h3{font-family:Georgia,serif;font-weight:700;letter-spacing:0}
.loyalty[data-reference=sage] .lc-logo{width:53px;height:53px}
.loyalty[data-reference=brick] .lc-head{flex-direction:row-reverse;justify-content:space-between;border-radius:2px}
.loyalty[data-reference=brick] .lc-head h1,.loyalty[data-reference=brick] .lc-part h3{text-transform:uppercase}
.loyalty[data-reference=brick] .lc-part{border-radius:2px}
.loyalty[data-reference=brick] .lc-stamp{outline:1px dashed var(--lc-edge);outline-offset:-4px}
.loyalty[data-reference=aqua] .lc-head{display:flex;flex-direction:column;text-align:center;border-radius:4px;gap:6px}
.loyalty[data-reference=aqua] .lc-head h1{font-family:'Arial Black',system-ui,sans-serif;text-transform:uppercase;letter-spacing:-.065em}
.loyalty[data-reference=aqua] .lc-lead{background:#ef8b43;color:#362218;border-radius:7px;padding:4px 10px;display:inline-block}
.loyalty[data-reference=aqua] .lc-logo{width:50px;height:50px}
.loyalty[data-reference=tangerine] .lc-head,.loyalty[data-reference=tangerine] .lc-part{border-radius:4px}
.loyalty[data-reference=tangerine] .lc-head{flex-direction:row-reverse;justify-content:space-between}
.loyalty[data-reference=tangerine] .lc-kicker,.loyalty[data-reference=tangerine] .lc-head h1{text-transform:uppercase}
.loyalty[data-reference=red-ink] .lc-head{flex-direction:column;text-align:center;gap:5px;background:#fff8e9;border-radius:3px}
.loyalty[data-reference=red-ink] .lc-logo{width:56px;height:56px}
.loyalty[data-reference=red-ink] .lc-head h1{font-weight:900;transform:rotate(-2deg)}
.loyalty[data-reference=red-ink] .lc-lead{font-family:Georgia,serif;font-style:italic}
.loyalty[data-reference=olive] .lc-head{justify-content:center;text-align:center;isolation:isolate}
.loyalty[data-reference=olive] .lc-logo{position:absolute;inset:0;margin:auto;opacity:.23;width:138px;height:128px;z-index:-1}
.loyalty[data-reference=olive] .lc-head h1{font-family:'Segoe Print','Comic Sans MS',cursive;font-weight:600}
.loyalty[data-reference=matcha] .lc-head{flex-direction:row-reverse;justify-content:space-between}
.loyalty[data-reference=matcha] .lc-head h1{font-family:'Arial Black',system-ui,sans-serif;text-transform:uppercase;letter-spacing:-.065em}
.loyalty[data-reference=matcha] .lc-part h3{text-transform:none;letter-spacing:.024em}
.loyalty[data-reference=cobalt] .lc-head{justify-content:center;border-radius:4px;text-align:center}
.loyalty[data-reference=cobalt] .lc-head h1{font-family:'Arial Black',system-ui;font-weight:900;letter-spacing:-.07em}
.loyalty[data-reference=cobalt] .lc-part{outline:1px dashed var(--lc-edge);outline-offset:-9px;border-radius:4px}
.loyalty[data-reference=red-awning] .lc-head{min-height:180px;padding-bottom:38px;text-align:center;justify-content:center;isolation:isolate;overflow:hidden}
.loyalty[data-reference=red-awning] .lc-head::after{position:absolute;content:"";bottom:0;left:0;right:0;height:32px;background:repeating-linear-gradient(90deg,#f5a7b2 0 17px,#f8d1d2 17px 33px);border-top:8px dotted #a7091a;z-index:-1}
.loyalty[data-reference=red-awning] .lc-head h1,.loyalty[data-reference=red-awning] .lc-part h3{text-transform:uppercase}
.loyalty[data-reference=pink] .lc-head{flex-direction:column;justify-content:center;text-align:center}
.loyalty[data-reference=pink] .lc-logo{width:54px;height:54px}
.loyalty[data-reference=pink] .lc-head h1,.loyalty[data-reference=pink] .lc-part h3{font-family:Georgia,serif;letter-spacing:-.015em}
.loyalty[data-reference=pink] .lc-stamp{border-radius:50% 50% 38% 38%}
.loyalty[data-reference=scallop] .lc-head,.loyalty[data-reference=scallop] .lc-part{border-radius:0;border-block:9px dotted #e69b9c}
.loyalty[data-reference=scallop] .lc-head h1{font-family:Georgia,serif;font-weight:900;font-style:italic}
.loyalty[data-reference=scallop] .lc-head{flex-direction:row-reverse;justify-content:space-between}
.loyalty[data-reference=neon] .lc-head{flex-direction:column;justify-content:center;text-align:center;gap:6px}
.loyalty[data-reference=neon] .lc-logo{width:65px;height:65px}
.loyalty[data-reference=neon] .lc-head h1{text-transform:uppercase;letter-spacing:.09em;text-shadow:0 0 11px #ffd95d}
.loyalty[data-reference=neon] .lc-stamp:not(.on){border-radius:40% 52% 37% 49%}
.loyalty[data-reference=neon] .lc-stamp:nth-child(4n+1):not(.on){background:#f3a6eb}
.loyalty[data-reference=neon] .lc-stamp:nth-child(4n+2):not(.on){background:#f2ad92}
.loyalty[data-reference=neon] .lc-stamp:nth-child(4n+3):not(.on){background:#96e9df}
.loyalty[data-reference=neon] .lc-stamp:nth-child(4n+4):not(.on){background:#b8e780}
.loyalty[data-reference=ink-blue] .lc-head,.loyalty[data-reference=ink-blue] .lc-part{border-radius:1px}
.loyalty[data-reference=ink-blue] .lc-head h1{font-family:'Segoe Print','Comic Sans MS',cursive;font-weight:900}
.loyalty[data-reference=ink-blue] .lc-stamp:not(.on){border-width:1.5px;border-radius:8px 8px 45% 45%}
"""
