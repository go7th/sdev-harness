# Software Development Harness

**软件开发驾驭框架** · 仓库 `sdev-harness` · 命令 `sdh`

一个本地运行的模块化开发框架：通过受控业务说明理解需求，经人工确认后发现、组装、测试和执行工具，再将验证成功的流程沉淀为候选能力。

首版交付两大模块和模块工厂：**输入负责业务理解，输出负责工具执行**；工厂管理两棵独立的树及其稳定 ID 映射、跨模块关系。默认催款草稿业务仅操作本地 SQLite。默认模型是**固定领域演示解析器**，不是通用自然语言 AI；消息发送适配器未接入，绝不会实际发送。

## 安装与启动

使用 Python 3.12，在仓库根目录执行（本版按源码仓库运行）：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-build-isolation --no-deps -e .
sdh integrity check
sdh serve
```

打开 **http://127.0.0.1:8765**。默认只监听 loopback。启动后查看本地 `runtime/operator.key`，在页面中输入该独立人工口令登录；不要提交或分享该文件。机器身份不能调用确认接口。退出后需要重新登录。修改端口用 `sdh serve --port 8877`；如设置了 `SDH_PUBLIC_ORIGIN`，应与实际访问地址完全一致。

首次启动从 `business/` 初始化运行数据库。运行后数据库是唯一可编辑权威源；刷新页面不会重新覆盖数据库。所有运行数据、凭据、测试安装与日志都在忽略目录中。`--db` 可指定独立工作区，示例：

```bash
sdh --db runtime/demo/harness.sqlite3 serve
```

人工凭据文件生成在该数据库所在目录；生产环境应使用独立身份系统和只读部署，见 [部署与权限](docs/security.md)。

## 通过 ServiceMonitor 启动

本机已接入同级 `ServiceMonitor/projects.yaml` 的 **OPC → Software Development Harness**。打开 ServiceMonitor（默认 http://localhost:7788），重载配置后点击启动；项目 README 也可在面板中直接查看。

面板在项目根目录执行：

```bash
exec .venv/bin/sdh serve --port 8877
```

配置环境变量 `SDH_PUBLIC_ORIGIN=http://127.0.0.1:8877`、`SDH_MODEL_MODE=demo`，访问 **http://127.0.0.1:8877**。该端口避开本机 Memora 使用的 8765；请使用配置中的 `127.0.0.1` 地址，Host/Origin 安全检查不接受任意别名。首次运行前仍须完成上面的依赖安装。

人工登录口令位于项目 `runtime/operator.key`，由本机操作员读取后输入页面，不写入面板配置、README 或 Git。运行数据库位于 `runtime/harness.sqlite3`。页面由同一进程提供，不需要额外启动前端；停止操作由 ServiceMonitor 管理。

## 走完样例

1. 登录，展开“本地经营项目 → 财务域 → 账单”，点击查看规则与技术说明。图中选择节点可定位树。
2. 提交默认需求，日期 `2026-12-20`。沿树读取说明并通过图发现争议、客户和草稿模块。
3. 选择或编辑候选判断，人工确认后才发现工具。页面展示高层工具缺失、向下检索、工具适用性、参数映射与向上组装。
4. 人工选择隔离沙箱、已配置的 `test-local` 环境或明确跳过。测试失败无法执行，必须重新测试/改计划，或人工明确跳过后重新最终确认。
5. 审查目标、计划版本、环境、范围、测试记录、副作用与补偿方案，点击最终确认，再执行。
6. 样例为 `c1`、`c3` 各创建一份草稿，合计 **140050 分**。争议、当天到期和已结清账单排除；不会发送消息。同任务重试不会重复创建。
7. 成功并验证后生成 **candidate** 工作流；在新任务中复用仍需判断、测试选择、最终确认和依赖检查。
8. 新建需求时选择故障注入，可验证“后置验证失败 → 已补偿”和“补偿失败 → 待人工处理”。故障参数也绑定确认，失败结果不会沉淀为可靠能力。
9. 图编辑支持演示语法 `关联 disputes drafts depends`、`移动 disputes 到 finance`、`解除 <关系ID>`。先查看真实差异与影响，再应用；归属移动与关系修改分开。版本冲突要求重新加载。
10. 在 Hash 追溯中输入完整 hash，查询业务上下文、判断、组装、确认、工具调用、验证及补偿的时间线。

## CLI 与 MCP

```bash
sdh modules list
sdh modules list --parent finance
sdh modules list --kind output
sdh modules inspect billing
sdh tasks create '按指定日期识别逾期客户，生成催款草稿' --date 2026-12-20
sdh tasks get <task-id>
sdh tasks execute <task-id>
sdh workflows list
sdh workflows run <workflow-id> --date 2026-12-20
sdh audit --hash <64位hash>
sdh integrity check
sdh scope-check business/modules/nodes.json
```

未批准的 `execute` 返回等待人工确认状态及入口，不自动批准。`workflows run` 创建新任务，也不直接执行。

