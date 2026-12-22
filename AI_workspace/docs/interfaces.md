# 前后端对接

在 AI_workspace 下执行以下命令。界面入口是 main.py 或 python -m windows。测试使用独立临时库。

```powershell
$python = 'D:\Python_Envs\GISlanguage_task12\python.exe'
& $python main.py
& $python -m unittest discover -s tests
```

## 文件与服务约定

### 管理员导入的工作簿

`CourseHUB_八学期教学班.xlsx` 包含下列四张工作表。公共课程随班表一并提供，避免管理员再导入原始清单。生成端和导入端共用下列表名和字段，列名定义见 `database.import_data.SHEETS`。

| 工作表 | 每行内容 | 关联与校验 |
|---|---|---|
| 公共课程 | 课程编号、课程名称、课程类别、原课程归属（2024-2027级）、开课学院、学分、总学时、分类依据、原表行号 | 沿用原清单字段，按编号关联 200 门公共课。68 门方案课程由内置清单提供 |
| 教师 | 教师账号、姓名、学院、教师类别 | 账号唯一，教师类别区分培养方案教师与公共课教师 |
| 教学班 | 教学班编号、课程编号、课程名称、学期、班号、教师账号、容量 | 教学班编号唯一，课程编号、学期、班号组合也唯一。课程名只用于核对 |
| 上课时段 | 教学班编号、星期、开始节次、结束节次、教室 | 每个每周时段一行。同一教学班可对应两行，不重复建班 |

编号、账号、班号使用文本，保留前导零。教学班编号沿用 `课程编号-S学期-班号`，如 `10104111008-S3-01`。Excel 中星期采用 1–5 表示周一到周五，写入服务时转换为 0–4。节次按原值传入。

1. 预览只读。校验工作表名、列名、编号、教师关联、开课周期、时段和容量。按[排课验收表](模拟数据生成规则.md)核对基准文件。
2. 确认时按公共课程、教师、教学班、时段的顺序写入。遇到缺失关联或冲突，报告工作表、行号、对象编号和原因，不留下没有时段的班或未完成的关联记录。
3. 同一文件再次导入时，相同记录跳过，缺失记录补入。与现有手工排课、账号身份或选课数据冲突时保留原记录并提示，不能用整表替换。分别汇总新增、跳过及冲突数量。
4. `database.import_data.read_workbook(content)` 解析文件字节。`import_workbook(path, actor, tables, preview=True)` 接收数据库路径、管理员用户编号和解析结果，默认在内存快照上预检。确认时传 `preview=False`。返回按表统计的 added、skipped、conflicts 和错误列表 errors。有冲突整份回滚。旧版 `import_electives` 拒绝多表工作簿。

### 演示账号查阅表

`CourseHUB_教师及管理员账号.xlsx` 单独生成，每个账号一行，字段为角色、姓名、账号、初始密码、所属学院或部门。名单覆盖全部教师及唯一管理员，教师账号与“教师”表逐一匹配。只供演示查阅，不作为管理员导入文件，不包含学生信息、数据库密码哈希或用户修改后的密码。

### 注册与管理员结算

- `Session.register(name, account, password)` 返回成功标志和提示。服务端固定学生身份，校验账号唯一性，一并建立用户和学生记录。登录复用当前身份验证流程。
- 管理员登录后通过 `session.semesters` 调用 `services.admin_service.SemesterService`。`advance(term)` 关闭该期并逐人结算，`roster(term)` 查名单，`add_class(student, term, class_id)` 为待处理学生加课，`settle(student, term)` 重试一人，`reset()` 重置本届演示。学生参数为学号。
- 学生选课和确认接口继续限制在开放期。管理员结算、关窗后手动加课需单独校验管理员身份，按指定学生与原学期复用业务校验，不放宽学生端权限。
- 批量结算返回每位学生的处理结果、学分和原因。管理员处理不足学分的学生时只重试该生原学期的记录。验收时检查重复点击、部分成功和新学期已开放三种情况。

## 数据库与管理端（现有接口）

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

| 测试文件 | 主要覆盖范围 |
|---|---|
| [test_database.py](../tests/test_database.py) | 初始化、完整工作簿的预检与确认、账号冲突、重复导入、回滚及八学期流程 |
| [test_selection.py](../tests/test_selection.py) | 登录转正、跨年补修、逐人结算、关窗加课与演示重置 |
| [test_ui.py](../tests/test_ui.py) | 注册、窗口跳转、选课树与结算弹窗 |
| [test_credit.py](../tests/test_credit.py) | 学期学分边界及毕业审核 |
| [test_conflict.py](../tests/test_conflict.py) | 教师、教室及学生课表冲突 |

完整导入测试在内存中构造班表样本。拿到排课脚本生成的文件后，另按[模拟数据生成规则](模拟数据生成规则.md)核对八学期班数，再通过管理员端预检和导入。

在临时库验证新教师首次开课、跨窗口刷新待修原因、筛选后保持折叠、换班失败保留原班、同学期已通过课程禁止重选、未来通过记录不能满足先修，以及第八学期学业进度与毕业审核的差异。界面控件与操作见[前端说明](../ui/README.md)。
