"""教师开课与教学班管理服务。"""
from database.connection import get_connection
from .conflict_service import check_teaching_slots
from .course_service import count_formal_enrolled
from .schedule_service import ScheduleService


class TeachingService:
    """教师创建、修改、删除教学班及查看名单。"""

    def __init__(self, db_path=None):
        self.db_path = db_path
        self.schedule_service = ScheduleService(db_path)

    def _validate_slots(self, slots):
        """检查上课时段格式是否正确。每项为 (weekday, start_period, end_period, classroom)。"""
        if not slots:
            return False, "请至少添加一个上课时段。"
        for item in slots:
            if len(item) < 4:
                return False, "上课时段格式不正确。"
            try:
                day, start_p, end_p = map(int, item[:3])
            except (TypeError, ValueError):
                return False, "星期和节次须为整数。"
            room = str(item[3] or "").strip()
            if not 0 <= day <= 6:
                return False, "星期必须在 0~6（周一至周日）之间。"
            if start_p < 1 or end_p > 12 or start_p > end_p:
                return False, "节次范围无效（需满足 1 <= 开始节次 <= 结束节次 <= 12）。"
            if not room:
                return False, "请填写教室地点。"
        return True, ""

    @staticmethod
    def _save_slots(conn, cid, slots):
        for item in slots:
            day, start_p, end_p, room = int(item[0]), int(item[1]), int(item[2]), str(item[3]).strip()
            t_type = item[4] if len(item) >= 5 else "理论课"
            conn.execute(
                "INSERT INTO schedules (class_id, weekday, start_period, end_period, classroom, teaching_type) VALUES (?, ?, ?, ?, ?, ?)",
                (cid, day, start_p, end_p, room, t_type),
            )

    def create_teaching_class(self, course_id, teacher_id, semester_id, class_number, capacity, slots, class_id=None, class_name=""):
        """新建教学班并保存多个上课时段。返回 (是否成功, 提示信息, class_id)。"""
        number = str(class_number or "").strip()
        if not number:
            return False, "请填写班号。", None
        number = number.zfill(2)
        try:
            cap = int(capacity)
        except (TypeError, ValueError):
            return False, "人数上限必须为正整数。", None
        if cap < 1:
            return False, "人数上限必须大于 0。", None
        ok, msg = self._validate_slots(slots)
        if not ok:
            return False, msg, None

        sem_id = int(semester_id)
        cid = class_id or (course_id + "-S" + str(sem_id) + "-" + number)

        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            course_row = conn.execute("SELECT course_name FROM courses WHERE course_id = ?", (course_id,)).fetchone()
            if not course_row:
                return False, "课程不存在: " + str(course_id), None
            tea_row = conn.execute("SELECT teacher_id FROM teachers WHERE teacher_id = ?", (teacher_id,)).fetchone()
            if not tea_row:
                return False, "教师不存在: " + str(teacher_id), None
            dup = conn.execute(
                "SELECT 1 FROM teaching_classes WHERE class_id = ? OR (course_id = ? AND semester_id = ? AND class_number = ?)",
                (cid, course_id, sem_id, number),
            ).fetchone()
            if dup:
                return False, "该课程在本学期已存在相同班号的教学班。", None

            reason = check_teaching_slots(conn, teacher_id, sem_id, slots)
            if reason:
                return False, reason, None
            final_name = class_name or (course_row["course_name"] + number + "班")
            conn.execute(
                """
                INSERT INTO teaching_classes (class_id, course_id, teacher_id, semester_id, class_number, class_name, capacity)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, course_id, teacher_id, sem_id, number, final_name, cap),
            )
            self._save_slots(conn, cid, slots)
            conn.commit()
            return True, "教学班创建成功。", cid
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def update_teaching_class(self, class_id, class_number, capacity, slots):
        """修改教学班的班号、容量和上课时段。返回 (是否成功, 提示信息)。"""
        number = str(class_number or "").strip()
        if not number:
            return False, "班号不能为空，容量须为正数"
        try:
            cap = int(capacity)
        except (TypeError, ValueError):
            return False, "人数上限必须为正整数。"
        if cap < 1:
            return False, "班号不能为空，容量须为正数"
        number = number.zfill(2)
        ok, msg = self._validate_slots(slots)
        if not ok:
            return False, msg

        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM teaching_classes WHERE class_id = ?", (class_id,)).fetchone()
            if not row:
                return False, "教学班不存在。"

            enrolled = count_formal_enrolled(conn, class_id)
            if cap < enrolled:
                return False, "人数上限不能小于当前正式已选人数（" + str(enrolled) + " 人）。"

            dup = conn.execute(
                """
                SELECT 1 FROM teaching_classes
                WHERE course_id = ? AND semester_id = ? AND class_number = ? AND class_id <> ?
                """,
                (row["course_id"], row["semester_id"], number, class_id),
            ).fetchone()
            if dup:
                return False, "同课程本学期已存在其他相同班号的教学班。"

            reason = check_teaching_slots(conn, row["teacher_id"], row["semester_id"], slots, class_id)
            if reason:
                return False, reason
            course_row = conn.execute(
                "SELECT course_name FROM courses WHERE course_id = ?",
                (row["course_id"],),
            ).fetchone()
            new_class_name = (course_row["course_name"] + number + "班") if course_row else row["class_name"]
            conn.execute(
                "UPDATE teaching_classes SET class_number = ?, class_name = ?, capacity = ? WHERE class_id = ?",
                (number, new_class_name, cap, class_id),
            )
            conn.execute("DELETE FROM schedules WHERE class_id = ?", (class_id,))
            self._save_slots(conn, class_id, slots)
            conn.commit()
            return True, "教学班已更新。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def delete_teaching_class(self, class_id):
        """删除尚无正式选课学生的教学班。返回 (是否成功, 提示信息)。"""
        conn = get_connection(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT 1 FROM teaching_classes WHERE class_id = ?", (class_id,)).fetchone()
            if not row:
                conn.rollback()
                return False, "教学班不存在。"
            enrolled = count_formal_enrolled(conn, class_id)
            if enrolled > 0:
                conn.rollback()
                return False, "已有学生正式选择该教学班，不能删除。"
            conn.execute("DELETE FROM teaching_classes WHERE class_id = ?", (class_id,))
            conn.commit()
            return True, "教学班已删除。"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_teacher_classes(self, teacher_id, semester_id):
        """获取教师某学期的教学班列表。"""
        return self.schedule_service.get_teacher_schedule(teacher_id, semester_id)

    def get_roster(self, class_id, mode="formal"):
        """获取某教学班的学生名单。"""
        return self.schedule_service.get_class_roster(class_id, mode=mode)
