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
- CourseService.get_all_courses() 返回课程列表，get_courses() 返回教学班。TeachingService.create_teaching_class(course_id,teacher_id,semester_id,class_number,capacity,slots) 返回成功标志、消息、班级编号。slots 为星期索引 0–6、起止节次 1–12、地点组成的元组列表。每个班独立调用。update_teaching_class 修改班号、容量及时间地点。
- SelectionService.enter_semester(student_id,semester_id,mode="mock",now=None) 按学期自动选必修，返回待修编号到原因的字典。正式模式仅开放期执行。请勿在查询课表时触发选课。
- select_course(student_id,class_id,mode="mock",replace_id=None) 按关键字传入原教学班编号进行换班。drop_course(student_id,class_id,mode="mock") 退课。通常返回 (bool,str)，阻碍毕业或破坏同修时抛出 services.rules.GraduationError，窗口捕获并提示。原有可选冲突、先修、学分检查回调在内置规则之后执行。
- check_minimum(student_id,semester_id,mode="formal") 按学期核对最低学分并返回结果和说明。第 1–6 学期最低 15 学分，第 7、8 学期应跳过最低学分检查。graduation(student_id) 返回 eligible、total、earned、remaining、missing。ScheduleService 提供 get_student_schedule、get_teacher_schedule 和 get_class_roster。

## 规则接口

- services.conflict_service.check_conflict(selected_classes, new_class) 接收教学班列表和目标教学班，返回 (是否冲突, 原因)。检查同学期全部时段，包含起止节次。check_teaching_slots 检查开课和调课占用。
- services.credit_service.calculate_credits(courses) 接受课程或带课程的教学班，按编号去重，返回学分总和。check_credits(selected_courses, new_course) 返回 (是否满足上限, 原因)。
- services.prerequisite_service.check_prerequisites(db, student, target, selected) 以当前连接、学号、目标教学班和同模式已选教学班检查通过与同修要求。返回 (是否允许, 原因)。
- SelectionService.availability_for_term(student_id, semester_id, classes, mode) 返回按班级编号索引的 (状态, 说明)。选课和正式确认在事务内重新检查。AdminService.get_progress(student) 返回 (当前学期, 已修编号集合)。

## 窗口层（前端）

windows.session.Session 连接真实服务。界面测试使用独立临时 SQLite 库。示例调用如下。

```python
from services.admin_service import AdminService
from services.selection_service import SelectionService

admin = AdminService()
report = admin.import_electives("data/CourseHUB_全校选修课程清单.xlsx")
pending = SelectionService().enter_semester("20240001", 1, "mock")
```

回归时覆盖清单重复导入、课程换班、退选再登录、同修、待修、学分上限及三角色页面。

SelectionService.confirm_semester(student_id,semester_id,now=None) 在开放期确认正式课表，返回 (bool,str)。第 1–6 学期须满足 15–35 学分，第 7、8 学期仅检查 35 学分上限，其他选课条件不变。confirmed(student_id,semester_id) 返回确认状态。

check_minimum 在第 7、8 学期返回通过并提示“不设最低学分要求”。confirm_semester 仍校验开放时间、学分上限、先修及冲突。
