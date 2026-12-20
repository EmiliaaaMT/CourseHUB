"""管理员类，继承自 User。"""
from .user import User


class Administrator(User):
    """管理员实体类。"""

    def __init__(
        self,
        user_id,
        username,
        name,
        admin_id="",
        department="教务处",
        position="教务管理员",
        password_hash="",
        is_active=True,
    ):
        super().__init__(user_id, username, name, "admin", department, password_hash, is_active)
        self.admin_id = admin_id or username or user_id
        self.position = position

    def get_unit(self):
        return self.department or "教务处"

    def to_dict(self):
        data = super().to_dict()
        data["admin_id"] = self.admin_id
        data["position"] = self.position
        return data
