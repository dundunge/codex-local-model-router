# Codex 本地模型路由器

[English](README.md) | [简体中文](README.zh-CN.md)

以 Codex 作为熟悉的主界面，由显式调用的 Luna-low Bridge Agent 通过可审计的项目 Router，连接本地配置的 Grok、DeepSeek、Gemini 和 Opus 工作模型。

```text
当前 Codex 父模型（主持、实现、决策）
        -> 冻结任务 + 最小化 packet
gpt-5.6-luna / low Bridge Agent（仅负责传输）
        -> 一个固定的 Router executor
Grok CLI / DeepSeek API / Antigravity Gemini / Antigravity Opus
        -> 结构化候选结果
Router 哈希 + 身份 + 版本校验
        -> 父 Codex 审查、整合、测试及可选接受
```

外部模型不会注册到 Codex 原生模型选择器中，父 Codex 模型始终掌握控制权。Bridge 不负责解决业务任务、修改正式文件、选择其他模型、主持圆桌会议或接受结果。

## 包含的组件

| 组件 | 显式入口 | 用途 |
|---|---|---|
| 可审计 Router Skill | `$game-model-router` | 冻结任务、打包最小上下文、调用固定传输、校验、审查、接受及恢复 |
| Grok 插件 | `$ask-grok` | 获取一个已配置 Grok 模型的候选结果 |
| DeepSeek 插件 | `$ask-deepseek` | 获取一个已配置 DeepSeek 模型的候选结果 |
| Gemini 插件 | `$ask-gemini` | 获取一个已配置 Antigravity Gemini 模型的候选结果 |
| Opus 插件 | `$ask-opus` | 获取一个已配置 Antigravity Opus 模型的候选结果 |
| 圆桌插件 | `$model-roundtable` | 并行获取相互独立的候选结果，由当前 Codex 父模型综合判断 |
| 四个 Bridge Agent | `game_*` | 由 Luna-low 执行、受 packet 约束的传输会话 |

## 运行要求

- 已启用 Custom Agents 和 Multi-agent 的 Codex。
- Python 3.10 或更高版本。Router 只使用 Python 标准库。
- 足够的子 Agent 并发容量。四模型圆桌除父模型外还需要四个子 Agent 槽位。
- 至少配置一种 executor：
  - 已有独立登录状态的 Grok CLI（`grok`）。
  - 通过 `DEEPSEEK_API_KEY`，或由 `GAME_ROUTER_DEEPSEEK_ENV_FILE` 显式指定的环境文件调用 DeepSeek API。
  - 已配置所需 Gemini 和/或 Opus 模型的 Antigravity CLI（`agy`）。
  - Router 也支持 Reasonix 作为可选备用传输。

本仓库不捆绑、不安装、不背书任何第三方 CLI 或模型服务，也不代替它们完成身份验证。

## 安装

克隆仓库，然后将 Router Skill 和 Bridge Agents 安装到 Codex 主目录：

```powershell
git clone --branch v0.1.0 https://github.com/dundunge/codex-local-model-router.git
cd codex-local-model-router
python scripts/manage.py install --json
python scripts/manage.py verify --json
```

安装器会遵循 `CODEX_HOME`；未设置时使用 `~/.codex`。除非显式传入 `--force`，否则不会覆盖已有的托管路径。

将本仓库添加为 Git 插件市场：

```powershell
codex plugin marketplace add dundunge/codex-local-model-router@v0.1.0
```

随后在 Codex 中打开 `/plugins`，按需安装 `local-grok`、`local-deepseek`、`local-gemini`、`local-opus` 和/或 `model-roundtable`。安装或升级后请新建一个 Codex 任务，以加载新增的 Skills 和 Custom Agents。只有在明确需要尚未发布的最新改动时才使用 `@main`。

从本地检出进行开发时：

```powershell
codex plugin marketplace add .
```

OpenAI 官方文档约定仓库插件市场位于 `.agents/plugins/marketplace.json`，并支持 GitHub 简写、Git URL 或本地市场根目录。

## 配置项目

全局运行层只约束传输行为。每个项目的模型名称、推理强度、路由、任务、packet、结果、审查和 checkpoint 都保存在该项目自己的 `.game-router/` 目录中。

初始化项目：

