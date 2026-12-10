# Android ADB 输入后端方案

- 状态：方案待实施
- 平台：`android`
- 输入后端：`adb`
- 目标：在现有平台化契约下，为 Android 模拟器提供可落地、可测试、无设备端常驻组件的输入后端
- 非目标：多点触控、minitouch、scrcpy、文本/按键输入、UI 语义树、自动设备发现

## 1. 结论

首版采用 ADB `input` 作为 Android 输入基线：

- 设备选择必须显式指定 `serial`，不自动猜测；
- 截图使用 `adb exec-out screencap -p`；
- 点击使用 `adb shell input tap`；
- 拖拽使用 `adb shell input swipe`，整段手势由一个进程完成；
- 固定坐标只使用设备屏幕像素，不进入 CDP 的 `ref/layout` 坐标体系；
- 输入类型新增 `android.click`、`android.drag`、`android.wait`；
- 契约仍只表达点击、拖拽、等待，ADB 只是会话层实现，后续可替换为 scrcpy。

选择 ADB 的原因：

- 覆盖 AVD、主流第三方模拟器和真机，兼容面最大；
- 设备端无需安装 APK、无需常驻进程、无需 root；
- 没有客户端/服务端版本锁，设备重启后无需恢复组件；
- 当前主循环默认每轮等待 1.5s，ADB 进程开销不是主要瓶颈；
- 实现和单测成本最低，失败模式清晰。

主要代价：

- 每次输入都有进程启动和 adb 往返开销，延迟抖动高于常驻 socket；
- 不支持多点触控；
- 拖拽只能线性插值，无法表达曲线路径和压力；
- 密集点击序列的时序精度有限。

当出现多点触控、短间隔精确序列或高频手势需求时，再评估 scrcpy 控制协议；不把 scrcpy 作为首版依赖。

## 2. 现有架构与改动边界

现有平台抽象：

- `studio/platforms.py` 定义 `PlatformSession` 和 `create_session`；
- 会话接口包含截图、URL、视口、点击、拖拽；
- `studio/input_types.py` 按平台注册输入类型；
- `studio/runtime.py` 的实机循环每轮读取 URL、设置视口、截图、评估条件、执行动作；
- Lab 使用 `draft.json` 中的 `platform` 决定可用输入类型。

Android 后端需要的改动：

| 位置 | 改动 |
| --- | --- |
| 新增 `studio/adb.py` | `AdbClient`：解析 adb、执行命令、超时和错误映射 |
| `studio/platforms.py` | 新增 `AndroidAdbSession`，注册 `android` 平台 |
| `studio/platforms.py` | `create_session` 支持平台相关选项，而不是只支持 CDP 的 `port`/`url_contains` |
| `studio/input_types.py` | 注册 `android.click`、`android.drag`、`android.wait` |
| `studio/cli.py` | 新增 `--serial`；Android 配置不再要求 `--port`/`--url-contains` |
| `studio/runtime.py` | URL 与视口改为平台能力；Android 跳过 URL 停止判断和视口设置 |
| `studio/runtime.py` | `expected_viewport` 在 Android 下优先使用设备实际屏幕尺寸 |
| `studio/coordinates.py` | Android 固定坐标只使用 `screen` 空间，不应用 ref/layout/校准 |
| `studio/lab/server.py`、`studio/lab/store.py` | Lab 项目支持平台选择；一键调试命令按平台生成参数 |
| `tests/` | 覆盖命令构造、尺寸解析、契约平台校验、Lab 命令生成 |

约束：

- 不保留 CDP 与 Android 之间的兼容别名；
- 平台不匹配的输入类型由契约直接拒绝；
- 不把 `adb.click`、`scrcpy.click` 等后端名称写进业务语义，输入类型只表达动作。

## 3. ADB 客户端设计

### 3.1 命令执行

新增 `studio/adb.py`：

```python
class AdbError(RuntimeError):
    pass


class AdbClient:
    def __init__(self, serial: str, adb_path: str = "adb", timeout: float = 5.0) -> None: ...

    def run(self, *args: str, timeout: float | None = None) -> bytes: ...

    def shell(self, *args: str, timeout: float | None = None) -> str: ...
```

要求：

- 所有命令使用参数数组，不使用 `shell=True`；
- 统一加上 `-s <serial>`；
- 捕获 stdout/stderr/returncode；
- 非零退出码抛出 `AdbError`，消息包含子命令和 stderr；
- 命令超时抛出明确错误，不静默重试；
- 截图命令单独设置更长超时。

adb 可执行文件解析顺序：

1. 显式配置的 `adb_path`；
2. 环境变量 `ADB`；
3. PATH 中的 `adb`。

第三方模拟器可能自带不同版本的 adb。文档和错误提示应明确：优先使用模拟器自带的 adb，或保证 PATH 中只有一个 adb server 版本；不要用 `adb kill-server` 作为常规修复手段，它会中断同一主机上的其他任务。

