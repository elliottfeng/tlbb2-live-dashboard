# -*- coding: utf-8 -*-
"""Streamlit 地图渲染：把选中角色按场景分组生成 HTML Canvas（真实地图贴图 + 红点）"""
import os
import json
import base64
import io
import math
import time
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / 'resources'
MAPS = RES / 'maps'

_scene_cache = {}

_CN_DIGITS = '零一二三四五六七八九'


def _chinese_number(value):
    try:
        n = int(value)
    except Exception:
        return str(value)
    if n < 0:
        return '-' + _chinese_number(-n)
    if n < 10:
        return _CN_DIGITS[n]
    if n < 20:
        return '十' + ('' if n == 10 else _CN_DIGITS[n % 10])
    if n < 100:
        tens, ones = divmod(n, 10)
        return _CN_DIGITS[tens] + '十' + ('' if ones == 0 else _CN_DIGITS[ones])
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        prefix = _CN_DIGITS[hundreds] + '百'
        if rem == 0:
            return prefix
        if rem < 10:
            return prefix + '零' + _CN_DIGITS[rem]
        return prefix + _chinese_number(rem)
    return str(n)


def line_label(scene_inst=0):
    if scene_inst is None or (isinstance(scene_inst, float) and math.isnan(scene_inst)) or scene_inst == '':
        inst = 0
    else:
        try:
            inst = int(scene_inst)
        except Exception:
            return '线路未知'
    if inst < 0:
        return f'{inst}线'
    return f'{_chinese_number(inst + 1)}线'


def load_scene_info():
    if 'info' not in _scene_cache:
        try:
            _scene_cache['info'] = json.load(open(RES / 'scene_info.json', encoding='utf-8'))
        except Exception:
            _scene_cache['info'] = {}
        rev = {}
        for sid, info in _scene_cache['info'].items():
            nm = (info.get('name') or '').strip()
            if nm:
                rev.setdefault(nm, []).append(sid)
        _scene_cache['rev'] = rev
    return _scene_cache['info']


def scene_id_by_name(name):
    load_scene_info()
    ids = _scene_cache.get('rev', {}).get((name or '').strip())
    if not ids:
        return None
    try:
        return int(sorted(ids, key=lambda x: int(x))[0])
    except Exception:
        return ids[0]


@lru_cache(maxsize=128)
def _map_data_uri(texture_name):
    if not texture_name:
        return None
    p = MAPS / (str(texture_name) + '.png')
    if not p.exists():
        return None
    raw = p.read_bytes()
    # 优先转成 JPEG 减小 HTML 体积（地图基本不透明）
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(raw)).convert('RGB')
        # 等比缩小到最大 640，减小 base64 体积
        w, h = img.size
        if max(w, h) > 640:
            s = 640.0 / max(w, h)
            img = img.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode('ascii')
        return 'data:image/jpeg;base64,' + b64
    except Exception:
        b64 = base64.b64encode(raw).decode('ascii')
        return 'data:image/png;base64,' + b64


def _get(row, name):
    try:
        if name in row.index:
            v = row[name]
            if v is None:
                return None
            if isinstance(v, float) and math.isnan(v):
                return None
            return v
    except Exception:
        pass
    return None


def build_scene_groups(df, flip_y=True):
    info_map = load_scene_info()
    groups = {}
    for _, row in df.iterrows():
        try:
            px = float(_get(row, 'pos_x'))
            pz = float(_get(row, 'pos_z'))
        except Exception:
            continue
        scene_name = _get(row, 'scene_name') or ''
        scene_class = _get(row, 'scene_class')
        scene_inst = _get(row, 'scene_inst')
        if scene_inst in (None, '') or (isinstance(scene_inst, float) and math.isnan(scene_inst)):
            scene_inst = 0
        try:
            scene_inst = int(scene_inst)
        except Exception:
            pass
        if scene_class is None or (isinstance(scene_class, float) and math.isnan(scene_class)):
            scene_class = scene_id_by_name(str(scene_name))
        try:
            scene_class = int(scene_class) if scene_class is not None else None
        except Exception:
            scene_class = None
        if not scene_name and scene_class is not None:
            sinfo = info_map.get(str(scene_class), {})
            scene_name = sinfo.get('name') or str(scene_class)
        if not scene_name and scene_class is None:
            continue
        key = (str(scene_class), str(scene_name), str(scene_inst))
        if key not in groups:
            groups[key] = {'scene_id': scene_class, 'scene_name': scene_name,
                           'scene_inst': scene_inst, 'line_label': line_label(scene_inst), 'points': []}
        groups[key]['points'].append({
            'name': str(_get(row, 'name') or ''),
            'guild': str(_get(row, 'guild') or ''),
            'profession_name': str(_get(row, 'profession_name') or ''),
            'rank_info': str(_get(row, 'rank_info') or ''),
            'level': _get(row, 'level'),
            'line_label': groups[key]['line_label'],
            'pos_x': px, 'pos_z': pz,
        })
    scenes = []
    def _scene_sort_key(kv):
        g = kv[1]
        try:
            inst = int(g.get('scene_inst') or 0)
        except Exception:
            inst = 0
        return (str(g.get('scene_name') or ''), str(g.get('scene_id')), inst)
    for key, g in sorted(groups.items(), key=_scene_sort_key):
        scene_id = g['scene_id']; scene_name = g['scene_name']
        sinfo = info_map.get(str(scene_id)) or {}
        width = float(sinfo.get('width') or 400.0)
        length = float(sinfo.get('length') or 400.0)
        texture = sinfo.get('texture')
        try:
            wsx = float(sinfo.get('walk_start_x') if sinfo.get('walk_start_x') is not None else 0.0)
            wex = float(sinfo.get('walk_end_x') if sinfo.get('walk_end_x') is not None else width)
            wsy = float(sinfo.get('walk_start_y') if sinfo.get('walk_start_y') is not None else 0.0)
            wey = float(sinfo.get('walk_end_y') if sinfo.get('walk_end_y') is not None else length)
        except Exception:
            wsx, wex, wsy, wey = 0.0, width, 0.0, length
        if wex <= wsx:
            wsx, wex = 0.0, width
        if wey <= wsy:
            wsy, wey = 0.0, length
        try:
            offer_x = max(0.0, float(sinfo.get('offer_x') or 0.0))
            offer_y = max(0.0, float(sinfo.get('offer_y') or 0.0))
            tex_w = float(sinfo.get('texture_width') or 0.0)
            tex_h = float(sinfo.get('texture_height') or 0.0)
        except Exception:
            offer_x = offer_y = tex_w = tex_h = 0.0
        if tex_w <= 0:
            tex_w = (wex - wsx) + 2.0 * offer_x if offer_x > 0 else (wex - wsx)
        if tex_h <= 0:
            tex_h = (wey - wsy) + 2.0 * offer_y if offer_y > 0 else (wey - wsy)
        margin_x = min(0.49, max(0.0, offer_x / tex_w)) if tex_w > 0 else 0.0
        margin_y = min(0.49, max(0.0, offer_y / tex_h)) if tex_h > 0 else 0.0
        inner_w = max(0.01, 1.0 - 2.0 * margin_x)
        inner_h = max(0.01, 1.0 - 2.0 * margin_y)
        # 同坐标做微偏移
        coord_counts = {}
        for p in g['points']:
            ck = (round(p['pos_x'], 1), round(p['pos_z'], 1))
            coord_counts.setdefault(ck, []).append(p)
        points = []
        for ck, items in coord_counts.items():
            n = len(items)
            for j, p in enumerate(items):
                raw_fx = (p['pos_x'] - wsx) / (wex - wsx)
                raw_fz = (p['pos_z'] - wsy) / (wey - wsy)
                clamped = raw_fx < 0 or raw_fx > 1 or raw_fz < 0 or raw_fz > 1
                fx = margin_x + max(0.0, min(1.0, raw_fx)) * inner_w
                fz_c = max(0.0, min(1.0, raw_fz))
                y_frac = ((1.0 - margin_y) - fz_c * inner_h) if flip_y else (margin_y + fz_c * inner_h)
                ox = oy = 0.0
                if n > 1:
                    ang = 2 * math.pi * j / n
                    ox = math.cos(ang) * 5.0
                    oy = math.sin(ang) * 5.0
                points.append({
                    'name': p['name'], 'guild': p['guild'], 'profession_name': p['profession_name'],
                    'rank_info': p['rank_info'], 'level': p['level'],
                    'line_label': p.get('line_label') or g.get('line_label') or line_label(g.get('scene_inst')),
                    'x_frac': fx, 'y_frac': y_frac, 'ox': ox, 'oy': oy,
                    'pos_x': p['pos_x'], 'pos_z': p['pos_z'], 'clamped': clamped,
                })
        scenes.append({
            'scene_id': scene_id, 'scene_name': scene_name,
            'scene_inst': g.get('scene_inst'), 'line_label': g.get('line_label') or line_label(g.get('scene_inst')),
            'texture': texture, 'has_image': bool(_map_data_uri(texture)),
            'image': _map_data_uri(texture),
            'width': width, 'length': length,
            'points': points,
        })
    return scenes


