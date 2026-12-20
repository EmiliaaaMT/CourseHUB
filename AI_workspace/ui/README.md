# CourseHUB 界面演示

在 `AI_workspace` 目录内，使用项目的 Python 3.11 环境执行以下命令。界面依赖 PyQt5，工作簿预览还需 openpyxl。

```powershell
python -m windows
```

登录页点击身份即可填入演示账号，再点“登录”。退出登录可切换角色，退出程序后演示数据重置。

| 身份 | 账号 | 可体验的操作 |
| --- | --- | --- |
| 学生 | 20240001 | 八学期切换、选退课、课表、培养方案和学分 |
| 教师 | T001 | 新建或修改教学班、添加多个时段、查询课表和名单 |
| 管理员 | admin | 编辑用户及课程、设置选课时段、预览 Excel |

三个示例账号的演示密码均为 `demo`。请勿在演示界面输入真实密码。

## 体验流程

1. 使用学生账号进入第 3 学期，在模拟选课中预选 GIS 程序设计语言 01 班。我的课表会同时显示周一和周四的课程，退选后两处都会移除。
2. 退出登录，切换到管理员，在学期管理中确认起止时间包含当前时间，开放第 3 学期。
3. 再次使用学生账号，将右上角模式切换为正式选课，选择该教学班。
4. 用教师账号查看 01 班名单，核对新增的学生。模拟选课和正式选课在本次演示中分开记录。

## 界面截图

[登录](preview/login.png) · [自主选课](preview/student.png) · [学生课表](preview/student_schedule.png) · [学分统计](preview/student_credits.png) · [教学班](preview/teacher.png) · [授课课表](preview/teacher_schedule.png) · [用户管理](preview/admin.png) · [学期管理](preview/admin_terms.png)

## 前端维护与联调

- `ui/designer` 内的四个表单可用 Qt Designer 编辑。更新后从 `AI_workspace` 运行下方命令重新生成 Python 文件。
- `windows` 负责窗口交互，`resources/styles/coursehub.qss` 管理公共样式。图标和插画使用本地 SVG。
- `windows/demo.py` 提供内存中的示例数据。课程状态、学分进度和名单用于检查展示效果，新增用户不会创建可登录账号。导入页仅预览首张工作表的前 20 行、前 12 列。
- 正式联调时需用 services 替换示例数据与登录逻辑。真实身份认证、持久化、预选自动转正、先修与学分校验、时间冲突判定、Excel 入库均由业务层提供。项目入口由负责人集成。
- 项目组姓名来自项目 README。学号待确认后补入三个角色的侧栏和个人信息页。

```powershell
Get-ChildItem ui/designer/*.ui | ForEach-Object {
    python -m PyQt5.uic.pyuic "ui/designer/$($_.Name)" -o "ui/generated/ui_$($_.BaseName).py"
}
python -m unittest discover -s tests -p test_ui.py -v
```
