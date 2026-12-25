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
        r = db.run_query('SELECT DISTINCT guild FROM players WHERE guild IS NOT NULL AND guild <> \'\' ORDER BY guild', limit=500)
        if r.get('ok') and len(r['df']):
            guilds = [str(x) for x in r['df'].iloc[:, 0].tolist()]
        r2 = db.run_query("SELECT DISTINCT scene_name FROM player_locations WHERE scene_name IS NOT NULL AND scene_name <> '' ORDER BY scene_name", limit=500)
        if r2.get('ok') and len(r2['df']):
            scenes = [str(x) for x in r2['df'].iloc[:, 0].tolist()]
    return guilds, scenes


def render_body(src, queries, keyword, sel_guilds, sel_scenes, show_labels, flip_y):
    # 数据统计
    c = db.get_counts()
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric('排行榜记录', c.get('ranks', 0))
    m2.metric('玩家角色', c.get('players', 0))
    m3.metric('完整面板', c.get('roleview', 0))
    m4.metric('结拜', c.get('brotherhoods', 0))
    m5.metric('在线位置', c.get('locations', 0))
    st.divider()

    page = st.radio('页面', ['实时看板', '在线位置地图'], horizontal=True, key='page_select', label_visibility='collapsed')

    if page == '实时看板':
        names = [q['name'] for q in queries]
        idx = st.selectbox('选择内置查询', list(range(len(queries))), index=0,
                           format_func=lambda i: names[i], key='preset_query')
        q = queries[idx]
        res = db.run_query(q['sql'], limit=20000)
        if not res.get('ok'):
            st.error('查询失败：' + res.get('error', ''))
            return
        df = apply_filters(res['df'], keyword, sel_guilds, sel_scenes)
        cap = f"显示 {len(df)} / 共 {res.get('row_count', 0)} 行 · 查询耗时 {res.get('elapsed_ms', 0):.1f} ms"
        if res.get('truncated'):
            cap += '（已截断）'
        st.caption(q['name'] + ' · ' + cap + ' · 点击表头可排序')
        st.dataframe(df, width='stretch', hide_index=True, height=460)
        st.download_button('导出当前结果 CSV', data=df.to_csv(index=False).encode('utf-8-sig'),
                           file_name=q.get('id', 'query') + '.csv', mime='text/csv', key='dl_' + q.get('id', str(idx)))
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
    df = apply_filters(res['df'], keyword, sel_guilds, sel_scenes)
    st.caption(f"在线位置显示 {len(df)} / 共 {res.get('row_count', 0)} 行 · 勾选角色后下方显示地图（可多选），也可显示全部")
    if df.empty:
        st.info('当前筛选条件下没有在线位置数据')
        return
    edit_df = df.copy().reset_index(drop=True)
    edit_df.insert(0, '选择', False)
    disabled_cols = [c for c in edit_df.columns if c != '选择']
    edited = st.data_editor(
        edit_df,
        width='stretch',
        hide_index=True,
        height=340,
        disabled=disabled_cols,
        column_config={'选择': st.column_config.CheckboxColumn('选择', help='勾选后在地图中显示红点')},
        key='loc_editor',
    )
    sel_mask = edited['选择'].fillna(False).astype(bool)
    selected = edited[sel_mask].copy()
    c1, c2, c3, c4 = st.columns([1, 1, 1, 2])
    with c1:
        show_all_unselected = st.checkbox('未勾选时显示全部', value=True, key='show_all_unselected')
    with c2:
        show_labels = st.checkbox('显示名字', value=show_labels, key='map_show_labels')
    with c3:
        flip_y = st.checkbox('Y轴翻转', value=flip_y, key='map_flip_y')
    chosen = selected if len(selected) > 0 else (df if show_all_unselected else pd.DataFrame())
    if len(chosen) == 0:
        st.info('请在上方表格勾选一个或多个角色，或勾选“未勾选时显示全部”')
        return
    # 移除勾选列，避免地图渲染函数将其当作业务字段（不影响）
    if '选择' in chosen.columns:
        chosen = chosen.drop(columns=['选择'])
    st.caption(f'地图显示 {len(chosen)} 名角色 · 悬停红点查看详情')
    html = map_render.render_maps_html(chosen, show_labels=show_labels, flip_y=flip_y)
    st_html(html, height=780, scrolling=True)


def main():
    src = db.get_source_info()
    meta = db.get_sync_meta() if src.get('ok') else {}

    with st.sidebar:
        st.title('天龙八部2 看板')
        if src.get('ok'):
            st.success('数据源：' + src['label'])
            if meta.get('last_sync_time'):
                st.caption('最近同步：' + str(meta.get('last_sync_time')))
        else:
            st.error(src.get('label'))
            st.code('SUPABASE_DB_URL = "postgresql://...pooler.supabase.com:6543/postgres?sslmode=require"', language='toml')
        st.divider()
        refresh_label = st.selectbox('自动刷新', ['关闭', '10 秒', '30 秒', '60 秒'], index=2, key='refresh_interval')
        keyword = st.text_input('关键词筛选（空格分隔多个）', '', key='keyword_filter')
        guilds, scenes = get_filter_options(src)
        sel_guilds = st.multiselect('帮会筛选', guilds, default=[], key='guild_filter')
        sel_scenes = st.multiselect('场景筛选', scenes, default=[], key='scene_filter')
        st.divider()
        st.caption('数据源配置：Streamlit Cloud Secrets 配置 SUPABASE_DB_URL；本地可用 LOCAL_SQLITE_PATH 指向 live_data.db 测试。')

    if not src.get('ok'):
        st.error('请先在 Secrets 配置 SUPABASE_DB_URL（Supabase 数据库连接串），或设置 LOCAL_SQLITE_PATH 本地演示。')
        return

    interval = {'关闭': 0, '10 秒': 10, '30 秒': 30, '60 秒': 60}[refresh_label]
    queries = QUERIES_SQLITE if src.get('mode') == 'sqlite' else QUERIES_PG
    args = (src, queries, keyword, sel_guilds, sel_scenes, True, False)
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
