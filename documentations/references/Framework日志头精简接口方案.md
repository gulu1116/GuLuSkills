# Framework 日志头精简接口方案

> 方案状态：讨论定稿，待开发
> 适用范围：`src/framework` 日志模块
> 核心结论：保留现有完整日志接口及输出行为不变；新增一族显式 opt-in 的精简日志宏，由启动配置决定精简头中是否保留 `module`、`文件名:行号`、`函数名`、`线程ID`。时间和日志级别始终强制输出，不提供配置开关。

## 一、需求背景

Framework 当前所有日志都使用完整日志头：

```text
[时间戳|级别|module|文件名:行号|函数名|线程ID] 正文\n
```

例如：

```text
[2026-08-28 14:23:05.123|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] force upload append .logging files: added=3
```

完整头适合错误定位和常规业务排查，但对部分高频状态、周期性统计、心跳或正文自带完整上下文的日志来说，`文件名:行号`、`函数名`等字段存在重复开销。

本需求的本质不是修改 Framework 的默认日志格式，而是：

1. 保留当前完整日志接口，所有存量调用继续输出完整头；
2. 新增一个由业务代码主动选择的精简日志接口；
3. 精简接口允许业务按进程配置可选字段；
4. 精简接口在不配置时使用统一、可预期的默认组合；
5. 不修改现有 sink、日志级别过滤、缓冲区、文件轮转、DDS 发布和 abort 行为。

## 二、现有实现结论

日志主链路位于 `src/framework/src/frame/log/`：

```text
XRLOG_INFO(module)
  → XRLOG_IF：判断日志级别
  → 构造 LogMessage(level, module, __FILE__, __LINE__, __FUNCTION__, Logging::Log)
  → LogMessage::GenerateHeader()：把完整日志头写入 LogBuf
  → operator<<：把正文追加到同一个 LogBuf
  → LogMessage 析构：补 \n\0，并调用 Logging::Log
  → Logging::Log：把同一条完整字符串交给所有 ILogger 后端
```

当前有三个 Framework 日志后端：

- `StdoutLogger`：输出到标准输出；
- `RotateFileLogger`：写入轮转日志文件；
- `PublisherLogger`：通过 `framework::msg::LogMessages` 发布。

日志头在 `LogMessage` 构造阶段已经生成，后端只拿到最终字符串。因此，本方案应该在 `LogMessage` 生成日志头时决定字段，而不是让每个 logger 后端重新解析或裁剪字符串。

这一点也决定了：同一条精简日志在 stdout、文件和 publisher 中使用相同的头格式。第一版不支持“stdout 使用完整头、文件使用精简头”这类按后端区分的格式。

## 三、已确认的设计约束

### 3.1 必须满足

1. **现有 `XRLOG_*` 宏行为不变。**
   - 不使用新接口的业务不受任何影响；
   - 现有日志继续输出 `[时间|级别|module|文件:行号|函数名|线程ID]`；
   - 现有 `XRLOG_*_EVERY_N`、`XRLOG_ABORT`、`XRLOG_CHECK` 行为不变。

2. **精简日志必须由调用点主动选择。**
   - 普通调用使用 `XRLOG_INFO(module)`；
   - 需要精简头的调用改用 `XRLOG_INFO_BRIEF(module)`；
   - 只修改配置、不改调用宏，不会把任何现有日志变成精简日志。

3. **时间和日志级别为强制字段。**
   - 所有完整日志和精简日志都必须有时间；
   - 所有完整日志和精简日志都必须有日志级别；
   - proto 中不定义 `enable_time`、`enable_level`，从类型层面禁止配置。

4. **以下四个字段允许独立配置。**
   - `module`；
   - `文件名:行号`，作为一个不可拆分的字段；
   - `函数名`；
   - `线程ID`。

5. **字段输出顺序固定。**

```text
时间 → 级别 → module → 文件名:行号 → 函数名 → 线程ID
```

关闭字段只会让该字段缺席，不会改变其他字段的相对顺序。

6. **精简日志的默认组合固定为：**

```text
[时间|级别|module|线程ID]
```

### 3.2 第一版明确不做

