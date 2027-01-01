"""登录验证、密码加密和用户查询服务。"""
from datetime import datetime
import hashlib
import hmac
import secrets

from config import MIN_PASSWORD_LENGTH
from database.init_db import DEFAULT_PLAN_ID
from database.connection import get_connection
from models.admin import Administrator
from models.student import Student
from models.teacher import Teacher

PBKDF2_ITERATIONS = 10_000


def hash_password(password):
    """使用随机盐 + PBKDF2-HMAC-SHA256 对密码进行加密，避免数据库存明文。"""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        str(password).encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest}"


def verify_password(password, stored_hash):
    """校验输入密码与数据库哈希是否一致（同时兼容旧版 SHA256 哈希）。"""
    if not stored_hash or "$" not in stored_hash:
        return False

    parts = stored_hash.split("$")
    # 新版格式：pbkdf2_sha256$迭代次数$随机盐$十六进制摘要
    if len(parts) == 4 and parts[0] == "pbkdf2_sha256":
        try:
            iterations = int(parts[1])
        except ValueError:
            return False
        salt = parts[2]
        old_digest = parts[3]
        new_digest = hashlib.pbkdf2_hmac(
            "sha256",
            str(password).encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        ).hex()
        return hmac.compare_digest(new_digest, old_digest)

    # 旧版格式：随机盐$SHA256摘要
    salt, old_digest = stored_hash.split("$", 1)
    new_digest = hashlib.sha256((salt + str(password)).encode("utf-8")).hexdigest()
    return hmac.compare_digest(new_digest, old_digest)


STAFF_PASSWORD = "123456"


def insert_account(conn, account, real_name, norm_role, password, department="",
                   unit_detail="", grade="", is_team_member=False):
    """在调用方事务内创建完整的账号与角色记录。"""
    dept = department or ("教务处" if norm_role == "admin" else "资源与环境工程学院")
    conn.execute(
        "INSERT INTO users (user_id, username, password_hash, name, role, department) VALUES (?, ?, ?, ?, ?, ?)",
        (account, account, hash_password(password), real_name, norm_role, dept),
    )
    if norm_role == "student":
        conn.execute(
            "INSERT INTO students (student_id, user_id, major, class_name, grade, plan_id, is_team_member) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (account, account, "地理信息科学", unit_detail, grade, DEFAULT_PLAN_ID, 1 if is_team_member else 0),
        )
        conn.execute("INSERT INTO student_terms VALUES (?,1)", (account,))
        conn.execute("INSERT INTO demo_students VALUES (?)", (account,))
    elif norm_role == "teacher":
        conn.execute(
            "INSERT INTO teachers (teacher_id, user_id, department, title) VALUES (?, ?, ?, ?)",
            (account, account, unit_detail or dept, ""),
        )
    else:
        conn.execute(
            "INSERT INTO administrators (admin_id, user_id, department, position) VALUES (?, ?, ?, ?)",
            (account, account, unit_detail or dept, "教务管理员"),
        )


def require_admin(db, actor):
    if not db.execute("""SELECT 1 FROM users JOIN administrators USING(user_id)
            WHERE user_id=? AND role='admin' AND is_active=1""", (actor,)).fetchone():
        raise PermissionError("请使用有效管理员账号登录。")


