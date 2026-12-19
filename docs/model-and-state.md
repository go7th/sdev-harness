# 数据、状态和追溯

## 一个权威模型，多种派生视图

SQLite `nodes` 同时保存 input/output 节点，但 `kind` 不同且跨树 parent 被禁止。每个节点有稳定 ID、parent_id、版本、标签、文档和更新时间。`path` 使用 ID 段 `/project/finance/billing/`，仅是可重建索引，UI 名称不是引用。路径查询用二进制范围 `[prefix, prefix最后的/替换为0)`，要求结尾 `/`，不会混入 `/a/b2/`。

`idx_nodes_parent` 用于直接子节点，`idx_nodes_path` 用于子树，`tags` 有反向索引。祖先从物化路径 ID 段迭代读取，无递归。导入使用队列拓扑遍历；移动单事务更新路径前缀及深度，禁止自身/后代，保留节点 ID。无硬编码层级上限；实际受 SQLite、磁盘和显式查询/导入预算限制。1300 层树有自动验证。

关系 `relations` 有 source/target 邻接索引；业务关系允许环，树不允许环。`mappings` 把工具 ID 与业务节点关联，工具所属 output 节点无需与 input 树同构。图、树和详情都查询这些表，无额外可编辑副本。

普通查询有 limit、offset、depth、budget；业务检索使用 summary-first 接口与 retrieve 权限，管理检查使用 inspect 权限。默认语义能力未接入，前缀索引不冒充语义检索。名称包含查询仍可能扫描，不能声称所有查询均为最优。

`tools` 保存完整契约和维护白名单实现引用；`workflows` 保存版本化声明式步骤与等价 fingerprint。`tasks` 保存状态、版本、确认及计划；`steps` 保存每个步骤实例的输入摘要、输出和补偿标志。业务客户/账单/草稿表由 `business/extension.py` 初始化，核心存储没有催款规则。

所有实体结构见 `schemas/*.schema.json`，对应唯一代码源 `core/contracts.py`。生成命令 `python scripts/seed_package.py` 是维护工具，会同时重建默认样例包；不要在普通业务操作中调用覆盖人工改动。

## 状态机

```mermaid
stateDiagram-v2
  [*] --> received
  received --> understanding
  understanding --> awaiting_judgment
  understanding --> model_failed
  awaiting_judgment --> assembling: 独立人工确认
  awaiting_judgment --> rejected
  assembling --> awaiting_test
  assembling --> failed
  awaiting_test --> testing: 人工选择沙箱/测试环境
  awaiting_test --> test_skipped: 人工明确跳过
  testing --> test_failed
  testing --> awaiting_final
  test_failed --> testing: 人工重试
  test_failed --> test_skipped: 人工明确跳过
  test_skipped --> awaiting_final
  awaiting_final --> ready: 人工最终确认
  ready --> executing
  executing --> awaiting_step_approval
  awaiting_step_approval --> executing: 独立人工授权
  executing --> verifying
  verifying --> succeeded
  executing --> failed
  verifying --> failed
  failed --> compensating: 存在已提交副作用
  compensating --> compensated
  compensating --> manual_required
  manual_required --> compensating: 人工重试
```

取消只在尚未活动执行的明确允许阶段受理；已执行的任务需新建任务，不能原地换参数复用幂等键。拒绝可重新理解。修改参数/目标清除判断及下游确认；修改计划清除测试和最终确认；工厂业务变更保守清除所有未执行任务的判断与下游确认。活动理解、组装、测试、执行、补偿和执行授权暂停期间拒绝结构变更。

HTTP 准备和执行使用本地后台任务：先持久化阶段状态，再处理模型/执行；控制台每 2 秒按任务版本轮询，组装发现事件逐条提交。CLI/MCP 使用相同服务的同步入口。进程中断的理解/组装任务可在租约到期后从控制台恢复，模型调用仍受预算限制；后台任务不是分布式队列。

确认摘要包含任务、目标、输入参数、环境、规则版本、全部计划与测试记录；计划有独立摘要。工具及补偿工具版本都锁定。机器身份不能确认。服务层不接受 `human=true`；HTTP 会话、CSRF、Origin、Host 检查在适配层，权限、状态和版本检查在服务层。

执行前和每一步重检规则/工具版本及权限。每次调用的业务副作用、输出校验和步骤检查点同 SQLite 事务提交。进程中断后租约到期可恢复；已提交步骤按输入摘要复用。不宣称外部服务 exactly-once。

补偿按照反向步骤逐个提交，每个动作保存已完成标记。失败保存 pending 动作与错误，状态是 manual_required；恢复或重试时不会重复已完成补偿。业务验证失败但尚无副作用时状态保持 failed。

## Hash 链

每条审计记录保存 `seq, at, actor, kind, task_id, payload, prev_hash, hash`。`hash = SHA256(canonical({at, actor, kind, task_id, payload, prev_hash}))`，canonical 是排序键、UTF-8 JSON，无 NaN。审计与引起事件的数据变更在同一写事务内串联。

记录包括初始业务包摘要、实际读取的受控业务上下文、模型输出及预算信息、判断确认、工具发现/组装、计划与映射、测试选择/结果、最终确认、工具契约摘要/实现引用/输入引用/结果证据、验证、沉淀、失败及补偿。新增原子工具的开发不由模型运行时完成；工具契约的工厂注册/版本变更可追溯，但不伪造不存在的开发过程。

控制台与 `sdh audit --hash ...`、MCP `audit_lookup` 可按完整 hash 找到同任务的调用时间线。分页返回有界记录；完整性校验会遍历整个链。凭据字段递归脱敏，模型密钥/人工口令不会被传入业务上下文。业务文本本身不得放凭据或不必要的个人信息。

本链未签名、没有外部锚定，也没有可信时间戳。同权限进程可重写整条链或截断尾部再重建；需要把链头定期发布到独立只追加存储来获得更强证据。
