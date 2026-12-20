"""教师类，继承自 User。"""
from .user import User


class Teacher(User):
    """教师实体类。"""

    def __init__(
        self,
        user_id,
        username,
        name,
        teacher_id="",
        department="资源与环境工程学院",
        title="",
        email="",
        password_hash="",
        is_active=True,
    ):
        super().__init__(user_id, username, name, "teacher", department, password_hash, is_active)
        self.teacher_id = teacher_id or username or user_id
        self.title = title
        self.email = email

    def get_unit(self):
        return self.department or "资源与环境工程学院"

    def to_dict(self):
        data = super().to_dict()
        data["teacher_id"] = self.teacher_id
        data["title"] = self.title
        data["email"] = self.email
        return data
