# -*- coding: utf-8 -*-
"""天龙八部2 实时看板 / 在线位置地图（Streamlit）"""
import json
from pathlib import Path
import pandas as pd
import streamlit as st
from streamlit.components.v1 import html as st_html

import db
import map_render

st.set_page_config(page_title='天龙八部2 实时看板', page_icon='🗺️', layout='wide')

HERE = Path(__file__).resolve().parent
QUERIES_PG = json.load(open(HERE / 'preset_queries_pg.json', encoding='utf-8'))
QUERIES_SQLITE = json.load(open(HERE / 'preset_queries_sqlite.json', encoding='utf-8'))

COLUMN_WIDTHS = {
    '选择': 60,
    'name': 150,
    '名字': 150,
    'guild': 120,
    '帮会': 120,
    'profession_name': 90,
    '职业': 90,
    'scene_name': 110,
    '场景': 110,
    'brotherhood_name': 200,
    'brotherhood_count': 120,
    'combat_value': 120,
    'rank_info': 170,
    '功力榜': 170,
    'player_count': 90,
    '线路': 80,
    'query_time': 170,
    '时间': 170,
    'max_attack': 105,
    'max_attack_field': 105,
    'max_defence': 105,
    'max_defence_field': 105,
    'max_defence_dec': 110,
    'max_defence_dec_field': 110,
    'pos_x': 80,
    'pos_z': 80,
}


def column_config_for(columns):
    return {str(c): st.column_config.Column(width=COLUMN_WIDTHS.get(str(c), 120)) for c in columns}


def apply_filters(df, keyword='', guilds=None, scenes=None):
    if df is None or df.empty:
        return df
    out = df
    if guilds and 'guild' in out.columns:
        out = out[out['guild'].isin(guilds)]
    if scenes and 'scene_name' in out.columns:
        out = out[out['scene_name'].isin(scenes)]
    if keyword and keyword.strip():
        tokens = keyword.lower().split()
        def match_row(row):
            joined = ' '.join('' if v is None else str(v) for v in row.tolist()).lower()
            return all(t in joined for t in tokens)
        mask = out.apply(match_row, axis=1)
        out = out[mask]
    return out


def get_filter_options(src):
    guilds = []
    scenes = []
    if src.get('mode') in ('supabase', 'sqlite'):
        r = db.run_query("SELECT DISTINCT guild FROM players WHERE guild IS NOT NULL AND guild <> '' AND guild <> '天下無雙' ORDER BY guild", limit=500)
        if r.get('ok') and len(r['df']):
            guilds = [str(x) for x in r['df'].iloc[:, 0].tolist()]
        r2 = db.run_query("SELECT DISTINCT scene_name FROM player_locations WHERE scene_name IS NOT NULL AND scene_name <> '' ORDER BY scene_name", limit=500)
        if r2.get('ok') and len(r2['df']):
            scenes = [str(x) for x in r2['df'].iloc[:, 0].tolist()]
    return guilds, scenes


