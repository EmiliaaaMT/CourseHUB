"""数据库初始化、Excel 导入和多实例共享数据库测试。"""
from pathlib import Path
import tempfile
import unittest

from openpyxl import Workbook

from database.connection import get_connection
from database.import_data import import_all_from_dir
from database.init_db import init_database
from services.course_service import CourseService
from services.login_service import LoginService
from services.selection_service import SelectionService


def save_xlsx(path, rows):
    """创建用于测试的简单 Excel 文件。"""
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    book.save(path)


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "test_coursehub.db"
        self.data_dir = self.root / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_sample_excels(self):
        save_xlsx(
            self.data_dir / "courses.xlsx",
            [
                ["课程编号", "课程名称", "课程类别", "学分", "建议学期", "先修课程"],
                ["C001", "C程序设计基础A", "学科基础", 3.5, 1, "无"],
                ["C002", "GIS程序设计语言", "专业必修", 3.5, 3, "C程序设计基础A"],
                ["C003", "遥感原理与应用B", "专业必修", 3.0, 4, "遥感原理与应用B"],  # 故意测试自环忽略
            ],
        )
        save_xlsx(
            self.data_dir / "training_plan.xlsx",
            [
                ["培养方案编号", "课程编号", "建议学期", "最低学期", "是否必修", "先修课程"],
                ["GIS_2024", "C001", 1, 1, "是", ""],
                ["GIS_2024", "C002", 3, 2, "是", "C001"],
            ],
        )
        save_xlsx(
            self.data_dir / "students.xlsx",
            [
                ["学号", "姓名", "专业", "班级", "年级", "密码", "小组成员"],
                ["20240001", "余盛超", "地理信息科学", "地信2401", "2024", "demo", "是"],
                ["20240002", "邹浩亮", "地理信息科学", "地信2401", "2024", "demo", "是"],
            ],
        )
        save_xlsx(
            self.data_dir / "teachers.xlsx",
            [
                ["教师工号", "姓名", "学院", "职称", "密码"],
                ["T001", "张明远", "资源与环境工程学院", "教授", "demo"],
            ],
        )
        save_xlsx(
            self.data_dir / "teaching_plan.xlsx",
            [
                ["课程编号", "教师工号", "开课学期", "班号", "人数上限", "星期", "开始节次", "结束节次", "教室"],
                ["C002", "T001", 3, "01", 60, "周一", 1, 2, "教一201"],
                ["C002", "T001", 3, "01", 60, "周四", 3, 4, "教一201"],  # 同班第二个时段
                ["C001", "T001", 1, "01", 50, "周二", 1, 2, "教二103"],
            ],
        )

    def test_init_database_is_idempotent(self):
        init_database(self.db_path)
        conn = get_connection(self.db_path)
        try:
            conn.execute("UPDATE semesters SET is_open = 1 WHERE semester_id = 3")
            conn.commit()
        finally:
            conn.close()

        # 第二次初始化不能清空或覆盖已修改的数据
        init_database(self.db_path)
        conn = get_connection(self.db_path)
        try:
            sem_count = conn.execute("SELECT COUNT(*) FROM semesters").fetchone()[0]
            sem3_open = conn.execute("SELECT is_open FROM semesters WHERE semester_id = 3").fetchone()[0]
            self.assertEqual(sem_count, 8)
            self.assertEqual(sem3_open, 1)
        finally:
            conn.close()

    def test_import_empty_placeholder_files_safely(self):
        for filename in ("courses.xlsx", "training_plan.xlsx", "students.xlsx", "teachers.xlsx", "teaching_plan.xlsx"):
            (self.data_dir / filename).write_bytes(b"")
        reports = import_all_from_dir(self.data_dir, self.db_path)
        for name in reports:
            self.assertEqual(reports[name]["inserted"], 0)
            self.assertEqual(len(reports[name]["errors"]), 0)
            self.assertGreater(len(reports[name]["warnings"]), 0)

    def test_excel_import_and_repeat_idempotency(self):
        self._create_sample_excels()
        first = import_all_from_dir(self.data_dir, self.db_path)
        self.assertEqual(first["courses"]["inserted"], 3)
        self.assertEqual(first["students"]["inserted"], 2)
        self.assertEqual(first["teachers"]["inserted"], 1)
        self.assertEqual(first["teaching_plan"]["inserted"], 2)

        course_service = CourseService(self.db_path)
        gis_classes = course_service.get_courses(semester_id=3)
        self.assertEqual(len(gis_classes), 1)
        self.assertEqual(len(gis_classes[0].schedule_slots), 2)
        self.assertEqual(gis_classes[0].course.prerequisites, ["C程序设计基础A"])

        # 验证自环先修已被过滤掉
        rs_course = course_service.get_course_by_id("C003")
        self.assertEqual(rs_course.prerequisites, [])

        # 先选一门模拟课，再重复导入，确认不会重复建表也不会丢选课记录
        selection = SelectionService(self.db_path)
        ok, _ = selection.select_course("20240001", gis_classes[0].class_id, mode="mock")
        self.assertTrue(ok)

        second = import_all_from_dir(self.data_dir, self.db_path)
        self.assertEqual(second["courses"]["inserted"], 0)
        self.assertEqual(second["courses"]["updated"], 3)
        self.assertEqual(second["teaching_plan"]["inserted"], 0)
        self.assertEqual(second["teaching_plan"]["updated"], 2)

        gis_classes_after = course_service.get_courses(semester_id=3)
        self.assertEqual(len(gis_classes_after[0].schedule_slots), 2)
        picked = selection.get_enrollments("20240001", semester_id=3, mode="mock")
        self.assertEqual(len(picked), 1)

    def test_multi_instance_shared_database(self):
        self._create_sample_excels()
        import_all_from_dir(self.data_dir, self.db_path)

        # 模拟两个独立的程序实例各自打开同一个数据库文件
        instance_a = SelectionService(self.db_path)
        instance_b = SelectionService(self.db_path)
        login_b = LoginService(self.db_path)

        res = login_b.login("20240002", "demo")
        self.assertTrue(res["success"])

        ok, _ = instance_a.select_course("20240001", "C002-S3-01", mode="mock")
        self.assertTrue(ok)
        ok, _ = instance_b.select_course("20240002", "C002-S3-01", mode="mock")
        self.assertTrue(ok)

        # 实例 A 应立刻看到实例 B 的写入
        self.assertEqual(len(instance_a.get_enrollments("20240002", semester_id=3, mode="mock")), 1)
        self.assertEqual(len(instance_b.get_enrollments("20240001", semester_id=3, mode="mock")), 1)


if __name__ == "__main__":
    unittest.main()
