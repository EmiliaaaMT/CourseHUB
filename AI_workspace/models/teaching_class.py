"""教学班、上课时段和选课记录实体类。"""

WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


class ScheduleSlot:
    """每周的一个上课时段。weekday: 0=周一 .. 6=周日，节次: 1..12。"""

    def __init__(self, weekday, start_period, end_period, classroom, schedule_id=None, class_id="", teaching_type="理论课"):
        self.weekday = int(weekday)
        self.start_period = int(start_period)
        self.end_period = int(end_period)
        self.classroom = classroom
        self.schedule_id = schedule_id
        self.class_id = class_id
        self.teaching_type = teaching_type

        if self.weekday < 0 or self.weekday > 6:
            raise ValueError("星期必须在 0~6 之间")
        if self.start_period < 1 or self.end_period > 12 or self.start_period > self.end_period:
            raise ValueError("节次范围无效，应满足 1 <= 开始节次 <= 结束节次 <= 12")

    def as_tuple(self):
        """返回 (星期索引, 开始节次, 结束节次, 教室)，方便前端直接显示。"""
        return (self.weekday, self.start_period, self.end_period, self.classroom)

    def format_text(self):
        """生成便于阅读的时间文字，例如：周一 1–2 节 教一101。"""
        return WEEKDAYS[self.weekday] + " " + str(self.start_period) + "–" + str(self.end_period) + " 节 " + self.classroom


class TeachingClass:
    """教师开设的教学班实体类。"""

    def __init__(
        self,
        class_id,
        course_id,
        teacher_id,
        semester_id,
        class_number="01",
        class_name="",
        teacher_name="",
        capacity=60,
        enrolled_count=0,
        target_major="地理信息科学",
        target_grade="",
        status="开放",
        schedule_slots=None,
        course=None,
    ):
        self.class_id = class_id
        self.course_id = course_id
        self.teacher_id = teacher_id
        self.semester_id = int(semester_id)
        self.class_number = str(class_number)
        self.class_name = class_name
        self.teacher_name = teacher_name
        self.capacity = int(capacity)
        self.enrolled_count = int(enrolled_count)
        self.target_major = target_major
        self.target_grade = target_grade
        self.status = status
        if schedule_slots is None:
            self.schedule_slots = []
        else:
            self.schedule_slots = list(schedule_slots)
        self.course = course

        # 兼容前端 demo.py 字段名
        self.number = self.class_number
        self.teacher = self.teacher_name or self.teacher_id
        self.term = self.semester_id
        self.enrolled = self.enrolled_count

    def get_slots_tuples(self):
        """返回全部时段的四元组列表。"""
        result = []
        for slot in self.schedule_slots:
            result.append(slot.as_tuple())
        return result


class Enrollment:
    """学生的一条选课记录。mode 只能是 mock（模拟）或 formal（正式）。"""

    def __init__(
        self,
        student_id,
        class_id,
        course_id,
        semester_id,
        mode,
        status="selected",
        enrollment_id=None,
        created_at="",
        updated_at="",
    ):
        self.student_id = student_id
        self.class_id = class_id
        self.course_id = course_id
        self.semester_id = int(semester_id)
        self.mode = mode
        self.status = status
        self.enrollment_id = enrollment_id
        self.created_at = created_at
        self.updated_at = updated_at

    def get_mode_label(self):
        if self.mode == "mock":
            return "模拟选课"
        return "正式选课"
