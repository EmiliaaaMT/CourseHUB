"""各窗口共用的标签与初始示例账号。"""
from models.course import COURSE_CATEGORIES as CATEGORIES
from models.teaching_class import WEEKDAYS as DAYS
from models.user import ROLE_LABELS as ROLES
from database.init_db import DEFAULT_SEMESTERS

TERMS = [name for _, name in DEFAULT_SEMESTERS]
ACCOUNTS = {"student": "20240001", "teacher": "T001", "admin": "admin"}