MCP 使用官方 **Python SDK 1.26.0**，真实 stdio 服务已用官方客户端握手及调用测试。客户端配置示例（替换绝对路径）：

```json
{
  "mcpServers": {
    "sdev-harness": {
      "command": "/absolute/path/sdev-harness/.venv/bin/sdh",
      "args": ["--db", "/absolute/path/sdev-harness/runtime/harness.sqlite3", "mcp"],
      "env": {"SDH_MODEL_MODE": "demo"}
    }
  }
}
```

`modules_list`、`modules_inspect`、`capabilities_list`、`task_create`、`task_get`、`task_execute`、`workflow_run`、`audit_lookup` 共享同一注册表与运行时。没有 MCP 人工确认工具，也不暴露绕过审批的原子写工具。Web 与 MCP 指向同一数据库，Web 地址由运行中的 `sdh serve` 提供。

## 模型接入

默认 `SDH_MODEL_MODE=demo`，只识别催款草稿领域和上面列出的图修改语法；不支持的需求明确失败。统一模型接口覆盖理解、计划、图提案、轨迹提炼。真实适配器以环境变量配置 OpenAI-compatible `/chat/completions` JSON 服务：

```bash
export SDH_MODEL_MODE=compatible
export SDH_MODEL_URL=https://your-provider.example/v1
export SDH_MODEL_NAME=your-model
# 通过安全环境注入 SDH_MODEL_KEY，不要写进仓库、工作流或日志
sdh serve
```

服务需支持 `response_format: {"type":"json_object"}`。有超时、调用次数、上下文和输出预算，所有输出经 Schema 校验及运行时业务检查。适配器已通过受控模拟响应测试，**未用真实密钥调用真实模型**。语义检索提供扩展协议，尚未接入向量库。见 [扩展说明](docs/extensions.md)。

## 目录与权威边界

```text
core/                  状态机、工厂、注册表、受约束执行、权限、审计与完整性
adapters/              HTTP、CLI、官方 MCP、模型适配器
web/                   可交互控制台 HTML / CSS / JavaScript
schemas/               闭合 Pydantic 契约生成的 JSON Schema
business/
  modules/             输入模块与受控业务说明初始化包
  tools/               原子工具契约 + 独立维护的实现白名单
  workflows/           复合流程初始化包（首次为空）
  relations/           跨模块关系初始化包
  fixtures/            本地样例客户与账单
  extension.py         业务策略、存储及验证扩展；独立工具维护权限
runtime/               唯一运行数据库、会话与凭据（忽略）
examples/              声明式工作流、MCP 与 HTTP 使用例
tests/                 实际自动化测试
scripts/               验证、基准与独立框架维护脚本
AGENTS.md              框架 AI 约束
integrity-baseline.json 核心与检查机制的完整性清单
```

初始化文件不会持续与数据库自动双向同步；人工可导出明确 Schema 的快照，版本匹配后导入。导入有活动任务时拒绝。业务工厂仅修改结构化数据库，不提供任何框架源码、任意路径或任意命令写入接口。

## 验证

```bash
python -m pytest -q
python scripts/benchmark.py
node --check web/app.js
# DOM + 真实 API 交互验证（无监听端口）
npm install --prefix runtime/web-test jsdom@26.1.0
node scripts/dom-smoke.mjs
# 具备浏览器启动权限时，执行浏览器交互/响应式截图检查
python -m playwright install chromium
python scripts/browser-smoke.py
```

实际执行记录见 [验证报告](docs/verification.md) 和 [基准原始数据](docs/benchmark.json)。已通过 FastAPI/CLI/MCP 自动化测试、真实 `app.js` + DOM/API 交互测试，以及 Chrome 中的完整审批执行流程和移动端宽度检查；已通过 ServiceMonitor 在 8877 启动真实 HTTP 服务，并验证浏览器登录、图加载与退出。Playwright 脚本的完整业务测试采用路由转发到真实 FastAPI TestClient，独立临时数据库不污染默认业务数据。

## 设计和限制

- [实施前架构及相似 GitHub 项目](docs/architecture.md)
- [数据模型、状态机与 hash 链](docs/model-and-state.md)
- [权限、完整性和部署](docs/security.md)
- [业务扩展与工作流契约](docs/extensions.md)
- [AI 规则](AGENTS.md) / [业务 AI 规则](business/AGENTS.md)

首版是可运行的本地参考框架，不是生产认证产品：只有一个本地催款业务扩展；外部消息、远程测试环境、通用代码生成、分布式执行、真实语义检索未接入。测试隔离是本地数据库隔离，不是容器/操作系统沙箱。声明式步骤只调用白名单原子工具，不支持动态代码或递归工作流调用。补偿可能失败，外部副作用不能承诺可撤销。Hash 链与完整性清单检测内部一致性，不能防止同权限进程重写日志、代码和基线；更强保护需外部可信锚点与只读身份隔离。
