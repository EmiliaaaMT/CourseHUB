# CourseHUB 数据库界面

在 AI_workspace 运行 main.py 或 python -m windows。首次空库启动创建示例账号 admin、T001、20240001，初始密码 demo。操作会写入本地 SQLite，退出后保留。勿输入真实个人信息。

1. 管理员在数据导入页选取全校选修清单，预览后确认导入。在用户编辑页设置当前学期与已修课程。
2. 教师选择学期和课程，按不同班号分别添加教学班。
3. 学生切换学期，查看待修原因、预选、换班和学分核对。正式开放后重新登录，检查转正与教师名单。
4. 交互逻辑位于 windows，生成文件来自 ui/designer。旧截图仅供布局参考，测试窗口使用连接临时 SQLite 数据库的 Session。

## 界面截图

[登录](preview/login.png) · [自主选课](preview/student.png) · [学生课表](preview/student_schedule.png) · [学分统计](preview/student_credits.png) · [教学班](preview/teacher.png) · [授课课表](preview/teacher_schedule.png) · [用户管理](preview/admin.png) · [学期管理](preview/admin_terms.png)

## 前端维护与联调

- `ui/designer` 内的四个表单可用 Qt Designer 编辑。更新后从 `AI_workspace` 运行下方命令重新生成 Python 文件。
- `windows` 负责窗口交互，`resources/styles/coursehub.qss` 管理公共样式。图标和插画使用本地 SVG。
- 项目组姓名来自项目 README。学号待确认后补入三个角色的侧栏和个人信息页。

```powershell
Get-ChildItem ui/designer/*.ui | ForEach-Object {
    python -m PyQt5.uic.pyuic "ui/designer/$($_.Name)" -o "ui/generated/ui_$($_.BaseName).py"
}
python -m unittest discover -s tests -p test_ui.py -v
```
