"""CourseHUB 实体模型包导出。"""
from .admin import Administrator
from .course import (
    CATEGORY_MIN_CREDITS,
    COURSE_CATEGORIES,
    GRADUATION_MIN_CREDITS,
    Course,
    normalize_category,
)
from .student import Student
from .teacher import Teacher
from .teaching_class import WEEKDAYS, Enrollment, ScheduleSlot, TeachingClass
from .user import ROLE_CODES, ROLE_LABELS, User, normalize_role

__all__ = [
    "User",
    "Student",
    "Teacher",
    "Administrator",
    "Course",
    "ScheduleSlot",
    "TeachingClass",
    "Enrollment",
    "ROLE_LABELS",
    "ROLE_CODES",
    "COURSE_CATEGORIES",
    "CATEGORY_MIN_CREDITS",
    "GRADUATION_MIN_CREDITS",
    "WEEKDAYS",
    "normalize_role",
    "normalize_category",
]
