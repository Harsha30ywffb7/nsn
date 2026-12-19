"""Owner-controlled loyalty card design, shared by preview and member page."""
import html
import re
from card_references import REFERENCES, CSS as REF_CSS

# Layout and colour inspirations drawn from the nine references; original NSN artwork only.
THEMES = {
 'NSN Classic': ('#173b2d','#fff4e4','#172d25','#f5ecdc','#b79361','rounded','solid','left','✓','serif'),
 'Sage Badges': ('#354f32','#e8edda','#233821','#d5dec1','#53694e','scalloped','solid','center','✓','serif'),
 'Brick Café': ('#9d2d31','#fff0d7','#45211b','#f2d8b5','#963a39','round','double','left','✿','sans'),
 'Lagoon Punch': ('#104952','#ccecf0','#102c33','#b8e4e9','#97521f','round','solid','center','★','sans'),
 'Blush Stripe': ('#992850','#fff1f5','#54132a','#f7d7e4','#a24c6b','scalloped','stripe','center','♥','serif'),
 'Tangerine Ticket': ('#a93c07','#fff0dc','#4b260f','#ffe0b8','#ad4b1a','round','dashed','left','✓','sans'),
 'Ivory Ink': ('#96283a','#fffaf0','#4a2529','#faead9','#a84450','round','solid','left','✿','serif'),
 'Olive Paper': ('#4e582b','#f5f3d9','#393e22','#e8e8bd','#787d4c','scalloped','dotted','center','◆','serif'),
 'Deep Matcha': ('#c4e581','#223019','#f5f8e8','#14220e','#9cbb67','scalloped','solid','left','★','sans'),
 'Cobalt Stitch': ('#33378a','#f8f3e8','#25275e','#e7e4fa','#5556aa','round','dashed','center','✦','sans'),
}
PATTERNS={
 'NSN Classic':'woven','Sage Badges':'badges','Brick Café':'inkpress','Lagoon Punch':'punch-grid',
 'Blush Stripe':'awning','Tangerine Ticket':'ticket','Ivory Ink':'paper','Olive Paper':'watermark',
 'Deep Matcha':'bold-waves','Cobalt Stitch':'stitched',
}
LAYOUTS=dict(zip(THEMES,('crest','badges','poster','punch-ticket','awning','tearoff','editorial','gallery','bold-banner','stitched-frame')))
PALETTE=('accent','surface','card_ink','card_panel','card_edge','style','card_border','card_align','mark','card_font')
COPY={
 'card_ref_label': ('Card label','Loyalty card'),
 'card_company_details': ('Company details',''),
 'card_kicker': ('Brand line','{brand}'),
 'card_title': ('Main title','{name}’s card'),
 'tagline': ('Tagline','Shop. Stamp. Repeat.'),
 'card_welcome': ('Welcome heading','Welcome bonus'),
 'card_welcome_note': ('Welcome note','Separate from purchase rewards.'),
 'card_purchase': ('Purchase heading','Purchase reward'),
 'card_pitch': ('Reward message','{goal} purchase stamps unlock one garment worth up to {gift_cap}.'),
 'card_ready': ('Gift-ready message','{gifts} gift(s) ready. Show this card to staff. One garment worth up to {gift_cap} for this reward.'),
 'card_next': ('Next stamp label','Next purchase stamp'),
 'card_available': ('Available stamp message','available for a qualifying paid bill'),
 'card_history': ('History heading','Recent purchase stamps'),
 'card_empty': ('Empty history message','No purchase stamps yet'),
 'card_reminders': ('Reminders label','WhatsApp reward reminders'),
 'card_save': ('Reminders button','Save preference'),
 'card_success': ('Claim success message','Purchase stamp added.'),
}
DEFAULT={'reward_theme':'NSN Classic','card_pattern':'plain','stamp_art':'logo','stamp_logo_size':'full','card_layout':'classic','stamp_logo_tone':'original','ref_front':'#173B2D','ref_front_ink':'#FFFFFF','ref_empty':'#FAF1DF',**dict(zip(PALETTE,THEMES['NSN Classic'])),**{k:v for k,(_,v) in COPY.items()}}
CSS="""
.loyalty{position:relative;isolation:isolate;margin:16px auto;padding:clamp(15px,5vw,32px);max-width:590px;color:var(--lc-ink);background:var(--lc-surface);border:2px var(--lc-border) var(--lc-edge);border-radius:22px;box-shadow:0 10px 32px #161e191b;overflow-wrap:anywhere}
.loyalty[data-edge=stripe]{border:0;border-left:10px solid var(--lc-edge)}
.loyalty[data-edge=double]{border-width:6px}
.loyalty[data-edge=none]{border:0}
.loyalty[data-align=center] .lc-head{text-align:center;display:block}
.loyalty[data-align=center] .lc-logo{margin:0 auto 12px}
.lc-head{display:flex;align-items:center;gap:14px;margin-bottom:17px}
.lc-logo{display:block;flex:none;width:62px;height:62px;object-fit:contain;border-radius:14px;background:transparent;padding:0}
/* Original surface graphics and treatments inspired by printed loyalty cards. */
.loyalty[data-pattern=woven]{background-image:repeating-linear-gradient(0deg,transparent 0 7px,color-mix(in srgb,var(--lc-edge) 16%,transparent) 8px 9px),repeating-linear-gradient(90deg,transparent 0 7px,color-mix(in srgb,var(--lc-edge) 13%,transparent) 8px 9px)}
.loyalty[data-pattern=badges] .lc-part{border-radius:28px;border-width:0;background:var(--lc-panel)}
.loyalty[data-pattern=badges] .lc-head{border-radius:28px;padding:15px;background:var(--lc-panel)}
.loyalty[data-pattern=inkpress] .lc-head{padding:15px;border-left:9px solid var(--lc-fill);background:var(--lc-panel);border-radius:3px}
.loyalty[data-pattern=inkpress] .lc-stamp{outline:1px dashed var(--lc-edge);outline-offset:-4px}
.loyalty[data-pattern=punch-grid]{background-image:radial-gradient(color-mix(in srgb,var(--lc-edge) 33%,transparent) 1px,transparent 1px);background-size:12px 12px}
.loyalty[data-pattern=punch-grid] .lc-part{border-width:2px;border-radius:7px}
.loyalty[data-pattern=awning]{background-image:repeating-linear-gradient(90deg,transparent 0 14px,color-mix(in srgb,var(--lc-edge) 21%,transparent) 14px 28px)}
.loyalty[data-pattern=awning] .lc-head{background:var(--lc-panel);padding:15px;border-radius:15px 15px 28px 28px}
.loyalty[data-pattern=ticket]{border-radius:10px}
.loyalty[data-pattern=ticket] .lc-head{padding:12px;border-bottom:3px dotted var(--lc-edge)}
.loyalty[data-pattern=ticket] .lc-part{border:2px dashed var(--lc-edge);border-radius:3px}
.loyalty[data-pattern=paper]{border-radius:7px;border:3px double var(--lc-edge)}
.loyalty[data-pattern=paper] .lc-part{background:transparent;border-width:1px 0 0;border-radius:0}
.loyalty[data-pattern=watermark]{background-image:radial-gradient(ellipse at 85% 0%,color-mix(in srgb,var(--lc-edge) 37%,transparent),transparent 44%),repeating-linear-gradient(135deg,transparent 0 10px,color-mix(in srgb,var(--lc-edge) 12%,transparent) 10px 11px)}
.loyalty[data-pattern=watermark] .lc-part{border-radius:40px 16px 40px 16px}
.loyalty[data-pattern=bold-waves]{background-image:repeating-radial-gradient(ellipse at 100% 0%,transparent 0 16px,color-mix(in srgb,var(--lc-edge) 21%,transparent) 17px 19px,transparent 20px 32px)}
.loyalty[data-pattern=bold-waves] .lc-part{border-radius:7px 33px 7px 33px}
.loyalty[data-pattern=stitched] .lc-part{border:2px dashed var(--lc-edge);border-radius:7px;outline:1px solid var(--lc-edge);outline-offset:3px;margin:12px 4px}
.loyalty[data-pattern=stitched] .lc-logo{outline:1px dashed var(--lc-edge);outline-offset:3px}

/* Alternative compositions are owner-selectable separately from the surface art. */
.loyalty[data-layout=crest] .lc-head{display:flex;flex-direction:column;text-align:center;gap:8px;border-bottom:3px double var(--lc-edge);padding-bottom:15px}
.loyalty[data-layout=crest] .lc-logo{width:76px;height:76px;border-radius:100%;outline:1px solid var(--lc-edge);margin:0}
.loyalty[data-layout=badges] .lc-head{display:grid;grid-template-columns:1fr auto;text-align:left;align-items:center}
.loyalty[data-layout=badges] .lc-head>div{grid-column:1;grid-row:1}
.loyalty[data-layout=badges] .lc-logo{grid-column:2;grid-row:1;margin:0;width:58px;height:58px}
.loyalty[data-layout=badges] .lc-part{border-radius:36px;padding:17px}
.loyalty[data-layout=poster] .lc-head{position:relative;display:block;min-height:135px;padding:18px 86px 18px 17px;text-align:left}
.loyalty[data-layout=poster] .lc-logo{position:absolute;right:12px;bottom:12px;width:68px;height:68px;margin:0}
.loyalty[data-layout=poster] .lc-head h1{font-weight:900;text-transform:uppercase;letter-spacing:-.045em}
.loyalty[data-layout=punch-ticket] .lc-head{display:grid;grid-template-columns:60px 1fr;gap:13px;text-align:left;border-bottom:3px dotted var(--lc-edge);padding-bottom:17px}
.loyalty[data-layout=punch-ticket] .lc-logo{width:55px;height:55px;margin:0;border-radius:9px;outline:1px solid var(--lc-edge)}
.loyalty[data-layout=punch-ticket] .lc-part{border-radius:2px;border-width:2px}
.loyalty[data-layout=awning] .lc-head{position:relative;display:flex;flex-direction:column;text-align:center;gap:6px;padding-top:22px;border-top:8px solid var(--lc-fill)}
.loyalty[data-layout=awning] .lc-logo{margin:0;width:53px;height:53px}
.loyalty[data-layout=tearoff] .lc-head{display:flex;flex-direction:row-reverse;justify-content:space-between;text-align:left;padding:10px 0 16px;border-bottom:4px dotted var(--lc-edge)}
.loyalty[data-layout=tearoff] .lc-logo{margin:0;width:58px;height:58px;border-radius:5px}
.loyalty[data-layout=tearoff] .lc-next{margin-top:13px;padding-top:10px;border-top:2px dashed var(--lc-edge)}
.loyalty[data-layout=editorial] .lc-head{position:relative;display:block;text-align:left;padding:6px 0 9px 18px;border-left:4px solid var(--lc-fill)}
.loyalty[data-layout=editorial] .lc-logo{width:43px;height:43px;margin:0 0 4px 0;border-radius:8px}
.loyalty[data-layout=editorial] .lc-part{border-width:1px 0 0;border-radius:0}
.loyalty[data-layout=gallery] .lc-head{display:flex;flex-direction:column;text-align:center}
.loyalty[data-layout=gallery] .lc-logo{width:87px;height:87px;margin:0;outline:1px solid var(--lc-edge);outline-offset:4px;border-radius:20px 20px 34px 34px}
.loyalty[data-layout=gallery] .lc-part{border-radius:30px 10px}
.loyalty[data-layout=bold-banner] .lc-head{display:flex;text-align:left;border-radius:16px 4px;padding:14px;background:var(--lc-panel)}
.loyalty[data-layout=bold-banner] .lc-logo{width:64px;height:64px;margin:0;border-radius:20px}
.loyalty[data-layout=bold-banner] .lc-head h1{font-weight:900;letter-spacing:-.04em}
.loyalty[data-layout=stitched-frame]{outline:2px dashed var(--lc-edge);outline-offset:-10px;padding:clamp(18px,6vw,37px)}
.loyalty[data-layout=stitched-frame] .lc-head{display:block;text-align:center}
.loyalty[data-layout=stitched-frame] .lc-logo{border-radius:5px;margin:0 auto 10px;width:59px;height:59px}
.loyalty h1{font-family:var(--lc-family);font-size:clamp(25px,7vw,36px);line-height:1.12;margin:0 0 5px}
.lc-kicker{font-size:.78rem;font-weight:750;letter-spacing:.09em;text-transform:uppercase;margin:0 0 3px}
.lc-lead{margin-bottom:0}
.lc-part{background:var(--lc-panel);border:1px solid var(--lc-edge);border-radius:14px;margin:9px 0;padding:12px}
.lc-part h3{font:700 1rem/1.3 system-ui;margin:0 0 8px}
.lc-part p{margin:7px 0 0}.lc-marks{display:grid;grid-template-columns:repeat(auto-fit,minmax(35px,1fr));gap:5px;max-width:345px}
.lc-marks.welcome{grid-template-columns:repeat(auto-fit,35px)}.lc-marks.purchase{grid-template-columns:repeat(6,minmax(0,1fr))}
.lc-stamp{display:grid;place-items:center;aspect-ratio:1;width:100%;max-width:52px;border-radius:12px;border:1px solid var(--lc-edge);font-size:clamp(12px,4vw,18px);font-weight:750;color:var(--lc-ink);background:var(--lc-surface)}
.loyalty[data-unified=true] .lc-head{padding-bottom:15px;border-bottom:1px solid var(--lc-edge)}
.loyalty[data-unified=true] .lc-part{padding:clamp(12px,5vw,23px);border-radius:19px}
.loyalty[data-unified=true] .lc-part h3{text-align:center;margin-bottom:12px;letter-spacing:.025em}
.loyalty[data-unified=true] .lc-marks.purchase{margin:auto;max-width:360px;gap:clamp(6px,3vw,13px);grid-template-columns:repeat(4,minmax(0,1fr))}
.loyalty[data-unified=true] .lc-stamp{max-width:none}
.loyalty[data-unified=true] .lc-result{text-align:center}
.loyalty[data-unified=true] .lc-next{text-align:center}
.lc-stamp.round{border-radius:100%}.lc-stamp.square{border-radius:2px}
.lc-stamp.scalloped{clip-path:polygon(50% 0,63% 10%,79% 9%,86% 24%,100% 36%,94% 50%,100% 64%,86% 76%,79% 91%,63% 90%,50% 100%,37% 90%,21% 91%,14% 76%,0 64%,6% 50%,0 36%,14% 24%,21% 9%,37% 10%);border:0;box-shadow:inset 0 0 0 14px color-mix(in srgb,var(--lc-edge) 32%,transparent)}
.lc-stamp.scalloped{--badge-shape:polygon(50% 0,63% 10%,79% 9%,86% 24%,100% 36%,94% 50%,100% 64%,86% 76%,79% 91%,63% 90%,50% 100%,37% 90%,21% 91%,14% 76%,0 64%,6% 50%,0 36%,14% 24%,21% 9%,37% 10%)}
.lc-stamp-logo{width:75%;height:75%;object-fit:contain;border-radius:50%;padding:0;background:transparent}
.loyalty[data-logo-size=full] .lc-stamp.logo-mark{position:relative;box-sizing:border-box}
.loyalty[data-logo-size=full] .lc-stamp.logo-mark.scalloped{clip-path:none;background:none;border:0}
.loyalty[data-logo-size=full] .lc-stamp.logo-mark.scalloped::before{position:absolute;inset:0;content:"";background:var(--lc-fill);clip-path:var(--badge-shape)}
.loyalty[data-logo-size=full] .lc-stamp.logo-mark .lc-stamp-logo{position:absolute;inset:1px;width:calc(100% - 2px);height:calc(100% - 2px);padding:0;border-radius:0;background:transparent;object-fit:contain}
.lc-stamp.on{background:var(--lc-fill);color:var(--lc-mark-ink);box-shadow:none}
.lc-result{font-weight:650;margin:13px 0 6px}.lc-next{margin:0;font-size:.87rem}
"""
CSS+=REF_CSS+"""
.loyalty .lc-stamp-logo.tint,.loyalty[data-reference] .lc-stamp.logo-mark .lc-stamp-logo.tint,.loyalty[data-logo-size=full] .lc-stamp.logo-mark .lc-stamp-logo.tint{background:var(--lc-stamp-ink);mask:var(--lc-logo-source) center / contain no-repeat;-webkit-mask:var(--lc-logo-source) center / contain no-repeat}
"""
CHOICES={'stamp_art':('logo','symbol'),'stamp_logo_size':('full','inset'),'card_layout':('classic',*LAYOUTS.values()),'card_pattern':('plain',*PATTERNS.values()),'style':('rounded','round','square','scalloped'),'card_border':('solid','dashed','dotted','double','stripe','none'),'card_align':('left','center'),'card_font':('sans','serif','mono')}
REF_COLORS=('ref_front','ref_front_ink','ref_empty')
TONES=('original','theme ink')
COLORS=('accent','surface','card_ink','card_panel','card_edge')
FONTS={'sans':'system-ui,sans-serif','serif':'Georgia,serif','mono':'monospace'}
def esc(s):
 return html.escape(str(s),quote=True)
