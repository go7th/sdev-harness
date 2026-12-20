# Software Development Harness

**软件开发驾驭框架** · 仓库：`sdev-harness` · CLI：`sdh`

## 一、介绍

Software Development Harness 是**随工程一起交付、约束后续迭代的开发底座**。从用户需求出发，先梳理业务关系、业务模块与原子能力，经人工确认后生成携带底座的新工程，方便人和 AI 快速查看当前业务关系与工具能力。

它的目标是：**让 AI 通过业务逻辑理解项目，通过原子业务能力完成需求，按需要自动组合并沉淀对应业务模块的工具，持续适配 AI 能力的进化。**

项目向 AI 提供业务模块、业务规则、模块关系和原子能力。AI 根据当前需求理解业务、提出判断，再沿业务模块寻找能力、组合工具。经过验证的组合可以沉淀为模块工具，供后续任务复用或重新组合。在已有原子能力覆盖的范围内，AI 可以通过这些业务说明和工具推进开发任务，无须先阅读业务源码。

### 两种建项方式

- **新项目**：用户需求 → 业务树、关系图与原子能力规划 → 人工确认 → 新工程 + 独立底座 + 迭代约束。
- **已有项目改造**：只读分析旧代码 → 在旧项目同级目录生成新业务树、关系图和能力规划 → 人工确认 → 结合规划与旧代码上下文，在另一个同级目录生成新代码和底座。原工程不改写、不覆盖，也不会执行旧工程脚本。

![新项目与旧项目工程化路径](docs/images/project-lifecycle.png)

<details>
<summary>查看可编辑图源（Mermaid）</summary>

```mermaid
flowchart TD
    NEW["新项目需求"] --> PLAN["梳理业务树、关系图与原子能力"]
    OLD["已有项目 + 改造目标"] --> READ["只读采样旧代码<br/>原工程保持不变"]
    READ --> REVIEWFILES["原工程同级目录<br/>生成待审查业务树与关系图"]
    REVIEWFILES --> PLAN
    PLAN --> REVIEW{"人工确认本版规划？"}
    REVIEW -->|"修改"| EDIT["调整模块、关系与能力契约"]
    EDIT --> PLAN
    REVIEW -->|"确认"| GEN["校验规划、源码与底座版本<br/>生成到新的工程目录"]
    GEN --> APP["新业务代码 / 待实现接口"]
    GEN --> BASE["独立开发底座<br/>业务视图 + 能力目录 + AI 约束"]
    APP --> ITERATE["后续迭代：按业务理解与能力组合推进"]
    BASE --> ITERATE
    classDef source fill:#eef2ff,stroke:#7188dc,color:#24365b
    classDef human fill:#fff3d9,stroke:#d7a94b,color:#624716
    classDef result fill:#e8f6ee,stroke:#61a97a,color:#244c34
    class NEW,OLD,READ,REVIEWFILES,PLAN source
    class REVIEW,EDIT human
    class GEN,APP,BASE,ITERATE result
```

</details>

图中展示两种模式的工程生成路径。未实现能力生成接口并标注状态；模型生成的业务代码仍需审查与测试，不会直接执行。

生成的工程携带自己的业务说明、能力目录、Web 控制台、CLI/MCP、AI 规则与完整性基线。后续迭代先检查当前业务模型和能力，再组合、开发或补齐所需业务实现。

### 主要解决两个问题

**1. AI 在进化，人工预先设计的业务工作流需要不断重做。**

如果把每一种需求的实施步骤都提前固化为工作流，模型能力、业务需求或模块关系发生变化时，就需要人工重新设计这些流程。工作流越复杂，这种维护负担越重，也越容易限制 AI 新能力的发挥。

框架把业务逻辑、模块关系和原子能力作为长期维护的基础，让 AI 按当前需求生成执行组合。工作流是一次任务中产生的可检查执行计划；验证有效后可以沉淀为模块能力，但后续仍可根据需求展开、调整和重新组合。这样可以减少为了追随模型进化而反复手工设计业务流程的工作。

**2. 人工预包装的工具，容易与 AI 真正需要的能力不匹配。**