### 3.2 连接预检

`AndroidAdbSession.connect()` 至少执行：

```text
adb -s <serial> get-state
adb -s <serial> shell getprop ro.build.version.sdk
adb -s <serial> shell wm size
adb -s <serial> shell settings get system accelerometer_rotation
adb -s <serial> shell settings get system user_rotation
```

返回元数据：

```python
{
    "platform": "android",
    "serial": serial,
    "title": f"Android device {serial}",
    "url": "",
    "width": width,
    "height": height,
    "sdk": sdk,
    "orientation_locked": bool,
}
```

规则：

- `get-state` 不是 `device` 就报错，覆盖 `offline`、`unauthorized`、`no devices`；
- 多设备且未提供 `serial` 直接报错，不自动选择；
- `wm size` 优先使用 `Override size`，没有则使用 `Physical size`；
- 方向未锁定（`accelerometer_rotation=1`）时给出警告；模板坐标会随旋转失效；
- 屏幕实际尺寸以首帧截图为准；如果与 `wm size` 不一致，以截图尺寸为准并警告；
- 首版不处理折叠屏、副屏和多显示设备，只使用主显示。

### 3.3 截图

```text
adb -s <serial> exec-out screencap -p
```

要求：

- 必须使用 `exec-out`，不要使用 `shell screencap -p`；后者在 Windows 上可能把 PNG 中的换行改写为 CRLF，导致图片损坏；
- stdout 按二进制读取，交给 `cv2.imdecode` 解码为 BGR；
- 解码失败立即报错，不返回占位图；
- 截图超时建议 15s，超时后报明确错误；
- 不在截图命令中做重试；由上层决定是否重试。

### 3.4 输入

```text
点击：adb -s <serial> shell input tap <x> <y>
拖拽：adb -s <serial> shell input swipe <x1> <y1> <x2> <y2> <duration_ms>
长按：adb -s <serial> shell input swipe <x> <y> <x> <y> <duration_ms>
```

要求：

- 坐标必须是设备当前方向下的屏幕像素；
- 点击前检查坐标是否落在屏幕范围内，越界直接拒绝；
- 拖拽使用单个 `swipe` 进程完成，duration 由输入配置提供；
- `input` 命令只返回进程退出码，不代表游戏一定接收到了事件；需要结合截图状态判断；
- 首版不调用 `input motionevent`：它需要 Android 8+，逐事件启动进程会造成拖拽抖动，且不能解决多点触控问题；
- 首版不调用 `sendevent`，因为它需要 root 且与设备事件码绑定。

## 4. 会话接口适配

当前 `PlatformSession` 包含 CDP 语义较强的 `get_page_url` 和 `set_viewport`。Android 首版有两种接法：

### 方案 A：最小改动

- `get_page_url()` 返回空字符串；
- `set_viewport()` 为空操作；
- `connect()` 返回 `url=""`；
- 运行循环保持原样，URL 停止标记永远不会命中。

优点：改动小。缺点：运行循环仍在执行无意义的平台调用，日志和语义容易误导。

### 方案 B：显式能力（推荐）

为平台会话增加能力标记：

```python
supports_url: bool
supports_viewport: bool
```

`run_live` 根据能力决定：

- `supports_url=False`：跳过 URL 停止判断；
- `supports_viewport=False`：跳过 `set_viewport`；
- 平台登录/CAPTCHA 停止标记属于 CDP 语义，Android 不应复用。

推荐方案 B，避免把“空字符串 URL”当成隐式兼容层。

## 5. 输入契约

### 5.1 `android.click`

字段：

| 字段 | 说明 |
| --- | --- |
| `position` | `match` 或 `fixed` |
| `source` | 位置来源条件；留空时按条件顺序取首个命中 |
| `anchor` | 命中框内位置 |
| `offset_x`、`offset_y` | 命中框内偏移 |
| `x`、`y` | `fixed` 时的屏幕像素坐标 |
| `wait_sec` | 执行后的等待时间 |

约束：

- 不提供 `space` 字段；固定坐标就是设备屏幕坐标；
- 点击起始点可以使用 `source="*"`，按条件顺序逐个点击每个条件的最优命中；这不是多点触控，而是多次顺序点击；
- `wait_sec` 默认 1.5s，保持与现有自动节点一致。

### 5.2 `android.drag`

字段：

| 字段 | 说明 |
| --- | --- |
| `position`、`source`、`anchor`、`offset_x/y` | 起点来源 |
| `x`、`y` | 起点为固定坐标时使用 |
| `end_position`、`end_source`、`end_anchor`、`end_offset_x/y` | 终点来源 |
| `x2`、`y2` | 终点为固定坐标时使用 |
| `duration_ms` | 手势持续时间，默认 300，建议范围 50–5000 |
| `wait_sec` | 执行后的等待时间 |

