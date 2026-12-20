# 前后端对接

在 AI_workspace 下执行以下命令。界面入口是 main.py 或 python -m windows。测试使用独立临时库。

```powershell
$python = 'D:\Python_Envs\GISlanguage_task12\python.exe'
& $python main.py
& $python -m unittest discover -s tests
```

## 数据库与管理端（后端）

- init_database(db_path=None) 返回数据库路径。可先执行 python -m database.init_db。窗口启动会自动调用。
- AdminService.import_electives(path) 接收单个 xlsx 路径，返回 inserted、updated、failed 整数和 errors 字符串列表。失败行可与成功行共存，文件级失败时显示 errors。旧目录批量导入接口已移除。
- 首张表按列名匹配，必填为课程编号、课程名称、课程类别、原课程归属（2024-2027级）、开课学院、学分、总学时。分类依据和原表行号可选。学分正数，学时和原行号正整数。编号按文本保存。文件内同编号首次有效行生效，其后计失败。
- AdminService.list_users/create_user/update_user/delete_user 维护账号，set_progress(student, term, completed) 设置学号、1–8 学期及完整已修编号集合。传入空集合取消全部已修。使用学生学号而非用户名。
- create_course/update_course 保留 prerequisite_ids 参数，更新时 None 保留，空列表清空。relations(code, reverse=False, direct=False) 返回编号集合，reverse=True 查后修，direct=True 只查一层。拒绝自环和循环。
- set_semester_window、open_semester、close_semester 使用学期编号和本地时间，格式为 YYYY-MM-DD HH:mm。

## 选课与规则（负责人和后端）

- LoginService.login(username,password) 返回 success、user、role、message、promotion。学生登录自动转正，无容量限制。重复登录不重复写入。
- CourseService.get_all_courses() 返回课程列表，get_courses() 返回教学班。TeachingService.create_teaching_class(course_id,teacher_id,semester_id,class_number,capacity,slots) 返回成功标志、消息、班级编号。slots 为星期索引 0–6、起止节次 1–12、地点组成的元组列表。每个班独立调用。新建对话框打开前调用 Session.reload()，候选课程来自完整课程库。仅教学班列表、本人课表与名单按当前教师筛选。update_teaching_class 修改班号、容量及时间地点。
- SelectionService.enter_semester(student_id,semester_id,mode="mock",now=None) 按学期自动选必修，返回待修编号到原因的字典。正式模式仅开放期执行。请勿在查询课表时触发选课。
- `SelectionService.pending_courses(student_id, semester_id, mode, states)` 只读计算待修原因。传入同一学生、学期和模式下 `availability_for_term` 的结果，返回以**课程编号**为键的原因字典。已有可选班但尚未选中的必修仍在待修中，选上后移除。正式模式未开放时返回空字典。
- select_course(student_id,class_id,mode="mock",replace_id=None) 按关键字传入原教学班编号进行换班。drop_course(student_id,class_id,mode="mock") 退课。通常返回 (bool,str)，阻碍毕业或破坏同修时抛出 services.rules.GraduationError，窗口捕获并提示。原有可选冲突、先修、学分检查回调在内置规则之后执行。
- check_minimum(student_id,semester_id,mode="formal") 按学期核对最低学分并返回结果和说明。第 1–6 学期最低 15 学分，第 7、8 学期应跳过最低学分检查。ScheduleService 提供 get_student_schedule、get_teacher_schedule 和 get_class_roster。
- `SelectionService.confirm_semester(student_id, semester_id, now=None)` 在开放期校验学分、先修和冲突，返回 `(bool, str)`。第 7、8 学期仍检查 35 学分上限。`confirmed(student_id, semester_id)` 返回确认状态。

## 学期与修读记录

| 接口 | 返回值 |
|---|---|
| `services.prerequisite_service.passed(db, student, before_term=None)` | 已通过的课程编号集合 |
| `services.credit_service.graduation(db, student, before_term=None)` | 毕业审核字典，包含 `eligible`、`total`、`earned`、`remaining`、`missing` |
| `SelectionService.graduation(student_id, before_term=None)` | 使用服务所连接的数据库，返回同一格式 |

`before_term` 为整数或 `None`。传入 T 时只统计学期编号小于 T 的通过记录。省略参数或传入 `None` 时查询所有学期。普通先修使用 T，目标课查重和允许同修的通过记录使用 T + 1。允许同修的基础课还可由同学期、同模式的已选记录满足。

## 规则接口

- services.conflict_service.check_conflict(selected_classes, new_class) 接收教学班列表和目标教学班，返回 (是否冲突, 原因)。检查同学期全部时段，包含起止节次。check_teaching_slots 检查开课和调课占用。
- services.credit_service.calculate_credits(courses) 接受课程或带课程的教学班，按编号去重，返回学分总和。check_credits(selected_courses, new_course) 返回 (是否满足上限, 原因)。
- services.prerequisite_service.check_prerequisites(db, student, target, selected) 以当前连接、学号、目标教学班和同模式已选教学班检查通过与同修要求。返回 (是否允许, 原因)。
- SelectionService.availability_for_term(student_id, semester_id, classes, mode) 返回按班级编号索引的 (状态, 说明)。选课和正式确认在事务内重新检查。AdminService.get_progress(student) 返回 (当前学期, 已修编号集合)。

## 窗口层（前端）

学生端调用 `windows.session.Session.selection(mode, term, *, refresh=False)`，返回已选教学班列表，并更新 `picked`、`states` 和 `pending`。窗口传入“模拟选课”或“正式选课”，服务层也支持 `mock` 和 `formal`。

1. 首次进入或模式、学期、开放状态变化时，调用 `enter_semester` 尝试安排必修，再加载最新数据。
2. 状态不变时，`refresh=True` 重新读取课程和教学班，不触发自动选课。只需查询待修原因时直接使用 `pending_courses`。
3. `states[class_id]` 保存教学班状态和说明，`pending[course_id]` 保存课程待修原因。不要将两个编号混用。

以下示例使用已登录学生的 `session`，只读取数据。

```python
selector = session.selector
student, term = session.student, 8
classes = session.catalog.get_courses(semester_id=term)
states = selector.availability_for_term(student, term, classes, "mock")
pending = selector.pending_courses(student, term, "mock", states)
progress = selector.graduation(student, before_term=term)  # 第一至第七学期
audit = selector.graduation(student)                     # 包含第八学期
```

## 联调检查

在临时库验证新教师首次开课、跨窗口刷新待修原因、筛选后保持折叠、换班失败保留原班、同学期已通过课程禁止重选、未来通过记录不能满足先修，以及第八学期学业进度与毕业审核的差异。界面控件与操作见[前端说明](../ui/README.md)。