```powershell
$Router = Join-Path $env:CODEX_HOME 'skills/game-model-router/scripts/game_model_router.py'
python $Router init --project . --title 'My Project' --json
python $Router doctor --project . --probe-executors --json
```

请使用模型提供方实际开放的模型 ID 创建 profile。完整示例见 [examples/minimal-project/README.md](examples/minimal-project/README.md)。模型版本属于项目配置，而不是插件代码；Grok、DeepSeek、Gemini 或 Opus 更新时，只需更新对应 profile。

## 使用方法

调用单个模型：

```text
使用 $ask-grok 质疑这个实现计划。
使用 $ask-deepseek 检查这个算法的正确性风险。
使用 $ask-gemini 从这些资料中提取重要事实。
使用 $ask-opus 审查这个架构。
```

召开圆桌会议：

```text
使用 $model-roundtable，让我配置的 Grok、Opus、Gemini 和 DeepSeek 对这个问题进行比较讨论。
```

父 Codex 模型会创建一个共享的冻结任务，为每位参与者生成一个不可变 packet，并在不继承父对话历史的情况下派生 Bridge Agents（当前协作 API 中称为 `fork_turns="none"`）。每份结果都会单独校验，分歧和少数意见会被保留，最终建议由父模型作出。圆桌绝不会把多数票作为自动接受规则。

## 信任、隐私与成本边界

- Packet 可能包含源代码或其他项目文本；对外调用前应先检查其内容。
- 除非组织政策允许向对应提供方传输，否则不要路由机密数据。
- Router 会拒绝常见秘密文件和凭据路径并记录源文件哈希，但 packet 内容仍由使用者负责。
- 凭据只应保存在模型提供方登录状态或环境变量中，绝不能进入 packet、提示词、结果、运行记录或 Git。
- 外部输出只是候选证据，不包含受信任的项目产物；`completed` 不等于 `accepted`。
- 生成、审查、整合与接受是彼此独立的阶段。
- 模型调用可能产生费用。执行实时调用前，建议先使用 Router 的 dry-run 和 mock 流程。
- `.game-router/packets`、`results`、`runs` 和 `tmp` 通常不应提交到 Git。

## 验证与测试

```powershell
python -m unittest discover -s tests -v
python router-skill/game-model-router/scripts/test_game_model_router.py
python scripts/manage.py verify --json
```

`doctor --probe-executors` 会在支持的情况下执行不产生模型费用的就绪探测，但它不能证明账户拥有每个模型的调用权限。

## 升级与卸载

通过 Codex 升级 Git 插件市场、检出所需版本，然后重新安装运行文件：

```powershell
codex plugin marketplace upgrade codex-local-model-router
python scripts/manage.py install --force --json
python scripts/manage.py verify --json
```

卸载时只删除哈希仍与安装回执一致的文件：

```powershell
python scripts/manage.py uninstall --json
```

用户修改过的文件会被保留并报告。卸载不会删除项目的 `.game-router` 数据、凭据、模型提供方登录状态或第三方 CLI。

## 设计原则

- 项目文件和已接受 checkpoint 才是权威来源，模型响应均为临时候选。
- 按任务进行路由，而不是切换整个 Codex 对话的模型。
- 外部模型 ID 和推理强度由 profile 管理；Bridge 模板只管理传输行为。
- 必需上下文绝不能被静默截断。
- Packet 哈希、版本、提供方、模型、profile 和 executor 必须全部匹配。
- Bridge Agent 不得派生其他 Bridge Agent。
- 当前 Codex 父模型主持圆桌会议，不额外创建第五个 Luna 主席。
- 参与者失败时单独重试，不重复调用已经成功的模型。

Router 的详细说明见 [架构](router-skill/game-model-router/references/architecture.md)、[契约](router-skill/game-model-router/references/contracts.md)和 [executors](router-skill/game-model-router/references/executors.md)。

## 参与贡献

请保持 Router 的确定性、将模型提供方凭据留在仓库之外，并确保插件 Skill 职责单一。每项契约或安全边界改动都应增加测试。绝不要提交真实 packet、模型输出、运行记录或凭据。

## 许可证与商标

本项目采用 MIT 许可证。Grok、DeepSeek、Gemini、Claude、Opus、Antigravity、OpenAI、ChatGPT 和 Codex 均为其各自所有者的商标或产品名称。本社区项目与上述提供方不存在从属或背书关系。