1. 不修改 `src/logger` 中独立的 `xr::sdk::logger`；
2. 不修改现有完整日志头，不默认删除函数名；
3. 不迁移现有约 8000 处 `XRLOG_*` 调用；
4. 不支持运行时热更新，修改配置后需要重启节点；
5. 不支持按 logger 后端分别配置格式；
6. 不新增无头 `RAW` 日志；
7. 不在第一版新增 `_BRIEF_EVERY_N` 宏，避免在没有实际调用需求时扩大宏接口；
8. 不做时间戳缓存、短日期、级别单字符等其他日志优化，这些与本需求分开评估。

## 四、最终方案：调用接口和格式配置分成两个维度

这个方案有两个独立的选择：

### 4.1 调用点决定“是否使用精简头”

```cpp
// 原有接口：始终使用完整日志头
XRLOG_INFO(robot_log) << "start pack";

// 新增接口：使用 brief_log_header 配置决定精简头字段
XRLOG_INFO_BRIEF(robot_log) << "pack tick, queue=" << queue_size;
```

这一步由写业务代码的人决定。配置无法表达“只有某一行日志使用精简头”，因此必须有新的调用接口。

### 4.2 配置决定“精简头包含哪些可选字段”

配置是进程级的。同一个节点进程内，所有 `XRLOG_*_BRIEF` 调用共享同一套 `brief_log_header` 配置。

这两层组合后的行为如下：

| 业务调用 | 是否配置 `brief_log_header` | 实际输出 |
|---|---|---|
| `XRLOG_INFO` | 否 | 完整头，保持现状 |
| `XRLOG_INFO` | 是 | 仍然是完整头，配置对原有接口无效 |
| `XRLOG_INFO_BRIEF` | 否 | 默认精简头 `[时间|级别|module|线程ID]` |
| `XRLOG_INFO_BRIEF` | 是 | 按配置输出可选字段，时间和级别始终存在 |

这张表是兼容性的核心：**配置只影响新接口，不影响旧接口。**

## 五、配置设计

### 5.1 Proto 定义

在 `src/framework/src/frame/proto/application_config.proto` 中新增：

```proto
// 精简日志头字段开关。
// 仅影响 XRLOG_*_BRIEF 系列宏，不影响 XRLOG_* 普通宏。
// 时间和日志级别为强制字段，不提供配置开关。
message BriefLogHeaderConfig {
    // module，例如 robot_log
    optional bool enable_module = 1 [default = true];

    // 文件名:行号，例如 packer_component.cpp:755
    optional bool enable_file_line = 2 [default = false];

    // 函数名，例如 AppendForceLoggingFiles
    optional bool enable_func_name = 3 [default = false];

    // Linux 线程 ID
    optional bool enable_thread_id = 4 [default = true];
}
```

在现有 `LogConfig` 中追加字段，不占用已有编号：

```proto
message LogConfig {
    // 现有字段 1～6 保持不变
    optional BriefLogHeaderConfig brief_log_header = 7;
}
```

### 5.2 默认配置必须和默认输出一致

默认组合是：

```text
[时间|级别|module|线程ID]
```

因此四个 proto 默认值必须是：

| 配置字段 | 默认值 | 默认是否输出 |
|---|---:|---:|
| `enable_module` | `true` | 是 |
| `enable_file_line` | `false` | 否 |
| `enable_func_name` | `false` | 否 |
| `enable_thread_id` | `true` | 是 |

以下三种配置写法应得到完全相同的精简头：

```text
# 写法一：整块不写
# 结果：[时间|级别|module|线程ID]
```

```proto
// 写法二：写空块，所有字段使用 proto default
brief_log_header {
}
```

```proto
// 写法三：显式写出默认配置，推荐作为配置示例
brief_log_header {
    enable_module: true
    enable_file_line: false
    enable_func_name: false
    enable_thread_id: true
}
```

为了防止 C++ 默认掩码与 proto 默认值将来被单独修改，测试必须锁定两者的一致性：

```cpp
EXPECT_EQ(BuildBriefLogHeaderFields(default_proto_config), kDefaultBriefLogHeaderFields);
```

### 5.3 业务可以自由开关四个可选字段

例如，业务不需要 module 和线程ID，但希望保留源码位置和函数名：

```proto
brief_log_header {
    enable_module: false
    enable_thread_id: false
    enable_func_name: true
    enable_file_line: true
}
```

对应输出：

