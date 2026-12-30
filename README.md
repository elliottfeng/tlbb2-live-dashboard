# 天龙八部2 实时看板 / 在线位置地图（Streamlit）

数据流：本地桌面采集助手 → 本地 `live_data.db` → `remote_sync.py` 定时同步到 Supabase PostgreSQL → Streamlit Cloud 只读展示。
核心同步表包含 `sword_teams`、`sword_team_members`（拭剑天下队伍/成员）；表结构变化会自动补齐，首次同步运行 `--once` 或桌面“立即同步”即可，无需 `--init`。

## 1. Supabase 初始化与同步

```powershell
# 在项目里安装依赖（或使用 .venv）
uv sync --group dev

# 初始化表结构
$env:SUPABASE_DB_URL="postgresql://postgres.xxxxx:PASSWORD@aws-0-region.pooler.supabase.com:6543/postgres?sslmode=require"

# 上面参数仅示例；实际命令：
python C:\Users\yf387\tlbb_work\desktop\src\tlbb2_app\core\remote_sync.py --local-db C:\Users\yf387\tlbb_work\output\live\live_data.db --init

# 定时同步（每 30 秒核心表；加 --full 同时同步属性表）
python C:\Users\yf387\tlbb_work\desktop\src\tlbb2_app\core\remote_sync.py --local-db C:\Users\yf387\tlbb_work\output\live\live_data.db --interval 30
```

也可以使用桌面软件高级设置里的“云同步”：填入 Supabase 连接串，开启自动同步。
注意：Supabase 连接串请使用 **Session Pooler / Transaction Pooler**（IPv4，ssl mode require），不要提交到 Git。

## 2. 本地运行 Streamlit

```powershell
cd C:\Users\yf387\tlbb_work\desktop
.venv\Scripts\python.exe -m streamlit run streamlit_app\app.py
```

没有配置 Supabase 时，可设置 `LOCAL_SQLITE_PATH` 读取本地 `live_data.db` 进行本地演示。

## 3. 部署到 Streamlit Community Cloud

1. 将仓库推送到 GitHub（包含 `desktop/streamlit_app/`）。
2. Streamlit Cloud 新建 App，Main file path 填 `streamlit_app/app.py`。
3. App settings → Secrets 添加：
   ```toml
   SUPABASE_DB_URL = "postgresql://...pooler.supabase.com:6543/postgres?sslmode=require"
   ```
4. 部署后即可查看 6 条内置查询看板与在线位置地图；在线位置表格在“场景”后显示“线路”列（0 显示一线），地图标签/标题/悬浮详情同样显示线路；网页端不提供自定义 SQL 编辑。