def render_maps_html(df, show_labels=True, flip_y=True, canvas_size=720):
    scenes = build_scene_groups(df, flip_y=flip_y)
    if not scenes:
        return '<div style="font-family:sans-serif;color:#64748b;padding:12px;">选中角色缺少坐标或场景数据，无法显示地图。</div>'
    payload = json.dumps({'scenes': scenes, 'showLabels': bool(show_labels), 'size': canvas_size},
                         ensure_ascii=False).replace('</', '<\\/')
    html = r'''<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body{margin:0;font-family:"Microsoft YaHei",Arial,sans-serif;background:#ffffff;}
  #navbar{display:flex;align-items:center;gap:5px;margin-bottom:4px;}
  #sceneSelect{flex:1;min-width:0;padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;font-size:13px;background:#fff;color:#0f172a;}
  .navbtn{padding:5px 8px;border:1px solid #cbd5e1;border-radius:4px;background:#f8fafc;cursor:pointer;font-size:12px;color:#0f172a;}
  .navbtn:hover{background:#e2e8f0;}
  #sceneCount{font-size:12px;color:#64748b;white-space:nowrap;}
  #head{font-weight:bold;color:#334155;margin-bottom:2px;font-size:13px;line-height:1.3;}
  #wrap{position:relative;display:block;}
  canvas{border-radius:4px;cursor:crosshair;width:100%;max-width:640px;height:auto;display:block;}
  #tip{position:fixed;display:none;background:rgba(15,23,42,0.92);color:#fff;padding:6px 9px;border-radius:4px;
       font-size:12px;line-height:1.5;pointer-events:none;z-index:9999;white-space:nowrap;}
  #foot{color:#64748b;font-size:11px;margin-top:2px;}
</style>
</head>
<body>
<div id="head"></div>
<div id="navbar">
  <button class="navbtn" id="prevScene" title="上一个场景">◀</button>
  <select id="sceneSelect"></select>
  <button class="navbtn" id="nextScene" title="下一个场景">▶</button>
  <span id="sceneCount"></span>
</div>
<div id="wrap"><canvas id="map"></canvas><div id="tip"></div></div>
<div id="foot">红点为角色位置；鼠标悬停红点查看详情；同坐标多人有微小偏移。</div>
<script>
const DATA = __PAYLOAD__;
const canvas = document.getElementById('map');
const ctx = canvas.getContext('2d');
const tip = document.getElementById('tip');
let cur = 0, hits = [], currentScene = null;
const imgCache = {};
function loadImage(scene){
  return new Promise((resolve)=>{
    if(!scene.image){ resolve(null); return; }
    if(imgCache[scene.scene_id]){ resolve(imgCache[scene.scene_id]); return; }
    const im = new Image();
    im.onload = ()=>{ imgCache[scene.scene_id]=im; resolve(im); };
    im.onerror = ()=> resolve(null);
    im.src = scene.image;
  });
}
function updateNav(){
  const sel=document.getElementById('sceneSelect');
  const cnt=document.getElementById('sceneCount');
  if(sel) sel.value=String(cur);
  if(cnt) cnt.textContent=(cur+1)+' / '+DATA.scenes.length;
}
function drawTabs(){
  const bar=document.getElementById('navbar');
  const sel=document.getElementById('sceneSelect');
  if(!sel || !bar) return;
  sel.innerHTML='';
  if(DATA.scenes.length<=1){ bar.style.display='none'; return; }
  DATA.scenes.forEach((s,i)=>{
    const opt=document.createElement('option');
    opt.value=String(i);
    opt.textContent=s.scene_name+' · '+s.line_label+' ['+s.scene_id+'] ('+s.points.length+')';
    sel.appendChild(opt);
  });
  sel.onchange=()=>{ cur=parseInt(sel.value,10)||0; updateNav(); drawScene(); };
  const prevBtn=document.getElementById('prevScene');
  const nextBtn=document.getElementById('nextScene');
  if(prevBtn) prevBtn.onclick=()=>{ if(cur>0){ cur--; updateNav(); drawScene(); } };
  if(nextBtn) nextBtn.onclick=()=>{ if(cur<DATA.scenes.length-1){ cur++; updateNav(); drawScene(); } };
  updateNav();
}
async function drawScene(){
  const S = DATA.scenes[cur]; currentScene = S;
  const size = DATA.size; canvas.width=size; canvas.height=size;
  const margin = 18, area = size - margin*2;
  ctx.clearRect(0,0,size,size);
  ctx.fillStyle='#f8fafc'; ctx.fillRect(0,0,size,size);
  document.getElementById('head').textContent = S.scene_name+' · '+S.line_label+'（场景ID '+S.scene_id+'） · 角色 '+S.points.length+' 人'+(S.has_image?' · 地图贴图 '+S.texture:' · 无贴图，使用坐标网格');
  let img = await loadImage(S);
  if(img){
    ctx.drawImage(img, margin, margin, area, area);
    ctx.strokeStyle='#94a3b8'; ctx.lineWidth=1; ctx.strokeRect(margin,margin,area,area);
  }else{
    ctx.fillStyle='#eef2f7'; ctx.fillRect(margin,margin,area,area);
    ctx.strokeStyle='#cbd5e1'; ctx.lineWidth=1;
    const divs=8;
    for(let i=1;i<divs;i++){
      const x=margin+area*i/divs; ctx.beginPath(); ctx.moveTo(x,margin); ctx.lineTo(x,margin+area); ctx.stroke();
      const y=margin+area*i/divs; ctx.beginPath(); ctx.moveTo(margin,y); ctx.lineTo(margin+area,y); ctx.stroke();
    }
    ctx.strokeStyle='#94a3b8'; ctx.strokeRect(margin,margin,area,area);
    ctx.fillStyle='#64748b'; ctx.font='11px sans-serif';
    for(let i=0;i<=4;i++){
      const t=i/4;
      ctx.fillText((S.width*t).toFixed(0), margin+area*t-8, margin+area+16);
      ctx.fillText((S.length*t).toFixed(0), 2, margin+area*t+4);
    }
  }
  hits=[];
  S.points.forEach((p)=>{
    const sx = margin + p.x_frac*area + p.ox;
    const sy = margin + p.y_frac*area + p.oy;
    ctx.beginPath(); ctx.arc(sx, sy, 6.0, 0, Math.PI*2);
    ctx.fillStyle='#ef4444'; ctx.fill();
    ctx.lineWidth=1.8; ctx.strokeStyle='#ffffff'; ctx.stroke();
    if(DATA.showLabels && S.points.length<=150 && p.name){
      ctx.font='12px "Microsoft YaHei",sans-serif';
      const tw=ctx.measureText(p.name).width;
      let tx=sx+8, ty=sy-6;
      if(tx+tw+4>margin+area){ tx=sx-tw-8; }
      if(ty<margin+12){ ty=sy+16; }
      ctx.fillStyle='rgba(255,255,255,0.82)';
      ctx.fillRect(tx-2, ty-11, tw+4, 14);
      ctx.fillStyle='#111827';
      ctx.fillText(p.name, tx, ty);
    }
    hits.push({sx, sy, p});
  });
}
canvas.addEventListener('mousemove',(e)=>{
  const rect=canvas.getBoundingClientRect();
  const scaleX=canvas.width/rect.width, scaleY=canvas.height/rect.height;
  const mx=(e.clientX-rect.left)*scaleX, my=(e.clientY-rect.top)*scaleY;
  let best=null, bestD=14;
  for(const h of hits){ const d=Math.hypot(h.sx-mx,h.sy-my); if(d<bestD){bestD=d;best=h;} }
  if(best){
    const p=best.p;
    let lines=[p.name];
    if(p.guild) lines.push('帮会：'+p.guild);
    if(p.profession_name) lines.push('职业：'+p.profession_name);
    if(p.rank_info) lines.push('功力榜：'+p.rank_info);
    if(p.line_label) lines.push('线路：'+p.line_label);
    lines.push('坐标：X='+Number(p.pos_x).toFixed(1)+' Z='+Number(p.pos_z).toFixed(1));
    if(p.clamped) lines.push('（坐标超出地图范围，已贴边显示）');
    tip.innerHTML=lines.map(x=>x.replace(/</g,'&lt;')).join('<br>');
    tip.style.display='block';
    tip.style.left=(e.clientX+14)+'px';
    tip.style.top=(e.clientY+12)+'px';
    canvas.style.cursor='pointer';
  }else{
    tip.style.display='none';
    canvas.style.cursor='crosshair';
  }
});
canvas.addEventListener('mouseleave',()=>{ tip.style.display='none'; });
drawTabs();
drawScene();
</script>
</body>
</html>'''
    return html.replace('__PAYLOAD__', payload)