```text
[2026-08-28 14:23:05.123|INFO|packer_component.cpp:755|AppendForceLoggingFiles] start pack
```

四个字段全部关闭也是合法配置：

```proto
brief_log_header {
    enable_module: false
    enable_file_line: false
    enable_func_name: false
    enable_thread_id: false
}
```

对应最简输出：

```text
[2026-08-28 14:23:05.123|INFO] start pack
```

这里不人为禁止“只保留函数名”“关闭 module”等组合。它们可能不是推荐组合，但不会破坏日志系统。既然提供了字段开关，就应尊重业务配置，不做“配置了但被框架静默改回去”的隐式行为。

> 字段名称是 `module`，不是 `model`。

### 5.4 时间和级别不能被配置

proto 中没有以下字段：

```proto
// 不存在，也不允许新增
// enable_time
// enable_level
```

因此业务无法合法关闭时间或级别。按当前 Framework 配置加载方式，下面的写法不会被忽略，而是直接解析失败：

```proto
brief_log_header {
    enable_time: false
}
```

```proto
brief_log_header {
    enable_level: false
}
```

原因是 `application.conf` 通过 `google::protobuf::TextFormat::Parse` 严格解析，未启用未知字段忽略。解析失败后：

```text
ConfigSingleton::LoadFromFile() 返回 false
  → Application::OnPreInitialize() 中 XRLOG_CHECK 失败
  → 打印失败信息并 abort
```

这种 fail-fast 行为是预期设计：时间和级别不是“配置了但不生效”，而是根本不存在对应配置项。

### 5.5 配置漏写和乱写的结果

按当前 `ProtobufTextFormat::ParseFromFile` 行为：

| 配置情况 | 结果 |
|---|---|
| 整个 `brief_log_header` 不写 | 使用默认组合 |
| 写 `brief_log_header {}` | 使用默认组合 |
| 某一个 bool 字段不写 | 该字段使用 proto default |
| 正确写小写 `true` / `false` | 按配置生效 |
| 字段名拼错 | 配置解析失败，节点启动失败 |
| 块名拼错 | 配置解析失败，节点启动失败 |
| 写不存在的 `enable_time` / `enable_level` | 配置解析失败，节点启动失败 |
| 写 `yes`、`on` 或空值 | 配置解析失败，节点启动失败 |
| 同一个字段重复配置 | 配置解析失败，节点启动失败 |

protobuf 的 TextFormat 可能接受 `1/0`、`t/f`、`True/False` 等布尔写法，但项目配置只约定并推荐小写 `true` / `false`。不要依赖其他字面量，避免不同 protobuf 版本或人工审查产生歧义。

## 六、业务方如何使用

### 6.1 配置在哪里写

配置写在各业务包自己的 `config/application.conf` 里。例如：

```text
src/application/config/application.conf
src/robot_log/config/application.conf
src/recorder/config/application.conf
src/teleoperation/config/application.conf
```

以 robot_log 为例：

```proto
log_config {
    log_level: DEBUG
    log_save_path: "/home/xr/logs/robot_log/"
    enable_stdout: true
    enable_log_publisher: false
    enable_log_to_file: true

    # 仅控制 XRLOG_*_BRIEF；普通 XRLOG_* 始终使用完整日志头
    # 时间和日志级别始终输出，不提供开关
    brief_log_header {
        enable_module: true
        enable_file_line: false
        enable_func_name: false
        enable_thread_id: true
    }
}
```

如果业务接受默认精简组合，这一块可以完全不写。

### 6.2 代码里怎么调用

原有调用无需修改：

```cpp
XRLOG_INFO(robot_log) << "start pack";
```

输出仍然是完整头：

```text
[2026-08-28 14:23:05.123|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] start pack
```

只有明确需要精简头的调用点才改用新接口：

```cpp
XRLOG_INFO_BRIEF(robot_log) << "pack tick, queue=" << queue_size;
```

不配置 `brief_log_header` 时输出：

```text
[2026-08-28 14:23:05.123|INFO|robot_log|1234567] pack tick, queue=3
```

第一版计划提供以下接口：

```cpp
XRLOG_VERBOSE_BRIEF(module)
XRLOG_DEBUG_BRIEF(module)
XRLOG_INFO_BRIEF(module)
XRLOG_WARNING_BRIEF(module)
XRLOG_ERROR_BRIEF(module)
XRLOG_FATAL_BRIEF(module)
```

