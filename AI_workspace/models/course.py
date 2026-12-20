"""课程类和培养方案学分常量。"""

# 六大课程类别（与前端和 AGENTS.md 6.1 保持一致）
COURSE_CATEGORIES = (
    "通识必修",
    "通识选修",
    "学科基础",
    "专业必修",
    "专业选修",
    "个性课程",
)

# 各类课程最低学分要求，合计 143 学分
CATEGORY_MIN_CREDITS = {
    "通识必修": 38.0,
    "通识选修": 9.0,
    "学科基础": 22.5,
    "专业必修": 44.0,
    "专业选修": 23.5,
    "个性课程": 6.0,
}

GRADUATION_MIN_CREDITS = 143.0

# 兼容带"课程"二字的写法
CATEGORY_ALIASES = {
    "通识必修课程": "通识必修",
    "通识选修课程": "通识选修",
    "学科基础课程": "学科基础",
    "专业必修课程": "专业必修",
    "专业选修课程": "专业选修",
    "个性化课程": "个性课程",
}


def normalize_category(category):
    """把课程类别统一成标准的六个名字。"""
    text = str(category or "").strip()
    if text in COURSE_CATEGORIES:
        return text
    if text in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[text]
    if text:
        return text
    return "专业选修"


class Course:
    """课程实体类。"""

    def __init__(
        self,
        course_id,
        course_name,
        category,
        credits,
        recommended_semester=1,
        english_name="",
        department="资源与环境工程学院",
        total_hours=0.0,
        theory_hours=0.0,
        experiment_hours=0.0,
        computer_hours=0.0,
        practice_hours=0.0,
        min_semester=1,
        assessment_type="考试",
        description="",
        prerequisites=None,
    ):
        self.course_id = course_id
        self.course_name = course_name
        self.category = normalize_category(category)
        self.credits = float(credits)
        self.recommended_semester = int(recommended_semester)
        self.english_name = english_name
        self.department = department
        self.total_hours = float(total_hours)
        self.theory_hours = float(theory_hours)
        self.experiment_hours = float(experiment_hours)
        self.computer_hours = float(computer_hours)
        self.practice_hours = float(practice_hours)
        self.min_semester = int(min_semester or 1)
        self.assessment_type = assessment_type
        self.description = description
        # 如果没传先修课列表，就设为空列表
        if prerequisites is None:
            self.prerequisites = []
        else:
            self.prerequisites = list(prerequisites)

        # 下面几个同名属性用于兼容前端 demo.py 的字段名
        self.code = self.course_id
        self.name = self.course_name
        self.term = self.recommended_semester

    def get_prerequisite_text(self):
        """把先修课程列表拼成一行中文文字。"""
        return "、".join(self.prerequisites)

    def to_dict(self):
        return {
            "course_id": self.course_id,
            "course_name": self.course_name,
            "category": self.category,
            "credits": self.credits,
            "recommended_semester": self.recommended_semester,
            "min_semester": self.min_semester,
            "department": self.department,
            "total_hours": self.total_hours,
            "theory_hours": self.theory_hours,
            "experiment_hours": self.experiment_hours,
            "assessment_type": self.assessment_type,
            "description": self.description,
            "prerequisites": list(self.prerequisites),
        }