def validated(cfg):
 d={**DEFAULT,**cfg}
 if d['reward_theme'] not in (*THEMES,*REFERENCES) or d['stamp_logo_tone'] not in TONES or any(d[k] not in opts for k,opts in CHOICES.items()):
  raise ValueError('Choose an available card style, border, alignment and typeface.')
 if not all(re.fullmatch('#[a-fA-F0-9]{6}',d[k]) for k in (*COLORS,*REF_COLORS)):
  raise ValueError('Use #RRGGBB for all five colours.')
 if not 2<=len(d['brand'])<=50 or any(len(d[k])>180 for k in COPY) or not 1<=len(d['mark'])<=4:
  raise ValueError('Use a 2–50 character brand, short card labels and a 1–4 character stamp mark.')
 return d
def rules(goal,welcome):
 if not re.fullmatch(r'[0-9]{1,2}',goal) or not 1<=int(goal)<=24 or not re.fullmatch(r'[0-9]{1,2}',welcome) or not 0<=int(welcome)<=12:
  raise ValueError('Use 1–24 purchase stamps and 0–12 welcome stamps.')
 return str(int(goal)),str(int(welcome))
def ref_preset(name):
 ref=REFERENCES[name]
 return dict(zip(PALETTE,(ref.fill,ref.back,ref.ink,ref.back,ref.edge,ref.shape,'none','left','✓',ref.font)),
             card_layout='classic',card_pattern='plain',stamp_art='logo',stamp_logo_size='full',stamp_logo_tone='theme ink',
             ref_front=ref.front,ref_front_ink=ref.front_ink,ref_empty=ref.blank)