约束：

- 起点和终点都必须是设备屏幕像素；
- 不支持曲线路径、压力和多个触点；
- 拖拽只使用一个 `input swipe` 进程。

### 5.3 `android.wait`

字段：`wait_sec`，默认 1.0s，不发送输入。

### 5.4 长按

首版不新增 `android.long_press`。如果实际需要，可以：

- 临时用起终点相同的 `android.drag`，设置较长 `duration_ms`；
- 或新增 `android.long_press`，字段与点击一致，外加 `duration_ms`。

建议等出现真实需求后再增加类型，避免首版契约膨胀。

### 5.5 不支持的能力

- 多点触控；
- 压力；
- 文本输入；
- 按键事件；
- 滚动事件；
- 自定义手势路径。

这些能力如果后续需要，优先通过新的输入类型和 scrcpy 后端实现，不修改 ADB 后端的语义。

## 6. 坐标与视口

Android 使用设备屏幕像素：

- 模板匹配坐标来自截图，直接作为 `input tap/swipe` 坐标；
- 固定坐标也是屏幕像素，不做 DPI 换算、不做窗口缩放换算；
- 不进入 `ref`/`layout` 坐标空间，不应用 `CoordinateTransformer` 的布局和校准变换；
- 安全黑名单区域同样使用屏幕像素。

方向处理：

- 启动时要求锁定方向；
- 模板应在同一方向下采集；
- 如果运行中方向变化，截图尺寸和坐标会同时变化，应立即停止并提示重新校准，而不是继续点击；
- 首版不支持自动旋转适配。

视口处理：

- Android 不调用 `set_viewport`；
- `expected_viewport` 优先取 `wm size` 和首帧截图尺寸；
- 配置中的 `expected_viewport` 可以作为显式覆盖，但与设备尺寸不一致时打印警告；
- 不尝试修改模拟器分辨率。

## 7. 运行循环适配

决策引擎、条件评估、自动化节点、看门狗逻辑保持不变。

需要处理：

1. URL 停止判断：Android 无 URL，跳过；登录/CAPTCHA 需要玩家手动处理，或后续通过模板条件表达；
2. `set_viewport`：Android 不执行；
3. `expected_viewport`：使用设备实际尺寸，避免默认 1264×765 造成误报；
4. `max_steps`：保持不变，仍按循环次数限制；
5. `--shots`：保持不变，按状态变化保存截图；
6. `max_same_state_ticks`、`max_battle_idle_steps`：仍按循环次数统计，不改为时间；
7. 默认等待：首版保持现有 1.5s，实测后再决定是否降低。

## 8. 延迟与性能

ADB 路径的耗时构成：

- adb 主机子进程启动；
- adb 与设备通信；
- 设备端 `input` 进程启动；
- Android 输入分发；
- 配置的 `wait_sec`。

特点：

- 单次点击延迟和抖动高于常驻 socket；
- 拖拽因为是一个 `swipe` 进程，通常比逐事件发送稳定；
- 连续 N 次点击会产生 N 次进程启动，密集序列误差累积；
- 截图 `screencap` 本身也有明显耗时，可能成为一轮循环的主要成本。

优化顺序：

1. 先减少每轮等待时间；
2. 减少启用条件数量、缩小 ROI、减少模板缩放尺度；
3. 降低截图分辨率或裁剪截图；
4. 仍不满足时再评估 scrcpy 控制协议。

## 9. 兼容性与运维

### 9.1 Android 版本

- `input tap`、`input swipe` 覆盖范围广；
- `input motionevent` 需要 Android 8+，首版不使用；
- `screencap`、`wm size` 在常见版本可用；
- 不同 OEM 的 `input` 行为可能有差异，需要设备池实测。

### 9.2 设备与 adb

- 必须显式提供 serial；
- 多设备未指定 serial 直接报错；
- 设备未授权、离线、被其他 adb server 占用时给出明确错误；
- 第三方模拟器可能自带 adb，版本冲突时优先使用模拟器自带版本；
- 不建议自动执行 `adb kill-server`；
- 无线 adb 的延迟和抖动高于 USB，低延迟场景优先 USB。

### 9.3 注入权限

- ADB `input` 通过 shell 注入，不需要 root；
- 部分 ROM 可能限制注入，需要开启“USB 调试（安全设置）”或类似选项；
- 锁屏、安全窗口、系统弹窗可能吞掉输入；运行前应解锁并关闭遮挡窗口；
- 首版不尝试绕过系统安全限制。

### 9.4 安全边界

- adb 本身是高权限通道，只允许本机可信进程访问；
- 不要把 adb TCP 端口暴露到不可信网络；
- 不记录设备序列号之外的敏感信息；
- 输入坐标来自配置和匹配结果，仍需经过安全黑名单校验。

