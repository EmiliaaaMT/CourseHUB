"""管理员后台管理服务：用户、课程、学期开放时间、规则参数和数据导入。"""
from datetime import datetime

from database.connection import get_connection
from database.import_data import import_electives, PUBLIC
from contextlib import closing, contextmanager
from .rules import related, REQUIRED
from database.init_db import DEFAULT_PLAN_ID
from models.course import normalize_category
from models.user import normalize_role
from .login_service import STAFF_PASSWORD, build_user_object, hash_password, insert_account, require_admin
from .course_service import load_prerequisites_map
from .credit_service import calculate_credits
from . import rules
from .selection_service import SelectionService, parse_datetime_text


class AdminService:
    """管理员常用增删改查和学期配置接口。"""

    def __init__(self, db_path=None):
        self.db_path = db_path

    # ---------------- 用户管理 ----------------

    def list_users(self, role=None, keyword=None):
        """查询用户列表，支持按身份和关键词筛选。"""
        conn = get_connection(self.db_path)
        try:
            sql = "SELECT * FROM users WHERE 1 = 1"
            params = []
            if role and role != "全部身份":
                sql += " AND role = ?"
                params.append(normalize_role(role))
            if keyword and str(keyword).strip():
                kw = "%" + str(keyword).strip() + "%"
                sql += " AND (username LIKE ? OR name LIKE ?)"
                params.append(kw)
                params.append(kw)
            sql += " ORDER BY role, username"
            rows = conn.execute(sql, params).fetchall()
            users = []
            for row in rows:
                users.append(build_user_object(conn, row))
            return users
        finally:
            conn.close()

    def create_user(self, username, name, role, password=None, department="", unit_detail="", grade="", is_team_member=False):
        """新增用户（同步写入对应身份子表）。返回 (是否成功, 提示信息)。"""
        account = str(username or "").strip()
        real_name = str(name or "").strip()
        if not account or not real_name:
            return False, "请填写账号和姓名。"
        norm_role = normalize_role(role)
        if password is None:
            password = "demo" if norm_role == "student" else STAFF_PASSWORD
        if not str(password).strip():
            return False, "密码不能为空。"

        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            dup = conn.execute("SELECT 1 FROM users WHERE username = ? OR user_id = ?", (account, account)).fetchone()
            if norm_role == "admin" and conn.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
                return False, "已有管理员账号。"
            if dup:
                return False, "账号已存在。"

            insert_account(conn, account, real_name, norm_role, password, department,
                           unit_detail, grade, is_team_member)
            conn.commit()
            return True, "用户创建成功。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_user(self, username, name, department=None, is_active=None, unit_detail=None):
        """修改用户基本信息。返回 (是否成功, 提示信息)。"""
        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (str(username).strip(),)).fetchone()
            if not row:
                return False, "用户不存在。"
            new_dept = row["department"] if department is None else department
            new_active = row["is_active"] if is_active is None else (1 if is_active else 0)
            conn.execute(
                "UPDATE users SET name = ?, department = ?, is_active = ?, updated_at = datetime('now', 'localtime') WHERE user_id = ?",
                (name, new_dept, new_active, row["user_id"]),
            )
            if unit_detail is not None:
                if row["role"] == "student":
                    conn.execute("UPDATE students SET class_name = ? WHERE user_id = ?", (unit_detail, row["user_id"]))
                elif row["role"] == "teacher":
                    conn.execute("UPDATE teachers SET department = ? WHERE user_id = ?", (unit_detail, row["user_id"]))
                else:
                    conn.execute("UPDATE administrators SET department = ? WHERE user_id = ?", (unit_detail, row["user_id"]))
            conn.commit()
            return True, "用户信息已更新。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def reset_password(self, username, new_password):
        """管理员重置指定用户密码。"""
        if not new_password or len(str(new_password)) < 4:
            return False, "新密码长度至少需要 4 位。"
        conn = get_connection(self.db_path)
        try:
            cur = conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = datetime('now', 'localtime') WHERE username = ?",
                (hash_password(new_password), str(username).strip()),
            )
            conn.commit()
            if cur.rowcount == 0:
                return False, "用户不存在。"
            return True, "密码已重置。"
        finally:
            conn.close()

    def delete_user(self, username):
        """删除用户（若该教师仍有教学班，会由外键保护并提示）。"""
        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT user_id FROM users WHERE username = ?", (str(username).strip(),)).fetchone()
            if not row:
                return False, "用户不存在。"
            conn.execute("DELETE FROM users WHERE user_id = ?", (row["user_id"],))
            conn.commit()
            return True, "用户已删除。"
        except Exception:
            conn.rollback()
            return False, "删除失败：该用户可能仍有关联的教学班数据。"
        finally:
            conn.close()

    # ---------------- 课程管理 ----------------

    def create_course(self, course_id, course_name, category, credits, recommended_semester=1, prerequisite_ids=None, description=""):
        """新增课程及先修关系。返回 (是否成功, 提示信息)。"""
        cid = str(course_id or "").strip()
        cname = str(course_name or "").strip()
        if not cid or not cname:
            return False, "请填写课程编号和课程名称。"
        conn = get_connection(self.db_path)
        try:
            if conn.execute("SELECT 1 FROM courses WHERE course_id = ?", (cid,)).fetchone():
                return False, "课程编号已存在。"
            conn.execute(
                """
                INSERT INTO courses (course_id, course_name, category, credits, recommended_semester, description)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, cname, normalize_category(category), float(credits), int(recommended_semester), description),
            )
            if not self._plan(conn,cid,category,recommended_semester,prerequisite_ids):
                return False, "先修关系不能形成循环"
            if prerequisite_ids:
                for pre_id in prerequisite_ids:
                    if pre_id and pre_id != cid:
                        conn.execute(
                            "INSERT OR IGNORE INTO prerequisites (course_id, prerequisite_id) VALUES (?, ?)",
                            (cid, pre_id),
                        )
            conn.commit()
            return True, "课程创建成功。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_course(self, course_id, course_name, category, credits, recommended_semester, prerequisite_ids=None):
        """修改课程信息（可选同步更新先修关系）。"""
        conn = get_connection(self.db_path)
        try:
            if not conn.execute("SELECT 1 FROM courses WHERE course_id = ?", (course_id,)).fetchone():
                return False, "课程不存在。"
            conn.execute(
                """
                UPDATE courses SET course_name = ?, category = ?, credits = ?, recommended_semester = ?
                WHERE course_id = ?
                """,
                (course_name, normalize_category(category), float(credits), int(recommended_semester), course_id),
            )
            if not self._plan(conn,course_id,category,recommended_semester,prerequisite_ids):
                return False, "先修关系不能形成循环"
            if prerequisite_ids is not None:
                for old in related(conn,course_id,direct=True) - set(prerequisite_ids):
                    conn.execute("DELETE FROM prerequisites WHERE course_id=? AND prerequisite_id=?",(course_id,old))
                for pre_id in prerequisite_ids:
                    if pre_id and pre_id != course_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO prerequisites (course_id, prerequisite_id) VALUES (?, ?)",
                            (course_id, pre_id),
                        )
            conn.commit()
            return True, "课程信息已更新。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ---------------- 学期与正式选课时间管理 ----------------

    def list_semesters(self, now=None):
        """查询 8 个学期的配置和当前状态文字。"""
        current = now if now is not None else datetime.now()
        conn = get_connection(self.db_path)
        try:
            rows = conn.execute("SELECT * FROM semesters ORDER BY semester_id").fetchall()
            result = []
            for row in rows:
                start_dt = parse_datetime_text(row["start_time"])
                end_dt = parse_datetime_text(row["end_time"])
                if not row["is_open"]:
                    state = "已关闭"
                elif current < start_dt:
                    state = "未开始"
                elif current > end_dt:
                    state = "已结束"
                else:
                    state = "开放中"
                result.append({
                    "semester_id": row["semester_id"],
                    "name": row["name"],
                    "start_time": row["start_time"],
                    "end_time": row["end_time"],
                    "is_open": bool(row["is_open"]),
                    "min_credits": row["min_credits"],
                    "max_credits": row["max_credits"],
                    "status": state,
                })
            return result
        finally:
            conn.close()

    def set_semester_window(self, semester_id, start_time, end_time):
        """设置指定学期的正式选课起止时间（格式 YYYY-MM-DD HH:MM）。"""
        start_dt = parse_datetime_text(start_time)
        end_dt = parse_datetime_text(end_time)
        if start_dt >= end_dt:
            return False, "结束时间必须晚于开始时间。"
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "UPDATE semesters SET start_time = ?, end_time = ? WHERE semester_id = ?",
                (start_dt.strftime("%Y-%m-%d %H:%M"), end_dt.strftime("%Y-%m-%d %H:%M"), int(semester_id)),
            )
            conn.commit()
            return True, "选课时间已保存。"
        finally:
            conn.close()

    def open_semester(self, semester_id, start_time=None, end_time=None):
        """开放某个学期的正式选课（同一时间只允许开放一个学期）。"""
        sem_id = int(semester_id)
        if start_time is not None and end_time is not None:
            ok, msg = self.set_semester_window(sem_id, start_time, end_time)
            if not ok:
                return False, msg

        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE semesters SET is_open = 0")
            conn.execute("UPDATE semesters SET is_open = 1 WHERE semester_id = ?", (sem_id,))
            conn.commit()
            return True, "已开放第 " + str(sem_id) + " 学期正式选课。"
        finally:
            conn.close()

    def close_semester(self, semester_id=None):
        """关闭指定学期（若不传则关闭全部学期）的正式选课。"""
        conn = get_connection(self.db_path)
        try:
            if semester_id is None:
                conn.execute("UPDATE semesters SET is_open = 0")
            else:
                conn.execute("UPDATE semesters SET is_open = 0 WHERE semester_id = ?", (int(semester_id),))
            conn.commit()
            return True, "正式选课已关闭。"
        finally:
            conn.close()

    # ---------------- 规则与统计 ----------------

    def get_rules(self):
        """读取全部系统规则参数字典。"""
        conn = get_connection(self.db_path)
        try:
            rows = conn.execute("SELECT rule_key, rule_value FROM system_rules").fetchall()
            rules = {}
            for row in rows:
                rules[row["rule_key"]] = row["rule_value"]
            return rules
        finally:
            conn.close()

    def set_rule(self, rule_key, rule_value, description=""):
        """更新或新增一条系统规则参数。"""
        conn = get_connection(self.db_path)
        try:
            exists = conn.execute("SELECT 1 FROM system_rules WHERE rule_key = ?", (rule_key,)).fetchone()
            if exists:
                conn.execute(
                    "UPDATE system_rules SET rule_value = ? WHERE rule_key = ?",
                    (str(rule_value), rule_key),
                )
            else:
                conn.execute(
                    "INSERT INTO system_rules (rule_key, rule_value, description) VALUES (?, ?, ?)",
                    (rule_key, str(rule_value), description),
                )
            conn.commit()
            return True, "规则已保存。"
        finally:
            conn.close()

    def get_summary_stats(self):
        """返回管理员首页统计数字。"""
        conn = get_connection(self.db_path)
        try:
            user_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
            stu_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM students").fetchone()["cnt"]
            tea_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM teachers").fetchone()["cnt"]
            course_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM courses").fetchone()["cnt"]
            class_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM teaching_classes").fetchone()["cnt"]
            formal_cnt = conn.execute("SELECT COUNT(*) AS cnt FROM enrollments WHERE mode = 'formal' AND status = 'selected'").fetchone()["cnt"]
            return {
                "users": user_cnt,
                "students": stu_cnt,
                "teachers": tea_cnt,
                "courses": course_cnt,
                "teaching_classes": class_cnt,
                "formal_enrollments": formal_cnt,
            }
        finally:
            conn.close()

    def import_electives(self, path):
        return import_electives(path,self.db_path)

    def get_progress(self, student):
        from .prerequisite_service import passed
        with closing(get_connection(self.db_path)) as db:
            row = db.execute("SELECT current_term FROM student_terms WHERE student_id=?", (student,)).fetchone()
            return row[0] if row else 1, passed(db, student)

    def set_progress(self, student, term, completed):
        if term not in range(1,9):
            raise ValueError("学期须为 1–8")
        with closing(get_connection(self.db_path)) as db, db:
            db.execute("INSERT INTO student_terms VALUES (?,?) ON CONFLICT(student_id) DO UPDATE SET current_term=excluded.current_term",(student,term))
            old = {r[0] for r in db.execute("SELECT course_id FROM academic_records WHERE student_id=? AND passed=1",(student,))}
            completed = set(completed)
            for cid in old - completed:
                db.execute("UPDATE academic_records SET passed=0 WHERE student_id=? AND course_id=?", (student,cid))
            for cid in completed - old:
                db.execute("""INSERT INTO academic_records(student_id,course_id,semester_id) VALUES (?,?,?)
                    ON CONFLICT(student_id,course_id,semester_id) DO UPDATE SET passed=1""",(student,cid,max(1,term-1)))

    def relations(self, code, reverse=False, direct=False):
        with closing(get_connection(self.db_path)) as db:
            return related(db,code,reverse,direct)

    @staticmethod
    def _plan(db, code, cat, term, parents):
        if parents is not None and ({code}|related(db,code,True)) & set(parents):
            return False
        if normalize_category(cat) in PUBLIC:
            db.execute("DELETE FROM plan_courses WHERE course_id=? AND plan_id=?", (code,DEFAULT_PLAN_ID))
        else:
            db.execute("""INSERT INTO plan_courses(plan_id,course_id,recommended_semester,is_required)
                VALUES (?,?,?,?) ON CONFLICT(plan_id,course_id) DO UPDATE SET
                recommended_semester=excluded.recommended_semester,is_required=excluded.is_required""",
                (DEFAULT_PLAN_ID,code,term,normalize_category(cat) in REQUIRED))
        return True


class SemesterService:
    """按原学期逐人结算，关窗后为待处理学生加课。"""

    def __init__(self, path, actor):
        self.path = path
        self.actor = actor
        self.selector = SelectionService(path)

    @contextmanager
    def transaction(self, write=True):
        with closing(get_connection(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            require_admin(db, self.actor)
            yield db

    def roster(self, term):
        """列出本期学生以及已办理本期结算的学生，供管理员逐项复查。"""
        with self.transaction(False) as db:
            return [dict(r) for r in db.execute("""
                SELECT s.student_id,u.name,t.current_term,r.settled,r.reason,
                    coalesce(r.credits, (SELECT sum(c.credits) FROM enrollments e
                        JOIN courses c USING(course_id) WHERE e.student_id=s.student_id
                        AND e.semester_id=? AND e.mode='formal' AND e.status='selected'),0) AS credits
                FROM demo_students d JOIN students s USING(student_id)
                JOIN users u USING(user_id) JOIN student_terms t USING(student_id)
                LEFT JOIN semester_results r ON r.student_id=s.student_id AND r.semester_id=?
                WHERE u.is_active AND (t.current_term=? OR r.student_id IS NOT NULL)
                ORDER BY r.settled IS NULL,r.settled,s.student_id""", (term, term, term))]

    def _check(self, db, student, term):
        row = db.execute("""SELECT current_term FROM demo_students JOIN student_terms USING(student_id)
                JOIN students USING(student_id) JOIN users USING(user_id)
                WHERE student_id=? AND is_active=1""", (student,)).fetchone()
        if not row or row[0] != term or self.selector._settled(db, student, term):
            raise ValueError("该学生不在本期演示名单中或已经结算。")

        if db.execute("SELECT is_open FROM semesters WHERE semester_id=?", (term,)).fetchone()[0]:
            raise ValueError("请先关闭该学期的选课窗口。")

    def advance(self, term):
        if term not in range(1, 9):
            raise ValueError("学期须为 1–8。")
        with self.transaction() as db:
            db.execute("UPDATE semesters SET is_open=0 WHERE semester_id=?", (term,))
        results = []
        for row in self.roster(term):
            if row["settled"] or row["current_term"] != term:
                continue
            sid = row["student_id"]
            try:
                results.append(self.settle(sid, term))
            except ValueError as exc:
                results.append(dict(student_id=sid, settled=False, reason=str(exc)))
        return results

    def settle(self, student, term):
        with self.transaction() as db:
            self._check(db, student, term)
            ok, reason, classes = self.selector._validate_formal(db, student, term)
            credits = calculate_credits(classes)
            if ok:
                db.execute("""INSERT OR IGNORE INTO semester_confirmations(student_id,semester_id)
                              VALUES (?,?)""", (student, term))
                db.executemany("""INSERT INTO academic_records(student_id,course_id,semester_id,passed)
                    VALUES (?,?,?,1) ON CONFLICT(student_id,course_id,semester_id)
                    DO UPDATE SET passed=1""", [(student, c.course_id, term) for c in classes])
                db.execute("UPDATE student_terms SET current_term=? WHERE student_id=?",
                           (min(8, term + 1), student))
            db.execute("""INSERT INTO semester_results VALUES (?,?,?,?,?)
                ON CONFLICT(student_id,semester_id) DO UPDATE SET settled=excluded.settled,
                credits=excluded.credits, reason=excluded.reason""", (student, term, ok, credits, reason))
            return dict(student_id=student, settled=ok, reason=reason, credits=credits)

    def add_class(self, student, term, class_id):
        with self.transaction() as db:
            self._check(db, student, term)
            if not db.execute("""SELECT 1 FROM semester_results
                    WHERE student_id=? AND semester_id=? AND settled=0""", (student, term)).fetchone():
                raise ValueError("请先办理本学期结算，再为待处理学生加课。")
            prereqs = load_prerequisites_map(db)
            target = self.selector._load_class(db, class_id, prereqs)
            if not target or target.semester_id != term:
                raise ValueError("教学班不属于待处理学期。")
            selected = self.selector._load_selected_classes(db, student, term, "formal", prereqs)
            if any(c.course_id == target.course_id for c in selected):
                raise ValueError("该课程已经选入。")
            if target.enrolled_count >= target.capacity:
                raise ValueError("教学班已满。")
            _, error = rules.evaluate(db, student, target, selected)
            if error:
                raise ValueError(error)
            db.execute("""INSERT INTO enrollments(student_id,class_id,course_id,semester_id,mode,status)
                          VALUES (?,?,?,?,'formal','selected')""", (student, class_id, target.course_id, term))
            valid, reason, classes = self.selector._validate_formal(db, student, term)
            db.execute("""UPDATE semester_results SET credits=?,reason=?
                          WHERE student_id=? AND semester_id=?""",
                       (calculate_credits(classes), "请重新结算" if valid else reason, student, term))
            return target.course.name

    def reset(self):
        with self.transaction() as db:
            for table in ("enrollments", "academic_records", "semester_confirmations", "semester_results"):
                db.execute(f"DELETE FROM {table} WHERE student_id IN (SELECT student_id FROM demo_students)")
            db.execute("UPDATE student_terms SET current_term=1 WHERE student_id IN (SELECT student_id FROM demo_students)")
            db.execute("UPDATE semesters SET is_open=0 WHERE is_open=1")
