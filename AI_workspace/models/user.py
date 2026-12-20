"""用户基类。"""

# 英文角色 -> 中文角色
ROLE_LABELS = {
    "student": "学生",
    "teacher": "教师",
    "admin": "管理员",
}

# 中文角色 -> 英文角色
ROLE_CODES = {
    "学生": "student",
    "教师": "teacher",
    "管理员": "admin",
}


def normalize_role(role):
    """把中英文角色名统一成 student / teacher / admin。"""
    text = str(role or "").strip()
    lower_text = text.lower()
    if lower_text in ROLE_LABELS:
        return lower_text
    if text in ROLE_CODES:
        return ROLE_CODES[text]
    raise ValueError("不支持的用户角色: " + str(role))


class User:
    """所有用户的父类（学生、教师、管理员都继承它）。"""

    def __init__(self, user_id, username, name, role, department="", password_hash="", is_active=True):
        self.user_id = user_id
        self.username = username
        self.name = name
        self.role = normalize_role(role)
        self.department = department
        self.password_hash = password_hash
        self.is_active = bool(is_active)

    def get_role_label(self):
        """返回中文角色名称。"""
        return ROLE_LABELS[self.role]

    def get_unit(self):
        """返回所属单位或班级，子类可以重写这个方法。"""
        return self.department

    def to_dict(self):
        """转成不含密码的字典，方便前端界面读取。"""
        return {
            "user_id": self.user_id,
            "username": self.username,
            "name": self.name,
            "role": self.role,
            "role_label": self.get_role_label(),
            "unit": self.get_unit(),
            "department": self.department,
            "is_active": self.is_active,
        }
