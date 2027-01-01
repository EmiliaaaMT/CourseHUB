"""学生、教师和教室冲突回归。"""
import tempfile
import unittest
from pathlib import Path

from database.init_db import init_database
from models.teaching_class import ScheduleSlot, TeachingClass
from services.admin_service import AdminService
from services.conflict_service import check_conflict
from services.course_service import CourseService
from services.selection_service import SelectionService
from services.teaching_service import TeachingService


class ConflictTests(unittest.TestCase):
    def test_all_slots_and_inclusive_boundaries(self):
        first = TeachingClass("a", "A", "t", 1, schedule_slots=[
            ScheduleSlot(0, 1, 2, "甲"), ScheduleSlot(4, 5, 8, "乙")])
        for term, day, start, end, expected in [
                (1, 4, 8, 9, True), (1, 4, 6, 7, True), (1, 4, 9, 10, False),
                (1, 0, 3, 4, False), (2, 0, 1, 2, False), (1, 6, 5, 8, False)]:
            with self.subTest(term=term, day=day, start=start):
                second = TeachingClass("b", "B", "u", term, schedule_slots=[
                    ScheduleSlot(day, start, end, "丙")])
                self.assertEqual(check_conflict([first], second)[0], expected)

    def test_teacher_room_and_student_rescheduling(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = init_database(Path(tmp) / "test.db")
            admin = AdminService(path)
            admin.create_user("s", "学生", "student")
            for teacher in ("t1", "t2"):
                admin.create_user(teacher, teacher, "teacher")
            for code in ("A", "B"):
                admin.create_course(code, code, "通识选修", 2)
            teaching = TeachingService(path)
            add = teaching.create_teaching_class
            first = [(1, 3, 5, "101")]
            second = [(1, 5, 6, "102")]
            a = add("A", "t1", 3, "01", 20, first)[2]
            self.assertIn("重叠", add("B", "t2", 3, "01", 20, first + second)[1])
            self.assertIn("教室", add("B", "t2", 3, "01", 20, first)[1])
            self.assertIn("教师", add("B", "t1", 3, "01", 20, second)[1])
            b = add("B", "t2", 3, "01", 20, second)[2]
            selection = SelectionService(path)
            self.assertTrue(selection.select_course("s", a)[0])
            target = CourseService(path).get_teaching_class_by_id(b)
            self.assertEqual(selection.get_class_availability("s", target), "时间冲突")
            self.assertIn("时间冲突", selection.select_course("s", b)[1])
            edit = teaching.update_teaching_class
            self.assertTrue(edit(b, "01", 20, [(1, 6, 7, "102")])[0])
            self.assertTrue(selection.select_course("s", b)[0])
            self.assertIn("学生", edit(b, "01", 20, second)[1])
            self.assertEqual(CourseService(path).get_teaching_class_by_id(b).get_slots_tuples(),
                             [(1, 6, 7, "102")])