`XRLOG_FATAL_BRIEF` 只是 fatal 级别日志，行为与现有 `XRLOG_FATAL` 对齐；真正会终止进程的 `XRLOG_ABORT` 和 `XRLOG_CHECK` 不增加 brief 版本，并始终走原有完整日志头。

### 6.3 会不会把默认日志都变成精简头

不会。

- 所有现有 `XRLOG_*` 调用保持完整头；
- 所有现有 `XRLOG_*_EVERY_N` 调用保持完整头；
- `XRLOG_ABORT` 和 `XRLOG_CHECK` 保持完整头；
- `brief_log_header` 只影响显式使用 `XRLOG_*_BRIEF` 的新调用；
- 业务必须同时“使用新宏”，配置才有作用。

只增加配置而没有使用新宏，运行结果和改动前完全一致。

### 6.4 配置是不是运行时动态生效

不是。这里的“可配置”是**启动时可配置**，不是热更新。

`Application::OnPreInitialize()` 先加载 `config/application.conf`，之后 `InitLogger()` 把 `brief_log_header` 转成进程内字段掩码。节点运行期间不再重新读取该配置。

修改配置后必须重启对应节点。第一版不增加配置监听、ROS service 或动态参数接口，避免把一个小型日志接口需求扩大成运行时配置系统。

## 七、输出效果示例

同一条业务日志：

```cpp
XRLOG_INFO_BRIEF(robot_log) << "start pack";
```

不同配置对应的输出如下：

| 可选字段配置 | 输出 |
|---|---|
| 默认：module + tid | `[时间|INFO|robot_log|1234567] start pack` |
| module + file:line + tid | `[时间|INFO|robot_log|packer_component.cpp:755|1234567] start pack` |
| module + file:line + func + tid | `[时间|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] start pack` |
| file:line + func | `[时间|INFO|packer_component.cpp:755|AppendForceLoggingFiles] start pack` |
| module only | `[时间|INFO|robot_log] start pack` |
| 四个可选字段全关 | `[时间|INFO] start pack` |

无论怎样配置：

1. 时间始终是第一个字段；
2. 日志级别始终是第二个字段；
3. 其余字段始终按 `module → 文件:行号 → 函数名 → 线程ID` 排列；
4. 不会产生连续的 `||` 或多余的尾部分隔符。

## 八、代码修改思路

### 8.1 新增日志头字段定义

建议新增：

```text
src/framework/src/frame/log/log_header_fields.h
src/framework/src/frame/log/log_header_fields.cpp
```

C++ 内部使用一个 `uint8_t` 位掩码保存四个可选字段：

```cpp
enum LogHeaderField : uint8_t
{
    kLogHeaderModule   = 1U << 0,
    kLogHeaderFileLine = 1U << 1,
    kLogHeaderFuncName = 1U << 2,
    kLogHeaderThreadId = 1U << 3,
};
```

提供两个常量：

```cpp
// 现有完整头的可选字段，全开
constexpr LogHeaderFields kFullLogHeaderFields =
    kLogHeaderModule | kLogHeaderFileLine | kLogHeaderFuncName | kLogHeaderThreadId;

// 新精简接口默认字段：module + tid
constexpr LogHeaderFields kDefaultBriefLogHeaderFields =
    kLogHeaderModule | kLogHeaderThreadId;
```

同时提供一个小型转换函数：

```cpp
LogHeaderFields BuildBriefLogHeaderFields(
    const ::frame::config::BriefLogHeaderConfig& config);
```

proto 对人暴露四个清晰的 bool；C++ 热路径只保存和判断一个字节。这样既保证配置可读，也避免给每个 `LogMessage` 放四个独立 bool。

### 8.2 保留旧构造函数，新增带字段掩码的重载

当前 `LogMessage` 构造函数签名保留不动：

```cpp
LogMessage(LogLevel level,
           const char* module,
           const char* file_path,
           int line,
           const char* func_name,
           std::function<void(LogMessage&)> log_func = nullptr);
```

新增一个只供精简接口使用的重载：

```cpp
LogMessage(LogLevel level,
           const char* module,
           const char* file_path,
           int line,
           const char* func_name,
           std::function<void(LogMessage&)> log_func,
           LogHeaderFields header_fields);
```

