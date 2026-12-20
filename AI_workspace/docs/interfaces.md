# 后端使用与对接说明

> 模块范围：`AI_workspace/` 下的 `models/`、`database/`、`services/`、`tests/`  
> 负责成员：邹浩亮

---

## 1. 环境运行与测试

在 `AI_workspace/` 目录下执行：

```powershell
# 初始化 SQLite 数据库（可重复执行，不会清空已有数据）
python -m database.init_db

# 导入 data/ 目录下的 5 个 Excel 文件（空文件自动跳过）
python -m database.import_data

# 运行后端单元测试
python -m unittest discover -s tests -p "test_database.py" -v
python -m unittest discover -s tests -p "test_selection.py" -v
```

运行后生成的 `database/coursehub.db` 已在 `.gitignore` 中排除，请勿提交至仓库。

---

## 2. 模块职责一览

| 目录 / 文件 | 职责说明 |
|---|---|
| `models/` | 实体类：`User`、`Student`、`Teacher`、`Administrator`、`Course`、`ScheduleSlot`、`TeachingClass`、`Enrollment` |
| `database/schema.sql` | 数据表结构、外键约束及防重复选课唯一索引 |
| `database/connection.py` | SQLite 连接管理（开启外键、`busy_timeout` 与 WAL 模式，支持多实例共享访问） |
| `database/init_db.py` | 幂等建表，初始化默认培养方案、8 个学期及基础规则参数 |
| `database/import_data.py` | 基于 `openpyxl` 的 Excel 数据导入（兼容常见中英文表头，支持重复导入更新） |
| `services/login_service.py` | 加盐 SHA256 密码校验、身份识别、密码修改、小组成员查询及登录自动转正触发 |
| `services/course_service.py` | 课程、先修关系及教学班多条件查询（含实时正式已选人数统计） |
| `services/selection_service.py` | 模拟/正式选退课、开放时间与容量校验、预选自动转正（仅转开放学期、忽略容量、幂等防重） |
| `services/schedule_service.py` | 学生课表、教师课表、教学班名单及周课表条目生成 |
| `services/teaching_service.py` | 教师教学班创建、修改与删除（支持多上课时段，含容量与在选人数保护） |
| `services/admin_service.py` | 用户/课程维护、密码重置、学期选课时间配置（单学期开放）、规则管理与数据导入入口 |

---

## 3. 团队对接方式

### 3.1 数据与规则对接

- **数据导入**：将课程、培养方案、学生、教师及开课计划填入 `data/` 对应 `.xlsx` 文件后，执行 `python -m database.import_data` 即可入库。重复导入按主键更新，不会产生重复记录或覆盖已有选课数据。
- **规则接入**：`SelectionService` 已预留三个可选校验参数，规则模块完成后直接传入，无需改动选课核心流程：
  - `conflict_checker(selected_classes, new_class)` → 返回 `(has_conflict, message)`
  - `prerequisite_checker(passed_course_ids, target_course)` → 返回 `(ok, message)`
  - `credit_checker(selected_courses, new_course)` → 返回 `(ok, message)`

### 3.2 前端界面对接

联调时将 `windows/` 中对内存演示数据 `DemoData` 的调用替换为对应服务接口：

| 前端模块 | 对应服务类 | 主要调用方法 |
|---|---|---|
| 登录页 / 小组成员 | `LoginService` | `login()`、`change_password()`、`get_team_members()` |
| 学生选课与培养方案 | `CourseService`、`SelectionService` | `get_courses()`、`get_all_courses()`、`select_course()`、`drop_course()`、`get_class_availability()` |
| 学生与教师课表 / 名单 | `ScheduleService` | `get_student_schedule()`、`get_teacher_schedule()`、`get_class_roster()` |
| 教师教学班管理 | `TeachingService` | `create_teaching_class()`、`update_teaching_class()`、`delete_teaching_class()`、`get_teacher_classes()`、`get_roster()` |
| 管理员后台 | `AdminService` | `list_users()`、`create_user()`、`update_user()`、`delete_user()`、`create_course()`、`update_course()`、`list_semesters()`、`set_semester_window()`、`open_semester()`、`close_semester()`、`import_excel_directory()` |

**字段约定**：
- 选课模式 `mode` 同时接受 `"mock"` / `"模拟选课"` 与 `"formal"` / `"正式选课"`。
- 上课时段统一为 `(weekday, start_period, end_period, classroom)`，`weekday` 取值 `0`（周一）至 `6`（周日）。
- 教学班名单统一返回 `[(学号, 姓名, 专业班级), ...]`。
- 正式选课时间格式为 `YYYY-MM-DD HH:MM`。
- `TeachingClass` 提供 `number`、`teacher`、`term`、`enrolled` 属性及 `get_slots_tuples()`；`Course` 提供 `code`、`name`、`term` 属性及 `get_prerequisite_text()`。

---

## 4. 当前状态

- 已完成：实体模型、数据库建表与导入、核心服务层及 9 项单元测试（全部通过）。
- 待联调：`data/*.xlsx` 真实数据填充、`conflict_service.py` / `credit_service.py` / `prerequisite_service.py` 规则接入，以及 `windows/` 和 `main.py` 集成。