def render_body(page, src, queries, keyword, sel_guilds, sel_scenes, show_labels, flip_y):

    if page == '实时看板':
        names = [q['name'] for q in queries]
        idx = st.selectbox('选择内置查询', list(range(len(queries))), index=0,
                           format_func=lambda i: names[i], key='preset_query')
        q = queries[idx]
        sql = q['sql']
        params = None
        selected_guild = None
        if q.get('guild_param'):
            guild_options = get_filter_options(src)[0]
            if not guild_options:
                st.warning('players 表中没有可选帮会（已排除天下無雙）')
                return
            default_index = guild_options.index('名扬天下') if '名扬天下' in guild_options else 0
            selected_guild = st.selectbox('选择帮会', guild_options, index=default_index,
                                          key='query_guild_' + q.get('id', str(idx)))
            placeholder = '?' if src.get('mode') == 'sqlite' else '%s'
            sql = sql.replace('{guild}', placeholder)
            params = (selected_guild,)
        res = db.run_query(sql, limit=20000, params=params)
        if not res.get('ok'):
            st.error('查询失败：' + res.get('error', ''))
            return
        df = apply_filters(res['df'], keyword, sel_guilds, sel_scenes)
        cap = f"显示 {len(df)} / 共 {res.get('row_count', 0)} 行 · 查询耗时 {res.get('elapsed_ms', 0):.1f} ms"
        if res.get('truncated'):
            cap += '（已截断）'
        title = q['name'] + (f' · 帮会：{selected_guild}' if selected_guild else '')
        st.caption(title + ' · ' + cap + ' · 点击表头可排序')
        st.dataframe(df, width='stretch', hide_index=True, height=600,
                     column_config=column_config_for(df.columns))
        file_suffix = ('_' + selected_guild) if selected_guild else ''
        st.download_button('导出当前结果 CSV', data=df.to_csv(index=False).encode('utf-8-sig'),
                           file_name=q.get('id', 'query') + file_suffix + '.csv', mime='text/csv', key='dl_' + q.get('id', str(idx)))
        return

    if page == '龙城争霸地图':
        render_longcheng_page(src, queries, keyword, sel_guilds, sel_scenes, show_labels, flip_y)
        return
    # 在线位置地图
    loc_q = next((q for q in queries if q.get('id') == 'online_locations'), None)
    if loc_q is None:
        st.warning('未找到在线位置默认查询')
        return
    res = db.run_query(loc_q['sql'], limit=20000)
    if not res.get('ok'):
        st.error('在线位置查询失败：' + res.get('error', ''))
        return
    df = apply_filters(res['df'], keyword, sel_guilds, sel_scenes).reset_index(drop=True)
    if df.empty:
        st.info('当前筛选条件下没有在线位置数据')
        return
    edit_df = df.copy()
    edit_df.insert(0, '选择', False)
    time_col = 'query_time' if 'query_time' in edit_df.columns else next(
        (c for c in edit_df.columns if str(c).startswith('datetime(') or str(c) == 'query_time_bj'), None)
    preferred = ['选择', 'name', 'guild', 'rank_info', 'profession_name', 'scene_name']
    display_cols = [c for c in preferred if c in edit_df.columns]
    if time_col:
        display_cols.append(time_col)
    display_df = edit_df[display_cols].copy()
    if 'scene_inst' in edit_df.columns and 'scene_name' in display_df.columns:
        line_values = edit_df['scene_inst'].map(map_render.line_label)
        line_pos = list(display_df.columns).index('scene_name') + 1
        display_df.insert(line_pos, '线路', line_values)
    if time_col and time_col != 'query_time':
        display_df = display_df.rename(columns={time_col: 'query_time'})
    labels = {'选择': '选择', 'name': '名字', 'guild': '帮会', 'rank_info': '功力榜', 'profession_name': '职业',
              'scene_name': '场景', '线路': '线路', 'pos_x': 'X', 'pos_z': 'Z', 'query_time': '时间'}
    col_cfg = {}
    for c in display_df.columns:
        width = COLUMN_WIDTHS.get(str(c), 120)
        if c == '选择':
            col_cfg[c] = st.column_config.CheckboxColumn('选择', help='勾选后在地图中显示红点', width=width)
        elif c in ('pos_x', 'pos_z'):
            col_cfg[c] = st.column_config.NumberColumn(labels.get(c, c), format='%.1f', width=width)
        else:
            col_cfg[c] = st.column_config.TextColumn(labels.get(c, c), width=width)
    t1, t2, t3, t4 = st.columns([1.1, 0.9, 0.9, 2.6])
    with t1:
        show_all_unselected = st.checkbox('未勾选时显示全部', value=True, key='show_all_unselected')
    with t2:
        show_labels = st.checkbox('显示名字', value=show_labels, key='map_show_labels')
    with t3:
        flip_y = st.checkbox('Y轴翻转（默认开启）', value=flip_y, key='map_flip_y')
    with t4:
        st.caption(f"在线位置 {len(df)} / 共 {res.get('row_count', 0)} 行 · 勾选角色后右侧地图显示红点")
    left, right = st.columns([1.15, 1.0], gap='medium')
    with left:
        edited = st.data_editor(
            display_df,
            width='stretch',
            hide_index=True,
            height=660,
            disabled=[c for c in display_df.columns if c != '选择'],
            column_config=col_cfg,
            key='loc_editor',
        )
        sel_mask = edited['选择'].fillna(False).astype(bool).to_numpy()
    with right:
        if int(sel_mask.sum()) > 0:
            chosen = df[sel_mask].copy()
        elif show_all_unselected:
            chosen = df.copy()
        else:
            chosen = pd.DataFrame()
        if chosen.empty:
            st.info('请在左侧表格勾选一个或多个角色，或勾选“未勾选时显示全部”')
        else:
            html = map_render.render_maps_html(chosen, show_labels=show_labels, flip_y=flip_y, canvas_size=640)
            st_html(html, height=740, scrolling=False)