旧构造函数内部委托给新构造函数，并固定传 `kFullLogHeaderFields`：

```cpp
LogMessage::LogMessage(/* 原参数 */)
    : LogMessage(/* 原参数 */, kFullLogHeaderFields)
{
}
```

这样比“直接给原构造函数末尾加默认参数”更保守：

- 原有函数签名保留；
- 原有直接构造 `LogMessage` 的测试和业务代码不用改；
- 原有宏仍调用旧构造函数；
- 新宏才调用带字段掩码的新构造函数。

### 8.3 `GenerateHeader()` 无条件输出时间和级别

生成逻辑调整为：

```cpp
void LogMessage::GenerateHeader()
{
    if (XR_UNLIKELY(header_length_ > 0))
    {
        return;
    }

    log_stream_ << "[";
    AppendLogTimeForHeader();
    log_stream_ << "|" << LogLevelToString(level_);

    if (header_fields_ & kLogHeaderModule)
    {
        log_stream_ << "|" << module_;
    }
    if (header_fields_ & kLogHeaderFileLine)
    {
        log_stream_ << "|" << file_name_ << ":" << line_;
    }
    if (header_fields_ & kLogHeaderFuncName)
    {
        log_stream_ << "|" << func_name_;
    }
    if (header_fields_ & kLogHeaderThreadId)
    {
        log_stream_ << "|" << thread_id_;
    }

    log_stream_ << "] ";
}
```

时间和级别不参与位掩码，因此任何配置都不可能关闭它们。

四个可选字段前都直接输出 `|`，不需要判断“当前是不是第一个字段”，因为时间和级别永远已经存在。代码比允许所有字段自由开关的实现更简单，也不会产生格式边界问题。

### 8.4 `Logging` 保存精简头的进程默认值

在 `Logging` 中新增：

```cpp
static void SetBriefLogHeaderFields(LogHeaderFields fields);
static LogHeaderFields GetBriefLogHeaderFields();
```

`logging.cpp` 中的初始值固定为：

```cpp
static LogHeaderFields brief_log_header_fields = kDefaultBriefLogHeaderFields;
```

这样即使某条 brief 日志异常早于 `InitLogger()` 被调用，也会得到确定的默认格式 `[时间|级别|module|线程ID]`，不会读到未初始化值。

当前 `Logging` 已明确标注“非线程安全，需要在单线程环境下使用”，日志级别同样在启动阶段设置、运行阶段读取。本次字段配置沿用相同模型：启动阶段写一次，运行阶段只读，不增加热更新和并发写。

### 8.5 只新增宏，不修改现有宏

现有 `XRLOG`、`XRLOG_IF` 和所有公开宏保持原文不变。

新增底层宏：

```cpp
#define XRLOG_BRIEF(level, module)                                         \
    xr::frame::LogMessage(level, #module, __FILE__, __LINE__, __FUNCTION__, \
                          xr::frame::Logging::Log,                         \
                          xr::frame::Logging::GetBriefLogHeaderFields())

#define XRLOG_BRIEF_IF(level, module)                                      \
    if (xr::frame::Logging::IsLogLevelEnabled(level)) XRLOG_BRIEF(level, module)
```

然后新增六个级别宏：

```cpp
#define XRLOG_INFO_BRIEF(module) \
    XRLOG_BRIEF_IF(xr::frame::LogLevel::kInfo, module)
```

其他级别同理。

新宏仍传入 `__FILE__`、`__LINE__` 和 `__FUNCTION__`。即使默认精简头不输出源码位置，现场排查时也可以仅修改配置：

```proto
enable_file_line: true
enable_func_name: true
```

重启节点后立刻恢复定位字段，不需要改代码或重新编译。这是运行时配置方案相对编译期裁剪方案的主要优势。

对应代价是：`__FILE__` 和 `__FUNCTION__` 字符串仍会进入二进制，本方案节省的是运行日志大小和传输量，不是二进制 `.rodata` 体积。

### 8.6 在 `Application::InitLogger()` 中应用配置

`Application::OnPreInitialize()` 已经先加载 `config/application.conf`，再调用 `InitLogger()`。因此在 `InitLogger()` 中增加：

