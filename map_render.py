# -*- coding: utf-8 -*-
"""Streamlit 地图渲染：把选中角色按场景分组生成 HTML Canvas（真实地图贴图 + 红点）"""
import os
import json
import base64
import io
import math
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
  #tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px;}
  .tab{padding:5px 10px;border:1px solid #cbd5e1;border-radius:4px;background:#f8fafc;cursor:pointer;font-size:13px;}
  .tab.active{background:#2563eb;color:#fff;border-color:#2563eb;}
  #head{font-weight:bold;color:#334155;margin-bottom:2px;font-size:13px;line-height:1.3;}
  #tabs{display:flex;flex-wrap:wrap;gap:5px;margin-bottom:4px;}
  #wrap{position:relative;display:block;}
  canvas{border-radius:4px;cursor:crosshair;width:100%;max-width:640px;height:auto;display:block;}
  #tip{position:fixed;display:none;background:rgba(15,23,42,0.92);color:#fff;padding:6px 9px;border-radius:4px;
       font-size:12px;line-height:1.5;pointer-events:none;z-index:9999;white-space:nowrap;}
  #foot{color:#64748b;font-size:11px;margin-top:2px;}
</style>
</head>
<body>
<div id="head"></div>
<div id="tabs"></div>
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
function drawTabs(){
  const tabs=document.getElementById('tabs');
  tabs.innerHTML='';
  if(DATA.scenes.length<=1){ tabs.style.display='none'; return; }
  DATA.scenes.forEach((s,i)=>{
    const d=document.createElement('div');
    d.className='tab'+(i===cur?' active':'');
    d.textContent=s.scene_name+' · '+s.line_label+' ['+s.scene_id+'] ('+s.points.length+')';
    d.onclick=()=>{ cur=i; drawTabs(); drawScene(); };
    tabs.appendChild(d);
  });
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