只提供人提前设想好的高层工具，常会出现工具太大、用途太窄或缺少必要组合的情况。AI 找不到合适能力，就又要阅读源码、理解实现、临时打造工具，再继续开发。

框架以可组合的原子业务能力作为基础。AI 先从目标业务模块查找已有模块工具；不满足需求时，向子模块展开，并沿关系图寻找跨模块能力，最终定位必要的原子工具，再向上组合成当前任务需要的模块工具。成功验证后，将该组合与对应业务模块关联并沉淀。

这里的“原子”指**最小且完整的业务动作**，例如“判断催款资格”“创建消息草稿”。工具内部负责业务一致性，不能把任意数据库字段修改拆给 AI 再要求它自行维护业务规则。

### 框架如何组织这些能力

| 组成部分 | 作用 |
| --- | --- |
| 输入模块：业务理解 | 用业务树组织模块和说明，用关系图表达跨模块依赖；AI 按需读取摘要、业务规则、流程和受控技术说明 |
| 输出模块：工具执行 | 用独立工具树管理原子工具及已沉淀的模块工具，通过稳定 ID 关联业务模块，支持按需求发现、组合、测试、执行与验证 |
| 模块工厂：结构管理 | 新增、移动、修改、删除、查询业务/工具模块，建立和解除关系，统一检查结构、引用及版本 |

![需求理解、能力组合与执行沉淀流程](docs/images/development-cycle.png)

<details>
<summary>查看可编辑图源（Mermaid）</summary>

```mermaid
flowchart TB
    REQUEST["用户需求"] --> INPUT["输入：理解业务逻辑<br/>按需读取模块与关系"]
    INPUT --> JUDGE{"人工确认判断"}
    JUDGE --> DISCOVER["输出：查找已有模块工具"]
    DISCOVER --> SUITABLE{"能满足当前需求？"}
    SUITABLE -->|"是"| COMPOSE["形成当前任务计划"]
    SUITABLE -->|"否"| EXPAND["向子模块及关联模块展开"]
    EXPAND --> ATOMS["发现原子能力"]
    ATOMS --> COMPOSE
    COMPOSE --> TEST["人工选择测试方式<br/>完成测试或明确跳过"]
    TEST --> TESTOK{"测试通过或已明确跳过？"}
    TESTOK -->|"是"| FINAL{"人工最终确认"}
    TESTOK -->|"否"| RETEST["修改计划或重新选择测试方式"]
    RETEST --> TEST
    FINAL --> EXECUTE["受控执行与业务验证"]
    EXECUTE -->|"验证成功"| SAVE["沉淀为候选模块工具"]
    SAVE -. "后续任务重新检查并复用" .-> DISCOVER
    EXECUTE -->|"失败"| RECOVER["失败记录 / 补偿 / 待人工处理"]
    classDef human fill:#fff3d9,stroke:#d7a94b,color:#624716
    class JUDGE,TEST,FINAL human
```

</details>

业务树表达归属，工具树独立组织能力，跨模块关系和稳定 ID 映射把它们连接起来：

![业务树、工具树与模块能力映射](docs/images/module-capability-map.png)

<details>
<summary>查看可编辑图源（Mermaid）</summary>

```mermaid
flowchart TB
    subgraph BUSINESS["输入：业务模块树与跨模块关系"]
        B0["项目"] --> B1["财务域"]
        B0 --> B2["客户模块"]
        B0 --> B3["争议处理模块"]
        B0 --> B4["消息域"]
        B1 --> B11["账单模块"]
        B4 --> B41["草稿模块"]
        B11 -. "依赖规则" .-> B3
        B11 -. "客户归属" .-> B2
        B11 -. "业务调用" .-> B41
    end
    subgraph CAPABILITIES["输出：独立工具树"]
        T0["工具目录"] --> T1["业务判断"]
        T0 --> T2["完整业务动作"]
        T1 --> A1["判断催款资格"]
        T1 --> A3["验证草稿结果"]
        T2 --> A2["创建消息草稿"]
        T2 --> A4["撤销本任务草稿"]
    end
    B11 -. "稳定 ID 映射" .-> A1
    B41 -. "稳定 ID 映射" .-> A2
    A1 --> COMBINED["AI 按需组合的模块工具<br/>验证后作为候选沉淀"]
    A2 --> COMBINED
    A3 --> COMBINED
    A4 -. "失败时补偿" .-> COMBINED
    COMBINED -. "关联回业务模块" .-> B1
```

