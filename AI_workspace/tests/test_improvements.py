# -*- coding: utf-8 -*-
"""针对问题与优化清单（#1-#45）的回归测试。"""
from datetime import datetime, timedelta
import hashlib
from pathlib import Path
import tempfile
import unittest

from database.connection import get_connection
from database.import_data import import_workbook, read_workbook
from database.init_db import init_database
from services.admin_service import AdminService, SemesterService
from services.course_service import CourseService
from services.credit_service import term_limits
from services.login_service import LoginService, verify_password
from services.prerequisite_service import related
from services.selection_service import SelectionService
from windows.session import Session


class ImprovementsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "improvements.db"
        init_database(self.db_path)
        self.session = Session(self.db_path)
        self.admin = AdminService(self.db_path)
        self.selector = SelectionService(self.db_path)
        self.login = LoginService(self.db_path)

    def test_settled_state_consistent_in_mock_and_formal(self):
        """#1: 结算后已通过课程在 mock 与 formal 模式下均显示为 已修完。"""
        admin_id = self.login.login("admin", "123456")["user"].user_id
        xlsx = Path(__file__).resolve().parent.parent / "data" / "CourseHUB_八学期教学班.xlsx"
        tables = read_workbook(xlsx.read_bytes())
        report = import_workbook(self.db_path, admin_id, tables, preview=False)
        self.assertFalse(report["errors"])

        self.assertTrue(self.session.register("测试甲", "stu01", "123456", "123456")[0])
        now = datetime.now()
        self.admin.open_semester(
            1,
            (now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M"),
            (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M"),
        )
        self.selector.enter_semester("stu01", 1, "formal")
        enrolled = self.selector.get_enrollments("stu01", 1, "formal")
        self.assertEqual(len(enrolled), 9)

        self.admin.close_semester(1)
        result = SemesterService(self.db_path, admin_id).advance(1)
        self.assertTrue(result[0]["settled"])
        self.assertTrue(self.selector.is_settled("stu01", 1))

        s1_classes = CourseService(self.db_path).get_courses(semester_id=1)
        mock_states = self.selector.availability_for_term("stu01", 1, s1_classes, "mock")
        formal_states = self.selector.availability_for_term("stu01", 1, s1_classes, "formal")

        for tc in enrolled:
            self.assertEqual(mock_states[tc.class_id][0], "已修完")
            self.assertEqual(formal_states[tc.class_id][0], "已修完")

    def test_system_rules_effective_and_validated(self):
        """#2: system_rules 修改后实际生效，且校验非法数字。"""
        self.assertFalse(self.admin.set_rule("max_credits_per_semester", "abc")[0])
        self.assertFalse(self.admin.set_rule("max_credits_per_semester", "-5")[0])
        self.assertTrue(self.admin.set_rule("max_credits_per_semester", "20")[0])

        conn = get_connection(self.db_path)
        try:
            minimum, maximum = term_limits(conn, 1)
            self.assertEqual((minimum, maximum), (15.0, 20.0))
            min7, max7 = term_limits(conn, 7)
            self.assertEqual((min7, max7), (0.0, 20.0))
        finally:
            conn.close()

    def test_registration_password_validation(self):
        """#3: 注册拒绝弱密码和两次密码不一致。"""
        self.assertFalse(self.session.register("张三", "s1", "1")[0])
        self.assertFalse(self.session.register("张三", "s1", "1234", "5678")[0])
        self.assertTrue(self.session.register("张三", "s1", "1234", "1234")[0])

    def test_pbkdf2_and_legacy_sha256_verify(self):
        """#5: 新密码使用 PBKDF2 存储，同时兼容旧版 salt$sha256 哈希。"""
        self.assertTrue(self.session.register("李四", "s2", "pass1234", "pass1234")[0])
        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT password_hash FROM users WHERE username='s2'").fetchone()
            self.assertTrue(row[0].startswith("pbkdf2_sha256$"))
        finally:
            conn.close()

        legacy_salt = "abcdef01"
        legacy_digest = hashlib.sha256((legacy_salt + "oldpass").encode("utf-8")).hexdigest()
        self.assertTrue(verify_password("oldpass", f"{legacy_salt}${legacy_digest}"))
        self.assertFalse(verify_password("wrong", f"{legacy_salt}${legacy_digest}"))

    def test_prerequisite_bfs_related(self):
        """#17: 普通队列 BFS 查询先修/后修与直接/间接关系正确。"""
        conn = get_connection(self.db_path)
        try:
            direct_pre = related(conn, "10201121071", direct=True)
            self.assertEqual(direct_pre, {"10201121072"})
            all_pre = related(conn, "10201121071", direct=False)
            self.assertEqual(all_pre, {"10201121072", "10201121073", "10201121074"})
            all_post = related(conn, "10201121074", reverse=True, direct=False)
            self.assertEqual(all_post, {"10201121073", "10201121072", "10201121071", "10105121013"})
        finally:
            conn.close()

    def test_delete_course_protection(self):
        """#14: 无关联课程可删除，被先修引用的课程受保护。"""
        self.assertTrue(self.admin.create_course("TEST001", "临时测试课", "个性课程", 1.0, 1)[0])
        self.assertTrue(self.admin.delete_course("TEST001")[0])
        self.assertFalse(self.admin.delete_course("10201121074")[0])

    def test_import_strict_benchmark_option(self):
        """#6: strict_benchmark=False 时规模差异写入 warnings 而非 errors。"""
        admin_id = self.login.login("admin", "123456")["user"].user_id
        xlsx = Path(__file__).resolve().parent.parent / "data" / "CourseHUB_八学期教学班.xlsx"
        tables = read_workbook(xlsx.read_bytes())
        report = import_workbook(self.db_path, admin_id, tables, preview=True, strict_benchmark=False)
        self.assertFalse(report["errors"])
        self.assertFalse(report["warnings"])

    def test_max_credits_raise_and_cross_validation(self):
        """#21/#22: 允许调高最高学分上限，并拒绝最低学分高于最高学分。"""
        self.assertTrue(self.admin.set_rule("max_credits_per_semester", "40")[0])
        conn = get_connection(self.db_path)
        try:
            self.assertEqual(term_limits(conn, 1), (15.0, 40.0))
        finally:
            conn.close()

        self.assertFalse(self.admin.set_rule("min_credits_per_semester", "45")[0])
        self.assertFalse(self.admin.set_rule("max_credits_per_semester", "10")[0])

    def test_whitespace_and_same_password_rejected(self):
        """#23/#28: 纯空格密码和与原密码相同的修改均应被拒绝。"""
        self.assertTrue(self.session.register("王五", "s3", "1234", "1234")[0])
        self.assertFalse(self.session.register("赵六", "s4", "1   ", "1   ")[0])
        self.assertFalse(self.login.change_password("s3", "1234", "    ")[0])
        self.assertFalse(self.login.change_password("s3", "1234", "1234")[0])
        self.assertFalse(self.admin.reset_password("s3", "    ")[0])
        self.assertTrue(self.login.change_password("s3", "1234", "5678")[0])

    def test_course_number_validation(self):
        """#24: 非法学分或越界学期应返回友好提示而非抛 IntegrityError。"""
        ok_neg, msg_neg = self.admin.create_course("BAD01", "坏课程", "个性课程", -2.0, 1)
        self.assertFalse(ok_neg)
        self.assertIn("负数", msg_neg)

        ok_sem, msg_sem = self.admin.create_course("BAD02", "坏学期", "个性课程", 2.0, 9)
        self.assertFalse(ok_sem)
        self.assertIn("1–8", msg_sem)

    def test_sanitize_filename(self):
        """#25: 导出默认文件名会清洗 Windows 非法字符。"""
        from windows.common import sanitize_filename
        self.assertEqual(sanitize_filename("名单_C/C++:基础*课?.xlsx"), "名单_C_C++_基础_课_.xlsx")

    def test_open_semester_invalid_keeps_current_open(self):
        """#29/#32: 开放非法学期不得关闭已开放学期，非法时间格式返回友好提示。"""
        self.assertTrue(self.admin.open_semester(1, "2020-01-01 00:00", "2099-01-01 00:00")[0])
        self.assertFalse(self.admin.open_semester(9)[0])
        conn = get_connection(self.db_path)
        try:
            open_ids = [r[0] for r in conn.execute("SELECT semester_id FROM semesters WHERE is_open=1")]
            self.assertEqual(open_ids, [1])
        finally:
            conn.close()
        self.assertFalse(self.admin.set_semester_window(1, "not-a-date", "2099-01-01 00:00")[0])

    def test_user_name_and_password_guards(self):
        """#30/#31: create_user 拒绝弱密码，update_user 拒绝空白姓名。"""
        self.assertFalse(self.admin.create_user("stu_w", "弱密", "student", "1")[0])
        self.assertTrue(self.admin.create_user("stu_ok", "原名", "student", "1234")[0])
        self.assertFalse(self.admin.update_user("stu_ok", "   ")[0])
        self.assertTrue(self.admin.update_user("stu_ok", " 新名 ")[0])

    def test_teaching_class_rename_and_capacity_guard(self):
        """#33/#34: 改班号同步更新 class_name，非法容量返回友好提示。"""
        from services.teaching_service import TeachingService
        tea = TeachingService(self.db_path)
        self.assertTrue(self.admin.create_user("T901", "林老师", "teacher", "123456")[0])
        ok_bad, msg_bad, cid_bad = tea.create_teaching_class("10104113027", "T901", 1, "01", "abc", [(0, 1, 2, "教一101")])
        self.assertFalse(ok_bad)
        self.assertIsNone(cid_bad)
        self.assertIn("正整数", msg_bad)

        ok, _, cid = tea.create_teaching_class("10104113027", "T901", 1, "01", 40, [(0, 1, 2, "教一101")])
        self.assertTrue(ok)
        self.assertTrue(tea.update_teaching_class(cid, "02", 40, [(0, 1, 2, "教一101")])[0])
        conn = get_connection(self.db_path)
        try:
            row = conn.execute("SELECT class_number, class_name FROM teaching_classes WHERE class_id=?", (cid,)).fetchone()
            self.assertEqual(tuple(row), ("02", "专业导论02班"))
        finally:
            conn.close()
        self.assertTrue(tea.delete_teaching_class(cid)[0])

    def test_protect_last_active_admin(self):
        """#36/#37: 禁止删除或停用最后一名启用状态的管理员。"""
        ok_del, msg_del = self.admin.delete_user("admin")
        self.assertFalse(ok_del)
        self.assertIn("管理员", msg_del)

        ok_dis, msg_dis = self.admin.update_user("admin", "教务管理员", is_active=False)
        self.assertFalse(ok_dis)
        self.assertIn("管理员", msg_dis)

    def test_set_progress_validates_student_and_courses(self):
        """#38/#39: set_progress 对不存在的学生或课程抛出明确 ValueError。"""
        with self.assertRaisesRegex(ValueError, "学生不存在"):
            self.admin.set_progress("NO_SUCH_STU", 1, [])
        self.assertTrue(self.admin.create_user("stu_p", "进度测试", "student", "1234")[0])
        with self.assertRaisesRegex(ValueError, "课程不存在"):
            self.admin.set_progress("stu_p", 1, ["NO_SUCH_COURSE"])

    def test_self_replace_rejected(self):
        """#41: 禁止使用同一教学班进行自我替换换班。"""
        from services.teaching_service import TeachingService
        tea = TeachingService(self.db_path)
        self.assertTrue(self.admin.create_user("stu_sr", "换班测试", "student", "1234")[0])
        self.assertTrue(self.admin.create_user("T902", "周老师", "teacher", "123456")[0])
        _, _, cid = tea.create_teaching_class("10104113027", "T902", 1, "01", 40, [(0, 1, 2, "教一101")])
        self.assertTrue(self.selector.select_course("stu_sr", cid, "mock")[0])
        ok, msg = self.selector.select_course("stu_sr", cid, "mock", replace_id=cid)
        self.assertFalse(ok)
        self.assertIn("同一教学班", msg)

    def test_bool_and_invalid_semester_ids_rejected(self):
        """#42/#44: 拒绝 bool 类型学期编号，is_semester_open 对非法输入返回 False。"""
        admin_id = self.login.login("admin", "123456")["user"].user_id
        self.assertFalse(self.admin.open_semester(True)[0])
        self.assertFalse(self.admin.set_semester_window(True, "2020-01-01 00:00", "2099-01-01 00:00")[0])
        with self.assertRaises(ValueError):
            SemesterService(self.db_path, admin_id).advance(True)
        self.assertFalse(self.selector.is_semester_open(True))
        self.assertFalse(self.selector.is_semester_open("abc"))
        self.assertFalse(self.selector.is_semester_open(9))

    def test_formal_selection_restricted_to_current_term(self):
        """#46: 低年级学生在高年级正式选课开放期不得跨学期正式选课、退课、自动选课、确认或转正；模拟选课不受限。"""
        from services.course_service import CourseService
        from services.teaching_service import TeachingService
        tea = TeachingService(self.db_path)
        catalog = CourseService(self.db_path)
        self.assertTrue(self.admin.create_user("stu_s1", "大一学生", "student", "1234")[0])
        self.assertTrue(self.admin.create_user("stu_s5", "大三学生", "student", "1234")[0])
        self.admin.set_progress("stu_s5", 5, [])
        self.assertTrue(self.admin.create_user("T903", "吴老师", "teacher", "123456")[0])
        self.assertTrue(self.admin.create_course("GE905", "高年级通选", "通识选修", 2.0, 5)[0])
        ok, _, cid = tea.create_teaching_class("GE905", "T903", 5, "01", 40, [(0, 1, 2, "教一201")])
        self.assertTrue(ok)
        self.assertTrue(self.admin.open_semester(5, "2020-01-01 00:00", "2099-01-01 00:00")[0])

        # 大一学生模拟选课仍可提前选择第5学期课程
        self.assertTrue(self.selector.select_course("stu_s1", cid, "mock")[0])
        # 大一学生正式选课、自动选课、确认、自动转正均应被阻止
        ok_sel, msg_sel = self.selector.select_course("stu_s1", cid, "formal")
        self.assertFalse(ok_sel)
        self.assertIn("第 1 学期", msg_sel)
        self.assertEqual(self.selector.enter_semester("stu_s1", 5, "formal"), {})
        self.assertEqual(self.selector.get_enrollments("stu_s1", 5, "formal"), [])
        ok_conf, msg_conf = self.selector.confirm_semester("stu_s1", 5)
        self.assertFalse(ok_conf)
        self.assertIn("第 1 学期", msg_conf)
        promo_s1 = self.selector.promote_mock_to_formal("stu_s1")
        self.assertEqual(promo_s1["promoted"], [])
        self.assertEqual(self.selector.get_enrollments("stu_s1", 5, "formal"), [])
        s5_classes = catalog.get_courses(semester_id=5)
        states_s1 = self.selector.availability_for_term("stu_s1", 5, s5_classes, "formal")
        self.assertEqual(states_s1[cid][0], "未开放")
        self.assertIn("第 1 学期", states_s1[cid][1])

        # 即使存在异常跨学期正式记录，低年级学生也不得跨学期正式退课
        conn = get_connection(self.db_path)
        try:
            conn.execute(
                "INSERT INTO enrollments (student_id, class_id, course_id, semester_id, mode, status) VALUES (?, ?, ?, 5, 'formal', 'selected')",
                ("stu_s1", cid, "GE905"),
            )
            conn.commit()
        finally:
            conn.close()
        ok_drop, msg_drop = self.selector.drop_course("stu_s1", cid, "formal")
        self.assertFalse(ok_drop)
        self.assertIn("第 1 学期", msg_drop)
        self.assertEqual(
            self.selector.availability_for_term("stu_s1", 5, s5_classes, "formal")[cid][0],
            "未开放",
        )

        # 大三学生（current_term=5）可正常正式选课及自动转正
        self.assertTrue(self.selector.select_course("stu_s5", cid, "mock")[0])
        promo_s5 = self.selector.promote_mock_to_formal("stu_s5")
        self.assertIn(cid, promo_s5["promoted"])
        self.assertTrue(self.selector.drop_course("stu_s5", cid, "formal")[0])

    def test_manual_passed_course_is_completed_without_settlement(self):
        """管理员手动标记已修、但没有结算记录时，模拟/正式均显示已修完。"""
        self.assertTrue(self.admin.create_user("stu_manual", "手动已修", "student", "1234")[0])
        self.assertTrue(self.admin.create_user("T904", "陈老师", "teacher", "123456")[0])
        self.assertTrue(self.admin.create_course("MANUAL1", "手动已修课程", "个性课程", 2.0, 1)[0])
        ok, msg, cid = self.session.teaching.create_teaching_class(
            "MANUAL1", "T904", 1, "01", 30, [(0, 1, 2, "教一101")]
        )
        self.assertTrue(ok, msg)
        self.assertTrue(self.selector.select_course("stu_manual", cid, "mock")[0])
        self.admin.set_progress("stu_manual", 1, ["MANUAL1"])
        self.assertFalse(self.selector.is_settled("stu_manual", 1))
        classes = self.session.catalog.get_courses(semester_id=1)
        for mode in ("mock", "formal"):
            states = self.selector.availability_for_term("stu_manual", 1, classes, mode)
            self.assertEqual(states[cid][0], "已修完")

    def test_set_rules_is_atomic_and_rejects_nonfinite_numbers(self):
        """多条规则一起保存；任一项失败不得部分生效，nan/inf 也不得写入。"""
        before = self.admin.get_rules()
        ok, _ = self.admin.set_rules({
            "min_credits_per_semester": "15",
            "max_credits_per_semester": "40",
            "graduation_min_credits": "-1",
        })
        self.assertFalse(ok)
        self.assertEqual(self.admin.get_rules(), before)
        for bad in ("nan", "inf", "-inf"):
            self.assertFalse(self.admin.set_rule("max_credits_per_semester", bad)[0])
        self.assertTrue(self.admin.set_rules({
            "min_credits_per_semester": "15",
            "max_credits_per_semester": "40",
            "graduation_min_credits": "150",
        })[0])
        rules = self.admin.get_rules()
        self.assertEqual(rules["max_credits_per_semester"], "40")
        self.assertEqual(rules["graduation_min_credits"], "150")

    def test_graduation_reports_effective_required_total(self):
        """毕业审核返回当前生效的总学分门槛，供界面直接显示。"""
        self.assertTrue(self.admin.set_rule("graduation_min_credits", "150")[0])
        self.assertTrue(self.session.register("门槛测试", "stu_limit", "1234", "1234")[0])
        report = self.selector.graduation("stu_limit")
        self.assertEqual(report["required_total"], 150.0)


if __name__ == "__main__":
    unittest.main()
