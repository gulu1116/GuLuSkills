---
name: pr-format
description: 规范 Pull Request 的标题、正文及测试说明，适用于中英文 PR 撰写与优化。
---

# PR 格式规范

- 用语自然、准确、易懂，简洁且有信息量，杜绝防御性语言、空泛表述和重复说明。
- 标题采用 `type: 简要说明` 格式，如 `feat`、`fix`、`refactor`，直接体现核心改动。
- 正文开头简要说明改动目的、核心内容及必要的影响范围。
- **主要改动**：按功能或模块组织，说明具体改动；简单 PR 直接列点，无需强行分类。
- **test**：列出实际执行的测试及结果，有关键数据时给出具体数据；未执行的测试如实说明。
- 根据改动规模控制篇幅，语言遵循目标项目的习惯或用户要求。英文 PR 使用 **Changes** 和 **Testing**。需要时在标题前注明 Repo 及源分支 → 目标分支。

# PR 示例

## 示例 1：按功能组织

Client：sdk2-bug-fix → feat/sdk2

标题：fix: 修复 Quanta X3 示例并补齐雷达点云支持

修复 Quanta X3 在传感器读取、机械臂轨迹、数据采集与回放、相机截图中的问题，补齐 Python/C++ 雷达点云示例。音频问题不在本次范围内。

**主要改动：**

- **传感器与机型识别**
  - 修复头部、IMU 独立验证入口未传入机型的问题，IMU 零值正常显示。
  - Radar/TOF 示例适配 EX002 接口撤回，仅将预期的 UNIMPLEMENTED 作为正常结果。
  - 更新 Client 和 Protocol 子模块，支持雷达点云单次读取与连续订阅；示例可分别选择雷达或底盘深度相机。

- **机械臂与数据采集**
  - Python/C++ 机械臂轨迹按实际经过时间执行，C++ 示例姿态与 X3 配置对齐。
  - 补齐 C++ X3 采集配置，覆盖四路相机、关节及底盘传感器。
  - Python 回放补齐腰部控制；C++ 底盘回放改用已开放的速度接口，控制失败时返回错误。

- **相机与示例运行**
  - X3 截图从公开视频流解码，等待视频参数和关键帧，修复中途订阅导致的解码失败。
  - 相机压力测试改用 X3 已开放的双眼和腕部视频流。
  - 修复点云流单次 Ctrl+C 无法退出的问题，更新示例文档和构建产物检查。

**test：**

- 完整构建通过，产物检查覆盖 39 个可执行文件和 49 个共享库。
- 非音频聚合验证 14/14 通过；四路相机截图、20 轮相机压力测试及点云读取通过。
- 实机采集与回放通过；Python/C++ 双臂原问题复测中，未选中臂目标保持不变，实测漂移均小于 0.01 rad。

## 示例 2：按模块组织

标题：feat: xxxxxxxxx

新增 robot_log 日志上传生命周期事件，在每轮日志打包、上传过程中生成 `run.started` 和 `run.finished`，并通过本地 JSONL outbox 持久化。
事件上报默认关闭，通用及 cx002 配置保持现有部署行为不变；支持通过环境变量按部署环境开启。

**主要改动**

`robot_log_config`：
1. 新增事件上报开关、事件文件保留天数和 run 超时时间配置。
2. 通用及 cx002 配置默认关闭事件上报，避免合入后直接影响现有机器人。
3. 从日志扫描配置中排除 `events/` 目录，避免事件文件被收进日志包。

`environment_override` / `robot_log_application`：
1. 支持通过 `ROBOT_LOG_ENABLE_EVENT_REPORT=true/false` 覆盖配置文件中的事件上报开关。
2. 环境变量未设置时沿用配置文件；值不合法时明确报错并终止启动。

`run_event/`：
1. 新增 `run.started` 和 `run.finished` 事件模型，记录机器人信息、触发方式、网络及上传权限、文件筛选、日志包和上传结果等上下文。
2. 新增独立 JSONL outbox，支持完整行落盘、文件滚动、过期清理和异常文件隔离。
3. 支持事件幂等和启动恢复，避免进程重启或重试产生重复事件。

`packer_component`：
1. 每轮计划打包或强制打包开始时创建 `run.started`，记录触发方式、网络、上传权限及文件筛选结果。
2. 无文件、筛选跳过或打包失败等无需进入上传流程的场景，直接生成对应 `run.finished`。
3. 日志包成功发布时记录实际生成时间，并在代码层再次排除事件目录，兼容尚未更新配置文件的部署环境。

`uploader_component`：
1. 将 run 上下文与实际日志包绑定，根据真实上传成功或失败结果生成相同 `run_id` 的 `run.finished`。
2. 重启后恢复未完成的 run，超过 TTL 时补充 timeout；timeout 后真实上传结果仍可继续上报，并使用后续事件序号。
3. 已存在终态时不重复生成 finished，保证 started、timeout 和真实上传结果的事件顺序及幂等性。

`local_log_file_manager`：
1. 在现有上传状态文件中持久化日志包对应的 run ID 和事件上下文，并兼容旧版本状态文件。
2. 状态持久化失败时完整恢复原有内存状态，避免留下无效或不完整记录。
3. 日志保留天数为 0 时，先完成对应 finished 事件，再删除日志包和 checkpoint。

**test**
- xxxxxxxxxxx
- xxxxxxxxxx

## 示例 3：英文 PR

This PR reduces duplicated logic in file stream setup, child lookup, and XML writer settings by sharing common implementations.

**Changes**

- Share file-open checks and locale setup across the JSON, XML, INI, and INFO file overloads.
- Introduce a private `find_child` helper to centralize path copying and traversal.
- Reuse `property_tree::detail::widen` in `xml_parser::widen`.

These changes reduce duplication while preserving existing interfaces and behavior.

**Testing**

Validated on Ubuntu 24.04 with GCC 13.3, Clang 18.1, and Boost 1.90.0 dependencies.

- All runtime and compile targets in `test/Jamfile.v2`, including eight runtime tests, `test_json_parser3`, 35 self-contained headers, and five examples. Built directly with GCC in C++11 mode using `-Wall -Wextra -Werror`.
- External regression suite: 3,708 assertions and 1,200 generated format round trips, with byte-identical output before and after refactoring. Additional checks cover path reuse, XML widening, and exception source locations.
- ASan, UBSan, and leak checks passed on both the baseline and final implementation.
- `git diff --check` passed.