# 业务扩展、模型与工作流

## 扩展原则：业务逻辑与原子能力优先

接入业务时，先维护业务逻辑、模块关系和完整原子能力，让 AI 按当前需求组合。无需为每种未来需求人工预设计工作流，也不应只提供按人类预想用途包装的高层工具。已有模块工具是已验证组合的沉淀，不能替代底层原子能力的发现与重新组合。

声明式流程是组合结果的执行表达。模型能力进化后，可以在保留业务规则、工具契约和运行时约束的前提下改进理解与组合方式，减少人工逐个重做业务工作流的负担。模型升级仍需兼容性和业务验证。

“通过业务逻辑开发、无需读取业务源码”适用于已接入的能力范围；缺少原子工具时须报告能力缺口，交给独立工具维护任务补齐。首版没有自动读源码造工具的功能，默认演示模型也没有通用规划能力。

## 新业务模块

用工厂在 input 树任意节点下新增模块。稳定 ID 不随重命名或移动改变；工具映射及关系引用 ID。非叶子填写职责/边界/子摘要/展开条件，叶子填写目的/术语/输入输出/前置条件/规则/不变量/状态/流程/技术说明/受控实现引用/版本对应/三类样例。说明不等于可执行业务校验。

两种查询职责：`Factory.query(mode='business')` 返回摘要供理解展开；management 模式供结构检查。输入模块采用有界队列展开子树和图邻居。语义搜索扩展接口 `adapters.models.SemanticSearch`，默认没有向量实现。

业务树和图的变更由工厂事务统一执行。最小新增例：

```json
{
  "expected_revision": 1,
  "operations": [{"op":"add","entity":"node","id":"new-leaf","value":{"kind":"input","name":"新业务","parent_id":"project","summary":"待完善的业务说明"}}]
}
```

修改、移动、删除、归档必须提供实体 `expected_version`；批次还检查全局 revision。关系用 link/unlink；删除有引用的节点时返回引用，不自动级联。可先审查解除关系与工具映射，也可 archive 保留稳定 ID。工作流及活动任务引用同样阻止静默删除。

## 新原子能力与业务策略

`business/tools/registry.py` 是独立维护的实现白名单，不是模型可修改的数据区域。原子工具应完成一个完整一致的业务动作，在实现中校验所有强制规则；不能要求模型组合底层数据库操作维护一致性。工具契约包含 Schema、前后置、权限/副作用、幂等、重试/超时、并发、错误、补偿、不可逆和环境。

维护新工具需要单独修改 business 实现白名单及契约并验证；工厂只能注册已经维护的实现。没有运行时动态 import、任意源码生成或执行通道。发送是与草稿分离的 `external.send.v1`，目前为明确 unavailable 接口，不会真实发送。

`core/extensions.py` 定义 `BusinessExtension` 协议，`business/extension.py` 是催款策略实现：指定摘要入口、参数校验、必须规则/能力、数据表、独立业务验证、测试复制表、结果范围与补偿说明。其他业务通过受信应用组合传入新的 extension 与模型适配器，核心状态机无需修改。首版启动命令只预装催款扩展；没有动态安装任意插件的管理界面。

## 模型

统一 `ModelAdapter.generate(operation, context, schema)`，业务运行的四个 operation：understanding、plan、proposal、capture，输出类型分别是 Understanding、Workflow、Proposal、Capture。工程新建与改造另有 project_blueprint、project_code，输出类型是 ProjectBlueprint、ProjectCode。演示适配器是固定领域逻辑；真实 CompatibleJSONModel 发 HTTP JSON 请求，经相同 Schema 与业务策略校验。

模型没有数据库连接、人工凭据、shell 或文件 API。输出非法、模型请求失败或预算耗尽产生明确 model_failed/failed/capture_error，不能成为默认批准。图提案在回滚事务内预演差异；应用时由人发起且重新校验版本。context 上限 60KB、响应 256KB、每任务 8 次模型调用、HTTP 25 秒。图提案每请求一次调用，受同样上下文/输出与 HTTP 预算；没有后台无界模型循环。

## 声明式流程

Workflow 的步骤是拓扑顺序 DAG；禁止重复 ID、向后依赖与递归子流程调用。`$params.date`、`$steps.eligible.customers`、`$item` 是数据引用，绝不是表达式代码。when/断言操作只支持 eq、truthy、not_empty、count_lte。step 支持 foreach、max_items、page_size、retries、timeout_seconds、compensation、compensation_version、approval、assertions。

foreach 只遍历有界结果列表，并分片处理；不是任意分页 SQL。大数据适配器须实现有界游标原子动作。工具超时/重试不得超过注册契约；仅超时/临时不可用错误可重试。每工具执行都重检权限与业务前置条件，输出验证与业务写入同事务提交。

人工暂停点 `approval=true` 只在执行阶段由独立人工会话放行；沙箱遇到未经授权的暂停点会报告测试失败，不伪装全流程测试成功，可修改测试计划或由人工明确跳过再最终确认。补偿工具版本锁定，逆向逐个执行；未完成记录不能清除。

成功验证才提炼日期/对象范围参数，保留原计划规则、权限与依赖，注册 candidate。已验证范围包含实际参数、环境与审计证据 hash。启用时必须能在当前权威库中找到对应成功任务证据；导入别人声明的假证据不能启用。等价 steps/rules/permissions fingerprint 去重；新版本和弃用人工控制。候选复用仍需全流程确认，无法把一次结果当作所有输入通用证明。

## 导入与导出

`GET /api/snapshot` → Snapshot v1；`POST /api/snapshot` 提交 snapshot 与 expected_revision。文件上传由浏览器解析为 JSON，服务不接受任意文件路径。导入 2MB HTTP 预算、Schema 数量预算，引用/树环/工具白名单检查；当前版本有活动任务时禁止替换。初始化包、导出文件和数据库之间不做暗中双向覆盖。