```cpp
const auto& brief_header = config.log_config().brief_log_header();
Logging::SetBriefLogHeaderFields(BuildBriefLogHeaderFields(brief_header));
```

不需要判断 `has_brief_log_header()`。即使整个配置块不存在，proto getter 返回的默认实例仍会给出 `true / false / false / true`。

### 8.7 构建系统无需修改

`framework/CMakeLists.txt` 已经使用：

```cmake
file(GLOB_RECURSE SRCS "src/*.cpp")
file(GLOB_RECURSE HDRS "src/*.h")
```

测试目录也使用：

```cmake
file(GLOB_RECURSE TEST_SRCS "*.cpp")
```

因此新增 `.h/.cpp` 和测试文件会自动加入构建；头文件也会被现有 `install(DIRECTORY src/ ... PATTERN "*.h")` 安装。预计不需要修改任何 CMake 文件。


## 十、兼容性与影响评估

### 10.1 对现有调用的影响

无行为变化：

- 不修改现有宏定义；
- 保留旧 `LogMessage` 构造函数；
- 旧构造函数固定使用完整字段掩码；
- 不修改现有业务调用点；
- 不修改现有配置文件。

### 10.2 对现有配置的影响

`brief_log_header` 是 `LogConfig` 中新增的 optional 字段。现有 14 份 `application.conf` 都可以不添加该配置块，仍可正常解析和启动。

### 10.3 对日志后端的影响

无接口变化：

- `ILogger::Log(LogMessage&)` 不变；
- `StdoutLogger` 不变；
- `RotateFileLogger` 不变；
- `PublisherLogger` 不变；
- `framework::msg::LogMessage` 消息结构不变。

后端继续接收一条已经拼好的字符串，不需要知道它是 full 还是 brief。

### 10.4 对日志解析的影响

现有完整日志保持原样，因此现有解析链路不会因为本功能自动发生变化。

当业务主动使用 `_BRIEF` 后，同一个文件里可能同时存在完整头和精简头：

```text
[时间|INFO|robot_log|packer_component.cpp:755|DoPack|1234567] start pack
[时间|INFO|robot_log|1234567] pack tick
```

人工阅读没有问题，但未来的结构化解析器不能再假设每一行都有固定数量的 `|`。字段顺序固定能降低解析复杂度，但当业务关闭多个字段时，仅靠字段序号不一定能无歧义恢复语义。

因此第一版的边界是：

- 日志内容仍以文本阅读、关键词检索和整体上传为主；
- 不新增结构化字段协议；
- 如后续要把日志稳定解析成结构化数据，应独立设计带 schema/version 的消息格式，而不是继续从可变文本头反推字段。

### 10.5 对排障能力的影响

只有主动使用 `_BRIEF` 的调用点会失去默认 `文件:行号` 和函数名。业务应优先把精简接口用于：

- 高频周期性状态；
- 心跳和存活检查；
- 正文包含 task_id、device_id、file_path 等唯一标识的日志；
- 全仓只有一个调用点的稳定文案；
- 明确接受通过配置临时恢复源码位置的场景。

不建议默认用于：

- `node is nullptr`、`init failed` 等重复且缺少上下文的错误文案；
- 崩溃和断言路径；
- 需要从单条日志直接定位代码位置的关键错误。

即使误用了，仍可在对应节点配置中临时开启：

```proto
enable_file_line: true
enable_func_name: true
```

重启后恢复定位信息。

### 10.6 性能和空间收益

默认 brief 头：

```text
[时间|级别|module|线程ID]
```

相对现有完整头删除了 `文件名:行号` 和 `函数名`。按前期真实调用点样本，单条头部通常可减少约 40～60 字节，约为完整头的 40%～50%。实际整行节省比例取决于正文长度。

性能上只增加一次字段掩码读取和最多四次位判断；同时少做若干 ostream 字段输出，整体不会比完整头更重。时间格式化仍是现有实现，本需求不改变其逻辑。

## 十一、主要风险与控制措施

