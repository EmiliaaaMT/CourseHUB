import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from openpyxl import Workbook
from database.connection import get_connection
from database.init_db import init_database
from database.import_data import HEADERS, import_electives
from services.admin_service import AdminService
from services.selection_service import SelectionService
from services.teaching_service import TeachingService
from services.rules import GraduationError


class TestDatabase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"test.db"
        init_database(self.path)
        self.admin = AdminService(self.path)
        self.admin.create_user("s","学生","student")
        self.admin.create_user("t","教师","teacher")
        self.admin.create_user("other","另一教师","teacher")
        self.s = SelectionService(self.path)

    def offer(self,cid,term,day=1,number="01",teacher="t"):
        ok,msg,key = TeachingService(self.path).create_teaching_class(cid,teacher,term,number,30,[(day,1,2,"教室"+teacher)])
        self.assertTrue(ok,msg)
        return key

    def test_seed_and_public(self):
        init_database(self.path)
        with closing(get_connection(self.path)) as db:
            self.assertEqual(db.execute("select count(*) from plan_courses").fetchone()[0],68)
            self.assertEqual(db.execute("select count(*) from prerequisites").fetchone()[0],34)
            self.assertEqual(db.execute("select count(*) from semesters").fetchone()[0],8)
        path = Path(__file__).resolve().parents[1]/"data"/"CourseHUB_全校选修课程清单.xlsx"
        result = self.admin.import_electives(path)
        self.assertEqual(result["inserted"],200,result)
        key = self.offer("GE0470",1)
        self.assertTrue(self.s.select_course("s",key)[0])
        self.assertEqual(import_electives(path,self.path)["updated"],200)
        self.assertEqual(SelectionService(self.path).get_enrollments("s")[0].class_id,key)
        with closing(get_connection(self.path)) as db:
            self.assertEqual(dict(db.execute("SELECT category,count(*) FROM courses JOIN public_sources USING(course_id) GROUP BY category")),{"通识选修":160,"个性课程":40})
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_bad_rows(self):
        book = Workbook()
        path = self.path.with_suffix(".xlsx")
        book.active.append(HEADERS)
        for cid,h in [("x",16),("x",16),("10153121060",16),("z",-1)]:
            book.active.append([cid,"课程","个性课程","艺术","学院",1,h])
        book.save(path)
        r = import_electives(path,self.path)
        self.assertEqual((r["inserted"],r["failed"]),(1,3))

    def test_concurrent(self):
        a,b,p = "10153121061","10153121060","10153113042"
        self.admin.set_progress("s",2,[a])
        math = self.offer(b,2)
        physics = self.offer(p,2,2)
        self.assertFalse(self.s.select_course("s",physics)[0])
        self.s.enter_semester("s",2)
        self.assertEqual({t.class_id for t in self.s.get_enrollments("s")},{math,physics})
        with self.assertRaises(GraduationError):
            self.s.drop_course("s",math)
        self.admin.set_progress("s",3,[a,b])
        self.assertTrue(self.s.select_course("s",self.offer(p,3))[0])

    def test_retry_and_drop(self):
        cid="10201121074"
        self.admin.create_course("x","选修","通识选修",2)
        self.s.select_course("s",self.offer("x",1,teacher="other"))
        self.offer(cid,1)
        key=self.offer(cid,1,2,"02")
        self.s.enter_semester("s",1)
        self.assertIn(key,[t.class_id for t in self.s.get_enrollments("s")])
        with self.assertRaises(GraduationError):
            self.s.drop_course("s",key)
        self.schedule_english_retry()
        self.assertTrue(self.s.drop_course("s",key)[0])
        self.assertIn("主动退选",self.s.enter_semester("s",1)[cid])

    def test_graph(self):
        self.assertIn("10104113027",self.admin.relations("10097311013"))
        self.assertFalse(self.admin.update_course("10104113027","专业导论","学科基础",1,1,["10097311013"])[0])

    def test_session(self):
        from windows.session import Session
        from windows.login_window import WINDOWS
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        session = Session(self.path.with_name("ui.db"))
        for name in ("admin","20240001","T001"):
            role = session.authenticate(name,"demo")
            win = WINDOWS[role](session)
            if role=="student":
                self.assertEqual(len(win.picked),9)
                win.go("credits")
            for page in win.pages:
                win.go(page)
            if role == "admin":
                from unittest.mock import patch
                with patch("windows.admin_window.RecordDialog.exec_",return_value=False):
                    win.edit_user("20240001")
                    win.edit_course(win.data.courses[0])
            win.close()

    def test_credit_limit_and_swap(self):
        for cid,credits in [("a",14),("b",21),("c",1)]:
            self.admin.create_course(cid,cid,"通识选修",credits)
        a = self.offer("a",3)
        b = self.offer("b",3,2)
        c = self.offer("c",3,3)
        other = self.offer("a",3,2,"02","other")
        self.assertTrue(self.s.select_course("s",a)[0])
        self.assertFalse(self.s.check_minimum("s",3,"mock")[0])
        self.assertTrue(self.s.select_course("s",b)[0])
        self.assertTrue(self.s.check_minimum("s",3,"mock")[0])
        self.assertFalse(self.s.select_course("s",c)[0])
        self.assertFalse(self.s.select_course("s",other,replace_id=a)[0])
        self.assertIn(a,[t.class_id for t in self.s.get_enrollments("s")])
        self.assertTrue(self.s.select_course("s",self.offer("a",3,4,"03"),replace_id=a)[0])

    def test_formal_drop_and_login(self):
        from services.login_service import LoginService
        key=self.offer("10201121074",1)
        self.schedule_english_retry()
        self.s.enter_semester("s",1)
        self.admin.open_semester(1,"2020-01-01 00:00","2099-01-01 00:00")
        login=LoginService(self.path)
        self.assertIn(key,login.login("s","demo")["promotion"]["promoted"])
        self.assertTrue(self.s.drop_course("s",key,"formal")[0])
        self.assertFalse(login.login("s","demo")["promotion"]["promoted"])
        self.s.enter_semester("s",1,"formal")
        self.assertFalse(self.s.get_enrollments("s",1,"formal"))
        self.assertIn("10201121074",self.s.graduation("s")["missing"])

    def test_already_passed_and_chain(self):
        self.admin.set_progress("s",1,["10201121074"])
        self.offer("10201121074",1)
        intro=self.offer("10104113027",1,3)
        self.offer("10104113027",7)
        self.s.enter_semester("s",1)
        self.assertEqual([t.class_id for t in self.s.get_enrollments("s")],[intro])
        with self.assertRaises(GraduationError):
            self.s.drop_course("s",intro)

    def test_upgrade(self):
        from database.connection import SCHEMA_PATH
        old = self.path.with_name("legacy.db")
        with closing(get_connection(old)) as db, db:
            db.executescript(SCHEMA_PATH.read_text(encoding="utf8").split("CREATE TABLE IF NOT EXISTS public_sources")[0])
            db.execute("INSERT INTO courses(course_id,course_name,category) VALUES ('legacy','旧课','专业选修')")
        init_database(old)
        admin = AdminService(old)
        self.assertTrue(admin.update_course("10153113042","大学物理B","学科基础",5,2,[])[0])
        init_database(old)
        self.assertFalse(admin.relations("10153113042"))
        with closing(get_connection(old)) as db:
            self.assertEqual(db.execute("SELECT course_name FROM courses WHERE course_id='legacy'").fetchone()[0],"旧课")
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_admin_form(self):
        from windows.admin_window import AdminWindow,RecordDialog
        from windows.session import Session
        from unittest.mock import patch
        from PyQt5.QtWidgets import QApplication,QListWidget,QMessageBox
        from PyQt5.QtCore import Qt
        app = QApplication.instance() or QApplication([])
        session = Session(self.path.with_name("admin.db"))
        session.authenticate("admin","demo")
        win = AdminWindow(session)
        def save(dialog):
            dialog.inputs[1].setText("修改姓名")
            dialog.inputs[3].setText("地信")
            dialog.findChild(QListWidget).item(0).setCheckState(Qt.Checked)
            dialog.save()
            return dialog.result()
        with patch.object(RecordDialog,"exec_",save):
            win.edit_user("20240001")
        self.assertEqual(len(session.progress("20240001")[1]),1)
        self.assertEqual(session.users["20240001"][0],"修改姓名")
        win.preview_file(Path(__file__).resolve().parents[1]/"data"/"CourseHUB_全校选修课程清单.xlsx")
        with patch.object(QMessageBox,"exec_",return_value=0):
            win.do_import()
        self.assertEqual(len(session.courses),268)
        win.close()

    def test_confirmation(self):
        self.admin.open_semester(1,"2020-01-01 00:00","2099-01-01 00:00")
        self.admin.create_course("el","选修","个性课程",15)
        key=self.offer("el",1)
        self.assertFalse(self.s.confirm_semester("s",1)[0])
        self.assertTrue(self.s.select_course("s",key,"formal")[0])
        self.assertTrue(self.s.confirm_semester("s",1)[0])
        self.assertTrue(self.s.confirmed("s",1))
        self.assertTrue(self.s.drop_course("s",key,"formal")[0])
        self.assertFalse(self.s.confirmed("s",1))

    def schedule_english_retry(self):
        for term, code in enumerate(["10201121074","10201121073","10201121072","10201121071"],2):
            self.offer(code,term)

    def test_english_sequence(self):
        english = ["10201121074","10201121073","10201121072","10201121071"]
        for term, code in enumerate(english,1):
            self.assertEqual(self.admin.relations(code),set(english[:term-1]))
            self.offer(code,term)
            self.admin.set_progress("s",term,english[:term-1])
            self.s.enter_semester("s",term)
            self.assertEqual([t.course_id for t in self.s.get_enrollments("s",term)],[code])

    def test_gis_together(self):
        gis, basics, db, engineering = "10104111008","10104121036","10105111002","10104112033"
        self.admin.set_progress("s",5,[gis,basics])
        cls = self.offer(engineering,5)
        other = self.offer(db,5,2)
        self.assertIn("同修",self.s.select_course("s",cls)[1])
        self.s.enter_semester("s",5)
        self.assertEqual({t.class_id for t in self.s.get_enrollments("s")},{cls,other})
        with self.assertRaises(GraduationError):
            self.s.drop_course("s",other)
        self.admin.open_semester(5,"2020-01-01 00:00","2099-01-01 00:00")
        self.assertEqual(self.s.promote_mock_to_formal("s")["promoted"],[other,cls])
        self.admin.set_progress("s",6,[gis,basics,db])
        self.assertTrue(self.s.select_course("s",self.offer(engineering,6))[0])

    def test_curriculum_edges(self):
        for code,parents in {
            "10104111008":{"10121121088"}, "10104113041":{"10104117059"},
            "10104113042":{"10104117059"}, "10105113008":{"10104117057"},
            "10105121010":{"10104112023","10104121037","10104121036"},
            "10104117055":set(), "10104117057":set(), "10095113024":set(),
        }.items():
            self.assertEqual(self.admin.relations(code,direct=True),parents)

    def test_upgrade_v1(self):
        with closing(get_connection(self.path)) as db, db:
            db.execute("UPDATE seed_versions SET version='gis2024-v1'")
            db.execute("UPDATE courses SET recommended_semester=1 WHERE course_id='10201121073'")
            db.execute("UPDATE plan_courses SET recommended_semester=1 WHERE course_id='10201121073'")
            db.execute("DELETE FROM prerequisites WHERE course_id='10201121073' OR prerequisite_id='10105111002' AND course_id='10104112033'")
            db.execute("INSERT INTO prerequisites VALUES ('10104117055','10104111008')")
            db.execute("INSERT INTO prerequisites VALUES ('10104117055','10104121036')")
            db.execute("INSERT INTO prerequisites VALUES ('10104113042','10201121074')")
        init_database(self.path)
        init_database(self.path)
        self.assertEqual(self.admin.relations("10201121073"),{"10201121074"})
        self.assertEqual(self.admin.relations("10104117055"),set())
        self.assertEqual(self.admin.relations("10104113042",direct=True),{"10104117059","10201121074"})
        with closing(get_connection(self.path)) as db:
            self.assertEqual(db.execute("SELECT c.recommended_semester,p.recommended_semester FROM courses c JOIN plan_courses p USING(course_id) WHERE course_id='10201121073'").fetchone()[:],(2,2))
            self.assertEqual(db.execute("SELECT count(*) FROM concurrent_allowed").fetchone()[0],2)

    def test_strict_prerequisites_and_available_states(self):
        from services.course_service import CourseService
        catalog = CourseService(self.path)
        key = self.offer("10104111008",3)
        target = catalog.get_teaching_class_by_id(key)
        self.assertEqual(self.s.get_class_availability("s",target),"缺少先修")
        self.assertIn("C程序设计基础A",self.s.select_course("s",key)[1])
        self.admin.set_progress("s",3,["10121121088"])
        self.assertEqual(self.s.get_class_availability("s",target),"可选")
        self.assertTrue(self.s.select_course("s",key)[0])
        eng = self.offer("10104112033",5)
        self.admin.set_progress("s",5,["10105111002"])
        ok, msg = self.s.select_course("s",eng)
        self.assertFalse(ok)
        self.assertIn("GIS程序设计语言",msg)
        self.assertIn("地理信息系统概论",msg)
        self.assertIn("空间数据库原理（可同修）",catalog.get_course_by_id("10104112033").get_prerequisite_text())
