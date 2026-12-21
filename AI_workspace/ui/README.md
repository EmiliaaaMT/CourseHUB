# CourseHUB 前端界面

在 AI_workspace 运行 main.py 或 python -m windows。首次空库启动只创建管理员 `admin`，初始密码 `123456`。学生自行注册。操作会写入本地 SQLite，退出后保留。勿输入真实个人信息。

1. 管理员在数据导入页选取八学期教学班工作簿，预览后确认导入。在用户编辑页设置当前学期与已修课程。
2. 教师选择学期和课程，按不同班号分别添加教学班。
3. 学生切换学期，查看待修原因、预选、换班和学分核对。正式开放后重新登录，检查转正与教师名单。
4. 交互逻辑位于 windows，生成文件来自 ui/designer。旧截图仅供布局参考，测试窗口使用连接临时 SQLite 数据库的 Session。

## 注册、导入与结算

| 位置 | 用户操作和界面反馈 |
|---|---|
| 登录页 | 保留账号、密码和登录入口。新增“学生注册”，仅收集姓名、账号和密码，提示必填项和重复账号。成功后自动填入账号 |
| 管理员数据导入页 | 选择完整教学班工作簿，预览四张表的数量及错误位置，确认后显示各类导入结果。账号查阅表无需上传 |
| 管理员学期管理页 | “进入下个学期”按学生分别显示已结算与待处理结果。显示待处理学生的原学期、当前学分、缺口及原因，支持关闭选课后手动加课并只重试该生 |
| 最后一学期与重置 | 第 8 学期将推进按钮改为“结束第八学期”。“重置演示”单独放置，操作前明确显示受影响的学生和保留的数据 |

管理员的加课入口不改变学生端的开放状态。具体条件见[业务需求](../docs/requirements.md)，工作簿字段见[接口说明](../docs/interfaces.md)。

## 联调说明

- 空库没有教学班。导入完整班表后，教师可直接从课程库开设第一门课程，教学班列表和名单仅显示本人授课数据。
- 进入学期时尝试自动安排必修课。同一选课阶段内，重新进入自主选课页或点击刷新会更新教学班、余量和待修原因，不会替学生补选。正式选课开放期间，选课页每 20 秒刷新一次。
- 学分统计默认显示所选学期开始前已通过的课程。勾选毕业审核可计入全部已通过课程，包括第八学期的成绩。模拟及正式选课记录均不等于已通过。
- 普通先修要求在此前学期通过，允许同修的课程可在同学期通过或选中。同学期已经通过的课程不可重复选入。

## 自主选课与刷新

- `table_courses` 是两级 `QTreeWidget`。父节点显示课程名、编号、类别、学分及筛选后的班数。子节点显示教师、班号、上课时间、已选人数、容量、状态及操作。只有教学班行可打开详情。
- 搜索支持名称、编号和教师。可按类别、星期、学分与状态组合筛选。“可选”包含可换班的教学班。重建树时按课程编号恢复折叠状态，并尽量保留滚动位置。
- 点击“刷新”或返回“自主选课”会重读教学班。定时刷新仅在学生窗口可见、当前页为自主选课、上次读到正式选课已开放且没有模态对话框时执行。若管理员刚开放选课，手动刷新一次即可更新开放状态。
- “已选课程”仍是 `QTableWidget`，与选课树共用 `StudentWindow.controls` 生成状态和操作按钮。树控件测试用 `topLevelItem(i).child(j)` 取得教学班，再用 `itemWidget(child, 6)` 获取操作区。

## 界面截图（旧版布局参考）

[登录](preview/login.png) · [自主选课](preview/student.png) · [学生课表](preview/student_schedule.png) · [学分统计](preview/student_credits.png) · [教学班](preview/teacher.png) · [授课课表](preview/teacher_schedule.png) · [用户管理](preview/admin.png) · [学期管理](preview/admin_terms.png)

## 前端维护与联调

[登录窗口](../windows/login_window.py)包含注册弹窗，[管理员窗口](../windows/admin_window.py)包含工作簿预览、结算与加课弹窗。会话和身份切换由 [session.py](../windows/session.py) 对接服务。窗口公共控件见 [common.py](../windows/common.py)，界面标签见 [constants.py](../windows/constants.py)。

- `ui/designer` 内的四个表单可用 Qt Designer 编辑。更新后从 `AI_workspace` 运行下方命令重新生成 Python 文件。
- `windows` 负责窗口交互，`resources/styles/coursehub.qss` 管理公共样式。窗口标题、校徽和校色由 `windows/common.py` 与样式表统一设置。校徽来自 `resources/images/wut_emblem.png`，背景插画为 `resources/images/valley.svg`。
- 登录页的姓名与学号在 `windows/login_window.py` 维护。角色窗口隐藏旧侧栏团队占位控件。修改课程树结构时先编辑 `designer/student.ui`，再生成 `generated/ui_student.py`。

```powershell
$python = 'D:\Python_Envs\GISlanguage_task12\python.exe'
Get-ChildItem ui/designer/*.ui | ForEach-Object {
    & $python -m PyQt5.uic.pyuic "ui/designer/$($_.Name)" -o "ui/generated/ui_$($_.BaseName).py"
}
& $python -m unittest discover -s tests -p test_ui.py -v
```