@lru_cache(maxsize=1)
def load_longcheng_layout():
    try:
        return json.load(open(RES / 'longcheng_layout.json', encoding='utf-8'))
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _longcheng_data_uri():
    p = MAPS / 'Map_LongCheng_Full.png'
    if not p.exists():
        return None
    raw = p.read_bytes()
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(raw)).convert('RGB')
        w, h = img.size
        if max(w, h) > 1500:
            sc = 1500.0 / max(w, h)
            img = img.resize((max(1, int(w * sc)), max(1, int(h * sc))), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format='JPEG', quality=82)
        return 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')
    except Exception:
        return 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')


def _ts_text(v):
    try:
        n = int(v or 0)
        if n <= 0:
            return ''
        import datetime
        tz = datetime.timezone(datetime.timedelta(hours=8))
        return datetime.datetime.fromtimestamp(n, tz).strftime('%m-%d %H:%M:%S')
    except Exception:
        return ''


def _cell_local_frac(cell, pos_x, pos_z, flip_y=True):
    width = float(cell.get('width') or 400.0)
    length = float(cell.get('length') or 400.0)
    wsx = float(cell.get('walk_start_x') if cell.get('walk_start_x') is not None else 0.0)
    wex = float(cell.get('walk_end_x') if cell.get('walk_end_x') is not None else width)
    wsy = float(cell.get('walk_start_y') if cell.get('walk_start_y') is not None else 0.0)
    wey = float(cell.get('walk_end_y') if cell.get('walk_end_y') is not None else length)
    if wex <= wsx:
        wsx, wex = 0.0, width
    if wey <= wsy:
        wsy, wey = 0.0, length
    offer_x = max(0.0, float(cell.get('offer_x') or 0.0))
    offer_y = max(0.0, float(cell.get('offer_y') or 0.0))
    tex_w = float(cell.get('texture_width') or 0.0)
    tex_h = float(cell.get('texture_height') or 0.0)
    if tex_w <= 0:
        tex_w = (wex - wsx) + 2.0 * offer_x
    if tex_h <= 0:
        tex_h = (wey - wsy) + 2.0 * offer_y
    mx = min(0.49, max(0.0, offer_x / tex_w)) if tex_w > 0 else 0.0
    my = min(0.49, max(0.0, offer_y / tex_h)) if tex_h > 0 else 0.0
    inner_w = max(0.01, 1.0 - 2.0 * mx)
    inner_h = max(0.01, 1.0 - 2.0 * my)
    fx = (float(pos_x) - wsx) / (wex - wsx)
    fz = (float(pos_z) - wsy) / (wey - wsy)
    clamped = fx < 0 or fx > 1 or fz < 0 or fz > 1
    fx = max(0.0, min(1.0, fx))
    fz = max(0.0, min(1.0, fz))
    lx = mx + fx * inner_w
    ly = ((1.0 - my) - fz * inner_h) if flip_y else (my + fz * inner_h)
    return lx, ly, clamped


def _truthy(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v or '').strip().lower() in ('1', 'true', 'yes')


LONGCHENG_POWER_COLORS = {
    1: '#ff0000', 2: '#00ff00', 3: '#d0e4ff', 4: '#00dddd', 5: '#d900d1',
    6: '#ffa500', 7: '#911f8d', 8: '#ff69b4', 9: '#a52a2a', 10: '#ffd700',
    11: '#0068b3', 12: '#228b22', 13: '#7000c8', 14: '#ff7f50', 15: '#ffa6b6',
    16: '#00fa9a', 17: '#cc87ff', 18: '#ff4500', 19: '#a800ff', 20: '#c71585',
    21: '#ffe3c9', 22: '#dc143c', 23: '#98ff8d', 24: '#ffbf00', 25: '#fff61e',
    26: '#ff6347', 27: '#7574b3', 28: '#3e4a88', 29: '#ff7370', 30: '#b1a7db',
}


