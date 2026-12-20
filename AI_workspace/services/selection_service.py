"""模拟及正式选课、必修安排、退选与自动转正。内置规则通过后再调用扩展校验。"""
from datetime import datetime
import sqlite3
from contextlib import closing
from . import rules, credit_service

from database.connection import get_connection
from models.teaching_class import TeachingClass
from .course_service import build_course, count_formal_enrolled, load_prerequisites_map, load_slots_for_class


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
        current = now if now is not None else datetime.now()
        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT is_open, start_time, end_time FROM semesters WHERE semester_id = ?",
                (int(semester_id),),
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
        row = conn.execute(
            """
            SELECT tc.*, u.name AS teacher_name,
                   c.course_name, c.english_name, c.category, c.department,
                   c.credits, c.total_hours, c.theory_hours, c.experiment_hours,
                   c.computer_hours, c.practice_hours, c.recommended_semester,
                   c.min_semester, c.assessment_type, c.description
            FROM teaching_classes tc
            JOIN courses c ON c.course_id = tc.course_id
            JOIN teachers t ON t.teacher_id = tc.teacher_id
            JOIN users u ON u.user_id = t.user_id
            WHERE tc.class_id = ?
            """,
            (class_id,),
        ).fetchone()
        if not row:
            return None
        course = build_course(row, prereq_map)
        slots = load_slots_for_class(conn, class_id)
        enrolled_count = count_formal_enrolled(conn, class_id)
        return TeachingClass(
            class_id=row["class_id"],
            course_id=row["course_id"],
            teacher_id=row["teacher_id"],
            semester_id=row["semester_id"],
            class_number=row["class_number"],
            class_name=row["class_name"],
            teacher_name=row["teacher_name"],
            capacity=row["capacity"],
            enrolled_count=enrolled_count,
            target_major=row["target_major"],
            target_grade=row["target_grade"],
            status=row["status"],
            schedule_slots=slots,
            course=course,
        )

    def _load_selected_classes(self, conn, student_id, semester_id, mode, prereq_map):
        rows = conn.execute(
            """
            SELECT class_id FROM enrollments
            WHERE student_id = ? AND semester_id = ? AND mode = ? AND status = 'selected'
            ORDER BY enrollment_id
            """,
            (student_id, int(semester_id), mode),
        ).fetchall()
        classes = []
        for row in rows:
            tc = self._load_class(conn, row["class_id"], prereq_map)
            if tc:
                classes.append(tc)
        return classes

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

            # 检查是否已经选过同一个教学班，或同一门课程的其他班
            selected = self._load_selected_classes(conn, student_id, target.semester_id, norm_mode, prereq_map)
            if automatic and self._declined(conn, student_id, target.course_id, target.term, norm_mode):
                conn.rollback()
                return False, "已主动退选"
            if replace_id:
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
        norm_mode = normalize_mode(mode)
        conn = get_connection(self.db_path)
        try:
            prereq_map = load_prerequisites_map(conn)
            sql = """
                SELECT class_id FROM enrollments
                WHERE student_id = ? AND mode = ? AND status = 'selected'
            """
            params = [student_id, norm_mode]
            if semester_id is not None:
                sql += " AND semester_id = ?"
                params.append(int(semester_id))
            sql += " ORDER BY semester_id, enrollment_id"

            rows = conn.execute(sql, params).fetchall()
            result = []
            for row in rows:
                tc = self._load_class(conn, row["class_id"], prereq_map)
                if tc:
                    result.append(tc)
            return result
        finally:
            conn.close()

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

        for sem_id in open_semesters:
            mock_classes = self.get_enrollments(student_id, semester_id=sem_id, mode="mock")
            with closing(get_connection(self.db_path)) as db:
                dependent = {r[0] for r in db.execute("SELECT course_id FROM concurrent_allowed")}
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
            courses = db.execute("""SELECT c.course_id,c.course_name FROM courses c
                JOIN plan_courses p USING(course_id) JOIN students s USING(plan_id)
                WHERE s.student_id=? AND s.major='地理信息科学' AND p.is_required=1
                AND p.recommended_semester=? ORDER BY EXISTS (SELECT 1 FROM concurrent_allowed a WHERE a.course_id=c.course_id),c.course_id""",(student_id,semester_id)).fetchall()
            skip = rules.passed(db, student_id, semester_id + 1)
            skip.update(t.course_id for t in self.get_enrollments(student_id,semester_id,mode))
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

    def confirmed(self, student_id, semester_id):
        with closing(get_connection(self.db_path)) as db:
            return bool(db.execute("""SELECT 1 FROM semester_confirmations
                WHERE student_id=? AND semester_id=?""",(student_id,semester_id)).fetchone())

    def confirm_semester(self, student_id, semester_id, now=None):
        """正式课表整体验收。不改变已生效的选课记录。"""
        with closing(get_connection(self.db_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            sem = db.execute("SELECT * FROM semesters WHERE semester_id=?", (semester_id,)).fetchone()
            current = now or datetime.now()
            if not sem or not sem["is_open"] or not (
                    parse_datetime_text(sem["start_time"]) <= current <= parse_datetime_text(sem["end_time"])):
                return False,"请在正式选课开放期间确认"
            classes = self._load_selected_classes(db, student_id, semester_id, "formal", load_prerequisites_map(db))
            total = credit_service.calculate_credits(classes)
            minimum, maximum = credit_service.term_limits(db, semester_id)
            if total > maximum:
                return False, f"本学期已选 {total:g} 学分，超过 {maximum:g} 学分上限"
            if total < minimum:
                return False, f"本学期已选 {total:g} 学分，须达到 {minimum:g}–{maximum:g} 学分才能确认"
            for target in classes:
                _, reason = rules.evaluate(db, student_id, target, [t for t in classes if t != target])
                if reason:
                    return False, f"{target.course.name}：{reason}"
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
            for target in classes:
                if target.semester_id != semester_id:
                    continue
                if chosen.get(target.course_id) == target.class_id:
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