| 风险 | 影响 | 控制措施 |
|---|---|---|
| 误以为只改配置就会精简现有日志 | 配置看似“不生效” | 配置注释明确写“仅影响 `XRLOG_*_BRIEF`” |
| 默认精简日志缺少源码位置 | 排查需要额外步骤 | 配置开启 file:line/func 后重启，无需重新编译 |
| proto default 与 C++ 默认掩码漂移 | 初始化前后格式不一致 | 增加一致性单元测试 |
| 用户配置不存在的时间/级别开关 | 节点启动失败 | 文档和配置注释明确禁止；保持严格解析，快速暴露错误 |
| 同一文件混合 full/brief 格式 | 固定列解析失效 | 不影响现有调用；新解析器不得依赖固定字段数量 |
| 一个进程内不同 brief 调用想要不同组合 | 单套进程配置无法满足 | 第一版统一配置；有真实需求后再评估调用点级 override，暂不预设计 |
| 修改配置期望立刻生效 | 运行中的节点格式不变 | 明确为启动配置，修改后重启节点 |
| 旧构建产物与新头文件混用 | C++ 类型布局或链接不一致 | framework 及受影响包统一重新构建，不复用陈旧产物 |

## 十二、测试与验收方案

### 12.1 单元测试

建议新增 `test/log/log_header_fields_test.cpp`，并扩展 `log_message_test.cpp`：

1. **旧接口完整头测试**
   - 用旧构造函数生成日志；
   - 验证时间、级别、module、file:line、func、tid 全部存在；
   - 验证字段顺序与当前实现一致。

2. **默认精简头测试**
   - 使用 `kDefaultBriefLogHeaderFields`；
   - 验证输出为 `[时间|级别|module|tid]`；
   - 验证 file:line 和 func 不存在。

3. **四个字段独立开关测试**
   - module 分别开、关；
   - file:line 分别开、关；
   - func 分别开、关；
   - tid 分别开、关；
   - 因四个判断互相独立，不需要穷举 16 种组合。

4. **最简头测试**
   - 四个可选字段全关；
   - 验证输出只剩 `[时间|级别]`；
   - 验证没有 `||` 和尾部多余 `|`。

5. **默认值一致性测试**
   - 构造空的 `BriefLogHeaderConfig`；
   - 验证其映射结果等于 `kDefaultBriefLogHeaderFields`。

6. **日志级别过滤测试**
   - 验证 `_BRIEF` 宏和原有宏一样遵守 `Logging::IsLogLevelEnabled()`。

7. **原有测试回归**
   - 现有 `log_message_test`、`logging_test`、`stdout_logger_test`、`rotate_file_logger_test` 全部通过。

### 12.2 构建与测试命令

在具备项目 ROS2 和第三方依赖的环境中执行：

```bash
colcon build --packages-select framework --cmake-args -DBUILD_TEST=ON
colcon test --packages-select framework
colcon test-result --verbose
```

再选择至少一个代表性业务包做增量构建，确认安装头文件和 proto 传播正常：

```bash
colcon build --packages-select framework robot_log
```

当前本机缺少 `librclcpp.so`，已有 `build/framework/test/framework_test` 无法直接运行。开发完成后的正式验收必须在完整 ROS2 环境执行，不能以“代码能生成”代替测试结果。

### 12.3 验收标准

1. 不修改任何业务代码和配置时，现有日志输出与改动前一致；
2. 所有原有日志宏继续编译并保持原语义；
3. `XRLOG_INFO_BRIEF` 不配置时输出 `[时间|级别|module|线程ID]`；
4. 四个可选字段都能独立开启或关闭；
5. 时间和日志级别始终存在；
6. `enable_time`、`enable_level` 等未知配置不能被静默接受；
7. stdout、文件、publisher 对同一条 brief 日志输出相同文本；
8. 原有 Framework 日志测试全部通过；
9. 至少一个业务包完成编译验证；
10. 不修改 `framework::msg::LogMessage`、ILogger 接口和现有配置文件。

## 十三、预计开发计划

### 13.1 分支

建议从最新 `src/framework` `main` 创建：

```text
feature/configurable-brief-log-header
```

该命名和仓库现有 `feature/...` 分支风格一致，也明确表达“可配置的精简日志头”，不会和全局日志格式重构混淆。

### 13.2 Commit 数量和信息

建议拆成 2 个 commit。功能实现和对应单元测试放在同一个原子提交中，保证该提交自身可构建、可验证；纯说明文档单独提交，便于后续按需调整措辞。

#### Commit 1：功能实现与测试

```text
<feat>:新增可配置精简日志头接口
```

包含：

