# CourseHUB 目录说明

**开发、运行和测试都从 [AI_workspace](../AI_workspace/README.md) 开始。** 仓库根目录还保留早期同名文件，当前程序入口是 [AI_workspace/main.py](../AI_workspace/main.py)。完整文件树见[协作指南](../AI_workspace/AGENTS.md#项目目录结构)。

```text
CourseHUB/
├── README.md                 项目总览、版本记录与文档入口
├── .gitignore                全仓库共用的忽略规则
├── docs/                     目录说明、开发人员必读和工作文档入口
├── AI_workspace/             当前开发与运行目录
│   ├── main.py               程序入口
│   ├── config.py             学分规则
│   ├── requirements.txt      Python 依赖
│   ├── README.md             项目说明
│   ├── AGENTS.md             详细文件树与协作分工
│   ├── data/                 内置培养方案和全校选修课原始清单
│   ├── database/             建表、初始化、连接、Excel 导入
│   ├── models/               用户、课程、教学班等实体
│   ├── services/             开课、选退、学分、逐人结算等业务
│   ├── windows/              登录注册、三端窗口及服务对接
│   ├── ui/                   Qt 表单、生成代码、前端说明和旧版截图
│   ├── resources/            图标、图片、样式
│   ├── docs/                 当前需求、接口、操作手册及版本说明
│   └── tests/                数据库、选课、学分、冲突和界面测试
└── …                         根目录保留的早期代码和资源
```

## 数据文件从哪里来

| 文件 | 来源与用途 |
|---|---|
| [gis2024.json](../AI_workspace/data/gis2024.json) | 随仓库提供，首次初始化时自动写入培养方案和直接先修关系。 |
| [CourseHUB_全校选修课程清单.xlsx](../AI_workspace/data/CourseHUB_全校选修课程清单.xlsx) | 随仓库提供，供排课脚本读取。也可单独维护公共课程资料。 |
| `CourseHUB_八学期教学班.xlsx` | 排课脚本生成，管理员在“数据导入”选择这一份文件。 |
| `CourseHUB_教师及管理员账号.xlsx` | 排课脚本生成，仅供查阅初始账号。 |
| `AI_workspace/database/coursehub.db` | 本地首次启动时创建，Git 忽略。已有库启动时保留原数据。 |

无需分别准备学生、教师、课程、培养方案和教师开课计划五份表。

[本次版本更新](../AI_workspace/docs/版本更新说明.md) · [开发人员必读](docs（开发人员必读）.md) · [排课规则](../AI_workspace/docs/模拟数据生成规则.md)