def build_longcheng_payload(df, cities_df=None, flip_y=True):
    layout = load_longcheng_layout()
    cells = layout.get('cells') or {}
    if not cells:
        return None
    cols = int(layout.get('cols') or 11)
    rows = int(layout.get('rows') or 11)
    status_by_scene = {}
    if cities_df is not None and not cities_df.empty:
        for _, r in cities_df.iterrows():
            try:
                sid = int(r.get('city_id'))
            except Exception:
                continue
            declares = []
            raw_decl = r.get('declare_guilds')
            if isinstance(raw_decl, str) and raw_decl.strip():
                try:
                    declared = json.loads(raw_decl)
                    declares = [x.get('name') or x.get('short_name') or '' for x in declared if isinstance(x, dict)]
                except Exception:
                    pass
            declares = [x for x in declares if x]
            owner = str(r.get('owner_guild') or '')
            owner_server = str(r.get('owner_server') or '')
            offer = str(r.get('offer_guild') or '')
            offer_server = str(r.get('offer_server') or '')
            in_war = _truthy(r.get('in_war'))
            try:
                protect_end_ts = int(float(r.get('protect_end_time') or 0))
            except Exception:
                protect_end_ts = 0
            in_protect = _truthy(r.get('in_protect')) or protect_end_ts > int(time.time())
            declare_count = int(r.get('declare_count') or 0)
            if not owner and not in_war and not in_protect and not declare_count and not offer:
                continue
            try:
                color_id = int(float(r.get('color_id') or 0))
            except Exception:
                color_id = 0
            owner_color = LONGCHENG_POWER_COLORS.get(color_id) or '#16a34a'
            state = '受攻击' if in_war else ('免战中' if in_protect else ('已宣战' if (declare_count or offer) else '已占领'))
            status_by_scene[sid] = {
                'state': state, 'in_war': in_war, 'in_protect': in_protect,
                'owner_guild': owner, 'owner_server': owner_server,
                'owner_color': owner_color, 'color_id': color_id,
                'offer_guild': offer, 'offer_server': offer_server,
                'declare_count': declare_count, 'declare_names': declares,
                'last_attack_time': _ts_text(r.get('last_attack_time')),
                'protect_end_time': _ts_text(r.get('protect_end_time')),
                'protect_end_ts': protect_end_ts,
                'collected_at': _ts_text(r.get('collected_at')),
            }
    cell_payload = []
    for sid_s, c in cells.items():
        try:
            sid = int(sid_s)
        except Exception:
            continue
        st = status_by_scene.get(sid) or {}
        portals = []
        for pt in c.get('portals') or []:
            try:
                ppx = float(pt.get('pos_x'))
                ppz = float(pt.get('pos_z'))
            except Exception:
                continue
            lx, ly, _clamped = _cell_local_frac(c, ppx, ppz, flip_y=flip_y)
            portals.append({
                'target_scene_id': pt.get('target_scene_id'),
                'target_name': pt.get('target_name') or str(pt.get('target_scene_id') or ''),
                'pos_x': ppx, 'pos_z': ppz, 'x_frac': lx, 'y_frac': ly,
            })
        cell_payload.append({
            'scene_id': sid, 'col': int(c.get('col') or 0), 'row': int(c.get('row') or 0),
            'name': c.get('name') or '', 'city_type': int(c.get('city_type') or 0),
            'area_type': int(c.get('area_type') or 0), 'map_level': int(c.get('map_level') or 0),
            'status': st, 'resources': c.get('resources') or [], 'portals': portals,
            'texture': c.get('texture') or '',
        })
    points = []
    if df is not None and not df.empty:
        raw_points = []
        for _, row in df.iterrows():
            try:
                sid = int(row.get('scene_class'))
            except Exception:
                continue
            cell = cells.get(str(sid))
            if not cell:
                continue
            try:
                px = float(row.get('pos_x'))
                pz = float(row.get('pos_z'))
            except Exception:
                continue
            lx, ly, clamped = _cell_local_frac(cell, px, pz, flip_y=flip_y)
            gx = (int(cell.get('col') or 0) + lx) / cols
            gy = (int(cell.get('row') or 0) + ly) / rows
            key = (round(gx, 4), round(gy, 4))
            raw_points.append((key, {
                'name': str(_get(row, 'name') or ''), 'guild': str(_get(row, 'guild') or ''),
                'profession_name': str(_get(row, 'profession_name') or ''),
                'rank_info': str(_get(row, 'rank_info') or ''),
                'level': _get(row, 'level'),
                'line_label': line_label(_get(row, 'scene_inst')),
                'scene_name': str(_get(row, 'scene_name') or ''),
                'scene_id': sid, 'pos_x': px, 'pos_z': pz,
                'gx': gx, 'gy': gy, 'clamped': clamped,
            }))
        groups = {}
        for key, p in raw_points:
            groups.setdefault(key, []).append(p)
        for key, items in groups.items():
            n = len(items)
            for j, p in enumerate(items):
                ox = oy = 0.0
                if n > 1:
                    ang = 2 * math.pi * j / n
                    ox = math.cos(ang) * 4.0
                    oy = math.sin(ang) * 4.0
                p['ox'] = ox; p['oy'] = oy
                points.append(p)
    img_uri = _longcheng_data_uri()
    textures = {}
    for sid_s, c in cells.items():
        tex = c.get('texture')
        if tex and tex not in textures:
            uri = _map_data_uri(tex)
            if uri:
                textures[tex] = uri
    return {
        'cols': cols, 'rows': rows, 'cells': cell_payload, 'points': points,
        'image': img_uri, 'has_image': bool(img_uri), 'textures': textures,
    }


