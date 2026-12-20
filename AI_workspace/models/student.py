"""学生类，继承自 User。"""
from .user import User


class Student(User):
    """学生实体类。"""

    def __init__(
        self,
        user_id,
        username,
        name,
        student_id="",
        major="地理信息科学",
        class_name="",
        grade="",
        department="资源与环境工程学院",
        plan_id="GIS_2024",
        is_team_member=False,
        password_hash="",
        is_active=True,
    ):
        super().__init__(user_id, username, name, "student", department, password_hash, is_active)
        self.student_id = student_id or username or user_id
        self.major = major
        self.class_name = class_name
        self.grade = grade
        self.plan_id = plan_id
        self.is_team_member = bool(is_team_member)

    def get_unit(self):
        """返回'专业 班级'形式，方便界面显示。"""
        if self.major and self.class_name:
            if self.major in self.class_name:
                return self.class_name
            return self.major + " " + self.class_name
        return self.class_name or self.major or self.department

    def to_dict(self):
        data = super().to_dict()
        data["student_id"] = self.student_id
        data["major"] = self.major
        data["class_name"] = self.class_name
        data["grade"] = self.grade
        data["plan_id"] = self.plan_id
        data["is_team_member"] = self.is_team_member
        return data