- 新增日志头字段位定义和 proto 映射；
- 新增 `BriefLogHeaderConfig`；
- 保留旧 `LogMessage` 构造函数并新增重载；
- 调整 `GenerateHeader()` 支持字段掩码；
- 新增 `Logging` 精简头配置存取；
- 新增 `XRLOG_*_BRIEF` 宏；
- `Application::InitLogger()` 接入配置；
- proto default 与 C++ 默认值一致性测试；
- 完整头兼容性、默认 brief、字段开关、最简头和级别过滤测试。

#### Commit 2：使用说明

```text
<docs>:补充精简日志头配置和使用说明
```

包含：

- 在 Framework README 中说明旧宏与 `_BRIEF` 宏的区别；
- 补充默认配置、字段开关和输出示例；
- 明确时间和级别不能配置；
- 说明配置修改后需要重启节点；
- 说明错误配置会导致 `application.conf` 解析失败。

不添加 `Co-authored-by`、工具署名或其他无关 trailer。

### 13.3 预计文件范围

预计新增 3 个文件：

```text
src/frame/log/log_header_fields.h
src/frame/log/log_header_fields.cpp
test/log/log_header_fields_test.cpp
```

预计修改 6～7 个文件：

```text
src/frame/proto/application_config.proto
src/frame/log/log_message.h
src/frame/log/log_message.cpp
src/frame/log/logging.h
src/frame/log/logging.cpp
src/frame/application/application.cpp
test/log/log_message_test.cpp
```

如把使用说明同步进 `src/framework/README.md`，再增加 1 个文档修改文件。

预计不修改：

- `CMakeLists.txt`；
- 现有业务包的 `application.conf`；
- 现有业务调用点；
- 三个 logger 后端；
- ROS `LogMessage.msg` / `LogMessages.msg`；
- `src/logger` 独立 SDK 日志模块。

### 13.4 预计代码规模

这是一个小到中等规模的局部改动，预计：

| 类型 | 预计规模 |
|---|---:|
| 生产代码新增 | 约 130～180 行 |
| 生产代码修改 | 约 20～40 行 |
| 单元测试新增 | 约 100～160 行 |
| README / 配置注释 | 约 20～40 行 |
| 总 diff | 约 270～420 行，10～11 个文件 |

代码规模不包含 protobuf 自动生成文件；生成文件不应手工修改或单独提交。

### 13.5 预计执行顺序

1. 从最新 `main` 创建功能分支，确认工作区干净；
2. 新增 proto 和字段掩码定义；
3. 保留旧构造函数，实现新构造重载和可选字段输出；
4. 新增 `_BRIEF` 宏和进程级配置；
5. 在 `InitLogger()` 接入配置；
6. 编译 Framework，先确保原有测试通过；
7. 补充新测试并验证所有字段组合边界；
8. 构建一个代表性业务包；
9. 检查最终 diff，确认没有现有调用和配置的非预期修改；
10. 按上述两个 commit 提交。

### 13.6 预计工作量

在完整构建环境可用、没有额外接口变更的前提下：

- 代码实现：约 0.5～1 个工程日；
- 单元测试和回归：约 0.5 个工程日；
- 业务包编译、样例验证和评审修正：约 0.5 个工程日；
- 合计：约 1.5～2 个工程日。

如果后续追加运行时热更新、按 logger 后端配置、`_BRIEF_EVERY_N`、调用点级自定义组合或结构化日志协议，应单独评估，不纳入本次预计。

## 十四、最终结论

推荐按本方案实施。

它满足当前需求里最重要的两点：

1. **存量行为零侵入。**原有宏、配置、日志后端和输出格式保持不变；
2. **新接口足够灵活。**业务通过 `_BRIEF` 明确选择精简日志，再通过配置独立控制 module、file:line、func 和 tid，时间与级别由 Framework 强制保留。

相比修改全局默认格式，这个方案把风险限制在主动使用新接口的调用点；相比固定三档，它更贴合业务字段组合需求；相比编译期裁剪，它允许现场仅改配置并重启，快速恢复源码定位字段。

第一版应保持边界克制：只解决“新增可配置精简日志头接口”，不顺带重构日志系统，也不扩大到热更新、按 sink 格式化或结构化日志。这样改动集中、兼容性清晰、验证成本可控，也便于后续根据真实使用反馈继续扩展。
