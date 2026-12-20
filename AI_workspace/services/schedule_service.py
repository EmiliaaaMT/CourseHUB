"""课表与教学班学生名单查询服务。"""
from database.connection import get_connection
from models.teaching_class import WEEKDAYS
from .course_service import CourseService
from .selection_service import SelectionService, normalize_mode


class ScheduleService:
    """提供学生课表、教师课表及教学班名单查询。"""

    def __init__(self, db_path=None):
        self.db_path = db_path
        self.selection_service = SelectionService(db_path)
        self.course_service = CourseService(db_path)

    def get_student_schedule(self, student_id, semester_id, mode="formal"):
        """返回学生在某学期的已选教学班列表（可用于前端渲染周课表）。"""
        norm_mode = normalize_mode(mode)
        return self.selection_service.get_enrollments(student_id, semester_id=semester_id, mode=norm_mode)

    def get_teacher_schedule(self, teacher_id, semester_id):
        """返回某位教师在指定学期的全部授课教学班。"""
        all_classes = self.course_service.get_courses(semester_id=semester_id)
        result = []
        for tc in all_classes:
            if tc.teacher_id == teacher_id:
                result.append(tc)
        return result

    def get_class_roster(self, class_id, mode="formal"):
        """查询某个教学班的选课学生名单。

        返回列表，每项为 (学号, 姓名, 专业班级) 元组，与前端表格一致。
        """
        norm_mode = normalize_mode(mode)
        conn = get_connection(self.db_path)
        try:
            rows = conn.execute(
                """
                SELECT s.student_id, u.name, s.major, s.class_name
                FROM enrollments e
                JOIN students s ON s.student_id = e.student_id
                JOIN users u ON u.user_id = s.user_id
                WHERE e.class_id = ? AND e.mode = ? AND e.status = 'selected'
                ORDER BY s.student_id
                """,
                (class_id, norm_mode),
            ).fetchall()
            roster = []
            for row in rows:
                major = row["major"]
                cls_name = row["class_name"]
                if major and cls_name and major not in cls_name:
                    unit = major + " " + cls_name
                else:
                    unit = cls_name or major
                roster.append((row["student_id"], row["name"], unit))
            return roster
        finally:
            conn.close()

    def build_timetable_entries(self, teaching_classes):
        """把教学班列表展开成按星期/节次排序的课表条目字典列表。"""
        entries = []
        for tc in teaching_classes:
            for slot in tc.schedule_slots:
                entries.append({
                    "class_id": tc.class_id,
                    "course_id": tc.course_id,
                    "course_name": tc.course.course_name if tc.course else tc.course_id,
                    "class_number": tc.class_number,
                    "teacher_name": tc.teacher_name or tc.teacher_id,
                    "weekday": slot.weekday,
                    "weekday_label": WEEKDAYS[slot.weekday],
                    "start_period": slot.start_period,
                    "end_period": slot.end_period,
                    "classroom": slot.classroom,
                })
        entries.sort(key=lambda item: (item["weekday"], item["start_period"], item["end_period"]))
        return entries


def get_student_schedule(student_id, semester_id, mode="formal", db_path=None):
    """便捷函数，与 AGENTS.md 7.3 接口示例保持一致。"""
    service = ScheduleService(db_path)
    return service.get_student_schedule(student_id, semester_id, mode=mode)
