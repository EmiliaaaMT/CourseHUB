这是一个大概的目录说明，有些文件并未列出（比如说readme）。

CourseHUB/\
│\
├── main.py                      # 程序启动入口\
├── config.py                    # 系统全局配置\
├── requirements.txt             # Python依赖库\
├── README.md                    # 项目说明\
├── .gitignore                   # Git忽略文件\
├── AI_workspace/                                   #此目录未在AIworkspace里面的目录说明README中说明 对于各自的AI来说，AI_workspace就是项目的根目录，所有内容在那里面修改。
│\
├── ui/                          # 前端界面\
│   ├── \_\_init\_\_.py\
│   ├── designer/                # Qt Designer原始设计文件\
│   │   ├── login.ui\
│   │   ├── student.ui\
│   │   ├── teacher.ui\
│   │   └── admin.ui\
│   └── generated/               # UI转换生成的Python文件\
│       ├── \_\_init\_\_.py\
│       ├── ui_login.py\
│       ├── ui_student.py\
│       ├── ui_teacher.py\
│       └── ui_admin.py\
│\
├── windows/                     # 窗口控制与事件绑定\
│   ├── \_\_init\_\_.py\
│   ├── login_window\.py\
│   ├── student_window\.py\
│   ├── teacher_window\.py\
│   └── admin_window\.py\
│\
├── models/                      # 实体类\
│   ├── \_\_init\_\_.py\
│   ├── user.py\
│   ├── student.py\
│   ├── teacher.py\
│   ├── admin.py\
│   ├── course.py\
│   └── teaching_class.py\
│\
├── services/                    # 核心业务逻辑\
│   ├── \_\_init\_\_.py\
│   ├── login_service.py         # 登录验证\
│   ├── selection_service.py     # 选课与退课\
│   ├── schedule_service.py      # 课程表生成\
│   ├── credit_service.py        # 学分计算\
│   ├── conflict_service.py      # 时间冲突检测\
│   └── prerequisite_service.py  # 先修课程检测\
│\
├── database/                    # 数据库管理\
│   ├── \_\_init\_\_.py\
│   ├── connection.py            # 数据库连接\
│   ├── init_db.py               # 初始化数据库\
│   ├── schema.sql               # 数据库表结构\
│   ├── import_data.py           # 原始数据导入\
│   └── coursehub.db             # SQLite数据库\
│\
├── data/                        # 原始数据\
│   ├── courses.xlsx             # 课程信息\
│   ├── training_plan.xlsx       # 培养方案及先修关系\
│   ├── teaching_plan.xlsx       # 教师开课计划\
│   ├── students.xlsx            # 学生信息\
│   └── teachers.xlsx            # 教师信息\
│\
├── resources/                   # 静态资源\
│   ├── images/                  # 图片\
│   ├── icons/                   # 图标\
│   └── styles/                  # QSS界面样式\
│\
├── docs/                        # 项目文档（项目说明文件夹）\
│   ├── requirements.md          # 功能需求说明\
│   ├── database_design.md       # 数据库设计说明\
│   ├── interfaces.md            # 模块接口说明\
│   └── user_manual.md           # 软件使用教程\
│\
└── tests/                       # 功能测试\
&#x20;   ├── test_selection.py\
&#x20;   ├── test_conflict.py\
&#x20;   └── test_credit.py