def build_user_object(conn, row):
    """根据数据库 users 表的一行记录，创建对应的 Student / Teacher / Administrator 对象。"""
    role = row["role"]
    user_id = row["user_id"]

    if role == "student":
        stu = conn.execute("SELECT * FROM students WHERE user_id = ?", (user_id,)).fetchone()
        if stu:
            return Student(
                user_id=user_id,
                username=row["username"],
                name=row["name"],
                student_id=stu["student_id"],
                major=stu["major"],
                class_name=stu["class_name"],
                grade=stu["grade"],
                department=row["department"],
                plan_id=stu["plan_id"],
                is_team_member=bool(stu["is_team_member"]),
                password_hash=row["password_hash"],
                is_active=bool(row["is_active"]),
            )
        return Student(user_id, row["username"], row["name"], department=row["department"], is_active=bool(row["is_active"]))

    if role == "teacher":
        tea = conn.execute("SELECT * FROM teachers WHERE user_id = ?", (user_id,)).fetchone()
        if tea:
            return Teacher(
                user_id=user_id,
                username=row["username"],
                name=row["name"],
                teacher_id=tea["teacher_id"],
                department=tea["department"],
                title=tea["title"],
                email=tea["email"],
                password_hash=row["password_hash"],
                is_active=bool(row["is_active"]),
            )
        return Teacher(user_id, row["username"], row["name"], department=row["department"], is_active=bool(row["is_active"]))

    adm = conn.execute("SELECT * FROM administrators WHERE user_id = ?", (user_id,)).fetchone()
    if adm:
        return Administrator(
            user_id=user_id,
            username=row["username"],
            name=row["name"],
            admin_id=adm["admin_id"],
            department=adm["department"],
            position=adm["position"],
            password_hash=row["password_hash"],
            is_active=bool(row["is_active"]),
        )
    return Administrator(user_id, row["username"], row["name"], department=row["department"], is_active=bool(row["is_active"]))


class LoginService:
    """登录与账号密码管理。"""

    def __init__(self, db_path=None):
        self.db_path = db_path

    def login(self, username, password, now=None, auto_promote=True, selection_service=None):
        """验证用户名和密码。

        返回字典：
        {
            "success": True/False,
            "message": "提示文字",
            "user": User对象或None,
            "role": "student"/"teacher"/"admin"或None,
            "promotion": 自动转正结果字典或None
        }
        """
        account = str(username or "").strip()
        if not account or not password:
            return {"success": False, "message": "请输入账号和密码。", "user": None, "role": None, "promotion": None}

        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (account,)).fetchone()
            if not row:
                return {"success": False, "message": "账号或密码错误。", "user": None, "role": None, "promotion": None}
            if not row["is_active"]:
                return {"success": False, "message": "该账号已被停用，请联系管理员。", "user": None, "role": None, "promotion": None}
            if not verify_password(password, row["password_hash"]):
                return {"success": False, "message": "账号或密码错误。", "user": None, "role": None, "promotion": None}
            user = build_user_object(conn, row)
        finally:
            conn.close()

        # 学生登录时，如果当前有开放正式选课的学期，自动将该学期的有效预选课转为正式选课
        promotion = None
        if user.role == "student" and auto_promote:
            if selection_service is None:
                from .selection_service import SelectionService
                selection_service = SelectionService(self.db_path)
            current_time = now if now is not None else datetime.now()
            promotion = selection_service.promote_mock_to_formal(user.student_id, now=current_time)

        return {
            "success": True,
            "message": "登录成功。",
            "user": user,
            "role": user.role,
            "promotion": promotion,
        }

    def change_password(self, username, old_password, new_password):
        """修改用户密码。返回 (是否成功, 提示信息)。"""
        new_pwd = str(new_password or "")
        if len(new_pwd.strip()) < MIN_PASSWORD_LENGTH:
            return False, f"新密码去除首尾空格后长度至少需要 {MIN_PASSWORD_LENGTH} 位。"
        if new_pwd == str(old_password):
            return False, "新密码不能与原密码相同。"

        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT user_id, password_hash FROM users WHERE username = ?", (str(username).strip(),)).fetchone()
            if not row:
                return False, "账号不存在。"
            if not verify_password(old_password, row["password_hash"]):
                return False, "原密码不正确。"
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = datetime('now', 'localtime') WHERE user_id = ?",
                (hash_password(new_password), row["user_id"]),
            )
            conn.commit()
            return True, "密码修改成功。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_team_members(self):
        """查询标记为小组成员的学生（用于主界面展示姓名和学号）。"""
        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT u.*, s.student_id, s.major, s.class_name, s.grade, s.plan_id, s.is_team_member
                FROM students s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.is_team_member = 1
                ORDER BY s.student_id
                """
            ).fetchall()
            members = []
            for row in rows:
                members.append({
                    "student_id": row["student_id"],
                    "name": row["name"],
                    "major": row["major"],
                    "class_name": row["class_name"],
                })
            return members
        finally:
            conn.close()


def authenticate(username, password, db_path=None):
    """便捷函数：直接调用 LoginService.login。"""
    service = LoginService(db_path)
    return service.login(username, password)
