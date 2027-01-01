"""把 SQLite 服务适配到现有窗口。"""
from contextlib import closing
from config import MIN_PASSWORD_LENGTH
from database.connection import get_connection
from database.init_db import init_database
from services.admin_service import AdminService, SemesterService
from services.course_service import CourseService
from services.login_service import LoginService
from services.schedule_service import ScheduleService
from services.selection_service import SelectionService, parse_datetime_text
from services.teaching_service import TeachingService
from services.prerequisite_service import GraduationError
from models.course import CATEGORY_MIN_CREDITS
from .constants import ROLES


class Session:
    def __init__(self, path=None):
        self.path = path
        init_database(path)
        self.admin = AdminService(path)
        self.teaching = TeachingService(path)
        self.selector = SelectionService(path)
        self.catalog = CourseService(path)
        self.semesters = None

    def register(self, name, account, password, confirm_password=None):
        """学生注册（统一校验必填项、密码长度和确认密码）。"""
        clean_name = str(name or "").strip()
        clean_account = str(account or "").strip()
        raw_password = str(password or "")
        if not clean_name or not clean_account or not raw_password.strip():
            return False, "请填写姓名、账号和密码。"
        if len(raw_password.strip()) < MIN_PASSWORD_LENGTH:
            return False, f"密码去除首尾空格后长度至少需要 {MIN_PASSWORD_LENGTH} 位。"
        if confirm_password is not None and raw_password != str(confirm_password):
            return False, "两次输入的密码不一致。"
        return self.admin.create_user(clean_account, clean_name, "student", raw_password)

    def change_password(self, old_password, new_password):
        """修改当前登录账号的密码。"""
        return LoginService(self.path).change_password(self.account, old_password, new_password)

    def get_passed_records(self, student_id, before_term=None):
        """查询学生已通过的课程明细列表。"""
        with closing(get_connection(self.path)) as conn:
            rows = conn.execute(
                """
                SELECT a.semester_id, c.course_id, c.course_name, c.category, c.credits, a.score
                FROM academic_records a
                JOIN courses c ON c.course_id = a.course_id
                WHERE a.student_id = ? AND a.passed = 1
                  AND (? IS NULL OR a.semester_id < ?)
                ORDER BY a.semester_id, c.course_id
                """,
                (student_id, before_term, before_term),
            ).fetchall()
            return [dict(row) for row in rows]

    def authenticate(self, account,password):
        self.semesters = None
        result = LoginService(self.path).login(account,password)
        if not result["success"]:
            return None
        user = result["user"]
        self.account = user.username
        if user.role == "admin":
            self.semesters = SemesterService(self.path, user.user_id)
        self.student = getattr(user,"student_id",None)
        self.teacher_id = getattr(user,"teacher_id",None)
        self.term = self.progress(self.student)[0] if self.student else 1
        self.entered = None
        self.reload(class_term=self.term if self.student else None)
        return user.role

    def progress(self, student):
        return self.admin.get_progress(student)

    def reload(self, *, class_term=None):
        # 学生仅加载本人账号信息，避免把全量教师/管理员账号拉入内存
        if getattr(self, "student", None):
            users = self.admin.list_users(keyword=self.account)
            users = [u for u in users if u.username == self.account]
        else:
            users = self.admin.list_users()
        self.users = {u.username: (u.name, ROLES[u.role], u.get_unit() or u.department) for u in users}
        self.ids = {u.username: getattr(u, "student_id", u.user_id) for u in users}
        self.units = {u.username: getattr(u, "class_name", u.department) for u in users}
        self.courses = self.catalog.get_all_courses()
        self.course_index = {c.code: i for i, c in enumerate(self.courses)}
        by_code = {c.code: c for c in self.courses}
        for c in self.courses:
            c.prerequisite = c.get_prerequisite_text()
        self.classes = self.catalog.get_courses(semester_id=class_term)
        for t in self.classes:
            t.course = by_code[t.course_id]
            t.slots = t.get_slots_tuples()
        terms = self.admin.list_semesters()
        self.open_term = next((t["semester_id"] for t in terms if t["is_open"]), None)
        self.windows = {t["semester_id"]: (parse_datetime_text(t["start_time"]), parse_datetime_text(t["end_time"])) for t in terms}
        if self.student:
            self.audit = self.selector.graduation(self.student)
            self.credits = [(self.audit["earned"][cat], minimum)
                            for cat, minimum in CATEGORY_MIN_CREDITS.items()]

    def selection(self, mode, term, *, refresh=False):
        key = mode,term,self.is_open(term)
        entering = key != self.entered
        if entering:
            self.selector.enter_semester(self.student,term,mode)
            self.entered = key
        if entering or refresh:
            self.reload(class_term=term)
        ids = {t.class_id for t in self.selector.get_enrollments(self.student,term,mode)}
        self.picked = [t for t in self.classes if t.class_id in ids]
        self.states = self.selector.availability_for_term(self.student, term, self.classes, mode)
        self.pending = self.selector.pending_courses(self.student, term, mode, self.states)
        return self.picked

    def is_open(self,term):
        return self.selector.is_semester_open(term)

    def availability(self,section,mode):
        return self.states[section.class_id][0]

    def change_selection(self,section,mode,drop):
        try:
            if drop:
                result = self.selector.drop_course(self.student,section.class_id,mode)
            else:
                old = next((s.class_id for s in self.picked if s.course_id==section.course_id),None)
                result = self.selector.select_course(self.student,section.class_id,mode,replace_id=old)
        except GraduationError as exc:
            return False,str(exc)
        self.reload(class_term=section.term)
        return result

    def roster(self,section):
        return ScheduleService(self.path).get_class_roster(section.class_id)
