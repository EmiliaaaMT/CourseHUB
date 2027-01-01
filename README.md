# CourseHUB · 高校学生选课管理系统

CourseHUB 是武汉理工大学《GIS 程序设计语言》课程实验项目。系统基于地理信息科学专业 2024 版培养方案，用 Python、PyQt5 和 SQLite 模拟从第一学期选课到毕业审核的完整过程。

- **学生**可预选八学期课程、换班、查看课表和学分缺口。
- **教师**可开班、调课，导出授课课表和学生名单。
- **管理员**可导入班表、维护课程与先修关系、开放正式选课并逐人结算。

## 快速启动

在 Windows 下使用 Python 3.11，在仓库根目录打开 PowerShell。

```powershell
python -m pip install -r requirements.txt
python main.py
```

首次启动会创建本地数据库，初始化管理员和 68 门方案课程。用[使用手册](docs/user_manual.md)中的演示账号登录，在「数据导入」选择 [八学期教学班.xlsx](data/CourseHUB_八学期教学班.xlsx)，预检通过后确认导入。学生可在登录页自行注册。

已有数据库无需重复导入。教学班、选课记录和学业进度保存在本机 `database/coursehub.db`，不会随 Git 同步。请仅使用模拟身份和数据。

[文档导航](docs/README.md) · [开发与测试](docs/interfaces.md) · [功能讨论与设想](docs/功能讨论与设想.md)
