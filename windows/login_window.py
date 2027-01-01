"""统一登录界面。演示账号不使用真实用户信息。"""
from PyQt5 import QtWidgets as QtW
from PyQt5.QtCore import Qt

from config import MIN_PASSWORD_LENGTH, TEAM_MEMBERS
from ui.generated.ui_login import Ui_LoginWindow
from .admin_window import AdminWindow
from .common import button, fit_screen, icon, style
from .student_window import StudentWindow
from .teacher_window import TeacherWindow

WINDOWS = {"student": StudentWindow, "teacher": TeacherWindow, "admin": AdminWindow}


class RegistrationDialog(QtW.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("学生注册")
        self.setMinimumWidth(390)
        form = QtW.QFormLayout(self)
        form.setContentsMargins(24, 24, 24, 24)
        form.setSpacing(12)
        self.name = QtW.QLineEdit()
        self.account = QtW.QLineEdit()
        self.password = QtW.QLineEdit()
        self.password.setEchoMode(QtW.QLineEdit.Password)
        self.password.setPlaceholderText(f"至少 {MIN_PASSWORD_LENGTH} 位")
        self.confirm_password = QtW.QLineEdit()
        self.confirm_password.setEchoMode(QtW.QLineEdit.Password)
        self.error = QtW.QLabel()
        self.error.setObjectName("label_error")
        form.addRow("姓名", self.name)
        form.addRow("账号", self.account)
        form.addRow("密码", self.password)
        form.addRow("确认密码", self.confirm_password)
        form.addRow(self.error)
        self.submit = button("注册并返回登录", self.save, "primary")
        form.addRow(self.submit)

    def save(self):
        ok, message = self.parent().data.register(
            self.name.text(),
            self.account.text(),
            self.password.text(),
            self.confirm_password.text(),
        )
        if not ok:
            self.error.setText(message)
            return
        self.accept()


class LoginWindow(QtW.QWidget, Ui_LoginWindow):
    def __init__(self, data=None):
        super().__init__()
        self.setupUi(self)
        if data is None:
            from .session import Session
            data = Session()
        self.data = data
        self.session = None
        style(self, cover=True)
        team_lines = ["项目开发团队"] + [f"{member_name}    {member_id}" for member_name, member_id in TEAM_MEMBERS]
        self.team = QtW.QLabel("\n".join(team_lines))
        self.team.setStyleSheet("color: #004581; font-size: 13px; background: rgba(255,255,255,220); padding: 10px; border-radius: 8px;")
        panel = QtW.QVBoxLayout(self.frame_reserve)
        panel.setContentsMargins(0, 0, 0, 0)
        panel.addWidget(self.team, 0, Qt.AlignLeft | Qt.AlignTop)
        self.frame_signin.setFixedWidth(366)
        self.frame_reserve.setMinimumHeight(116)
        self.layout_cover.setContentsMargins(24, 24, 24, 24)
        self.layout_signin.setContentsMargins(32, 10, 32, 10)
        self.layout_signin.setSpacing(8)
        self.setMinimumSize(720, 450)
        fit_screen(self, 900, 550)
        self.edit_username.addAction(icon("profile"), QtW.QLineEdit.LeadingPosition)
        self.edit_password.addAction(icon("lock"), QtW.QLineEdit.LeadingPosition)
        eye = self.edit_password.addAction(icon("eye"), QtW.QLineEdit.TrailingPosition)
        eye.setToolTip("显示或隐藏密码")
        eye.triggered.connect(self.toggle_password)
        self.edit_username.returnPressed.connect(self.edit_password.setFocus)
        self.edit_password.returnPressed.connect(self.login)
        self.btn_login.clicked.connect(self.login)
        self.btn_exit.clicked.connect(self.close)
        self.btn_register = self.btn_student
        self.btn_register.setText("学生注册")
        self.btn_register.clicked.connect(self.register)
        self.btn_teacher.hide()
        self.btn_admin.hide()
        self.label_hint.setText("使用你的 CourseHUB 账号登录")
        self.label_demo.setText("还没有学生账号？")

    def register(self):
        dialog = RegistrationDialog(self)
        if dialog.exec_():
            self.edit_username.setText(dialog.account.text().strip())
            self.edit_password.clear()
            self.edit_password.setFocus()
            self.label_error.clear()
            self.label_demo.setText("注册成功，请输入密码登录。")
        dialog.deleteLater()

    def toggle_password(self):
        edit = self.edit_password
        edit.setEchoMode(edit.Normal if edit.echoMode() == edit.Password else edit.Password)

    def login(self):
        account = self.edit_username.text().strip()
        password = self.edit_password.text()
        if not account or not password:
            self.label_error.setText("请填写账号和密码。")
            return
        role = self.data.authenticate(account, password)
        if not role:
            self.label_error.setText("账号或密码有误。")
            return
        self.session = WINDOWS[role](self.data)
        self.session.logged_out.connect(self.back)
        self.session.show()
        self.hide()

    def back(self):
        self.data.semesters = None
        self.edit_password.clear()
        self.edit_password.setEchoMode(QtW.QLineEdit.Password)
        self.label_error.clear()
        self.session.deleteLater()
        self.session = None
        self.show()
        self.edit_username.setFocus()
