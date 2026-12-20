"""学分计算、已修记录和毕业门槛。"""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from database.connection import get_connection
from database.init_db import init_database
from models.course import Course
from services.admin_service import AdminService
from services.credit_service import calculate_credits, check_credits
from services.selection_service import SelectionService


class CreditTests(unittest.TestCase):
    def test_course_id_and_fractions(self):
        one = Course("a", "形势与政策", "通识必修", 0.25)
        two = Course("b", "形势与政策", "通识必修", 0.25)
        self.assertEqual(calculate_credits([one, two, one]), 0.5)
        other = Course("c", "测试", "专业选修", 34.75)
        self.assertTrue(check_credits([one], other)[0])
        self.assertFalse(check_credits([one, two], other)[0])

    def test_graduation_requires_categories_and_all_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = init_database(Path(tmp) / "test.db")
            admin = AdminService(path)
            admin.create_user("s", "学生", "student")
            for code, category, credits in [("GE", "通识选修", 9), ("PC", "个性课程", 6),
                                             ("ES", "专业选修", 23.5), ("extra", "专业选修", 15)]:
                admin.create_course(code, code, category, credits)
            with closing(get_connection(path)) as db:
                required = {r[0] for r in db.execute("SELECT course_id FROM plan_courses WHERE is_required=1")}
            service = SelectionService(path)
            completed = required | {"GE", "PC", "ES"}
            admin.set_progress("s", 8, completed)
            self.assertTrue(service.graduation("s")["eligible"])
            self.assertEqual(service.graduation("s")["total"], 143)
            with closing(get_connection(path)) as db, db:
                db.execute("INSERT INTO academic_records(student_id, course_id, semester_id) VALUES ('s','GE',2)")
            self.assertEqual(service.graduation("s")["total"], 143)
            admin.set_progress("s", 8, (completed - {"PC"}) | {"extra"})
            report = service.graduation("s")
            self.assertGreater(report["total"], 143)
            self.assertEqual(report["remaining"]["个性课程"], 6)
            self.assertFalse(report["eligible"])
            admin.set_progress("s", 8, completed - {"10201121074"})
            report = service.graduation("s")
            self.assertEqual(report["missing"], ["10201121074"])
            self.assertFalse(report["eligible"])
