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

    def test_final_term_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = init_database(Path(tmp) / "test.db")
            admin = AdminService(path)
            admin.create_user("s", "学生", "student")
            admin.create_course("PC", "个性", "个性课程", 6)
            with closing(get_connection(path)) as db, db:
                db.execute("INSERT INTO academic_records(student_id, course_id, semester_id) VALUES ('s','PC',8)")
            service = SelectionService(path)
            self.assertEqual(service.graduation("s", 8)["total"], 0)
            self.assertEqual(service.graduation("s")["total"], 6)

    def test_senior_minimum_and_upgrade(self):
        from services.credit_service import term_limits

        with tempfile.TemporaryDirectory() as tmp:
            path = init_database(Path(tmp) / "test.db")
            expected = [(15, 35)] * 6 + [(0, 35)] * 2
            with closing(get_connection(path)) as db, db:
                self.assertEqual([term_limits(db, i) for i in range(1, 9)], expected)
                db.execute("UPDATE semesters SET min_credits=15 WHERE semester_id IN (7,8)")
            init_database(path)
            init_database(path)
            with closing(get_connection(path)) as db:
                limits = db.execute("SELECT min_credits,max_credits FROM semesters ORDER BY semester_id")
                self.assertEqual([tuple(row) for row in limits], expected)

    def test_term_six_to_eight_confirmation(self):
        from services.teaching_service import TeachingService

        with tempfile.TemporaryDirectory() as tmp:
            path = init_database(Path(tmp) / "test.db")
            admin = AdminService(path)
            admin.create_user("s", "学生", "student")
            admin.create_user("t", "教师", "teacher")
            admin.create_course("a", "选修一", "通识选修", 1)
            admin.create_course("b", "选修二", "通识选修", 35)
            service = SelectionService(path)
            teach = TeachingService(path)
            for term in (6, 7, 8):
                admin.set_progress("s", term, [])
                admin.open_semester(term, "2020-01-01 00:00", "2099-01-01 00:00")
                self.assertEqual(service.confirm_semester("s", term)[0], term >= 7)
                for day, code in enumerate(("a", "b")):
                    ok, msg, key = teach.create_teaching_class(code, "t", term, "01", 30, [(day,1,2,"A")])
                    self.assertTrue(ok, msg)
                    selected, reason = service.select_course("s", key, "formal")
                    self.assertEqual(selected, code == "a", reason)
                    if code == "b":
                        self.assertIn("上限", reason)
                valid, message = service.check_minimum("s", term)
                self.assertEqual(valid, term >= 7)
                if term >= 7:
                    self.assertIn("不设最低", message)
                self.assertEqual(service.confirm_semester("s", term)[0], term >= 7)