def initialise(db):
 db.executemany('INSERT OR IGNORE INTO settings VALUES(?,?)',DEFAULT.items())
def label(cfg,key,**data):
 value=cfg.get(key,DEFAULT[key])
 values={'brand':cfg.get('brand','NSN TEXTILES'),**data}
 return esc(re.sub(r'\{(name|brand|goal|gifts|gift_cap|visits)\}',lambda m:str(values.get(m[1],m[0])),value))
def render(cfg,name,welcome,step,goal,gifts=0,next_stamp='',logo='/logo',*,unified=False,visits=None,cap=200000):
 d=validated({'stamp_art':'symbol',**cfg})
 ref=REFERENCES.get(d['reward_theme'])
 if unified and d['card_purchase']==DEFAULT['card_purchase']:d['card_purchase']='Stamps'
 if unified and d['card_pitch'] in (DEFAULT['card_pitch'],'{goal} purchase stamps unlock one garment worth up to ₹2,000.'):
  d['card_pitch']='Fill the card to earn one garment worth up to {gift_cap}.'
 old_default={'card_ready':'{gifts} gift(s) ready. Show this card to staff. One garment worth up to ₹2,000 per reward.','card_pitch':'{goal} purchase stamps unlock one garment worth up to ₹2,000.'}
 for k,old in old_default.items():
  if d[k]==old:d[k]=DEFAULT[k]
 vals=dict(name=name,goal=goal,gifts=gifts,gift_cap=f'₹{cap/100:,.2f}'.removesuffix('.00'),visits=visits or goal)
 def copy(k):return label(d,k,**vals)
 def stamps(n,total,kind):
  if d['stamp_art']=='logo':
   earned='<i class="lc-stamp-logo tint" aria-hidden="true"></i>' if d['stamp_logo_tone']=='theme ink' else f'<img class="lc-stamp-logo" src="{esc(logo)}" alt="">'
  else:earned=esc(d['mark'])
  return f'<div class="lc-marks {kind}">'+''.join(f'<span class="lc-stamp {d["style"]} {("on logo-mark" if d["stamp_art"]=="logo" else "on") if j<=n else ""}" aria-label="Stamp {j}: {"earned" if j<=n else "not yet earned"}">{earned if j<=n else j}</span>' for j in range(1,total+1))+'</div>'
 def luma(c):
  rgb=[int(c[i:i+2],16)/255 for i in (1,3,5)]
  return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),rgb))
 ink='#111111' if luma(d['accent'])>.18 else '#ffffff'
 css=f'--lc-fill:{d["accent"]};--lc-surface:{d["surface"]};--lc-ink:{d["card_ink"]};--lc-panel:{d["card_panel"]};--lc-edge:{d["card_edge"]};--lc-mark-ink:{ink};--lc-font:{FONTS[d["card_font"]]};--lc-family:var(--lc-font);--lc-border:{d["card_border"] if d["card_border"]!="stripe" else "solid"}'
 bonus=f'<section class="lc-part"><h3>{copy("card_welcome")} · {welcome}/{welcome}</h3>{stamps(welcome,welcome,"welcome")}<p>{copy("card_welcome_note")}</p></section>' if welcome and not unified else ''
 description=copy('card_company_details')
 details=f'<p class="lc-store">{description}</p>' if description else ''
 msg=f'<p class="lc-result">{copy("card_ready" if gifts else "card_pitch")}</p><p class="lc-next">{copy("card_next")}: {esc(next_stamp) if next_stamp else copy("card_available")}</p>'
 title=copy('card_kicker') if ref else copy('card_title')
 kicker=copy('card_ref_label') if ref else copy('card_kicker')
 config=''
 if ref:
  config=f' data-reference="{ref.slug}"'
  block_ink='#121b12' if luma(d['ref_empty'])>.18 else '#ffffff'
  css+=f';--lc-front:{d["ref_front"]};--lc-front-ink:{d["ref_front_ink"]};--lc-blank:{d["ref_empty"]};--lc-blank-ink:{block_ink}'
  msg='<section class="lc-ref-tail">'+msg+details+'</section>'
  details=''
  name_line=f'<p class="lc-lead">{copy("card_title")}</p>'
 else:name_line=''
 # CSS URL is restricted to the app's own logo endpoint or its locally prepared preview data.
 local_logo=logo if re.fullmatch(r"/[a-z-]+|data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=]+",logo) else '/logo'
 # Choose a stamp-ink shade from the theme where readable, then fall back to contrast.
 preferred=d['card_ink']
 l1,l2=sorted((luma(preferred),luma(d['accent'])),reverse=True)
 tone=preferred if (l1+.05)/(l2+.05)>=3 else ink
 css+=f";--lc-logo-source:url('{local_logo}');--lc-stamp-ink:{tone}"
 return f'''<article class="loyalty" data-theme="{esc(d["reward_theme"])}" data-edge="{d["card_border"]}" data-align="{d["card_align"]}" data-unified="{str(unified).lower()}" data-pattern="{d["card_pattern"]}" data-logo-size="{d["stamp_logo_size"]}" data-layout="{d["card_layout"]}"{config} style="{esc(css)}">
 <header class="lc-head"><img class="lc-logo" src="{esc(local_logo)}" alt=""><div><p class="lc-kicker">{kicker}</p><h1>{title}</h1><p class="lc-lead">{copy("tagline")}</p>{name_line}</div></header>
 {bonus}<section class="lc-part"><h3>{copy("card_purchase")} · {step}/{goal}</h3>{stamps(step,goal,"purchase")}</section>
 {msg}{details}</article>'''