</details>

图中实线树边表达各自目录的归属，虚线标注跨模块依赖、业务映射与沉淀联系；两棵树不要求同构。组合工具保留原子能力和业务约束，后续可以按新需求重新组合。

权限、确认、版本校验、执行边界和审计由框架运行时负责。它们为动态组合提供稳定约束；具体业务步骤由任务所需能力决定。

### 当前实现范围

已提供可运行的本地框架、新项目生成、旧项目工程化改造入口和催款草稿样例。当前工程模板为 Python/FastAPI。默认建项演示按需求分隔词或源码目录生成待核对规划，再生成可运行工程结构与未实现原子接口；它不声称完成旧业务语义重构。配置真实模型后，可生成规划及受限业务目录下的新代码，但代码不会在生成时执行或自动标记为已测试。默认模型是**固定催款领域的演示解析器**，使用领域模板展示组合过程，尚不具备任意业务的通用自动规划能力。真实模型接入接口已经提供。

业务原子工具需要先接入并注册。缺少必要原子能力时，系统报告能力缺口；新增底层能力属于独立工具开发与维护工作。业务任务没有任意源码读取或执行入口；仅旧项目改造模式按明确源码根目录读取有界文件，生成接口也限制模型文件只能写入新工程业务区域，不会自动启用未验证的原子能力。样例只操作本地数据，消息发送未接入。

## 二、如何使用

### 1. 安装并启动

使用 Python 3.12，在终端执行：

```bash
git clone https://github.com/go7th/sdev-harness.git
cd sdev-harness
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-build-isolation --no-deps -e .
sdh integrity check
sdh serve
```

打开 **http://127.0.0.1:8765**。另开一个终端，在仓库根目录读取本地人工登录口令：

```bash
cat runtime/operator.key
```

将完整口令粘贴到页面输入框，点击“进入工作台”。口令不应提交到仓库。停止服务可在启动终端按 `Ctrl+C`。

需要其他端口时使用 `sdh serve --port 8877`。如设置 `SDH_PUBLIC_ORIGIN`，它必须与实际访问地址一致；请使用配置中的 `127.0.0.1` 地址。

### 2. 从规划生成新工程，或改造旧项目

在 Web 的“工程建项 / 改造”中选择模式，填写项目名称、新目录名和需求。旧项目模式另填原项目的**目录名**，不接受任意路径。

可信启动配置控制可读与可写范围：

```bash
# 新项目统一输出到这个根目录
export SDH_PROJECTS_ROOT=/absolute/path/generated-projects
# 旧项目必须是这个根目录的直接子目录
export SDH_SOURCE_ROOT=/absolute/path/existing-projects
sdh serve
```

不配置时，新项目输出到本仓库同级的 `sdh-projects/`，旧项目从本仓库同级目录选取。旧项目模式的规划目录和新工程都在原工程同级。

1. 点击“分析并生成待审查规划”，检查图、树、原子能力、假设、验收条件和源码分析范围。
2. 如需调整，在规划编辑器修改并保存；旧确认随版本变化失效。
3. 点击“人工确认本版项目规划”。确认绑定规划摘要、源码摘要、底座版本及目标目录，机器身份不能代替确认。
4. 点击“生成新工程”。目标目录已存在时拒绝覆盖；旧源码发生变化时，必须重新分析和确认。
5. 在新工程中安装依赖，运行 `./sdh serve` 查看本工程自己的树、图与工具目录，按工程 `AGENTS.md` 继续开发。

CLI/MCP 也可提出规划和发起已确认生成；人工确认仍在 Web 完成：