def render_longcheng_html(df, cities_df=None, show_labels=True, flip_y=True, canvas_size=1400):
    payload = build_longcheng_payload(df, cities_df=cities_df, flip_y=flip_y)
    if not payload:
        return '<div style="font-family:sans-serif;color:#64748b;padding:12px;">缺少龙城地图布局资源，请先运行 build_longcheng_map.py。</div>'
    payload['showLabels'] = bool(show_labels)
    payload['size'] = canvas_size
    data_json = json.dumps(payload, ensure_ascii=False).replace('</', '<\\/')
    html = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body{margin:0;font-family:"Microsoft YaHei",Arial,sans-serif;background:#fff;}
  #head{font-weight:bold;color:#334155;margin-bottom:4px;font-size:13px;}
  #tools{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:5px;}
  #tools button{padding:3px 9px;border:1px solid #cbd5e1;border-radius:4px;background:#f8fafc;cursor:pointer;font-size:12px;color:#1e293b;}
  #tools button:hover{background:#e2e8f0;}
  #zlabel{font-size:12px;color:#64748b;}
  #wrap{position:relative;width:100%;}
  #scroll{overflow:auto;max-height:calc(100vh - 145px);border:1px solid #e2e8f0;border-radius:4px;background:#eef2f7;cursor:grab;}
  #scroll.dragging{cursor:grabbing;}
  canvas{border-radius:4px;cursor:crosshair;display:block;margin:0 auto;background:#eef2f7;user-select:none;}
  #tip{position:fixed;display:none;background:rgba(15,23,42,0.94);color:#fff;padding:6px 9px;border-radius:4px;
       font-size:12px;line-height:1.55;pointer-events:none;z-index:9999;white-space:normal;max-width:460px;}
  #foot{color:#64748b;font-size:11px;margin-top:4px;}
  #main{display:flex;gap:10px;align-items:flex-start;}
  #leftPane{flex:1.2;min-width:0;}
  #rightPane{flex:0.8;min-width:260px;max-width:560px;}
  #detailHead{font-weight:bold;color:#334155;font-size:13px;margin-bottom:4px;}
  #detailCanvas{width:100%;height:auto;display:block;border:1px solid #e2e8f0;border-radius:4px;background:#eef2f7;}
  #detailInfo{font-size:12px;color:#334155;line-height:1.55;margin-top:6px;max-height:230px;overflow:auto;}
  @media (max-width:760px){#main{flex-direction:column;}#rightPane{max-width:none;width:100%;}}
</style>
</head>
<body>
<div id="head"></div>
<div id="tools">
  <button id="zout">－ 缩小</button>
  <button id="zin">＋ 放大</button>
  <button id="zfit">适应窗口</button>
  <button id="z100">原始尺寸</button>
  <span id="zlabel">100%</span>
  <span style="color:#64748b;font-size:11px;">滚轮缩放，按住拖动平移</span>
</div>
<div id="main">
  <div id="leftPane"><div id="wrap"><div id="scroll"><canvas id="map"></canvas></div></div></div>
  <div id="rightPane">
    <div id="detailHead">点击左侧地块查看单张地图</div>
    <canvas id="detailCanvas"></canvas>
    <div id="detailInfo"></div>
  </div>
</div>
<div id="tip"></div>
<div id="foot">红点=在线角色，蓝点=有效传送点；交叉长剑=交战中/受攻击，银色十字盾=免战保护，橙色=有帮会宣战，彩色框=已有占领帮会（按帮会占领颜色，默认绿色）；点击左侧地块可在右侧查看该地图大图与详情。</div>
<script>
const DATA = __PAYLOAD__;
const canvas=document.getElementById('map'), ctx=canvas.getContext('2d'), tip=document.getElementById('tip');
const scrollEl=document.getElementById('scroll');
let img=null, hits=[], zoom=1, fitBase=700;
let baseCanvas=null, baseCtx=null, animRunning=false, lastAnim=0;
let selectedCell=null, dragMoved=0, detailImage=null, detailHits=[];
function applyZoom(){
  const px=Math.max(180, Math.round(fitBase*zoom));
  canvas.style.width=px+'px'; canvas.style.height=px+'px';
  const lab=document.getElementById('zlabel');
  if(lab) lab.textContent=Math.round(zoom*100)+'%';
}
function calcFit(){
  const w=(scrollEl && scrollEl.clientWidth) || 800;
  const h=Math.max(280, (window.innerHeight||900)-165);
  fitBase=Math.max(220, Math.min(w,h));
  applyZoom();
}
function loadImage(){
  return new Promise((resolve)=>{
    if(!DATA.image){resolve(null);return;}
    const im=new Image(); im.onload=()=>{img=im;resolve(im);}; im.onerror=()=>resolve(null); im.src=DATA.image;
  });
}
function cellAt(mx,my){
  const cw=DATA.size/DATA.cols, ch=DATA.size/DATA.rows;
  const col=Math.floor(mx/cw), row=Math.floor(my/ch);
  return DATA.cells.find(c=>c.col===col && c.row===row) || null;
}
function drawSword(ctx, cx, cy, angle, scale){
  ctx.save(); ctx.translate(cx, cy); ctx.rotate(angle); ctx.scale(scale, scale);
  const bg=ctx.createLinearGradient(-6,0,6,0);
  bg.addColorStop(0,'#e2e8f0'); bg.addColorStop(0.5,'#ffffff'); bg.addColorStop(1,'#94a3b8');
  ctx.beginPath(); ctx.moveTo(0,-27); ctx.lineTo(5,-18); ctx.lineTo(4,8);
  ctx.lineTo(-4,8); ctx.lineTo(-5,-18); ctx.closePath();
  ctx.fillStyle=bg; ctx.fill(); ctx.strokeStyle='#334155'; ctx.lineWidth=1.4; ctx.stroke();
  ctx.beginPath(); ctx.moveTo(0,-21); ctx.lineTo(0,4); ctx.strokeStyle='rgba(71,85,105,0.65)'; ctx.lineWidth=1; ctx.stroke();
  const gg=ctx.createLinearGradient(-10,0,10,0);
  gg.addColorStop(0,'#d97706'); gg.addColorStop(0.5,'#fbbf24'); gg.addColorStop(1,'#92400e');
  ctx.fillStyle=gg; ctx.fillRect(-10,8,20,4); ctx.strokeStyle='#78350f'; ctx.lineWidth=1; ctx.strokeRect(-10,8,20,4);
  ctx.fillStyle='#78350f'; ctx.fillRect(-2.5,12,5,11);
  ctx.beginPath(); ctx.arc(0,25,3.8,0,Math.PI*2); ctx.fillStyle='#d97706'; ctx.fill(); ctx.strokeStyle='#78350f'; ctx.stroke();
  ctx.restore();
}
function drawCrossSwords(ctx, cx, cy, t, scale){
  ctx.save(); ctx.translate(cx, cy); ctx.scale(scale, scale);
  const glow=ctx.createRadialGradient(0,0,2,0,0,30);
  glow.addColorStop(0,'rgba(239,68,68,0.30)'); glow.addColorStop(1,'rgba(239,68,68,0)');
  ctx.fillStyle=glow; ctx.beginPath(); ctx.arc(0,0,30,0,Math.PI*2); ctx.fill();
  const swing=Math.sin(t*6.0)*0.14;
  drawSword(ctx, -4, 0, -0.72 - swing, 1.0);
  drawSword(ctx, 4, 0, 0.72 + swing, 1.0);
  // 撞击火花
  const burst=0.35 + 0.65*Math.abs(Math.sin(t*5.0));
  for(let i=0;i<7;i++){
    const ang=t*2.3 + i*0.897;
    const len=4 + (i%3)*2 + burst*5;
    const x1=Math.cos(ang)*3, y1=Math.sin(ang)*3;
    const x2=Math.cos(ang)*(3+len), y2=Math.sin(ang)*(3+len);
    ctx.strokeStyle=i%2?'rgba(253,224,71,'+(0.55+0.4*burst)+')':'rgba(251,146,60,'+(0.55+0.4*burst)+')';
    ctx.lineWidth=1.7; ctx.lineCap='round';
    ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x2,y2); ctx.stroke();
    ctx.beginPath(); ctx.arc(x2+Math.cos(ang+0.7)*2, y2+Math.sin(ang+0.7)*2, 1.2, 0, Math.PI*2);
    ctx.fillStyle='#fef08a'; ctx.fill();
  }
  ctx.restore();
}
function drawShield(ctx, cx, cy, scale){
  ctx.save(); ctx.translate(cx, cy); ctx.scale(scale, scale);
  ctx.shadowColor='rgba(15,23,42,0.35)'; ctx.shadowBlur=5; ctx.shadowOffsetY=2;
  const sg=ctx.createLinearGradient(-20,-22,20,24);
  sg.addColorStop(0,'#ffffff'); sg.addColorStop(0.35,'#e2e8f0'); sg.addColorStop(0.7,'#94a3b8'); sg.addColorStop(1,'#64748b');
  ctx.beginPath();
  ctx.moveTo(0,-23);
  ctx.bezierCurveTo(7,-20,14,-19,20,-18);
  ctx.lineTo(20,-2);
  ctx.bezierCurveTo(20,12,10,20,0,25);
  ctx.bezierCurveTo(-10,20,-20,12,-20,-2);
  ctx.lineTo(-20,-18);
  ctx.bezierCurveTo(-14,-19,-7,-20,0,-23);
  ctx.closePath();
  ctx.fillStyle=sg; ctx.fill();
  ctx.shadowColor='transparent'; ctx.shadowBlur=0; ctx.shadowOffsetY=0;
  ctx.strokeStyle='#475569'; ctx.lineWidth=2.2; ctx.stroke();
  ctx.strokeStyle='rgba(255,255,255,0.75)'; ctx.lineWidth=1; ctx.stroke();
  // 银色十字
  ctx.fillStyle='#f8fafc'; ctx.strokeStyle='#64748b'; ctx.lineWidth=1.2;
  ctx.fillRect(-4,-14,8,28); ctx.strokeRect(-4,-14,8,28);
  ctx.fillRect(-12,-4,24,8); ctx.strokeRect(-12,-4,24,8);
  ctx.fillStyle='rgba(255,255,255,0.85)'; ctx.fillRect(-1.5,-12,2,10);
  ctx.restore();
}
function fmtCountdown(sec){
  sec=Math.max(0, Math.floor(sec));
  const h=Math.floor(sec/3600), m=Math.floor((sec%3600)/60), s=sec%60;
  const pad=(v)=>String(v).padStart(2,'0');
  return h>0 ? h+':'+pad(m)+':'+pad(s) : pad(m)+':'+pad(s);
}
function drawProtectCountdown(ctx, cx, cy, sec, scale){
  if(sec<=0) return;
  const text=fmtCountdown(sec);
  ctx.save();
  ctx.font='bold 10px "Microsoft YaHei",sans-serif';
  ctx.textAlign='center'; ctx.textBaseline='top';
  const tw=ctx.measureText(text).width;
  const bw=tw+10, bh=15;
  const bx=cx-bw/2, by=cy+24*scale;
  ctx.fillStyle='rgba(15,23,42,0.72)';
  ctx.fillRect(bx,by,bw,bh);
  ctx.strokeStyle='rgba(226,232,240,0.85)'; ctx.lineWidth=1;
  ctx.strokeRect(bx+0.5,by+0.5,bw-1,bh-1);
  ctx.fillStyle='#ffffff';
  ctx.fillText(text, cx, by+2);
  ctx.restore();
}
function drawSelection(ctx, cw, ch){
  if(!selectedCell) return;
  const x=selectedCell.col*cw, y=selectedCell.row*ch;
  ctx.fillStyle='rgba(250,204,21,0.12)'; ctx.fillRect(x+3,y+3,cw-6,ch-6);
  ctx.strokeStyle='#facc15'; ctx.lineWidth=4; ctx.strokeRect(x+3,y+3,cw-6,ch-6);
}
function drawDetailOverlay(dc, c, size){
  const cols=DATA.cols, rows=DATA.rows;
  detailHits=[];
  (c.portals||[]).forEach((pt)=>{
    const px=pt.x_frac*size, py=pt.y_frac*size;
    dc.beginPath(); dc.arc(px,py,9,0,Math.PI*2);
    dc.fillStyle='#2563eb'; dc.fill(); dc.lineWidth=4; dc.strokeStyle='#fff'; dc.stroke();
    dc.font='bold 15px "Microsoft YaHei",sans-serif'; dc.textAlign='left'; dc.textBaseline='top';
    const label=(pt.target_name||String(pt.target_scene_id));
    const tw=dc.measureText(label).width;
    dc.fillStyle='rgba(255,255,255,0.88)'; dc.fillRect(px+11,py-11,tw+8,20);
    dc.fillStyle='#1d4ed8'; dc.fillText(label,px+15,py-9);
  });
  const pts=DATA.points.filter((p)=>p.scene_id===c.scene_id);
  pts.forEach((p)=>{
    const fx=p.gx*cols-c.col, fy=p.gy*rows-c.row;
    const px=fx*size, py=fy*size;
    detailHits.push({x:px, y:py, p:p});
    dc.beginPath(); dc.arc(px,py,9,0,Math.PI*2);
    dc.fillStyle='#ef4444'; dc.fill(); dc.lineWidth=3; dc.strokeStyle='#fff'; dc.stroke();
    if(DATA.showLabels && p.name){
      dc.font='bold 15px "Microsoft YaHei",sans-serif'; dc.textAlign='left'; dc.textBaseline='top';
      const tw=dc.measureText(p.name).width;
      let tx=px+12, ty=py-10;
      if(tx+tw+8>size){ tx=px-tw-12; }
      dc.fillStyle='rgba(255,255,255,0.9)'; dc.fillRect(tx-2,ty-2,tw+6,20);
      dc.fillStyle='#111827'; dc.fillText(p.name,tx+1,ty);
    }
  });
}
function _esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
function drawDetail(){
  const head=document.getElementById('detailHead'), info=document.getElementById('detailInfo'), dcv=document.getElementById('detailCanvas');
  if(!head || !info || !dcv) return;
  const c=selectedCell;
  const dc=dcv.getContext('2d');
  const size=700;
  if(!c){
    head.textContent='点击左侧地块查看单张地图';
    info.innerHTML=''; dcv.width=size; dcv.height=size;
    dc.fillStyle='#eef2f7'; dc.fillRect(0,0,size,size);
    return;
  }
  head.textContent=c.name+'（场景 '+c.scene_id+'）';
  dcv.width=size; dcv.height=size;
  const paint=(im)=>{
    dc.clearRect(0,0,size,size);
    if(im){ dc.drawImage(im,0,0,size,size); }
    else { dc.fillStyle='#eef2f7'; dc.fillRect(0,0,size,size);
      dc.strokeStyle='#cbd5e1'; dc.lineWidth=1;
      for(let i=1;i<8;i++){ const v=i*size/8; dc.beginPath(); dc.moveTo(v,0); dc.lineTo(v,size); dc.stroke(); dc.beginPath(); dc.moveTo(0,v); dc.lineTo(size,v); dc.stroke(); }
    }
    drawDetailOverlay(dc,c,size);
  };
  const tex=c.texture || '';
  const uri=DATA.textures && DATA.textures[tex];
  if(uri){
    if(detailImage && detailImage.tex===tex){ paint(detailImage.im); }
    else {
      const im=new Image();
      im.onload=()=>{ detailImage={tex:tex,im:im}; if(selectedCell===c) paint(im); };
      im.onerror=()=>{ if(selectedCell===c) paint(null); };
      im.src=uri; paint(null);
    }
  } else { paint(null); }
  const st=c.status||{};
  const lines=[];
  if(c.city_type>0) lines.push('城池等级：'+({1:'关隘',2:'初级城',3:'高级城',4:'龙城'}[c.city_type]||c.city_type));
  if(st.owner_guild) lines.push('占领方：'+_esc(st.owner_guild)+(st.owner_server?' · '+_esc(st.owner_server):''));
  if(st.offer_guild) lines.push('进攻方：'+_esc(st.offer_guild)+(st.offer_server?' · '+_esc(st.offer_server):''));
  if(st.declare_count) lines.push('宣战帮会：'+st.declare_count+(st.declare_names&&st.declare_names.length?'（'+_esc(st.declare_names.join('、'))+'）':''));
  if(st.state) lines.push('状态：'+_esc(st.state));
  if(st.last_attack_time) lines.push('最近受攻击：'+_esc(st.last_attack_time));
  if(st.protect_end_time) lines.push('保护结束：'+_esc(st.protect_end_time));
  if(c.portals && c.portals.length){
    lines.push('—— 传送点 ——');
    c.portals.forEach((pt)=>lines.push('→ '+_esc(pt.target_name||pt.target_scene_id)+'（X='+Number(pt.pos_x).toFixed(1)+' Z='+Number(pt.pos_z).toFixed(1)+'）'));
  }
  if(c.resources && c.resources.length){
    lines.push('—— 资源点 ——');
    c.resources.forEach((r)=>{
      const label=(r.category && r.category!==r.resource_name)?(r.category+'·'+r.resource_name):(r.resource_name||r.category||'资源点');
      let s=(r.repeat>1?(r.repeat+'处 '):'')+label;
      if(r.guard_name) s+='｜'+r.guard_name+(r.guard_count?'×'+r.guard_count+'/处':'');
      if(r.refresh && r.refresh!=='全天') s+='｜刷新 '+r.refresh;
      if(r.reward) s+='｜'+r.reward;
      lines.push(_esc(s));
    });
  }
  info.innerHTML=lines.join('<br>');
}
function selectCell(c){
  selectedCell=document.getElementById('map')._cellRef===c ? null : c;
}
function startAnim(){
  if(animRunning) return;
  animRunning=true; lastAnim=0;
  requestAnimationFrame(animFrame);
}
function animFrame(now){
  if(!animRunning) return;
  requestAnimationFrame(animFrame);
  if(now-lastAnim<55) return;
  lastAnim=now;
  const size=DATA.size;
  ctx.clearRect(0,0,size,size);
  if(baseCanvas) ctx.drawImage(baseCanvas,0,0);
  const cw=size/DATA.cols, ch=size/DATA.rows, t=now/1000.0;
  const sc=Math.max(0.75, cw/150.0);
  const nowSec=Date.now()/1000;
  DATA.cells.forEach((c)=>{
    const st=c.status||{};
    const cx=c.col*cw+cw/2, cy=c.row*ch+ch/2;
    if(st.in_war){
      drawCrossSwords(ctx, cx, cy, t, sc);
    }else if(st.in_protect && st.protect_end_ts>nowSec){
      drawProtectCountdown(ctx, cx, cy, st.protect_end_ts-nowSec, Math.max(0.70, cw/175.0));
    }
  });
  drawSelection(ctx, cw, ch);
}
async function draw(){
  const size=DATA.size; canvas.width=size; canvas.height=size;
  document.getElementById('head').textContent='龙城争霸沙盘 · 在线角色 '+DATA.points.length+' 人 · 城池 '+DATA.cells.filter(c=>c.city_type>0).length+' 座';
  ctx.clearRect(0,0,size,size);
  if(!img){ await loadImage(); }
  if(img){ ctx.drawImage(img,0,0,size,size); }
  else { ctx.fillStyle='#eef2f7'; ctx.fillRect(0,0,size,size); }
  const cw=size/DATA.cols, ch=size/DATA.rows;
  ctx.strokeStyle='rgba(148,163,184,0.55)'; ctx.lineWidth=1;
  for(let c=0;c<=DATA.cols;c++){ ctx.beginPath(); ctx.moveTo(c*cw,0); ctx.lineTo(c*cw,size); ctx.stroke(); }
  for(let r=0;r<=DATA.rows;r++){ ctx.beginPath(); ctx.moveTo(0,r*ch); ctx.lineTo(size,r*ch); ctx.stroke(); }
  DATA.cells.forEach((c)=>{
    const x=c.col*cw, y=c.row*ch, st=c.status||{};
    if(st.in_war){
      ctx.fillStyle='rgba(239,68,68,0.22)'; ctx.fillRect(x,y,cw,ch);
      ctx.strokeStyle='#ef4444'; ctx.lineWidth=4; ctx.strokeRect(x+2,y+2,cw-4,ch-4);
    }else if(st.in_protect){
      ctx.fillStyle='rgba(245,158,11,0.14)'; ctx.fillRect(x,y,cw,ch);
      ctx.strokeStyle='#f59e0b'; ctx.lineWidth=2; ctx.strokeRect(x+2,y+2,cw-4,ch-4);
    }else if(st.owner_guild){
      ctx.strokeStyle=st.owner_color || '#16a34a'; ctx.lineWidth=2; ctx.strokeRect(x+2,y+2,cw-4,ch-4);
    }else if(st.declare_count || st.offer_guild){
      ctx.strokeStyle='#f97316'; ctx.lineWidth=2; ctx.strokeRect(x+2,y+2,cw-4,ch-4);
    }
    ctx.font='11px "Microsoft YaHei",sans-serif';
    ctx.textAlign='left'; ctx.textBaseline='top';
    ctx.fillStyle='rgba(255,255,255,0.82)';
    const name=c.name||''; const tw=ctx.measureText(name).width;
    ctx.fillRect(x+4,y+4,tw+5,16);
    ctx.fillStyle='#1e293b';
    ctx.fillText(name, x+6, y+6);
    let tagTop=y+4;
    const levels=[];
    (c.resources||[]).forEach((r)=>{
      const m=String(r.resource_name||'').match(/(\d+)级/);
      if(m && !levels.includes(m[1]+'级')) levels.push(m[1]+'级');
    });
    if(levels.length){
      const lvText=levels.join('/');
      ctx.font='bold 12px "Microsoft YaHei",sans-serif';
      const lw=ctx.measureText(lvText).width;
      ctx.fillStyle='rgba(255,255,255,0.88)';
      ctx.fillRect(x+cw-lw-13,y+4,lw+8,18);
      ctx.strokeStyle='rgba(148,163,184,0.8)'; ctx.lineWidth=1;
      ctx.strokeRect(x+cw-lw-13+0.5,y+4.5,lw+7,17);
      ctx.fillStyle='#b45309';
      ctx.fillText(lvText, x+cw-lw-9, y+6);
      tagTop=y+26;
    }
    let tag='';
    if(st.in_war) tag='受攻击';
    else if(st.declare_count || st.offer_guild) tag='宣战'+((st.declare_count)?' '+st.declare_count:'');
    if(tag){
      ctx.font='bold 12px "Microsoft YaHei",sans-serif';
      const w=ctx.measureText(tag).width;
      ctx.fillStyle=st.in_war?'rgba(220,38,38,0.9)':'rgba(234,88,12,0.9)';
      ctx.fillRect(x+cw-w-9,tagTop,w+7,18);
      ctx.fillStyle='#fff'; ctx.fillText(tag, x+cw-w-5, tagTop+2);
    }
    if(st.owner_guild){
      ctx.font='bold 11px "Microsoft YaHei",sans-serif';
      const owner=st.owner_guild.length>10?st.owner_guild.slice(0,10)+'…':st.owner_guild;
      const ow=ctx.measureText(owner).width;
      ctx.fillStyle='rgba(255,255,255,0.86)'; ctx.fillRect(x+4,y+ch-22,ow+6,17);
      ctx.fillStyle='#166534'; ctx.fillText(owner, x+6, y+ch-20);
    }
    const nowSecDraw=Date.now()/1000;
    if(st.in_protect && !st.in_war && !(st.protect_end_ts>0 && st.protect_end_ts<=nowSecDraw)){
      drawShield(ctx, x+cw/2, y+ch/2, Math.max(0.70, cw/175.0));
    }
    (c.portals||[]).forEach((pt)=>{
      const px=x+pt.x_frac*cw, py=y+pt.y_frac*ch;
      ctx.beginPath(); ctx.arc(px,py,6.0,0,Math.PI*2);
      ctx.fillStyle='#2563eb'; ctx.fill();
      ctx.lineWidth=2.0; ctx.strokeStyle='#ffffff'; ctx.stroke();
    });
  });
  hits=[];
  DATA.points.forEach((p)=>{
    const sx=p.gx*size+p.ox, sy=p.gy*size+p.oy;
    ctx.beginPath(); ctx.arc(sx,sy,6.0,0,Math.PI*2);
    ctx.fillStyle='#ef4444'; ctx.fill(); ctx.lineWidth=1.8; ctx.strokeStyle='#fff'; ctx.stroke();
    if(DATA.showLabels && DATA.points.length<=150 && p.name){
      ctx.font='11px "Microsoft YaHei",sans-serif'; ctx.textAlign='left'; ctx.textBaseline='alphabetic';
      const tw=ctx.measureText(p.name).width;
      let tx=sx+8, ty=sy-5;
      if(tx+tw+4>size){ tx=sx-tw-8; }
      if(ty<12){ ty=sy+15; }
      ctx.fillStyle='rgba(255,255,255,0.84)'; ctx.fillRect(tx-2,ty-11,tw+4,14);
      ctx.fillStyle='#111827'; ctx.fillText(p.name,tx,ty);
    }
    hits.push({sx,sy,p});
  });
  calcFit();
  if(!baseCanvas){ baseCanvas=document.createElement('canvas'); baseCtx=baseCanvas.getContext('2d'); }
  baseCanvas.width=size; baseCanvas.height=size;
  baseCtx.clearRect(0,0,size,size);
  baseCtx.drawImage(canvas,0,0);
  const nowSecStart=Date.now()/1000;
  if(selectedCell || DATA.cells.some((c)=>{
    const st=c.status||{};
    return st.in_war || (st.in_protect && st.protect_end_ts>nowSecStart);
  })){
    startAnim();
  }
}
const zin=document.getElementById('zin'), zout=document.getElementById('zout');
if(zin) zin.onclick=()=>{ zoom=Math.min(4, zoom*1.25); applyZoom(); };
if(zout) zout.onclick=()=>{ zoom=Math.max(0.35, zoom/1.25); applyZoom(); };
const zfit=document.getElementById('zfit');
if(zfit) zfit.onclick=()=>{ zoom=1; calcFit(); scrollEl.scrollLeft=0; scrollEl.scrollTop=0; };
const z100=document.getElementById('z100');
if(z100) z100.onclick=()=>{ zoom=Math.max(0.35, Math.min(4, 1400/Math.max(1,fitBase))); applyZoom(); };
if(scrollEl){
  scrollEl.addEventListener('wheel',(e)=>{
    if(!e.ctrlKey && !e.metaKey && Math.abs(e.deltaY)<1) return;
    e.preventDefault();
    const old=zoom;
    zoom=Math.max(0.35, Math.min(4, zoom*(e.deltaY<0?1.12:0.89)));
    if(zoom!==old) applyZoom();
  },{passive:false});
  let drag=null;
  scrollEl.addEventListener('mousedown',(e)=>{
    if(e.button!==0) return;
    drag={x:e.clientX,y:e.clientY,left:scrollEl.scrollLeft,top:scrollEl.scrollTop};
    dragMoved=0;
    scrollEl.classList.add('dragging');
  });
  window.addEventListener('mousemove',(e)=>{
    if(!drag) return;
    dragMoved=Math.max(dragMoved, Math.abs(e.clientX-drag.x)+Math.abs(e.clientY-drag.y));
    scrollEl.scrollLeft=drag.left-(e.clientX-drag.x);
    scrollEl.scrollTop=drag.top-(e.clientY-drag.y);
  });
  window.addEventListener('mouseup',()=>{ drag=null; scrollEl.classList.remove('dragging'); });
}
window.addEventListener('resize',calcFit);
canvas.addEventListener('click',(e)=>{
  if(dragMoved>4) return;
  const rect=canvas.getBoundingClientRect();
  const sx=canvas.width/rect.width, sy=canvas.height/rect.height;
  const mx=(e.clientX-rect.left)*sx, my=(e.clientY-rect.top)*sy;
  const cell=cellAt(mx,my);
  if(!cell) return;
  selectedCell = (selectedCell && selectedCell.scene_id===cell.scene_id) ? null : cell;
  drawDetail();
  if(selectedCell) startAnim();
});
canvas.addEventListener('mousemove',(e)=>{
  const rect=canvas.getBoundingClientRect();
  const sx=canvas.width/rect.width, sy=canvas.height/rect.height;
  const mx=(e.clientX-rect.left)*sx, my=(e.clientY-rect.top)*sy;
  let best=null,bd=15;
  for(const h of hits){ const d=Math.hypot(h.sx-mx,h.sy-my); if(d<bd){bd=d;best=h;} }
  if(best){
    const p=best.p; let lines=[p.name];
    if(p.guild) lines.push('帮会：'+p.guild);
    if(p.profession_name) lines.push('职业：'+p.profession_name);
    if(p.scene_name) lines.push('地块：'+p.scene_name);
    lines.push('坐标：X='+Number(p.pos_x).toFixed(1)+' Z='+Number(p.pos_z).toFixed(1));
    tip.innerHTML=lines.map(x=>String(x).replace(/</g,'&lt;')).join('<br>');
  }else{
    const cell=cellAt(mx,my);
    if(!cell){ tip.style.display='none'; canvas.style.cursor='crosshair'; return; }
    const st=cell.status||{};
    let lines=[cell.name || ('场景 '+cell.scene_id)];
    if(cell.city_type>0) lines.push('城池等级：'+({1:'关隘',2:'初级城',3:'高级城',4:'龙城'}[cell.city_type]||cell.city_type));
    if(st.owner_guild) lines.push('占领方：'+st.owner_guild+(st.owner_server?' · '+st.owner_server:''));
    if(st.offer_guild) lines.push('进攻方：'+st.offer_guild+(st.offer_server?' · '+st.offer_server:''));
    if(st.declare_count) lines.push('宣战帮会数：'+st.declare_count+(st.declare_names&&st.declare_names.length?'（'+st.declare_names.join('、')+'）':''));
    if(st.state) lines.push('状态：'+st.state);
    if(st.last_attack_time) lines.push('最近受攻击：'+st.last_attack_time);
    if(st.protect_end_time) lines.push('保护结束：'+st.protect_end_time);
    if(st.protect_end_ts){
      const rem=st.protect_end_ts-Date.now()/1000;
      lines.push(rem>0 ? ('保护剩余：'+fmtCountdown(rem)) : '保护已结束');
    }
    if(st.collected_at) lines.push('采集时间：'+st.collected_at);
    if(cell.portals && cell.portals.length){
      lines.push('—— 传送点 ——');
      cell.portals.forEach((pt)=>{
        lines.push('→ ' + (pt.target_name || pt.target_scene_id) + '（X=' + Number(pt.pos_x).toFixed(1) + ' Z=' + Number(pt.pos_z).toFixed(1) + '）');
      });
    }
    if(cell.resources && cell.resources.length){
      lines.push('—— 资源点 ——');
      cell.resources.forEach((r)=>{
        const label = (r.category && r.category !== r.resource_name) ? (r.category+'·'+r.resource_name) : (r.resource_name || r.category || '资源点');
        let s = (r.repeat > 1 ? (r.repeat + '处 ') : '') + label;
        if(r.guard_name) s += '｜' + r.guard_name + (r.guard_count ? '×' + r.guard_count + '/处' : '');
        if(r.refresh && r.refresh !== '全天') s += '｜刷新 ' + r.refresh;
        if(r.reward) s += '｜' + r.reward;
        lines.push(s);
      });
    }
    tip.innerHTML=lines.map(x=>String(x).replace(/</g,'&lt;')).join('<br>');
  }
  tip.style.display='block'; tip.style.left=(e.clientX+14)+'px'; tip.style.top=(e.clientY+12)+'px';
  canvas.style.cursor=best?'pointer':'help';
});
canvas.addEventListener('mouseleave',()=>{ tip.style.display='none'; });
const detailCanvas=document.getElementById('detailCanvas');
if(detailCanvas){
  detailCanvas.addEventListener('mousemove',(e)=>{
    const rect=detailCanvas.getBoundingClientRect();
    const sx=detailCanvas.width/rect.width, sy=detailCanvas.height/rect.height;
    const mx=(e.clientX-rect.left)*sx, my=(e.clientY-rect.top)*sy;
    let best=null, bd=18;
    for(const h of detailHits){ const d=Math.hypot(h.x-mx,h.y-my); if(d<bd){bd=d;best=h;} }
    if(!best){ tip.style.display='none'; detailCanvas.style.cursor='default'; return; }
    const p=best.p; let lines=[p.name];
    if(p.guild) lines.push('帮会：'+p.guild);
    if(p.profession_name) lines.push('职业：'+p.profession_name);
    if(p.level) lines.push('等级：'+p.level);
    if(p.scene_name) lines.push('地块：'+p.scene_name);
    lines.push('坐标：X='+Number(p.pos_x).toFixed(1)+' Z='+Number(p.pos_z).toFixed(1));
    tip.innerHTML=lines.map(x=>String(x).replace(/</g,'&lt;')).join('<br>');
    tip.style.display='block';
    let lx=e.clientX+14, ly=e.clientY+12;
    const tw=tip.offsetWidth||240, th=tip.offsetHeight||80;
    if(lx+tw>window.innerWidth-4) lx=e.clientX-tw-14;
    if(ly+th>window.innerHeight-4) ly=e.clientY-th-12;
    tip.style.left=Math.max(4,lx)+'px'; tip.style.top=Math.max(4,ly)+'px';
    detailCanvas.style.cursor='pointer';
  });
  detailCanvas.addEventListener('mouseleave',()=>{ tip.style.display='none'; });
}
draw();
</script>
</body>
</html>"""
    return html.replace('__PAYLOAD__', data_json)
