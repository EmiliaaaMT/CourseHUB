"""初始化 SQLite 数据库。重复运行不会清空已有数据。"""
import json
from datetime import datetime, timedelta
from pathlib import Path

from config import CATEGORY_MIN_CREDITS, GRADUATION_MIN_CREDITS, MIN_TERM_CREDITS, MAX_TERM_CREDITS, NO_MINIMUM_TERMS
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
    ("min_credits_per_semester", str(MIN_TERM_CREDITS), "第 1–6 学期默认最低学分"),
    ("max_credits_per_semester", str(MAX_TERM_CREDITS), "默认每学期最高学分"),
    ("graduation_min_credits", str(GRADUATION_MIN_CREDITS), "模拟毕业最低总学分"),
    *((f"credit_req_{k}", str(v), f"{k}最低学分") for k, v in CATEGORY_MIN_CREDITS.items()),
]


def _upgrade_plan(conn, rows):
    """仅升级仍符合 v1 默认值的字段，保留管理员定制的学期和先修。"""
    previous_terms = {"10201121073": 1, "10201121072": 2, "10201121071": 3}
    previous_parents = {
        "10201121073": set(), "10201121071": set(), "10104111008": set(),
        "10104112033": {"10104111008", "10104121036"},
        "10104113041": set(), "10104113042": set(), "10105113008": set(),
        "10104117055": {"10104111008", "10104121036"},
        "10105121010": {"10104112023", "10104121037"},
    }
    for cid, *_, term, parents in rows:
        if cid in previous_terms:
            args = (term, cid, previous_terms[cid])
            conn.execute("""UPDATE courses SET recommended_semester=?
                            WHERE course_id=? AND recommended_semester=?""", args)
            conn.execute("""UPDATE plan_courses SET recommended_semester=?
                            WHERE course_id=? AND recommended_semester=? AND plan_id=?""",
                         (*args, DEFAULT_PLAN_ID))
        if cid not in previous_parents:
            continue
        current = {r[0] for r in conn.execute(
            "SELECT prerequisite_id FROM prerequisites WHERE course_id=?", (cid,))}
        if current != previous_parents[cid]:
            continue
        conn.executemany("DELETE FROM prerequisites WHERE course_id=? AND prerequisite_id=?",
                         [(cid, p) for p in current - set(parents)])
        for parent in set(parents) - current:
            # 旧库可能已经添加了反向依赖，使用普通队列检查是否会引入循环
            visited = set()
            queue = [parent]
            has_cycle = False
            while queue:
                node_id = queue.pop(0)
                if node_id == cid:
                    has_cycle = True
                    break
                if node_id in visited:
                    continue
                visited.add(node_id)
                next_rows = conn.execute(
                    "SELECT prerequisite_id FROM prerequisites WHERE course_id = ?",
                    (node_id,),
                ).fetchall()
                for next_row in next_rows:
                    if next_row[0] not in visited:
                        queue.append(next_row[0])
            if has_cycle:
                raise ValueError(f"升级先修关系时发现循环，请核对 {cid} 与 {parent}")
            conn.execute("INSERT INTO prerequisites VALUES (?,?)", (cid, parent))


def sync_credit_limits(conn):
    """升级已有学期，不改变开放时间、选课状态或学分上限。"""
    conn.executemany(
        "UPDATE semesters SET min_credits=0 WHERE semester_id=? AND min_credits<>0",
        [(term,) for term in NO_MINIMUM_TERMS],
    )
    conn.execute("""UPDATE system_rules SET description='第 1–6 学期默认最低学分'
                    WHERE rule_key='min_credits_per_semester' AND description='默认每学期最低学分'""")


def _defaults_ready(conn):
    """已有库只读核对默认项，避免多开时为 INSERT OR IGNORE 等待写锁。"""
    if not conn.execute("SELECT 1 FROM seed_versions WHERE version='gis2024-v2'").fetchone():
        return False
    if not conn.execute("SELECT 1 FROM training_plans WHERE plan_id=?", (DEFAULT_PLAN_ID,)).fetchone():
        return False
    if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        return False
    terms = dict(conn.execute("SELECT semester_id, min_credits FROM semesters"))
    rules = dict(conn.execute("SELECT rule_key, description FROM system_rules"))
    return (all(term in terms for term, _ in DEFAULT_SEMESTERS)
            and all(terms.get(term) == 0 for term in NO_MINIMUM_TERMS)
            and all(key in rules for key, _, _ in DEFAULT_RULES)
            and rules["min_credits_per_semester"] != "默认每学期最低学分")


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
        if _defaults_ready(conn):
            return target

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
            minimum = 0 if semester_id in NO_MINIMUM_TERMS else MIN_TERM_CREDITS
            conn.execute(
                """
                INSERT OR IGNORE INTO semesters
                    (semester_id, name, start_time, end_time, is_open, min_credits, max_credits)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (semester_id, name, start_str, end_str, minimum, MAX_TERM_CREDITS),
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

        sync_credit_limits(conn)
        if not conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            from services.login_service import STAFF_PASSWORD, insert_account
            insert_account(conn, "admin", "教务管理员", "admin", STAFF_PASSWORD)
        if conn.execute("SELECT 1 FROM seed_versions WHERE version='gis2024-v2'").fetchone():
            conn.commit()
            return target
        path = Path(__file__).resolve().parent.parent / "data" / "gis2024.json"
        rows = json.loads(path.read_text(encoding="utf8"))
        if conn.execute("SELECT 1 FROM seed_versions WHERE version='gis2024-v1'").fetchone():
            _upgrade_plan(conn, rows)
        else:
            new = set()
            for cid, name, dept, cat, credits, hours, term, _ in rows:
                if conn.execute("""INSERT OR IGNORE INTO courses
                        (course_id,course_name,department,category,credits,total_hours,recommended_semester)
                        VALUES (?,?,?,?,?,?,?)""", (cid,name,dept,cat,credits,hours,term)).rowcount:
                    new.add(cid)
                elif conn.execute("SELECT course_name,category FROM courses WHERE course_id=?", (cid,)).fetchone()[:] != (name,cat):
                    raise ValueError(f"已有课程与内置方案冲突，请核对 {cid}")
                conn.execute("INSERT OR IGNORE INTO plan_courses VALUES (?,?,?,?,?)",
                             (DEFAULT_PLAN_ID,cid,term,1,cat != "专业选修"))
            for cid, *_, parents in rows:
                if cid in new:
                    conn.executemany("INSERT INTO prerequisites VALUES (?,?)", [(cid,p) for p in parents])
        conn.execute("""INSERT OR IGNORE INTO concurrent_allowed SELECT * FROM prerequisites
            WHERE (course_id='10153113042' AND prerequisite_id='10153121060')
               OR (course_id='10104112033' AND prerequisite_id='10105111002')""")
        conn.execute("INSERT INTO seed_versions VALUES ('gis2024-v2')")
        conn.commit()
    finally:
        conn.close()

    return target


if __name__ == "__main__":
    db = init_database()
    print("数据库初始化完成:", db)
