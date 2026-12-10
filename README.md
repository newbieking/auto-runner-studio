# auto-runner-studio

通用屏幕识别自动化平台：通过 Chrome DevTools Protocol 读取已打开页面的画面、用模板条件识别状态、按版本化节点契约生成动作，并把游戏专属规则全部交给插件。平台本身不包含任何具体游戏的业务逻辑。

## 能力边界

平台提供：

- CDP 连接、视口固定、截图与鼠标点击/拖拽输入（`studio/cdp.py`）。
- 模板匹配、白色 badge 检测与亮度判断（`studio/vision.py`），条件节点评估为条件快照（`studio/conditions.py`）。
- 版本化节点契约 v3：迁移、校验、编译（`studio/contract.py`）。
- 决策引擎：过渡帧 → 全局中断 → 状态规则 → 声明式自动化节点 → UNKNOWN 等待（`studio/engine.py`）。
- 坐标空间与布局/校准变换（`studio/coordinates.py`）、按状态生效的点击黑名单（`studio/safety.py`）。
- 实机循环、事件日志、关键帧截图、看门狗与安全停止（`studio/runtime.py`）。
- 本地匹配节点工作台：项目隔离、上传、批量匹配、校验与导出（`studio/lab/`）。

平台不提供：登录/验证码绕过、任何具体游戏的页面规则或宏流程。这些由游戏插件提供。

## 目录结构

| 路径 | 用途 |
| --- | --- |
| `studio/contract.py` | Lab 与运行时共享的 v3 契约、校验、迁移与编译 |
| `studio/conditions.py` | 条件节点评估，输出 `ConditionSnapshot` |
| `studio/engine.py` | 只消费条件快照，执行中断、状态规则与自动化节点 |
| `studio/automation.py` | 把声明式匹配节点解析为有序输入序列 |
| `studio/coordinates.py` | `ref` / `layout` / `screen` 坐标空间、布局变换与校准 |
| `studio/safety.py` | 点击黑名单校验 |
| `studio/cdp.py` | 最小 CDP 客户端与页面选择 |
| `studio/vision.py` | 模板检测、白色 badge 检测、亮度判断 |
| `studio/clock.py` | 可注入时钟，保证离线回归的确定性 |
| `studio/models.py` | `InputAction`、`PlannedAction`、`MacroSafetyError` |
| `studio/plugin.py` | 插件契约 `GamePlugin`、上下文与 `load_plugin` |
| `studio/runtime.py` | 运行期编排与对外门面 `AutoRunner` |
| `studio/cli.py` | 命令行入口 |
| `studio/lab/` | 工作台服务、项目隔离、草稿存储与前端静态资源 |
| `tests/` | 平台离线测试（契约、Lab、插件分发、坐标、CDP 选页、运行期、CLI） |

## 环境与安装

要求 Python ≥ 3.11（已在 3.12.1 验证），依赖由 `pyproject.toml` 声明：numpy、opencv-python-headless、websocket-client。测试使用标准库 `unittest`，没有额外开发依赖。

```powershell
cd D:\github\auto-runner-studio
uv sync
```

日常命令通过 `uv run` 执行，无需手动激活虚拟环境。

## 运行测试

```powershell
uv run python tests/run_quick.py              # 快速门禁，退出码 0 通过 / 1 失败 / 2 有跳过
uv run python -m unittest discover -s tests   # 全量
```

`tests/run_quick.py` 是显式列出的快速集合，不做全量发现；出现跳过项时返回 2，不视为完整通过。

## 命令行

```powershell
uv run auto-runner --config <v3 或旧版 JSON> --templates <模板目录> [--plugin <模块或 .py 文件>] `
    --dry-run <PNG 文件或目录>

uv run auto-runner --config <JSON> --templates <目录> [--plugin <模块或 .py>] `
    --live [--port 9222] [--url-contains <页面 URL 片段>] [--max-steps 50] `
    [--debug-dir <目录>] [--shots <目录>]

uv run auto-runner-lab --corpus <截图语料目录> --templates <目录> `
    --review-file <草稿 JSON> --config <生产配置 JSON> `
    [--projects-dir <目录>] [--port 8765] [--plugin <模块或 .py>]