## 10. 错误处理

统一错误类型：

```python
class AndroidSessionError(RuntimeError): ...
class AdbError(AndroidSessionError): ...
class AndroidPreflightError(AndroidSessionError): ...
class AndroidInputError(AndroidSessionError): ...
```

必须覆盖：

- adb 不存在；
- 设备未授权/离线/不存在；
- 多设备未指定 serial；
- `wm size` 解析失败；
- 截图超时或 PNG 解码失败；
- 输入坐标越界；
- 方向变化；
- `input` 命令非零退出；
- 屏幕尺寸与配置不一致。

原则：

- 不静默回退到其他 adb 命令；
- 不吞掉 stderr；
- 不在输入失败后继续执行同一轮剩余输入；
- 错误信息包含 serial、命令阶段和原始 stderr。

## 11. 测试策略

单元测试不依赖真实模拟器：

- 注入 fake runner，断言命令数组；
- 覆盖 `tap`、`swipe`、`exec-out screencap` 参数；
- 覆盖 `wm size` 的 `Physical size` / `Override size` 解析；
- 覆盖多设备、未授权、离线、超时、非零退出；
- 使用固定 PNG fixture 测试截图解码；
- 覆盖坐标越界拒绝；
- 覆盖契约平台校验：Android 配置拒绝 `cdp.*`，CDP 配置拒绝 `android.*`；
- 覆盖 Lab 平台选择和调试命令生成。

真实模拟器验证作为人工冒烟测试，不放入默认 CI，也不主动执行端到端测试。

## 12. 实施阶段

### 阶段 1：ADB 核心

- 新增 `studio/adb.py`；
- 新增 `AndroidAdbSession`；
- 注册 `android` 平台；
- 新增 `android.click`、`android.drag`、`android.wait`；
- CLI 增加 `--serial`；
- 补齐单元测试。

### 阶段 2：运行时与 Lab

- 运行循环适配 URL/视口能力；
- Android 使用设备实际屏幕尺寸；
- Lab 项目支持选择 `android` 平台；
- 一键调试命令按平台生成参数；
- 补齐契约和 Lab 测试。

### 阶段 3：可选增强

- `android.long_press`；
- 可配置的 `duration_ms`；
- 截图裁剪/降分辨率；
- scrcpy 控制协议后端（独立方案，不与 ADB 混用）。

## 13. 验收标准

- Android 配置可以完成连接、截图、条件匹配、点击、拖拽和等待；
- 点击和拖拽坐标与截图坐标系一致；
- 多设备未指定 serial 时明确失败；
- CDP 配置与 Android 配置不能混用输入类型；
- Android 运行不调用 URL 停止判断和 `set_viewport`；
- 屏幕尺寸不一致、方向变化、坐标越界有明确错误；
- 单元测试可在没有模拟器的环境运行；
- Lab 能创建 Android 项目并生成包含 `--serial` 的调试命令。

## 14. 待裁决项

1. 首版是否只支持 ADB：建议是；
2. 是否强制显式 serial：建议是；
3. Android 固定坐标是否只允许 `screen`：建议是；
4. `android.drag.duration_ms` 默认值是否取 300ms：建议是；
5. 首版是否支持长按：建议否，先复用零距离拖拽；
6. 是否新增平台能力标记而不是 no-op URL/视口：建议能力标记；
7. 是否首版支持多点触控：建议否；
8. 是否首版引入 scrcpy：建议否，等真实低延迟/多点需求出现。

## 15. 非目标

- minitouch 或 STFService 集成；
- scrcpy server 集成；
- 多点触控和压力；
- 文本输入、按键事件、滚动事件；
- UI 自动化树和语义选择器；
- 副屏、折叠屏、多显示设备；
- 无线 adb 的自动发现和重连；
- 绕过锁屏或系统安全限制。

## 附录：ADB 与 scrcpy 的边界

| 维度 | ADB `input` | scrcpy 控制协议 |
| --- | --- | --- |
| 首版定位 | 默认后端 | 后续可选后端 |
| 延迟 | 每次输入启动设备端进程，抖动较大 | 常驻 server + 持久 socket，延迟更低更稳 |
| 多点触控 | 不支持 | 支持 pointerId 多指 |
| 时序精度 | 密集点击受进程启动影响 | 可连续发送事件 |
| 版本兼容 | 无客户端/服务端版本锁 | server 与客户端必须精确同版本 |
| 设备端组件 | 无 | 需推送并启动 scrcpy-server |
| 维护成本 | 低 | 中高，需要协议和生命周期管理 |
| 适用场景 | 点击、拖拽、低频流程 | 多点、精细手势、短间隔序列 |

结论：ADB 是首版基线；scrcpy 只在明确出现多点或低延迟需求时引入，并且必须锁定 server 版本、补齐协议测试。