def render_longcheng_calendar_html(sched_items):
    import datetime, html as html_lib
    weekday_order = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
    today_idx = datetime.date.today().weekday()
    battle_cards = {d: {} for d in weekday_order}
    resource_cards = {d: {} for d in weekday_order}
    for item in sched_items or []:
        name = item.get('name') or ''
        if not name:
            continue
        panel = item.get('panel_type')
        gid = item.get('group_id')
        target = battle_cards if (str(panel) == '1' or (panel is None and str(gid) in ('1', '2', '3'))) else resource_cards
        slots = {}
        for sl in item.get('slots') or []:
            wd = sl.get('weekday_name') or ''
            if wd not in weekday_order:
                continue
            st = sl.get('start') or ''
            en = sl.get('end') or ''
            slots.setdefault(wd, []).append((st, en))
        for wd, times in slots.items():
            unique = sorted(set(times))
            rec = target[wd].get(name)
            if rec is None:
                rec = {'name': name, 'sort': int(item.get('sort') or 999), 'times': set()}
                target[wd][name] = rec
            for st, en in unique:
                rec['times'].add(f'{st}-{en}')

    def section(title, cards):
        cols = []
        for idx, wd in enumerate(weekday_order):
            cls = 'cal-head' + (' today' if idx == today_idx else '')
            col_cls = 'cal-col' + (' today' if idx == today_idx else '')
            col_cards = []
            is_resource = cards is resource_cards
            for rec in sorted(cards[wd].values(), key=lambda r: (r['sort'], r['name'])):
                times = sorted(rec['times'])
                if is_resource:
                    starts = []
                    for t in times:
                        h = str(t).split('-')[0]
                        try:
                            label = f'{int(h.split(":")[0])}点'
                        except Exception:
                            label = h
                        if label not in starts:
                            starts.append(label)
                    time_html = html_lib.escape('、'.join(starts))
                else:
                    time_html = '<br>'.join(html_lib.escape(t) for t in times)
                col_cards.append(
                    '<div class="cal-card"><div class="cal-name">' + html_lib.escape(rec['name']) +
                    '</div><div class="cal-time">' + time_html + '</div></div>')
            cols.append('<div class="' + col_cls + '">' + ''.join(col_cards) + '</div>')
        heads = ''.join('<div class="' + ('cal-head today' if i == today_idx else 'cal-head') +
                        '">' + wd + '</div>' for i, wd in enumerate(weekday_order))
        return ('<div class="cal-section"><div class="cal-title">' + title + '</div>' +
                '<div class="cal-grid">' + heads + ''.join(cols) + '</div></div>')

    html_out = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
