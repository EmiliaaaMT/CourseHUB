"""在项目根目录下运行 python -m windows。"""
import sqlite3
import sys
import traceback

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from .login_window import LoginWindow


def open_login():
    """双击启动时也能看到错误，并可在另一个窗口完成写入后重试。"""
    while True:
        try:
            return LoginWindow()
        except Exception as exc:
            traceback.print_exc()
            code = getattr(exc, "sqlite_errorcode", 0) or 0
            if code & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                hint = "数据库正忙，请等其他窗口完成操作后重试。"
            else:
                hint = "登录窗口启动失败，请检查下方错误信息。"
            choice = QMessageBox.critical(
                None, "CourseHUB 启动失败", f"{hint}\n\n{type(exc).__name__}: {exc}",
                QMessageBox.Retry | QMessageBox.Cancel, QMessageBox.Retry)
            if choice != QMessageBox.Retry:
                return None


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    QApplication.setAttribute(Qt.AA_DisableWindowContextHelpButton)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    login = open_login()
    if login is None:
        sys.exit(1)
    login.show()
    sys.exit(app.exec_())
