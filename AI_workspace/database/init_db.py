"""初始化 SQLite 数据库。重复运行不会清空已有数据。"""
from datetime import datetime, timedelta
from pathlib import Path

from models.course import CATEGORY_MIN_CREDITS, GRADUATION_MIN_CREDITS
from .connection import SCHEMA_PATH, get_connection, resolve_db_path

DEFAULT_PLAN_ID = "GIS_2024"

DEFAULT_SEMESTERS = [
    (1, "大一上 · 第1学期"),
    (2, "大一下 · 第2学期"),
    (3, "大二上 · 第3学期"),
    (4, "大二下 · 第4学期"),
    (5, "大三上 · 第5学期"),
    (6, "大三下 · 第6学期"),
    (7, "大四上 · 第7学期"),
    (8, "大四下 · 第8学期"),
]

DEFAULT_RULES = [
    ("min_credits_per_semester", "15", "默认每学期最低学分"),
    ("max_credits_per_semester", "35", "默认每学期最高学分"),
    ("graduation_min_credits", str(GRADUATION_MIN_CREDITS), "模拟毕业最低总学分"),
    ("credit_req_通识必修", str(CATEGORY_MIN_CREDITS["通识必修"]), "通识必修最低学分"),
    ("credit_req_通识选修", str(CATEGORY_MIN_CREDITS["通识选修"]), "通识选修最低学分"),
    ("credit_req_学科基础", str(CATEGORY_MIN_CREDITS["学科基础"]), "学科基础最低学分"),
    ("credit_req_专业必修", str(CATEGORY_MIN_CREDITS["专业必修"]), "专业必修最低学分"),
    ("credit_req_专业选修", str(CATEGORY_MIN_CREDITS["专业选修"]), "专业选修最低学分"),
    ("credit_req_个性课程", str(CATEGORY_MIN_CREDITS["个性课程"]), "个性课程最低学分"),
]


def init_database(db_path=None, schema_path=None):
    """创建全部数据表，并补齐默认培养方案、8个学期和规则。"""
    target = resolve_db_path(db_path)
    if schema_path is None:
        sql_file = SCHEMA_PATH
    else:
        sql_file = Path(schema_path)

    schema_sql = sql_file.read_text(encoding="utf-8")
    conn = get_connection(target)
    try:
        # 1. 建表（schema.sql 里都用了 IF NOT EXISTS，不会覆盖旧表数据）
        conn.executescript(schema_sql)
        conn.execute("PRAGMA foreign_keys = ON;")

        # 2. 插入默认培养方案（如果已存在则忽略）
        conn.execute(
            """
            INSERT OR IGNORE INTO training_plans
                (plan_id, plan_name, major, version, min_credits, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                DEFAULT_PLAN_ID,
                "地理信息科学2024版培养方案（模拟）",
                "地理信息科学",
                "2024",
                GRADUATION_MIN_CREDITS,
                "依据武汉理工大学地理信息科学专业2024版培养方案简化。",
            ),
        )

        # 3. 插入 8 个默认学期（不覆盖管理员修改过的时间和开放状态）
        now = datetime.now().replace(second=0, microsecond=0)
        start_str = now.strftime("%Y-%m-%d %H:%M")
        end_str = (now + timedelta(days=7)).strftime("%Y-%m-%d %H:%M")
        for semester_id, name in DEFAULT_SEMESTERS:
            min_credits = 0.0 if semester_id == 8 else 15.0
            conn.execute(
                """
                INSERT OR IGNORE INTO semesters
                    (semester_id, name, start_time, end_time, is_open, min_credits, max_credits)
                VALUES (?, ?, ?, ?, 0, ?, 35.0)
                """,
                (semester_id, name, start_str, end_str, min_credits),
            )

        # 4. 插入默认规则参数（不覆盖管理员修改过的参数）
        for key, value, description in DEFAULT_RULES:
            conn.execute(
                """
                INSERT OR IGNORE INTO system_rules (rule_key, rule_value, description)
                VALUES (?, ?, ?)
                """,
                (key, value, description),
            )

        conn.commit()
    finally:
        conn.close()

    return target


if __name__ == "__main__":
    db = init_database()
    print("数据库初始化完成:", db)
