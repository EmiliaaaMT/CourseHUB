"""database 包快捷导出。"""
from .connection import DEFAULT_DB_PATH, get_connection
from .init_db import DEFAULT_PLAN_ID, init_database
from .import_data import (
    import_all_from_dir,
    import_courses,
    import_training_plan,
    import_students,
    import_teachers,
    import_teaching_plan,
)
