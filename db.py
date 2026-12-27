# -*- coding: utf-8 -*-
"""Streamlit 数据访问层：Supabase PostgreSQL（只读）或本地 SQLite（演示/测试）"""
import os
import re
import time
import sqlite3
from pathlib import Path
import pandas as pd

FORBIDDEN = re.compile(r'\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|TRUNCATE|GRANT|REVOKE|COPY)\b', re.I)


def _read_secret_url():
    # 1) 环境变量
    url = os.environ.get('SUPABASE_DB_URL')
    if url:
        return url.strip()
    # 2) Streamlit secrets
    try:
        import streamlit as st
        try:
            if 'SUPABASE_DB_URL' in st.secrets:
                return str(st.secrets['SUPABASE_DB_URL']).strip()
        except Exception:
            pass
        try:
            if 'supabase' in st.secrets and 'db_url' in st.secrets['supabase']:
                return str(st.secrets['supabase']['db_url']).strip()
        except Exception:
            pass
    except Exception:
        pass
    return ''


def _local_sqlite_path():
    p = os.environ.get('LOCAL_SQLITE_PATH')
    if p:
        return p
    candidates = [
        Path(__file__).resolve().parents[2] / 'output' / 'live' / 'live_data.db',
        Path.home() / 'Documents' / 'TLBB2LiveData' / 'live_data.db',
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return str(candidates[1])


def get_source_info():
    url = _read_secret_url()
    if url:
        # 脱敏显示主机
        m = re.search(r'@([^/:?]+)', url)
        host = m.group(1) if m else 'Supabase'
        return {'mode': 'supabase', 'label': f'Supabase PostgreSQL（{host}）', 'url': url,
                'sqlite_path': None, 'ok': True}
    p = _local_sqlite_path()
    if os.path.exists(p):
        return {'mode': 'sqlite', 'label': f'本地 SQLite 演示模式（{Path(p).name}）', 'url': None,
                'sqlite_path': p, 'ok': True}
    return {'mode': 'none', 'label': '未配置 Supabase 连接串，且未找到本地 SQLite', 'url': None,
            'sqlite_path': p, 'ok': False}


def validate_readonly_sql(sql):
    s = (sql or '').strip()
    while True:
        if s.startswith('--'):
            nl = s.find('\n')
            s = '' if nl < 0 else s[nl + 1:].lstrip()
            continue
        if s.startswith('/*'):
            end = s.find('*/')
            s = '' if end < 0 else s[end + 2:].lstrip()
            continue
        break
    if not s:
        return False, 'SQL 为空'
    stripped = s.rstrip().rstrip(';').strip()
    if ';' in stripped:
        return False, '只允许单条 SQL 语句'
    first = stripped.split(None, 1)[0].upper() if stripped else ''
    if first not in ('SELECT', 'WITH'):
        return False, '只允许执行 SELECT / WITH 查询'
    if FORBIDDEN.search(stripped):
        return False, '查询包含不允许的写操作关键字'
    return True, ''


def run_query(sql, limit=20000, params=None):
    ok, msg = validate_readonly_sql(sql)
    if not ok:
        return {'ok': False, 'error': msg, 'columns': [], 'df': pd.DataFrame(), 'elapsed_ms': 0, 'truncated': False}
    src = get_source_info()
    t0 = time.time()
    try:
        if src['mode'] == 'supabase':
            import psycopg
            conn = psycopg.connect(src['url'], connect_timeout=20)
            try:
                try:
                    conn.read_only = True
                except Exception:
                    pass
                with conn.cursor() as cur:
                    if params is None:
                        cur.execute(sql)
                    else:
                        cur.execute(sql, params)
                    cols = [d.name for d in (cur.description or [])]
                    rows = cur.fetchmany(limit + 1)
                truncated = len(rows) > limit
                rows = rows[:limit]
            finally:
                conn.close()
        elif src['mode'] == 'sqlite':
            con = sqlite3.connect(f'file:{src["sqlite_path"]}?mode=ro', uri=True, timeout=5)
            try:
                con.execute('PRAGMA busy_timeout=5000')
                if params is None:
                    cur = con.execute(sql)
                else:
                    cur = con.execute(sql, params)
                cols = [d[0] for d in (cur.description or [])]
                fetched = cur.fetchmany(limit + 1)
                truncated = len(fetched) > limit
                rows = fetched[:limit]
            finally:
                con.close()
        else:
            return {'ok': False, 'error': '未配置数据源：请在 Streamlit Secrets 配置 SUPABASE_DB_URL，或设置 LOCAL_SQLITE_PATH',
                    'columns': [], 'df': pd.DataFrame(), 'elapsed_ms': 0, 'truncated': False}
        df = pd.DataFrame(rows, columns=cols)
        return {'ok': True, 'error': '', 'columns': cols, 'df': df,
                'elapsed_ms': (time.time() - t0) * 1000, 'truncated': truncated, 'row_count': len(df)}
    except Exception as e:
        return {'ok': False, 'error': str(e), 'columns': [], 'df': pd.DataFrame(),
                'elapsed_ms': (time.time() - t0) * 1000, 'truncated': False}


def get_counts():
    out = {'ranks': 0, 'players': 0, 'roleview': 0, 'brotherhoods': 0, 'locations': 0}
    queries = {
        'ranks': 'SELECT COUNT(*) AS c FROM ranks',
        'players': 'SELECT COUNT(*) AS c FROM players',
        'roleview': "SELECT COUNT(*) AS c FROM players WHERE data_source = 'roleview'",
        'brotherhoods': 'SELECT COUNT(*) AS c FROM brotherhoods',
        'locations': 'SELECT COUNT(*) AS c FROM player_locations',
    }
    for k, q in queries.items():
        r = run_query(q, limit=10)
        if r.get('ok') and len(r['df']):
            try:
                out[k] = int(r['df'].iloc[0, 0])
            except Exception:
                out[k] = 0
    return out


def get_sync_meta():
    src = get_source_info()
    meta = {'last_sync_time': '', 'mode': ''}
    if src['mode'] == 'supabase':
        r = run_query('SELECT "key", "value" FROM sync_meta', limit=100)
        if r.get('ok'):
            for _, row in r['df'].iterrows():
                meta[str(row.iloc[0])] = row.iloc[1]
    elif src['mode'] == 'sqlite':
        try:
            meta['last_sync_time'] = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(os.path.getmtime(src['sqlite_path'])))
            meta['mode'] = 'local'
        except Exception:
            pass
    return meta
