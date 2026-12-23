"""模拟及正式选课、必修安排、退选与自动转正。内置规则通过后再调用扩展校验。"""
from datetime import datetime
import sqlite3
from contextlib import closing
from . import rules, credit_service

from database.connection import get_connection
from .course_service import load_classes, count_formal_enrolled, load_prerequisites_map


def normalize_mode(mode):
    """把 '模拟选课'/'正式选课' 或 'mock'/'formal' 统一成 mock / formal。"""
    text = str(mode or "").strip().lower()
    if text in ("mock", "模拟", "模拟选课"):
        return "mock"
    if text in ("formal", "正式", "正式选课"):
        return "formal"
    raise ValueError("不支持的选课模式: " + str(mode))


def parse_datetime_text(text):
    """把数据库中的时间字符串转成 datetime 对象。"""
    raw = str(text or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    raise ValueError("无法解析时间字符串: " + raw)


class SelectionService:
    """学生选课与退课业务逻辑。"""

    def __init__(self, db_path=None, conflict_checker=None, prerequisite_checker=None, credit_checker=None):
        """
        可选规则检查回调函数：
        - conflict_checker(selected_classes, new_class) -> (has_conflict, message)
        - prerequisite_checker(passed_course_ids, target_course) -> (ok, message)
        - credit_checker(selected_courses, new_course) -> (ok, message)
        """
        self.db_path = db_path
        self.conflict_checker = conflict_checker
        self.prerequisite_checker = prerequisite_checker
        self.credit_checker = credit_checker

    def is_semester_open(self, semester_id, now=None):
        """判断指定学期当前是否处于正式选课开放时间内。"""
        if isinstance(semester_id, bool):
            return False
        try:
            sem_id = int(semester_id)
        except (TypeError, ValueError):
            return False
        if sem_id < 1 or sem_id > 8:
            return False
        current = now if now is not None else datetime.now()
        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT is_open, start_time, end_time FROM semesters WHERE semester_id = ?",
                (sem_id,),
            ).fetchone()
            if not row or not row["is_open"]:
                return False
            start_dt = parse_datetime_text(row["start_time"])
            end_dt = parse_datetime_text(row["end_time"])
            return start_dt <= current <= end_dt
        finally:
            conn.close()

    def get_open_semesters(self, now=None):
        """获取当前时间处于开放选课状态的学期编号列表。"""
        current = now if now is not None else datetime.now()
        conn = get_connection(self.db_path)
        try:
            rows = conn.execute("SELECT semester_id, start_time, end_time FROM semesters WHERE is_open = 1").fetchall()
            open_ids = []
            for row in rows:
                start_dt = parse_datetime_text(row["start_time"])
                end_dt = parse_datetime_text(row["end_time"])
                if start_dt <= current <= end_dt:
                    open_ids.append(int(row["semester_id"]))
            return open_ids
        finally:
            conn.close()

    def _load_class(self, conn, class_id, prereq_map):
        rows = load_classes(conn, prereq_map, class_id=class_id)
        return rows[0] if rows else None

    def _load_selected_classes(self, conn, student_id, semester_id, mode, prereq_map):
        return load_classes(conn, prereq_map, semester_id=semester_id, student_id=student_id, mode=mode)

    def _check_external_rules(self, conn, student_id, target_class, selected_classes):
        """如果接入了扩展规则，依次执行先修、冲突、学分检查。"""
        if self.prerequisite_checker is not None:
            passed_ids = rules.passed(conn, student_id, target_class.semester_id)
            ok, msg = self.prerequisite_checker(passed_ids, target_class.course)
            if not ok:
                return False, msg

        if self.conflict_checker is not None:
            has_conflict, msg = self.conflict_checker(selected_classes, target_class)
            if has_conflict:
                return False, msg

        if self.credit_checker is not None:
            selected_courses = []
            for tc in selected_classes:
                selected_courses.append(tc.course)
            ok, msg = self.credit_checker(selected_courses, target_class.course)
            if not ok:
                return False, msg

        return True, ""

    def select_course(self, student_id, class_id, mode="mock", now=None, ignore_capacity=False, *, replace_id=None, automatic=False):
        """学生选择教学班。返回 (是否成功, 提示信息)。"""
        norm_mode = normalize_mode(mode)
        current = now if now is not None else datetime.now()

        conn = get_connection(self.db_path)
        try:
            # 使用 BEGIN IMMEDIATE 防止多个窗口同时抢最后一个名额
            conn.execute("BEGIN IMMEDIATE;")
            prereq_map = load_prerequisites_map(conn)
            target = self._load_class(conn, class_id, prereq_map)
            if not target:
                conn.rollback()
                return False, "教学班不存在。"

            # 正式选课必须在开放学期和时间范围内
            if norm_mode == "formal":
                if self._settled(conn, student_id, target.semester_id):
                    conn.rollback()
                    return False, "该学期已结算。"
                sem_row = conn.execute(
                    "SELECT is_open, start_time, end_time FROM semesters WHERE semester_id = ?",
                    (target.semester_id,),
                ).fetchone()
                if not sem_row or not sem_row["is_open"]:
                    conn.rollback()
                    return False, "本学期正式选课未开放。"
                start_dt = parse_datetime_text(sem_row["start_time"])
                end_dt = parse_datetime_text(sem_row["end_time"])
                if not (start_dt <= current <= end_dt):
                    conn.rollback()
                    return False, "当前不在正式选课时间范围内。"
                current_term = self._current_term(conn, student_id)
                if target.semester_id != current_term:
                    conn.rollback()
                    return False, f"当前处于第 {current_term} 学期，仅可参加本学期的正式选课。"

            # 检查是否已经选过同一个教学班，或同一门课程的其他班
            selected = self._load_selected_classes(conn, student_id, target.semester_id, norm_mode, prereq_map)
            if automatic and self._declined(conn, student_id, target.course_id, target.term, norm_mode):
                conn.rollback()
                return False, "已主动退选"
            if replace_id:
                if replace_id == target.class_id:
                    conn.rollback()
                    return False, "不能将教学班替换为当前已选的同一教学班。"
                if not any(t.class_id == replace_id and t.course_id == target.course_id for t in selected):
                    conn.rollback()
                    return False, "原教学班不存在"
                selected = [t for t in selected if t.class_id != replace_id]
            for tc in selected:
                if tc.class_id == target.class_id:
                    conn.rollback()
                    return False, "你已经选过该教学班，请勿重复选择。"
                if tc.course_id == target.course_id:
                    conn.rollback()
                    return False, "同一学期内已选过《" + target.course.course_name + "》的其他教学班。"

            # 手动正式选课时检查容量（模拟选课和自动转正不检查容量）
            if norm_mode == "formal" and not ignore_capacity:
                if target.enrolled_count >= target.capacity:
                    conn.rollback()
                    return False, "该教学班人数已满。"

            _, reason = rules.evaluate(conn, student_id, target, selected)
            if reason:
                conn.rollback()
                return False, reason
            if replace_id:
                conn.execute("""UPDATE enrollments SET status='dropped'
                    WHERE student_id=? AND class_id=? AND mode=? AND status='selected'""",
                    (student_id,replace_id,norm_mode))
            # 调用额外规则
            ok, msg = self._check_external_rules(conn, student_id, target, selected)
            if not ok:
                conn.rollback()
                return False, msg

            conn.execute(
                """
                INSERT INTO enrollments (student_id, class_id, course_id, semester_id, mode, status)
                VALUES (?, ?, ?, ?, ?, 'selected')
                """,
                (student_id, target.class_id, target.course_id, target.semester_id, norm_mode),
            )
            conn.commit()
            label = "模拟预选" if norm_mode == "mock" else "正式选课"
            return True, label + "成功：《" + target.course.course_name + "》" + target.class_number + "班"
        except sqlite3.IntegrityError:
            conn.rollback()
            return False, "选课失败：存在重复选课记录或账号/课程不存在。"
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def drop_course(self, student_id, class_id, mode="mock", now=None):
        """学生退选教学班。返回 (是否成功, 提示信息)。"""
        norm_mode = normalize_mode(mode)
        current = now if now is not None else datetime.now()

        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                """
                SELECT enrollment_id, semester_id, course_id FROM enrollments
                WHERE student_id = ? AND class_id = ? AND mode = ? AND status = 'selected'
                """,
                (student_id, class_id, norm_mode),
            ).fetchone()
            if not row:
                conn.rollback()
                return False, "未找到对应的已选记录。"

            if norm_mode == "formal":
                if self._settled(conn, student_id, row["semester_id"]):
                    conn.rollback()
                    return False, "该学期已结算。"
                sem_row = conn.execute(
                    "SELECT is_open, start_time, end_time FROM semesters WHERE semester_id = ?",
                    (row["semester_id"],),
                ).fetchone()
                if not sem_row or not sem_row["is_open"]:
                    conn.rollback()
                    return False, "本学期正式选课未开放，无法退课。"
                start_dt = parse_datetime_text(sem_row["start_time"])
                end_dt = parse_datetime_text(sem_row["end_time"])
                if not (start_dt <= current <= end_dt):
                    conn.rollback()
                    return False, "当前不在正式退课时间范围内。"
                current_term = self._current_term(conn, student_id)
                if row["semester_id"] != current_term:
                    conn.rollback()
                    return False, f"当前处于第 {current_term} 学期，仅可退选本学期的正式课程。"

            rules.guard_drop(conn,student_id,row["course_id"],row["semester_id"],norm_mode)
            conn.execute(
                """
                UPDATE enrollments
                SET status = 'dropped', updated_at = datetime('now', 'localtime')
                WHERE enrollment_id = ?
                """,
                (row["enrollment_id"],),
            )
            conn.commit()
            return True, "退课成功。"
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def get_enrollments(self, student_id, semester_id=None, mode="mock"):
        """查询学生当前有效的已选教学班列表。"""
        with closing(get_connection(self.db_path)) as conn:
            return self._load_selected_classes(conn, student_id, semester_id, normalize_mode(mode),
                                               load_prerequisites_map(conn))

    def promote_mock_to_formal(self, student_id, now=None):
        """将当前开放学期的有效模拟选课自动转为正式选课（登录时调用）。

        规则（对应 AGENTS.md 6.3）：
        - 只转换处于开放时间内的学期；
        - 不转换其他学期的模拟选课记录；
        - 自动转正不考虑教学班容量限制；
        - 重复登录不会产生重复的正式选课记录。
        """
        current = now if now is not None else datetime.now()
        open_semesters = self.get_open_semesters(current)
        summary = {"open_semesters": open_semesters, "promoted": [], "skipped": []}
        if not open_semesters:
            return summary

        with closing(get_connection(self.db_path)) as db:
            current_term = self._current_term(db, student_id)
            dependent = {r[0] for r in db.execute("SELECT course_id FROM concurrent_allowed")}
        for sem_id in open_semesters:
            if sem_id != current_term:
                continue
            mock_classes = self.get_enrollments(student_id, semester_id=sem_id, mode="mock")
            for tc in sorted(mock_classes,key=lambda t:t.course_id in dependent):
                ok, msg = self.select_course(
                    student_id=student_id,
                    class_id=tc.class_id,
                    mode="formal",
                    now=current,
                    ignore_capacity=True, automatic=True,
                )
                if ok:
                    summary["promoted"].append(tc.class_id)
                else:
                    summary["skipped"].append({"class_id": tc.class_id, "reason": msg})
        return summary

    @staticmethod
    def _declined(conn, student, course, term, mode):
        return conn.execute("""SELECT 1 FROM enrollments WHERE student_id=? AND course_id=?
            AND semester_id=? AND (mode=? OR ?='formal') AND status='dropped'
            AND NOT EXISTS (SELECT 1 FROM enrollments active WHERE active.student_id=?
            AND active.course_id=? AND active.semester_id=? AND active.mode=enrollments.mode
            AND active.status='selected') LIMIT 1""",
            (student,course,term,mode,mode,student,course,term)).fetchone()

    def enter_semester(self, student_id, semester_id, mode="mock", now=None):
        """只在进入学期时尝试自动选课。"""
        return self._required(student_id, semester_id, mode, now, None)

    def pending_courses(self, student_id, semester_id, mode, states):
        """根据当前教学班状态更新待修原因，不写入选课记录。"""
        return self._required(student_id, semester_id, mode, None, states)

    def _required(self, student_id, semester_id, mode, now, states):
        mode = normalize_mode(mode)
        if mode == "formal" and not self.is_semester_open(semester_id,now):
            return {}
        pending = {}
        with closing(get_connection(self.db_path)) as db:
            if mode == "formal" and self._current_term(db, student_id) != semester_id:
                return {}
            courses = db.execute("""SELECT c.course_id, c.course_name FROM courses c
                JOIN plan_courses p ON p.course_id = c.course_id
                JOIN students s ON s.plan_id = p.plan_id
                LEFT JOIN training_plans tp ON tp.plan_id = s.plan_id
                WHERE s.student_id = ? AND s.major = COALESCE(tp.major, '地理信息科学')
                  AND p.is_required = 1
                  AND p.recommended_semester <= ?
                  AND (? - p.recommended_semester) % 2 = 0
                ORDER BY EXISTS (SELECT 1 FROM concurrent_allowed a WHERE a.course_id = c.course_id),
                         p.recommended_semester, c.course_id""", (student_id, semester_id, semester_id)).fetchall()
            skip = rules.passed(db, student_id, semester_id + 1)
            skip.update(r[0] for r in db.execute("""SELECT course_id FROM enrollments
                WHERE student_id=? AND semester_id=? AND mode=? AND status='selected'""",
                (student_id, semester_id, mode)))
            for code,name in courses:
                if code in skip:
                    continue
                if self._declined(db,student_id,code,semester_id,mode):
                    pending[code] = name + " 已主动退选"
                    continue
                errors = []
                classes = db.execute("""SELECT class_id FROM teaching_classes
                    WHERE course_id=? AND semester_id=? ORDER BY class_number""",(code,semester_id)).fetchall()
                for row in classes:
                    if states is not None:
                        state, reason = states.get(row[0], ("数据已变化", "请刷新教学班"))
                        if state == "可选":
                            pending[code] = name + " 已有可选教学班"
                            break
                        errors.append(reason or state)
                        continue
                    ok,msg = self.select_course(student_id,row[0],mode,now,automatic=True)
                    if ok:
                        break
                    errors.append(msg)
                else:
                    pending[code] = name + " " + ("；".join(dict.fromkeys(errors)) or "暂无教学班")
        return pending

    def check_minimum(self, student_id, semester_id, mode="formal"):
        total = credit_service.calculate_credits(self.get_enrollments(student_id, semester_id, mode))
        with closing(get_connection(self.db_path)) as db:
            minimum, _ = credit_service.term_limits(db, semester_id)
        if minimum == 0:
            return True, f"本学期 {total:g} 学分，不设最低学分要求"
        return total >= minimum, f"本学期 {total:g} 学分，最低 {minimum:g} 学分"

    @staticmethod
    def _current_term(db, student_id):
        """查询学生当前所处学期（student_terms.current_term），默认返回 1。"""
        row = db.execute(
            "SELECT current_term FROM student_terms WHERE student_id = ?",
            (student_id,),
        ).fetchone()
        return int(row[0]) if row and row[0] is not None else 1

    @staticmethod
    def _settled(db, student, term):
        return bool(db.execute("""SELECT 1 FROM semester_results
            WHERE student_id=? AND semester_id=? AND settled=1""", (student, term)).fetchone())

    def is_settled(self, student_id, semester_id):
        """查询指定学生在该学期是否已完成结算。"""
        with closing(get_connection(self.db_path)) as db:
            return self._settled(db, student_id, semester_id)

    def confirmed(self, student_id, semester_id):
        with closing(get_connection(self.db_path)) as db:
            return bool(db.execute("""SELECT 1 FROM semester_confirmations
                WHERE student_id=? AND semester_id=?""",(student_id,semester_id)).fetchone())

    def _validate_formal(self, db, student_id, semester_id):
        classes = self._load_selected_classes(db, student_id, semester_id, "formal", load_prerequisites_map(db))
        total = credit_service.calculate_credits(classes)
        minimum, maximum = credit_service.term_limits(db, semester_id)
        if total > maximum:
            return False, f"本学期已选 {total:g} 学分，超过 {maximum:g} 学分上限", classes
        if total < minimum:
            return False, f"本学期已选 {total:g} 学分，距最低要求还差 {minimum-total:g} 学分", classes
        for target in classes:
            _, reason = rules.evaluate(db, student_id, target, [t for t in classes if t != target])
            if reason:
                return False, f"{target.course.name}：{reason}", classes
        return True, "", classes

    def confirm_semester(self, student_id, semester_id, now=None):
        """正式课表整体验收。不改变已生效的选课记录。"""
        with closing(get_connection(self.db_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            sem = db.execute("SELECT * FROM semesters WHERE semester_id=?", (semester_id,)).fetchone()
            current = now or datetime.now()
            if not sem or not sem["is_open"] or not (
                    parse_datetime_text(sem["start_time"]) <= current <= parse_datetime_text(sem["end_time"])):
                return False,"请在正式选课开放期间确认"
            if self._settled(db, student_id, semester_id):
                return False, "该学期已结算。"
            current_term = self._current_term(db, student_id)
            if semester_id != current_term:
                return False, f"当前处于第 {current_term} 学期，仅可确认本学期的正式课表。"
            valid, message, classes = self._validate_formal(db, student_id, semester_id)
            if not valid:
                return False, message
            total = credit_service.calculate_credits(classes)
            db.execute("INSERT OR IGNORE INTO semester_confirmations(student_id,semester_id) VALUES (?,?)",
                       (student_id,semester_id))
            return True,f"已确认本学期正式课程，共 {total:g} 学分"

    def graduation(self, student_id, before_term=None):
        with closing(get_connection(self.db_path)) as db:
            return credit_service.graduation(db, student_id, before_term)

    def availability_for_term(self, student_id, semester_id, classes, mode="mock", now=None):
        """同一学期共用一份已选列表。提交时在写事务内重新判断。"""
        mode = normalize_mode(mode)
        opened = mode == "mock" or self.is_semester_open(semester_id, now)
        selected = self.get_enrollments(student_id, semester_id, mode)
        chosen = {t.course_id: t.class_id for t in selected}
        result = {}
        with closing(get_connection(self.db_path)) as db:
            is_settled = self._settled(db, student_id, semester_id)
            current_term = self._current_term(db, student_id)
            not_current_term = mode == "formal" and current_term != semester_id
            if mode == "formal" and (is_settled or not_current_term):
                opened = False
            # 已通过记录不仅来自正常结算，也可能由管理员维护或旧库迁移而来。
            # 只要截至该学期已通过，就统一显示“已修完”，不再取决于是否有选课记录。
            completed = rules.passed(db, student_id, semester_id + 1)
            for target in classes:
                if target.semester_id != semester_id:
                    continue
                if target.course_id in completed:
                    reason = "本学期已结算，该课程已通过" if is_settled else "截至本学期，该课程已通过"
                    status = "已修完", reason
                elif is_settled and mode == "formal":
                    status = "未开放", "当前学期已结算"
                elif not_current_term:
                    # 旧库中的跨学期正式记录也不能继续显示为可操作的本学期选课。
                    status = "未开放", f"当前处于第 {current_term} 学期，仅可参加本学期的正式选课"
                elif chosen.get(target.course_id) == target.class_id:
                    status = "已选", ""
                elif not opened:
                    status = "未开放", "当前学期未开放正式选课"
                elif mode == "formal" and count_formal_enrolled(db, target.class_id) >= target.capacity:
                    status = "已满", "该教学班暂无剩余名额"
                else:
                    others = [t for t in selected if t.course_id != target.course_id]
                    status = rules.evaluate(db, student_id, target, others)
                    if not status[1] and target.course_id in chosen:
                        status = "已选其他班", "可直接换班，失败时保留原班"
                result[target.class_id] = status
        return result

    def get_class_availability(self, student_id, teaching_class, mode="mock", now=None):
        states = self.availability_for_term(student_id, teaching_class.semester_id, [teaching_class], mode, now)
        return states[teaching_class.class_id][0]


def select_course(student_id, class_id, mode="mock", db_path=None):
    """便捷函数，与 AGENTS.md 7.3 接口示例保持一致。"""
    service = SelectionService(db_path)
    return service.select_course(student_id, class_id, mode=mode)


def drop_course(student_id, class_id, mode="mock", db_path=None):
    """便捷函数，与 AGENTS.md 7.3 接口示例保持一致。"""
    service = SelectionService(db_path)
    return service.drop_course(student_id, class_id, mode=mode)
