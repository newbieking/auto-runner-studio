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
| `studio/node_types.py` | 条件节点类型注册表：字段描述、归一化、评估与预览覆盖层 |
| `studio/schema.py` | 契约与节点注册表共用的原语校验 |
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

uv run auto-runner-lab [--data-dir <项目数据根目录>] [--port 8765] [--plugin <模块或 .py 文件>]
```

要点：

- `--dry-run` 只做离线识别，不连接 Chrome，也不发送任何输入。
- `--max-steps 0` 表示不限步数，安全停止、认证页停止与看门狗仍然生效。
- `--url-contains` 只匹配可调试的 `page` target，按完整 URL 做不区分大小写的子串匹配，必须恰好命中一个页面；未命中或命中多个都会在建立连接与发送输入之前报错。参数不能为空。不传时由插件提供默认值，平台本身不猜测页面：存在多个可调试页面且没有过滤器时直接报错。
- Lab 只监听 `127.0.0.1`，只做本地匹配，不发送 CDP 输入。

### auto-runner 使用说明

两种运行模式，二选一：`--dry-run` 离线识别，`--live` 实机运行；都不提供时只打印帮助并以退出码 1 结束，同时提供时优先 `--dry-run`：

```powershell
uv run auto-runner --config <JSON> --templates <目录> [--plugin <模块或 .py>] --dry-run <PNG 文件或目录>

uv run auto-runner --config <JSON> --templates <目录> [--plugin <模块或 .py>] --live `
    [--port 9222] [--url-contains <页面 URL 片段>] [--max-steps 50] `
    [--debug-dir <目录>] [--shots <目录>]
```

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `--config` | 是 | 节点契约 JSON（v3 或旧版，自动迁移） |
| `--templates` | 是 | 模板图片目录 |
| `--plugin` | 否 | 游戏插件（点分模块或 `.py`），提供规则键、默认页过滤与动作钩子 |
| `--dry-run` | 二选一 | 离线识别：PNG 文件，或目录下所有 `*.png`；打印每帧状态/动作/坐标/命中分数，不连 Chrome、不发输入 |
| `--live` | 二选一 | 通过 CDP 连接 Chrome 实机运行 |
| `--port` | 否 | Chrome CDP 端口，默认 `9222` |
| `--url-contains` | 否 | 按 URL 子串（不区分大小写）选择唯一可调试 `page`；不传时由插件提供默认值，存在多个页面且无过滤器时报错 |
| `--max-steps` | 否 | 实机循环上限，默认 `50`；`0` 为不限（安全停止、认证页停止与看门狗仍然生效） |
| `--debug-dir` | 否 | 调试输出目录，默认 `captures/auto_runner_debug`，写入 `events.jsonl` 与看门狗截图 |
| `--shots` | 否 | 实机模式：状态变化时保存关键帧 PNG |

示例：

```powershell
uv run auto-runner --config .\config.json --templates .\templates --dry-run .\captures\shot.png

uv run auto-runner --config .\config.json --templates .\templates --live `
    --url-contains "game" --max-steps 100 --shots .\captures\shots
```

要点：

- 实机启动时会把视口固定为配置中的 `expected_viewport`（缺省 1264×765），并在第一步前完成布局与校准坐标变换。
- `--dry-run` 会先打印已加载的模板列表，读图失败的帧标记为 `[SKIP]` 后继续。
- 各退出码含义见「安全与退出码」小节。

### Lab 使用说明

所有项目数据默认隔离保存在仓库根下的 `data/lab/`（已被 `.gitignore` 忽略，不会污染工作树）：

```powershell
uv run auto-runner-lab [--data-dir <项目数据根目录>] [--port 8765] [--plugin <模块或 .py 文件>]
```

| 参数 | 必填 | 说明 |
| --- | --- | --- |
| `--data-dir` | 否 | 项目数据根目录，默认 `<仓库根>/data/lab`；每个项目一个子目录，首次新建项目时自动创建 |
| `--port` | 否 | 监听端口，默认 `8765`，取值 1–65535 |
| `--plugin` | 否 | 游戏插件（点分模块或 `.py`），用于规则键校验 |

**项目隔离**：每个项目完全独立保存在 `<data-dir>/<项目 ID>/` 下：

| 路径 | 内容 |
| --- | --- |
| `screenshots/` | 项目截图语料与上传的测试画面（在 `uploads/` 子目录） |
| `templates/` | 项目模板图片与上传的模板（在 `uploads/` 子目录） |
| `draft.json` | 草稿工作区 |
| `production.json` | 生产配置（导出目标） |
| `project.json` | 项目元数据（名称等） |
| `.history/` | 保存时的草稿与生产配置快照 |

**节点类型**：条件节点由 `studio/node_types.py` 注册表驱动，工作台通过 `/api/node-types` 动态渲染表单。

| 类型 | 可编辑 | 说明 |
| --- | --- | --- |
| `template_match` | 是 | OpenCV 模板匹配：模板、阈值、尺度、ROI、灰度 |
| `white_badge` | 是 | ROI 内白色像素占比，用于半透明按钮状态 |
| `transition` | 否 | 整帧过渡帧判断，仅运行时使用 |

**组合条件**：一个工作台节点可包含多个条件，判定方式为“单一条件 / 全部满足 / 任一满足”，导出为 v3 契约的 `condition` / `when_all` / `when_any`。全部或任一模式下按条件列表顺序匹配，首个提供定位的命中项作为“匹配中心”点击位置；测试与预览会对每个条件分别求值，再按判定方式合并结果。被多个自动化节点共享的条件仍以只读方式保留。

新增类型只需改注册表并补测试：契约校验、运行时分发、工作台表单、预览覆盖层、匹配测试接口与导出都按描述符工作，不需要按类型名改代码。画布支持在截图预览上拖拽框选 ROI，以及框选区域直接生成模板（保存到项目 `templates/uploads/`）；预览框选结果由节点评估返回的通用覆盖层（rect/point）渲染。

启动时校验端口与插件，失败直接退出；端口无法监听时报错退出。启动后终端打印实际监听地址与项目数据目录。按 `Ctrl+C` 退出。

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

## 开发约定

- 契约保持 v3，除非插件 API 发生变化。
- 新增平台能力优先通过插件钩子或配置表达，不把游戏业务规则写进平台核心。
- 改动后先跑 `tests/run_quick.py`，再按需跑全量。
