"""数据库连接工具（支持多个程序同时打开同一个 SQLite 文件）。"""
from pathlib import Path
import sqlite3

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "coursehub.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"


def resolve_db_path(db_path=None):
    """统一转成 Path 对象，并确保所在文件夹存在。"""
    if db_path is None:
        target = DEFAULT_DB_PATH
    else:
        target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def get_connection(db_path=None, timeout=5.0):
    """打开并返回一个 SQLite 连接。

    1. 开启外键检查（PRAGMA foreign_keys = ON）
    2. 设置等待超时时间，避免多窗口同时写入时直接报错
    3. 尝试开启 WAL 模式，方便多个程序同时读数据库
    """
    target = resolve_db_path(db_path)
    conn = sqlite3.connect(str(target), timeout=timeout)
    conn.row_factory = sqlite3.Row  # 允许通过列名取数据，如 row["name"]
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except sqlite3.OperationalError:
        pass
    return conn
