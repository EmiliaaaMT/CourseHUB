先查看[版本更新说明](../AI_workspace/docs/版本更新说明.md)和[目录说明](目录说明README.md)，再根据任务查阅下列文档。

当前代码与工作文档统一维护在 [AI_workspace](../AI_workspace/README.md)。从该目录运行程序与测试，无需重复复制到项目根目录。

- 调整界面时查阅[前端说明](../AI_workspace/ui/README.md)，区分自主选课树和已选课程表。
- 调整业务逻辑时核对[当前需求](../AI_workspace/docs/requirements.md)和[接口约定](../AI_workspace/docs/interfaces.md)，区分进入学期与只读刷新、学期进度与毕业审核。
- 生成班表时遵循[模拟数据生成规则](../AI_workspace/docs/模拟数据生成规则.md)，核对四张工作表的表头和关联编号。账号查阅表无需导入。
- 联调时按[协作指南](../AI_workspace/AGENTS.md)分工，使用临时库测试重复导入、学生注册、跨年补修、逐人结算和重置。

使用 AI 协作时请说明自己的职责和本次修改范围，避免改动其他成员负责的模块。