```

要点：

- `--dry-run` 只做离线识别，不连接 Chrome，也不发送任何输入。
- `--max-steps 0` 表示不限步数，安全停止、认证页停止与看门狗仍然生效。
- `--url-contains` 只匹配可调试的 `page` target，按完整 URL 做不区分大小写的子串匹配，必须恰好命中一个页面；未命中或命中多个都会在建立连接与发送输入之前报错。参数不能为空。不传时由插件提供默认值，平台本身不猜测页面：存在多个可调试页面且没有过滤器时直接报错。
- Lab 只监听 `127.0.0.1`，只做本地匹配，不发送 CDP 输入。

## 插件接口

插件模块必须暴露名为 `PLUGIN` 的 `GamePlugin` 实例；`--plugin` 接受点分模块路径或 `.py` 文件路径。默认实现全部为空，游戏包只覆盖需要的方法：

| 方法 | 作用 |
| --- | --- |
| `create_state()` | 每个引擎实例的状态对象 |
| `config_rule_keys()` | 插件自有的配置规则键，其条件引用必须存在（如 `state_rules`、`global_interrupts`） |
| `transition_flag()` | 过渡帧标志名 |
| `idle_states()` | 计入全局空闲预算的状态集合 |
| `stop_url_markers()` | 触发人工登录停止的 URL 片段 |
| `default_url_contains()` | 未传 `--url-contains` 时的默认页面过滤值 |
| `lab_legacy_name()` | Lab 中原有工作区的显示名 |
| `before_state_rule(ctx)` | 状态规则命中后的优先覆盖动作 |
| `rule_handler(action)` | 规则动作处理器；返回 `None` 表示该动作未被插件接管 |
| `action_handler(kind)` | 运行期动作处理器；返回退出码则结束运行，返回 `None` 继续循环 |
| `apply_layout(cfg, transform)` / `apply_calibration(cfg, transform)` | 变换插件自有的坐标键 |
| `observe_action(action, engine)` | 每帧动作产出后的观察钩子 |

最小插件：

```python
from studio.plugin import GamePlugin


class MyPlugin(GamePlugin):
    def config_rule_keys(self):
        return ("state_rules", "global_interrupts")


PLUGIN = MyPlugin()
```

行为约定：

- 插件为某动作返回了处理器即完全接管该动作：处理器返回 `None` 表示本帧不产生动作，不会回落到通用 `click_match`。要让通用点击生效，插件不要为 `click_match` 声明处理器。
- 规则或中断动作既没有插件处理器也不是 `click_match` 时，引擎直接抛错，不做静默降级。

## 节点契约 v3

文档形状为 `{ "version": 3, "config": {…}, "condition_nodes": {…}, "automation_nodes": [...] }`：

- `config` 是不透明的旧版基础配置，原样保留。
- 条件节点与自动化节点使用稳定引用 ID；改显示名不会改写引用。
- 不支持的条件类型、字段与动作以只读方式保留，并阻止导出，不会被静默丢弃。
- 只有已保存且通过校验的工作区才能导出；生产配置引用的条件不能从草稿中删除。
- 插件通过 `config_rule_keys()` 声明的规则键会参与引用校验，未声明时忽略。

主要 API：`migrate_config`、`validate_document`、`compile_document`、`compile_config`（均接受 `rule_keys`）。编译使用独立副本，坐标变换不会污染源文档。

## 决策优先级与坐标

决策顺序：过渡帧标志 → 全局中断（带重复上限）→ 状态规则 → 声明式自动化节点 → UNKNOWN 等待。

坐标空间：

- 布局变换把 `layout` 空间的条件 ROI 按 `expected_viewport` 裁剪。
- 校准变换是「布局 ∘ 校准」的合成变换，不裁剪。
- 未声明 `space` 的输入节点会在布局与校准两趟各被变换一次；需要只变换一次时显式写 `space`。

## 安全与退出码

- 每个点击与输入序列在发送前都要通过黑名单校验；序列中任一输入被拒绝时，整段序列不发送。
- 检测到登录/验证码页面立即停止，交由用户在浏览器中手动完成。

| 退出码 | 含义 |
| --- | --- |
| 0 | 业务停止动作，或达到 `--max-steps` |
| 2 | 检测到认证/验证码页面 |
| 3 | 看门狗或全局空闲预算触发 |
| 4 | 拒绝黑名单内的点击或输入序列 |

## 与游戏项目的关系

游戏复现项目位于 `D:\dev\active\drive-isekai`，其中的 `tools/auto_runner/drive_isekai/` 是本平台的一个插件包，`runner.py` 与 `web_lab.py` 是注入游戏默认参数后的薄入口。游戏入口通过环境变量 `AUTO_RUNNER_STUDIO`（默认 `D:\github\auto-runner-studio`）把本仓库根目录加入模块搜索路径，因此**不要求安装本包**；本仓库的 uv 配置用于平台自身的开发与测试。

## 开发约定

- 契约保持 v3，除非插件 API 发生变化。
- 新增平台能力优先通过插件钩子或配置表达，不把游戏业务规则写进平台核心。
- 改动后先跑 `tests/run_quick.py`，再按需跑全量。