body{margin:0;background:#f7f1e7;font-family:"Microsoft YaHei",Arial,sans-serif;}
.calendar-wrap{background:#f3eadc;border:1px solid #d9c6a8;border-radius:16px;padding:8px;overflow:hidden;box-shadow:0 2px 6px rgba(90,60,30,0.10);}
.cal-section{margin-bottom:8px;}
.cal-section:last-child{margin-bottom:0;}
.cal-title{background:linear-gradient(180deg,#9a7a55,#755738);color:#fff;text-align:center;font-weight:bold;font-size:16px;line-height:22px;padding:5px;border-radius:10px;letter-spacing:2px;}
.cal-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px;margin-top:4px;}
.cal-head{background:linear-gradient(180deg,#f5b35a,#d4892d);color:#5b2f08;text-align:center;font-weight:bold;font-size:13px;line-height:18px;padding:5px 0;border-radius:8px;}
.cal-head.today{background:linear-gradient(180deg,#e36b4d,#b83f2b);color:#fff;}
.cal-col{background:#e4d7c2;border:1px solid #c7b291;border-radius:10px;padding:4px;min-height:76px;display:flex;flex-direction:column;gap:4px;box-sizing:border-box;}
.cal-col.today{background:#efe0cf;box-shadow:inset 0 0 0 2px #c65a40;}
.cal-card{background:linear-gradient(180deg,#9e9587,#81786c);color:#fff;border-radius:8px;padding:4px 2px;text-align:center;font-size:11px;line-height:1.35;box-shadow:0 1px 0 rgba(0,0,0,0.18);}
.cal-name{font-weight:bold;font-size:12px;line-height:16px;margin-bottom:2px;}
.cal-time{font-size:10px;line-height:14px;opacity:.96;}
</style></head><body><div class="calendar-wrap">""" + section('战斗周历', battle_cards) + section('资源周历', resource_cards) + "</div></body></html>"
    return html_out


def render_longcheng_page(src, queries, keyword, sel_guilds, sel_scenes, show_labels, flip_y):
    by_id = {q.get('id'): q for q in queries}
    sched_q = by_id.get('longcheng_schedule')
    sched_items = []
    if sched_q:
        r = db.run_query(sched_q['sql'], limit=500)
        if r.get('ok') and not r['df'].empty:
            for _, row in r['df'].iterrows():
                try:
                    slots = json.loads(row.get('slots') or '[]')
                except Exception:
                    slots = []
                sched_items.append({
                    'name': row.get('name') or '', 'slots': slots,
                    'group_id': row.get('group_id'), 'event_type': row.get('event_type'),
                    'panel_type': row.get('panel_type'), 'sort': row.get('sort'),
                })
    if not sched_items:
        try:
            sched_items = json.load(open(HERE / 'resources' / 'longcheng_schedule.json', encoding='utf-8'))
        except Exception:
            sched_items = []
    cities_df = pd.DataFrame()
    cities_err = ''
    cq = by_id.get('longcheng_cities')
    if cq:
        cr = db.run_query(cq['sql'], limit=500)
        if cr.get('ok'):
            cities_df = cr['df']
        else:
            cities_err = str(cr.get('error', ''))
    lq = by_id.get('longcheng_locations')
    lr = None
    df = pd.DataFrame()
    if lq:
        lr = db.run_query(lq['sql'], limit=20000)
        if lr.get('ok'):
            df = apply_filters(lr['df'], keyword, sel_guilds, sel_scenes)

    tab_cal, tab_map, tab_status = st.tabs(['周历', '沙盘', '城池状态'])
    with tab_cal:
        if sched_items:
            st_html(render_longcheng_calendar_html(sched_items), height=392, scrolling=False)
        else:
            st.info('暂无龙城争霸周历数据')
    with tab_map:
        if not lq:
            st.warning('未找到龙城争霸在线位置查询')
        elif lr is None or not lr.get('ok'):
            st.error('龙城争霸在线位置查询失败：' + (str((lr or {}).get('error', '')) if isinstance(lr, dict) else ''))
        else:
            st.caption(f'龙城争霸在线位置 {len(df)} 行 · 城池状态 {len(cities_df)} 行 · 红点为玩家，蓝点为传送点，城池格显示占领/宣战/受攻击状态')
            html = map_render.render_longcheng_html(df, cities_df=cities_df, show_labels=show_labels,
                                                    flip_y=flip_y, canvas_size=1400)
            st_html(html, height=960, scrolling=False)
            if not df.empty:
                show_cols = [c for c in ['name', 'guild', 'profession_name', 'scene_name', 'query_time'] if c in df.columns]
                stat_df = df.copy()
                def _clean_text(v, default):
                    if v is None:
                        return default
                    try:
                        if pd.isna(v):
                            return default
                    except Exception:
                        pass
                    sval = str(v).strip()
                    return sval if sval else default
                if 'scene_name' in stat_df.columns:
                    stat_df['_scene'] = stat_df['scene_name'].map(lambda v: _clean_text(v, '未知地图'))
                elif 'scene_class' in stat_df.columns:
                    stat_df['_scene'] = stat_df['scene_class'].map(lambda v: _clean_text(v, '未知地图'))
                else:
                    stat_df['_scene'] = '未知地图'
                if 'guild' in stat_df.columns:
                    stat_df['_guild'] = stat_df['guild'].map(lambda v: _clean_text(v, '无帮会'))
                else:
                    stat_df['_guild'] = '无帮会'
                top_rows = []
                for scene, count in stat_df['_scene'].value_counts().head(10).items():
                    sub = stat_df[stat_df['_scene'] == scene]
                    bd = sub['_guild'].value_counts()
                    top_rows.append({
                        '地图名称': scene,
                        '人数': int(count),
                        '帮会分布': '、'.join(f'{g}({int(n)})' for g, n in bd.items()),
                    })
                top_df = pd.DataFrame(top_rows, columns=['地图名称', '人数', '帮会分布'])
                left_col, right_col = st.columns([1.55, 1.0], gap='medium')
                with left_col:
                    st.markdown('**龙城争霸在线角色**')
                    st.dataframe(df[show_cols], width='stretch', hide_index=True, height=420,
                                 column_config=column_config_for(show_cols))
                with right_col:
                    st.markdown('**人数最多地图 Top 10**')
                    st.dataframe(top_df, width='stretch', hide_index=True, height=420,
                                 column_config=column_config_for(top_df.columns))
    with tab_status:
        if cities_err:
            st.warning('城池状态表尚未同步（请先运行采集助手的“龙城争霸”模块并同步）：' + cities_err)
        elif cities_df.empty:
            st.info('暂无城池状态数据，请先运行采集助手的“龙城争霸”模块并同步。')
        else:
            import time as _time
            status_df = cities_df.copy()
            if 'protect_end_time' in status_df.columns:
                now_ts = _time.time()
                def _fmt_remaining(v):
                    try:
                        end = int(float(v or 0))
                    except Exception:
                        end = 0
                    if end <= 0:
                        return ''
                    rem = int(end - now_ts)
                    if rem <= 0:
                        return '已结束'
                    h, m, sec = rem // 3600, (rem % 3600) // 60, rem % 60
                    return f'{h}:{m:02d}:{sec:02d}' if h > 0 else f'{m:02d}:{sec:02d}'
                if '保护剩余' not in status_df.columns:
                    pos = list(status_df.columns).index('protect_end_time') + 1
                    status_df.insert(pos, '保护剩余', status_df['protect_end_time'].map(_fmt_remaining))
            import datetime as _dt
            tz_cn = _dt.timezone(_dt.timedelta(hours=8))
            def _fmt_utc8(v):
                try:
                    end = int(float(v or 0))
                except Exception:
                    end = 0
                if end <= 0:
                    return ''
                return _dt.datetime.fromtimestamp(end, tz_cn).strftime('%m-%d %H:%M:%S')
            for src_col, dst_col in (('last_attack_time', '最近受攻击时间'),
                                     ('protect_end_time', '保护结束时间')):
                if src_col in status_df.columns and dst_col not in status_df.columns:
                    status_df[dst_col] = status_df[src_col].map(_fmt_utc8)
            if 'declare_guilds' in status_df.columns:
                import json as _json
                def _fmt_declares(v):
                    if v is None:
                        return ''
                    try:
                        arr = _json.loads(v) if isinstance(v, str) else v
                    except Exception:
                        return str(v)
                    if not isinstance(arr, list):
                        return ''
                    names = []
                    for x in arr:
                        if isinstance(x, dict):
                            nm = x.get('name') or x.get('short_name') or x.get('guid')
                            if nm not in names:
                                names.append(nm)
                    return '、'.join(str(x) for x in names if x)
                status_df['宣战帮会'] = status_df['declare_guilds'].map(_fmt_declares)
            status_df = status_df.drop(columns=['city_id', 'declare_guild_guids', 'declare_guilds', 'collected_at',
                                                 'color_id', 'offer_guild', 'offer_server', 'declare_count',
                                                 'in_war', 'in_protect', 'last_attack_time', 'protect_end_time'],
                                       errors='ignore')
            st.caption(f'城池状态 {len(status_df)} 行（最新采集）')
            st.dataframe(status_df, width='stretch', hide_index=True, height=520,
                         column_config=column_config_for(status_df.columns))

def main():
    src = db.get_source_info()
    meta = db.get_sync_meta() if src.get('ok') else {}

    with st.sidebar:
        st.title('天龙八部2 看板')
        if src.get('ok'):
            if meta.get('last_sync_time'):
                st.caption('最近同步：' + str(meta.get('last_sync_time')))
        else:
            st.error('数据服务未配置')
        st.divider()
        refresh_label = st.selectbox('自动刷新', ['关闭', '10 秒', '30 秒', '60 秒'], index=2, key='refresh_interval')
        keyword = st.text_input('关键词筛选（空格分隔多个）', '', key='keyword_filter')
        guilds, scenes = get_filter_options(src)
        sel_guilds = st.multiselect('帮会筛选', guilds, default=[], key='guild_filter')
        sel_scenes = st.multiselect('场景筛选', scenes, default=[], key='scene_filter')
        st.divider()

    if not src.get('ok'):
        st.error('数据服务未配置，请联系管理员。')
        return

    page = st.radio('页面', ['实时看板', '在线位置地图', '龙城争霸地图'], horizontal=True,
                   key='page_select', label_visibility='collapsed')
    interval = {'关闭': 0, '10 秒': 10, '30 秒': 30, '60 秒': 60}[refresh_label]
    queries = QUERIES_SQLITE if src.get('mode') == 'sqlite' else QUERIES_PG
    args = (page, src, queries, keyword, sel_guilds, sel_scenes, True, True)
    if interval > 0:
        try:
            frag = st.fragment(run_every=f'{interval}s')(render_body)
            frag(*args)
        except Exception:
            render_body(*args)
    else:
        render_body(*args)


if __name__ == '__main__':
    main()
