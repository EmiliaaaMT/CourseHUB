"""把 SQLite 服务适配到现有窗口。"""
from database.init_db import init_database
from services.admin_service import AdminService
from services.course_service import CourseService
from services.login_service import LoginService
from services.schedule_service import ScheduleService
from services.selection_service import SelectionService, parse_datetime_text
from services.teaching_service import TeachingService
from services.prerequisite_service import GraduationError
from models.course import CATEGORY_MIN_CREDITS
from .constants import ROLES, ACCOUNTS


class Session:
    def __init__(self, path=None):
        self.path = path
        init_database(path)
        self.admin = AdminService(path)
        self.teaching = TeachingService(path)
        self.selector = SelectionService(path)
        self.catalog = CourseService(path)
        if not self.admin.list_users():
            for role, code in ACCOUNTS.items():
                self.admin.create_user(code, "示例" + ROLES[role], role)
            for i,c in enumerate(self.catalog.get_all_courses()):
                if c.term == 1 and c.category != "专业选修":
                    start = i % 5 * 2 + 1
                    self.teaching.create_teaching_class(c.code,ACCOUNTS["teacher"],1,"01",60,
                                                        [(i//5,start,start+1,"示例教室")])

    def authenticate(self, account,password):
        result = LoginService(self.path).login(account,password)
        if not result["success"]:
            return None
        user = result["user"]
        self.account = account
        self.student = getattr(user,"student_id",None)
        self.teacher_id = getattr(user,"teacher_id",None)
        self.term = self.progress(self.student)[0] if self.student else 1
        self.entered = None
        self.reload()
        return user.role

    def progress(self, student):
        return self.admin.get_progress(student)

    def reload(self):
        users = self.admin.list_users()
        self.users = {u.username:(u.name,ROLES[u.role],u.get_unit() or u.department) for u in users}
        self.ids = {u.username:getattr(u,"student_id",u.user_id) for u in users}
        self.units = {u.username:getattr(u,"class_name",u.department) for u in users}
        self.courses = self.catalog.get_all_courses()
        by_code = {c.code:c for c in self.courses}
        for c in self.courses:
            c.prerequisite = c.get_prerequisite_text()
        self.classes = self.catalog.get_courses()
        for t in self.classes:
            t.course = by_code[t.course_id]
            t.slots = t.get_slots_tuples()
        terms = self.admin.list_semesters()
        self.open_term = next((t["semester_id"] for t in terms if t["is_open"]),None)
        self.windows = {t["semester_id"]:(parse_datetime_text(t["start_time"]),parse_datetime_text(t["end_time"])) for t in terms}
        if self.student:
            self.audit = self.selector.graduation(self.student)
            self.credits = [(self.audit["earned"][cat],minimum)
                            for cat,minimum in CATEGORY_MIN_CREDITS.items()]

    def selection(self, mode, term, *, refresh=False):
        key = mode,term,self.is_open(term)
        entering = key != self.entered
        if entering:
            self.selector.enter_semester(self.student,term,mode)
            self.entered = key
        if entering or refresh:
            self.reload()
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
        self.reload()
        return result

    def roster(self,section):
        return ScheduleService(self.path).get_class_roster(section.class_id)