```bash
sdh projects plan '客户管理，账单管理，争议处理' --name '新业务工程' --slug new-business
sdh projects plan '将现有业务改造为模块化工程' --name '改造工程' --slug legacy-modernized --mode legacy --source-name existing-project
sdh projects list
sdh projects inspect <plan-id>
# 先在 Web 审查并人工确认
sdh projects generate <plan-id>
```

生成后的主要目录：

```text
new-business/
  app/main.py                  可运行的 FastAPI 工程入口
  app/modules/                 原子契约、接口和待审查业务代码
  tests/business/              工程结构检查及业务测试区域
  .sdh/                        随工程交付的独立开发底座
  legacy-context/              旧项目分析片段（仅改造模式）
  project-plan.json            已确认规划、来源及授权摘要
  business-model.json          初始业务模型快照
  AGENTS.md                    后续迭代约束
  sdh                          本工程底座入口
```

在新目录执行：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./sdh serve
# 另开终端启动业务工程入口
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

旧项目分析最多采样 40 个支持的源码文件、32000 个字符，跳过依赖、运行数据、隐藏目录及大文件；片段可能截断，凭据识别仅做有限脱敏，不能保证识别所有秘密。`source-manifest.json` 记录实际范围，不能据此宣称已完整理解或迁移整个项目。生成不执行旧代码、依赖安装命令或模型代码；演示模式保留分析片段并输出待实现接口，真实模型输出同样需要独立代码审查、业务测试与受信注册。

### 3. 准备业务逻辑与原子能力

接入自己的项目时，先准备以下内容，无须为所有需求提前编写工作流：

| 内容 | 应提供的信息 |
| --- | --- |
| 业务模块树 | 模块归属、职责、边界、摘要；叶子节点中的业务目的、规则、流程、输入输出、技术说明及实现对应版本 |
| 业务关系图 | 模块之间的依赖、调用和数据流，用于跨模块理解与能力发现 |
| 原子业务工具 | 完整业务动作及输入输出契约、前后置条件、权限、副作用、幂等、超时、错误和补偿说明 |
| 工具与业务映射 | 工具属于哪个输出模块、可用于哪些业务模块；两棵树无需完全同构 |

业务说明让 AI 理解“要做什么、为什么、有什么规则”；原子工具负责真正执行规则和业务动作。已沉淀的高层工具是可复用组合，基础原子能力仍可供 AI 按新需求重新组合。

首版预装了催款业务。接入其他领域时，需要开发者维护相应原子实现和业务策略扩展，参考 `business/extension.py`、`core/extensions.py` 与[业务扩展说明](docs/extensions.md)。新可执行实现需要独立审核和测试，不能仅靠添加一份说明文件获得执行能力。

### 4. 提交需求并观察组合过程

在 Web 控制台中：

1. 展开或搜索业务树，检查说明、规则和对应版本；通过关系图查看跨模块联系。
2. 在“新需求”中输入目标和参数，系统检索业务上下文并提出候选判断。
3. 选择、修改或拒绝判断；确认后，系统才开始工具发现与组合。
4. 查看检索路径、已有工具不适用的原因、选中的原子能力、参数映射和向上组装结果。组合阶段不产生生产副作用。
5. 人工选择隔离沙箱、已配置测试环境或明确跳过测试。
6. 审查目标、计划和工具版本、环境、数据范围、测试记录、副作用及补偿方案，最终确认后执行。
7. 查看结果与验证证据。成功组合注册为候选模块工具；后续任务可复用，仍需检查适用条件、依赖版本、权限和必要确认。

判断、计划、参数或业务规则变化后，相关旧确认会失效。测试失败不会自动进入执行；补偿失败会保留待人工处理动作。

### 5. 管理模块、复用工具与追溯结果

| 控制台区域 | 使用方法 |
| --- | --- |
| 模块目录与详情 | 切换业务树/工具树，按需展开，查看业务逻辑、技术说明、方法与工具契约 |
| 模块工厂 | 提交结构化新增、移动、修改、删除、归档或关联变更；遇到版本冲突重新加载 |
| 业务关系图 | 点击节点定位树；生成修改提案，审查真实差异与影响后应用 |
| 能力沉淀 | 查看候选工具的组合、依赖与验证范围，人工启用/弃用，或在新任务中复用 |
| Hash 追溯 | 输入完整审计 hash，回溯业务依据、判断、确认、工具调用、结果与补偿的时间线 |

