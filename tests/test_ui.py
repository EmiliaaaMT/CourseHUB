"""各角色通过独立会话共享临时数据库。"""
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PyQt5 import QtWidgets as QtW
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest

from windows.login_window import LoginWindow, WINDOWS
from tempfile import TemporaryDirectory
from windows.session import Session
from windows.teacher_window import ClassDialog


ACCOUNTS = {"student": "20240001", "teacher": "T001", "admin": "admin"}


class UiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtW.QApplication.instance() or QtW.QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"ui.db"
        self.data = Session(self.path)
        self.data.register("学生", "20240001", "demo")
        self.data.admin.create_user("T001", "教师", "teacher")
        self.data.admin.set_progress("20240001",3,["10121121088"])
        self.data.admin.create_course("GIS","GIS程序设计实验","专业选修",3.5,3,["10121121088"])
        for number,slots in [("01",[(0,1,2,"101"),(3,3,4,"102")]),("02",[(1,1,2,"103")])]:
            ok,msg,_ = self.data.teaching.create_teaching_class("GIS","T001",3,number,30,slots)
            self.assertTrue(ok,msg)

    def window(self, role):
        session = Session(self.path)
        self.assertEqual(session.authenticate(ACCOUNTS[role], "demo" if role=="student" else "123456"),role)
        session.term = 3
        win = WINDOWS[role](session)
        win.setAttribute(Qt.WA_DontShowOnScreen)
        win.show()
        self.app.processEvents()
        self.addCleanup(win.close)
        return win

    def test_admin_student_password(self):
        from windows.admin_window import NewUserDialog
        win = self.window("admin")

        def fill(dialog):
            dialog.inputs[0].setText("S102")
            dialog.inputs[1].setText("新学生")
            dialog.inputs[3].setText("地信")
            dialog.save()
            self.assertIn("至少", dialog.error.text())
            dialog.password.setText("test-pass")
            dialog.inputs[2].setCurrentText("教师")
            self.assertTrue(dialog.password.isHidden())
            self.assertEqual(dialog.password.text(), "")
            dialog.inputs[2].setCurrentText("学生")
            dialog.password.setText("test-pass")
            dialog.confirm_password.setText("different")
            dialog.save()
            self.assertIn("不一致", dialog.error.text())
            dialog.confirm_password.setText("test-pass")
            dialog.save()
            return dialog.result()

        with patch.object(NewUserDialog, "exec_", fill):
            win.edit_user(None)
        session = Session(self.path)
        self.assertFalse(session.authenticate("S102", "demo"))
        self.assertEqual(session.authenticate("S102", "test-pass"), "student")

    def test_startup_retry_and_cancel(self):
        from windows import __main__ as startup
        from sqlite3 import OperationalError, SQLITE_BUSY
        error = OperationalError("database is locked")
        error.sqlite_errorcode = SQLITE_BUSY
        window = object()
        with patch.object(startup, "LoginWindow", side_effect=[error, window, error]), \
                patch.object(startup.traceback, "print_exc"), \
                patch.object(QtW.QMessageBox, "critical",
                             side_effect=[QtW.QMessageBox.Retry, QtW.QMessageBox.Cancel]) as prompt:
            self.assertIs(startup.open_login(), window)
            self.assertIn("数据库正忙", prompt.call_args.args[2])
            self.assertIsNone(startup.open_login())

    def test_login(self):
        login = LoginWindow(self.data)
        login.setAttribute(Qt.WA_DontShowOnScreen)
        login.show()
        self.addCleanup(login.close)
        self.assertTrue(login.team.isVisible())
        self.assertIn("王梦硕", login.team.text())
        login.btn_login.click()
        self.assertIn("填写", login.label_error.text())
        login.edit_username.setText(ACCOUNTS["student"])
        login.edit_password.setText("wrong")
        login.btn_login.click()
        self.assertIn("有误", login.label_error.text())
        for role, window in WINDOWS.items():
            login.edit_username.setText(ACCOUNTS[role])
            login.edit_password.setText("demo" if role == "student" else "123456")
            with patch.object(window, "show") as show:
                login.btn_login.click()
            show.assert_called_once()
            self.assertIsInstance(login.session, window)
            self.assertTrue(login.isHidden())
            login.session.btn_logout.click()
            self.assertIsNone(login.session)
            self.assertTrue(login.isVisible())

    def test_registration(self):
        from windows.login_window import RegistrationDialog
        login = LoginWindow(self.data)
        self.addCleanup(login.close)
        def submit(dialog):
            dialog.submit.click()
            self.assertTrue(dialog.error.text())
            dialog.name.setText("新同学")
            dialog.account.setText("20261221")
            dialog.password.setText("my-pass")
            dialog.confirm_password.setText("my-pass")
            dialog.submit.click()
            return dialog.result()
        with patch.object(RegistrationDialog,"exec_",submit):
            login.btn_register.click()
        self.assertEqual(login.edit_username.text(),"20261221")
        self.assertEqual(login.edit_password.text(),"")
        self.assertEqual(login.data.authenticate("20261221","my-pass"),"student")

    def test_settlement_dialog(self):
        from windows.admin_window import SettlementDialog
        admin = self.window("admin")
        admin.btn_terms.click()
        self.data.admin.create_course("F","补充课程","个性课程",15,3)
        self.assertTrue(self.data.teaching.create_teaching_class("F","T001",3,"01",30,[(4,5,6,"109")])[0])
        def handle(d):
            self.assertTrue(d.student)
            d.search.setText("补充课程")
            self.assertEqual(d.choices.count(),1)
            d.add_btn.click()
            self.assertIn("添加", d.notice.text())
            d.retry_btn.click()
            self.assertIn("结算成功", d.notice.text())
            self.assertFalse(d.add_btn.isEnabled())
            return d.Accepted
        with patch.object(QtW.QMessageBox,"question",return_value=QtW.QMessageBox.Yes), \
                patch.object(SettlementDialog,"exec_",handle):
            admin.advance_btn.click()
        self.assertEqual(self.data.progress("20240001")[0],4)
        admin.combo_semester.setCurrentIndex(7)
        self.assertEqual(admin.advance_btn.text(),"结束第八学期")
        with patch.object(QtW.QMessageBox,"warning",return_value=QtW.QMessageBox.Yes):
            admin.reset_btn.click()
        self.assertEqual(self.data.progress("20240001"), (1,set()))

    def test_navigation(self):
        for role in WINDOWS:
            win = self.window(role)
            for page in win.pages:
                getattr(win, "btn_" + page).click()
                self.assertEqual(win.stack.currentWidget().objectName(), "page_" + page)
                for i in range(8):
                    win.combo_semester.setCurrentIndex(i)
                    self.assertEqual(win.term, i+1)

    def first_action(self, tree):
        return tree.itemWidget(tree.topLevelItem(0).child(0), 6)

    def test_search_and_details(self):
        win = self.window("student")
        win.resize(970, 600)
        self.app.processEvents()
        self.assertEqual(win.table_courses.horizontalScrollBar().maximum(), 0)
        win.edit_query.setText("gis")
        self.assertEqual(win.table_courses.topLevelItem(0).childCount(), 2)
        win.combo_day.setCurrentIndex(4)
        self.assertEqual(win.table_courses.topLevelItem(0).childCount(), 1)
        with patch.object(QtW.QMessageBox, "information") as info:
            table = win.table_courses
            QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualItemRect(table.topLevelItem(0).child(0)).center())
            self.assertIn("C程序设计", info.call_args.args[2])
        win.combo_category.setCurrentText("个性课程")
        self.assertEqual(win.table_courses.topLevelItemCount(), 0)
        win.btn_reset.click()
        self.assertEqual(win.table_courses.topLevelItem(0).childCount(), 2)

    def test_course_controls_follow_viewport(self):
        win = self.window("student")
        tree = win.table_courses
        win.list_course_tree(win.visible_classes * 40)
        self.app.processEvents()
        course = tree.topLevelItem(0)
        first, last = course.child(0), course.child(course.childCount() - 1)
        self.assertIsNotNone(tree.itemWidget(first, 6))
        self.assertIsNone(tree.itemWidget(last, 6))
        with patch.object(win, "change") as change:
            tree.scrollToBottom()
            self.app.processEvents()
            self.assertIsNone(tree.itemWidget(first, 6))
            self.assertIsNotNone(tree.itemWidget(last, 5))
            tree.itemWidget(last, 6).findChild(QtW.QPushButton).click()
            change.assert_called_once_with(last.data(0, Qt.UserRole), False)
        tree.scrollToTop()
        self.app.processEvents()
        self.assertIsNotNone(tree.itemWidget(first, 6))

    def test_selection_and_schedule(self):
        win = self.window("student")
        table = win.table_courses
        self.first_action(table).findChild(QtW.QPushButton).click()
        self.assertEqual(win.label_value2.text(), "3.5")
        win.btn_selected.click()
        self.assertEqual(win.table_selected.rowCount(), 1)
        win.btn_preview.click()
        self.app.processEvents()
        calendar = win.table_schedule
        self.assertEqual(calendar.rowSpan(0, 0), 2)
        self.assertIsNotNone(calendar.item(2, 3))
        with patch.object(QtW.QMessageBox, "information") as info:
            QTest.mouseClick(calendar.viewport(), Qt.LeftButton, pos=calendar.cellWidget(0, 0).geometry().center())
            self.assertIn("GIS程序设计", info.call_args.args[2])
        win.btn_courses.click()
        with patch.object(QtW.QMessageBox, "question", return_value=QtW.QMessageBox.Yes):
            self.first_action(table).findChild(QtW.QPushButton).click()
        win.btn_schedule.click()
        self.assertIsNone(calendar.item(0, 0))
        self.assertEqual(win.label_value2.text(), "0")

    def test_formal_and_roster(self):
        admin = self.window("admin")
        admin.btn_terms.click()
        end = admin.date_end.dateTime()
        admin.date_end.setDateTime(admin.date_start.dateTime())
        admin.btn_save.click()
        self.assertIn("晚于", admin.label_feedback.text())
        admin.date_end.setDateTime(end)
        admin.btn_switch.click()
        student = self.window("student")
        student.combo_mode.setCurrentIndex(1)
        self.first_action(student.table_courses).findChild(QtW.QPushButton).click()
        teacher = self.window("teacher")
        teacher.btn_roster.click()
        self.assertEqual(teacher.table_roster.rowCount(), 1)
        self.assertEqual(teacher.table_roster.item(0, 0).text(), student.account)
        admin.btn_switch.click()
        self.assertFalse(self.data.is_open(3))
        student.refresh_timer.timeout.emit()
        self.assertIn("未开放", student.label_value3.text())

    def test_first_class_and_pending_refresh(self):
        student = self.window("student")
        code = "10104111008"
        self.assertIn("暂无教学班", student.data.pending[code])
        self.data.admin.create_user("T999", "新教师", "teacher")
        session = Session(self.path)
        self.assertEqual(session.authenticate("T999", "123456"), "teacher")
        session.term = 3
        teacher = WINDOWS["teacher"](session)
        self.addCleanup(teacher.close)
        self.assertFalse(teacher.sections)
        dialog = ClassDialog(teacher, None)
        index = next(i for i in range(dialog.course.count()) if dialog.course.itemData(i).code == code)
        dialog.course.setCurrentIndex(index)
        dialog.rows[0][-1].setText("教二 103")
        dialog.save()
        self.assertEqual(dialog.result(), dialog.Accepted)
        with patch("windows.teacher_window.ClassDialog", return_value=dialog), \
                patch.object(dialog, "exec_", return_value=dialog.Accepted):
            teacher.btn_create.click()
        self.assertEqual([c.course_id for c in teacher.sections], [code])
        student.btn_refresh.click()
        self.assertIn("可选", student.data.pending[code])
        self.assertFalse(student.picked)
        student.edit_query.setText(code)
        self.first_action(student.table_courses).findChild(QtW.QPushButton).click()
        student.btn_refresh.click()
        self.assertNotIn(code, student.data.pending)
        self.assertEqual([c.course_id for c in student.picked], [code])

    def test_tree_state_survives_search_and_reload(self):
        student = self.window("student")
        tree = student.table_courses
        tree.topLevelItem(0).setExpanded(False)
        student.edit_query.setText("不存在")
        student.edit_query.clear()
        student.btn_refresh.click()
        self.assertFalse(tree.topLevelItem(0).isExpanded())

    def test_completed_in_current_term(self):
        win = self.window("student")
        self.data.admin.set_progress(win.account, 4, ["10121121088", "GIS"])
        section = next(c for c in win.data.classes if c.course_id == "GIS")
        ok, reason = win.data.selector.select_course(win.account, section.class_id)
        self.assertFalse(ok)
        self.assertIn("已修完", reason)
        win.btn_credits.click()
        self.assertIn("2 /", win.label_credits.text())
        win.full_audit.click()
        self.assertIn("5.5 /", win.label_credits.text())

    def test_later_pass_cannot_unlock_earlier_course(self):
        win = self.window("student")
        self.data.admin.set_progress(win.account, 5, [])
        self.data.admin.set_progress(win.account, 5, ["10121121088"])
        win.btn_refresh.click()
        section = next(c for c in win.data.classes if c.course_id == "GIS")
        self.assertIn("先修", win.data.states[section.class_id][1])

    def test_class_editor(self):
        teacher = self.window("teacher")
        dialog = ClassDialog(teacher, None)
        dialog.save()
        self.assertTrue(dialog.error.text())
        dialog.rows[0][1].setCurrentIndex(4)
        dialog.rows[0][-1].setText("教二 102")
        dialog.add_slot(2, 3, 4, "教二 103")
        dialog.save()
        self.assertEqual(dialog.result(), dialog.Accepted)
        self.assertEqual(len(dialog.slots), 2)
        with patch("windows.teacher_window.ClassDialog", return_value=dialog), \
                patch.object(dialog, "exec_", return_value=dialog.Accepted):
            teacher.btn_create.click()
        self.assertEqual(teacher.table_classes.rowCount(), 3)
        teacher.btn_schedule.click()
        self.assertEqual(teacher.table_schedule.rowSpan(0, 4),2)

    def test_preview(self):
        import openpyxl
        admin = self.window("admin")
        admin.btn_upload.click()
        admin.preview_file(Path("data/does_not_exist.xlsx"))
        self.assertIn("无法读取", admin.label_feedback.text())
        buffer = BytesIO()
        book = openpyxl.Workbook()
        book.active.append(["课程", "学分"])
        book.active.append(["地图学", 3])
        book.save(buffer)
        buffer.seek(0)
        with patch.object(Path, "read_bytes", return_value=buffer.getvalue()):
            admin.preview_file(Path("test.xlsx"))
        self.assertEqual(admin.table_upload.item(0, 0).text(), "地图学")

    def test_detail_list_dialog_is_scrollable_and_bounded(self):
        from windows.student_window import DetailListDialog
        dialog = DetailListDialog(None, "课程明细", [f"课程 {i}" for i in range(100)])
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        self.app.processEvents()
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.items.count(), 100)
        self.assertGreater(dialog.items.verticalScrollBar().maximum(), 0)
        self.assertLessEqual(
            dialog.height(),
            self.app.primaryScreen().availableGeometry().height(),
        )
