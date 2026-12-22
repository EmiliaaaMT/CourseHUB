"""登录、增删改查、选退课、持久化、自动转正和重复登录测试。"""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

from database.init_db import init_database
from contextlib import closing
from database.connection import get_connection
from windows.session import Session
from services.admin_service import AdminService, SemesterService
from services.course_service import CourseService
from services.login_service import LoginService
from services.schedule_service import ScheduleService
from services.selection_service import SelectionService
from services.teaching_service import TeachingService


class TestBackendServices(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "coursehub_test.db"
        init_database(self.db_path)

        self.admin = AdminService(self.db_path)
        self.login = LoginService(self.db_path)
        self.courses = CourseService(self.db_path)
        self.teaching = TeachingService(self.db_path)
        self.selection = SelectionService(self.db_path)
        self.schedule = ScheduleService(self.db_path)

        # 准备基础测试数据
        self.admin.create_user("T001", "张明远", "teacher", "demo", unit_detail="资源与环境工程学院")
        self.admin.create_user("20240001", "余盛超", "student", "demo", unit_detail="地信2401", grade="2024", is_team_member=True)
        self.admin.create_user("20240002", "王梦硕", "student", "demo", unit_detail="地信2401", grade="2024", is_team_member=True)
        self.admin.create_user("20240003", "邹浩亮", "student", "demo", unit_detail="地信2401", grade="2024", is_team_member=True)

        self.admin.create_course("C001", "C程序设计基础A", "学科基础", 3.5, 1)
        self.admin.create_course("C002", "GIS程序设计语言", "专业必修", 3.5, 3, prerequisite_ids=["C001"])
        self.admin.create_course("C003", "空间分析A", "专业必修", 3.0, 4)

        for sid in ("20240001","20240002","20240003"):
            self.admin.set_progress(sid,3,["C001"])

        self.teaching.create_teaching_class("C002","T001",5,"01",40,[(0,1,2,"A")])
        # 创建两个教学班（其中 C002-01 容量仅 1 人，用于测试自动转正忽略容量）
        ok, _, self.cls_s3_01 = self.teaching.create_teaching_class(
            "C002", "T001", 3, "01", 1, [(0, 1, 2, "教一201"), (3, 3, 4, "教一201")]
        )
        self.assertTrue(ok)
        ok, _, self.cls_s3_02 = self.teaching.create_teaching_class(
            "C002", "T001", 3, "02", 40, [(2, 5, 6, "教二305")]
        )
        self.assertTrue(ok)
        ok, _, self.cls_s4_01 = self.teaching.create_teaching_class(
            "C003", "T001", 4, "01", 40, [(1, 1, 2, "教一105")]
        )
        self.assertTrue(ok)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_login_roles_password_and_team_members(self):
        res_stu = self.login.login("20240001", "demo")
        self.assertTrue(res_stu["success"])
        self.assertEqual(res_stu["role"], "student")

        res_tea = self.login.login("T001", "demo")
        self.assertTrue(res_tea["success"])
        self.assertEqual(res_tea["role"], "teacher")

        res_adm = self.login.login("admin", "123456")
        self.assertTrue(res_adm["success"])
        self.assertEqual(res_adm["role"], "admin")

        res_bad = self.login.login("20240001", "wrong")
        self.assertFalse(res_bad["success"])

        # 修改密码后旧密码失效、新密码有效
        ok, _ = self.login.change_password("20240001", "demo", "newpass123")
        self.assertTrue(ok)
        self.assertFalse(self.login.login("20240001", "demo")["success"])
        self.assertTrue(self.login.login("20240001", "newpass123")["success"])

        # 查询小组成员
        team = self.login.get_team_members()
        self.assertEqual(len(team), 3)

    def test_mock_selection_persistence_and_duplicate_block(self):
        ok, _ = self.selection.select_course("20240001", self.cls_s3_01, mode="mock")
        self.assertTrue(ok)

        # 重复选同一班失败
        ok, _ = self.selection.select_course("20240001", self.cls_s3_01, mode="mock")
        self.assertFalse(ok)

        # 同课程不同班也失败
        ok, _ = self.selection.select_course("20240001", self.cls_s3_02, mode="mock")
        self.assertFalse(ok)

        # 模拟重启程序：重新实例化服务读取同一个数据库文件
        restarted_service = SelectionService(self.db_path)
        saved = restarted_service.get_enrollments("20240001", semester_id=3, mode="mock")
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].class_id, self.cls_s3_01)

    def test_formal_window_capacity_and_roster_sync(self):
        # 未开放正式选课时禁止选课
        ok, msg = self.selection.select_course("20240001", self.cls_s3_01, mode="formal")
        self.assertFalse(ok)
        self.assertIn("未开放", msg)

        now = datetime.now().replace(second=0, microsecond=0)
        start_str = (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
        end_str = (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
        self.admin.open_semester(3, start_str, end_str)

        # 学生1正式选入容量为1的教学班 -> 成功
        ok, _ = self.selection.select_course("20240001", self.cls_s3_01, mode="formal", now=now)
        self.assertTrue(ok)

        # 教师名单应同步看到学生1
        roster = self.schedule.get_class_roster(self.cls_s3_01, mode="formal")
        self.assertEqual(len(roster), 1)
        self.assertEqual(roster[0][0], "20240001")

        # 已有正式学生时，不能把容量改小为0，也不能删除教学班
        ok, _ = self.teaching.delete_teaching_class(self.cls_s3_01)
        self.assertFalse(ok)

        # 学生2手动正式选入该满员班 -> 应被拒绝
        ok, msg = self.selection.select_course("20240002", self.cls_s3_01, mode="formal", now=now)
        self.assertFalse(ok)
        self.assertIn("已满", msg)

        # 学生1退课后，教师名单应清空
        ok, _ = self.selection.drop_course("20240001", self.cls_s3_01, mode="formal", now=now)
        self.assertTrue(ok)
        self.assertEqual(len(self.schedule.get_class_roster(self.cls_s3_01, mode="formal")), 0)

    def test_auto_promotion_ignores_capacity_only_open_term_and_no_duplicates(self):
        now = datetime.now().replace(second=0, microsecond=0)
        start_str = (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
        end_str = (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")

        # 学生2提前在第3学期（将开放）和第4学期（不会开放）做模拟选课
        self.selection.select_course("20240002", self.cls_s3_01, mode="mock")
        self.selection.select_course("20240002", self.cls_s4_01, mode="mock")

        # 管理员开放第3学期，学生1先手动占满容量为1的 C002-01 班
        self.admin.open_semester(3, start_str, end_str)
        ok, _ = self.selection.select_course("20240001", self.cls_s3_01, mode="formal", now=now)
        self.assertTrue(ok)

        # 学生2第一次登录：第3学期满员班应自动转正成功（忽略容量），第4学期不得转正
        res1 = self.login.login("20240002", "demo", now=now)
        self.assertTrue(res1["success"])
        self.assertEqual(res1["promotion"]["promoted"], [self.cls_s3_01])

        formal_s3 = self.selection.get_enrollments("20240002", semester_id=3, mode="formal")
        formal_s4 = self.selection.get_enrollments("20240002", semester_id=4, mode="formal")
        self.assertEqual(len(formal_s3), 1)
        self.assertEqual(len(formal_s4), 0)

        # 学生2第二次重复登录：不得产生重复的正式选课记录
        res2 = self.login.login("20240002", "demo", now=now)
        self.assertTrue(res2["success"])
        self.assertEqual(len(res2["promotion"]["promoted"]), 0)
        self.assertEqual(len(self.selection.get_enrollments("20240002", semester_id=3, mode="formal")), 1)

        # 教师课表和展开条目正常
        teacher_classes = self.schedule.get_teacher_schedule("T001", 3)
        self.assertEqual(len(teacher_classes), 2)
        entries = self.schedule.build_timetable_entries(formal_s3)
        self.assertEqual(len(entries), 2)

    def test_external_rule_hooks_plug_in(self):
        # 模拟接入余的冲突检测和先修检测函数
        def fake_conflict(selected_classes, new_class):
            return True, "模拟时间冲突拦截"

        hooked = SelectionService(self.db_path, conflict_checker=fake_conflict)
        ok, msg = hooked.select_course("20240003", self.cls_s3_02, mode="mock")
        self.assertFalse(ok)
        self.assertEqual(msg, "模拟时间冲突拦截")


class SemesterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"demo.db"
        self.session = Session(self.path)
        self.admin = self.session.admin
        self.selector = self.session.selector
        self.assertEqual([u.username for u in self.admin.list_users()], ["admin"])
        self.assertEqual(self.session.authenticate("admin", "123456"), "admin")
        self.service = self.session.semesters
        self.admin.create_user("T", "教师", "teacher")
        for sid in ("a", "b"):
            self.assertTrue(self.session.register("同学"+sid, sid, "secret")[0])

    def offer(self, code, term, day, credits=None, cap=10):
        if credits:
            self.admin.create_course(code, code, "通识选修", credits, term)
        ok, msg, cid = self.session.teaching.create_teaching_class(
            code, "T", term, "01", cap, [(day,1,2,"101")])
        self.assertTrue(ok, msg)
        return cid

    def open(self, term):
        self.admin.open_semester(term, "2020-01-01 00:00", "2099-01-01 00:00")

    def test_register_and_authorization(self):
        s = Session(self.path)
        self.assertFalse(s.register("学生","admin","secret")[0])
        self.assertFalse(s.register("学生","other","  ")[0])
        self.assertEqual(s.authenticate("a","secret"),"student")
        self.assertIsNone(s.semesters)
        self.assertEqual(s.authenticate("T","123456"),"teacher")
        self.assertEqual(s.authenticate("admin","123456"),"admin")
        with self.assertRaises(PermissionError):
            SemesterService(self.path, "T").advance(1)
        with self.assertRaises(PermissionError):
            SemesterService(self.path, "a").reset()

    def test_settle_retry_reset(self):
        self.open(1)
        base = self.offer("base",1,0,14)
        extra = self.offer("extra",1,1,1,1)
        self.offer("heavy",1,2,22)
        for sid in ("a","b"):
            self.assertTrue(self.selector.select_course(sid,base,"formal")[0])
        self.assertTrue(self.selector.select_course("a",extra,"formal")[0])
        self.assertTrue(self.selector.select_course("b",extra,"mock")[0])
        report = self.service.advance(1)
        self.assertEqual([r["settled"] for r in report],[True,False])
        self.assertEqual(self.selector.graduation("a")["total"],15)
        self.assertEqual(self.selector.graduation("b")["total"],0)
        self.assertTrue(self.selector.confirmed("a",1))
        self.assertFalse(self.selector.is_semester_open(1))
        self.assertEqual(self.admin.get_progress("a")[0],2)
        self.assertEqual(self.admin.get_progress("b")[0],1)
        self.open(2)
        with self.assertRaisesRegex(ValueError, "已满"):
            self.service.add_class("b",1,extra)
        with self.assertRaisesRegex(ValueError, "上限"):
            self.service.add_class("b",1,"heavy-S1-01")
        other = self.offer("other",1,3,1)
        self.assertFalse(self.selector.select_course("b",other,"formal")[0])
        self.service.add_class("b",1,other)
        self.assertTrue(self.service.settle("b",1)["settled"])
        self.assertTrue(self.selector.is_semester_open(2))
        self.assertEqual(self.service.advance(1), [])
        self.assertTrue(self.selector.is_semester_open(2))
        self.assertEqual(self.selector.graduation("b")["total"],15)
        self.assertEqual(self.admin.get_progress("a")[0],2)
        self.service.reset()
        self.assertFalse(self.selector.is_semester_open(2))
        self.assertEqual(self.admin.get_progress("b"),(1,set()))
        self.assertFalse(self.selector.confirmed("a",1))
        self.assertEqual(self.selector.get_enrollments("a",1,"formal"),[])
        self.assertEqual(self.selector.get_enrollments("b",1,"mock"),[])
        self.assertEqual(len(self.session.catalog.get_courses()),4)
        self.assertEqual(self.session.authenticate("b","secret"),"student")

    def test_eighth_and_legacy(self):
        self.admin.set_progress("a",7,[])
        self.admin.set_progress("b",3,["10121121088"])
        with closing(get_connection(self.path)) as db, db:
            db.execute("DELETE FROM demo_students WHERE student_id='b'")
        self.assertTrue(self.service.advance(7)[0]["settled"])
        self.open(8)
        k = self.offer("last",8,0,1)
        self.assertTrue(self.selector.select_course("a",k,"formal")[0])
        self.assertTrue(self.service.advance(8)[0]["settled"])
        self.assertEqual(self.service.advance(8),[])
        self.assertEqual(self.admin.get_progress("a"),(8,{"last"}))
        self.assertEqual(self.selector.graduation("a",8)["total"],0)
        self.assertEqual(self.selector.graduation("a")["total"],1)
        self.service.reset()
        self.assertEqual(self.admin.get_progress("b"),(3,{"10121121088"}))

    def test_retake_when_next_offered(self):
        code="10104111008"
        self.admin.set_progress("a",3,["10121121088"])
        for term in (3,4,5):
            self.offer(code, term, 0)
        self.selector.enter_semester("a",4)
        self.assertEqual(self.selector.get_enrollments("a",4),[])
        self.selector.enter_semester("a",5)
        self.assertEqual([c.course_id for c in self.selector.get_enrollments("a",5)],[code])


if __name__ == "__main__":
    unittest.main()