### 6. 使用 CLI 或 MCP

CLI 与 Web/MCP 共用注册表和执行运行时：

```bash
sdh modules list
sdh modules inspect billing
sdh tasks create '按指定日期识别逾期客户，生成催款草稿' --date 2026-12-20
sdh tasks get <task-id>
sdh tasks execute <task-id>
sdh workflows list
sdh workflows run <workflow-id> --date 2026-12-20
sdh audit --hash <64位hash>
```

未确认的执行会返回等待状态及人工确认入口。`workflows run` 创建新的受控任务，不会直接批准执行。

MCP 使用官方 Python SDK **1.26.0**。客户端配置如下，替换为实际路径，并与 Web 使用同一个数据库：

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

MCP 可发现业务模块、能力契约、工作流和任务，可创建或推进任务、查询 hash；不提供代替人确认的工具。

### 7. 配置模型及扩展项目

默认 `SDH_MODEL_MODE=demo` 无须密钥。真实模型适配器支持 OpenAI-compatible `/chat/completions` JSON 服务：

```bash
export SDH_MODEL_MODE=compatible
export SDH_MODEL_URL=https://your-provider.example/v1
export SDH_MODEL_NAME=your-model
# 通过安全环境注入 SDH_MODEL_KEY，不要写入仓库或工作流
sdh serve
```

服务须支持 `response_format: {"type":"json_object"}`。理解、计划、图提案和轨迹提炼均使用结构化输出，并由运行时校验。模型升级后仍需验证接口兼容性和业务结果；模型接入不会自动获得尚未注册的原子能力。真实适配器已测试配置、模拟响应和失败路径，尚未使用真实密钥调用远程模型。

目录中的职责如下：

```text
business/modules/     业务逻辑与受控实现说明初始化包
business/relations/   跨模块关系初始化包
business/tools/       原子工具契约与受信实现
business/workflows/   已组合工具的初始化目录
business/fixtures/    本地业务样例数据
core/                 工厂、状态机、执行、权限与审计
adapters/             CLI、MCP、HTTP 与模型接入
web/                  交互式控制台
runtime/              运行数据库、会话与凭据（不提交）
schemas/              业务与框架契约
tests/                自动化测试
```

首次运行从 `business/` 初始化，之后 SQLite 是唯一运行态权威源；可导出快照并在版本匹配后导入，不暗中双向覆盖。普通业务变更通过工厂完成；框架、协议、权限和原子实现升级走独立维护流程。

进一步阅读：[架构与定位](docs/architecture.md) · [业务扩展](docs/extensions.md) · [状态机与 Hash 链](docs/model-and-state.md) · [AI 规则](AGENTS.md) · [权限和部署](docs/security.md)。

## 三、样例

### 样例目标：识别逾期客户，生成催款草稿

首次体验使用默认演示模式。在“新需求”中填写：

```text
业务目标：按指定日期识别逾期客户，排除争议账单，生成催款草稿，不发送消息。
判断日期：2026-12-20
客户范围：留空，使用全部本地样例客户
演示故障注入：正常业务
```

这个需求跨越客户、账单、争议处理和消息草稿模块。输入模块提供的业务逻辑包括：到期日严格早于判断日、未清偿余额大于零才算逾期；争议中的账单不得自动催款；同一任务重试不得重复创建草稿；创建草稿与发送消息分开。

### 从业务逻辑到能力组合

先在业务树展开“本地经营项目 → 财务域 → 账单”，再通过关系图查看争议处理、客户和草稿模块。提交需求后，检查候选判断是否符合原意，点击“确认判断，开始组装”。

首次运行没有已沉淀的高层催款工具，系统查找相应原子能力，形成以下组合，并在控制台展示发现过程和数据依赖：

![催款草稿样例与失败补偿路径](docs/images/collection-example.png)

<details>
<summary>查看可编辑图源（Mermaid）</summary>

```mermaid
flowchart TD
    START["已确认的日期与客户范围"] --> ELIGIBILITY["原子工具：判断催款资格"]
    ELIGIBILITY --> FILTER["到期日早于判断日<br/>余额大于零<br/>排除争议账单"]
    FILTER --> GROUP["按客户聚合非争议逾期账单"]
    GROUP --> DRAFT["原子工具：创建消息草稿<br/>有界逐客户处理 / 同任务幂等"]
    DRAFT --> VERIFY["原子工具：验证草稿结果"]
    VERIFY --> CHECK{"范围、金额与数量符合规则？"}
    CHECK -->|"是"| SUCCESS["返回草稿结果<br/>沉淀候选模块工具"]
    CHECK -->|"否"| COMPENSATE["原子工具：撤销本任务草稿"]
    COMPENSATE --> COMPRESULT{"补偿是否完成？"}
    COMPRESULT -->|"是"| RESTORED["已补偿"]
    COMPRESULT -->|"否"| MANUAL["保留未完成动作<br/>待人工处理"]
    classDef ok fill:#e8f6ee,stroke:#61a97a,color:#244c34
    classDef warn fill:#fff3d9,stroke:#d7a94b,color:#624716
    class SUCCESS,RESTORED ok
    class COMPENSATE,COMPRESULT,MANUAL warn
```

</details>

本样例由固定领域演示模板产生上述计划，用于展示框架机制。通用的按需自动组合需要接入具有相应能力的模型与业务扩展。

### 测试、确认与执行

选择“创建隔离沙箱测试”。测试通过后，核对最终确认摘要，点击人工最终确认，再执行已确认计划。默认本地数据的结果是：

| 客户 | 创建草稿金额 | 原因 |
| --- | ---: | --- |
| c1 | 120050 分（1200.50 元） | 计入其非争议逾期账单，排除争议账单 |
| c2 | 不创建 | 一张账单当天到期，另一张已经结清 |
| c3 | 20000 分（200.00 元） | 存在非争议逾期未结账单 |

合计两份草稿、140050 分。沙箱中的草稿不会进入实际本地结果表；同任务重试不重复创建。整个样例不发送消息。

### 沉淀与下一次复用

执行成功且业务验证通过后，“能力沉淀”出现候选复合工具，保留原子步骤、参数引用、业务规则、权限、依赖版本与已验证范围。

点击“在新任务中复用”，会创建一个新的业务任务，重新检查依赖并经过判断、测试选择和最终确认。已有组合可被复用；新的需求若超出其适用范围，设计上应继续展开查找并重新组合原子能力。一次成功只证明实际验证过的范围，不代表通用可靠。

### 观察异常与关系变更

- 新建任务，故障选择“后置验证失败 → 补偿成功”：测试报告失败；若由人明确跳过测试并最终确认，执行失败后逐份撤销草稿，状态为“已补偿”。
- 故障选择“后置验证失败 → 补偿失败”：保存未完成的撤销动作，状态为“待人工处理”，不会显示成已经恢复。
- 在图修改框输入 `关联 disputes drafts depends`，先审查差异，再应用到真实业务模型；`移动 disputes 到 finance` 修改归属，`解除 <关系ID>` 解除关系。演示解析器仅支持这些明确语法。
- 在 Hash 追溯中输入任务记录的完整 hash，查看业务逻辑依据、判断、组合、测试、确认、调用及结果的时间线。

### 验证与边界

```bash
python -m pytest -q
sdh integrity check
python scripts/benchmark.py
```

当前已有 **60 项自动化测试通过**，并完成 Chrome 交互及真实本地 HTTP 登录验证。详见[验证报告](docs/verification.md)和[查询测量](docs/benchmark.json)。

本版没有接入真实消息发送、远程测试环境、向量检索或分布式执行。工程生成只支持受控 Python/FastAPI 模板与限定业务目录的新代码，不能保证自动完成任意旧项目的行为等价重构。沙箱是本地数据库隔离；补偿可能失败。Hash 链与完整性基线能检查内部一致性，但同权限进程仍可能同时改写代码、基线与日志；更强保护需要只读部署、独立身份和外部可信锚点。
