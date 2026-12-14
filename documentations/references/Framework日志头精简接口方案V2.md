# Framework 调用点可选字段精简日志头接口方案 V2

> 方案状态：需求重评版，待开发
> 适用范围：`src/framework` 日志模块
> 核心结论：保留现有完整日志接口及输出行为不变；新增一族显式 opt-in 的精简日志宏，由每个调用点通过逗号传入需要保留的日志头字段。同一个 node 内的不同调用点可以使用不同字段组合。只有时间始终强制输出；日志级别、`module`、`文件名:行号`、`函数名`和`线程ID`均为可选字段，默认全部关闭；不再通过 `application.conf` 做进程级统一配置。

## 一、需求背景

Framework 当前所有日志都使用完整日志头：

```text
[时间戳|级别|module|文件名:行号|函数名|线程ID] 正文\n
```

例如：

```text
[2026-08-28 14:23:05.123|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] force upload append .logging files: added=3
```

完整头适合错误定位和常规业务排查，但对部分高频状态、周期性统计、心跳或正文自带完整上下文的日志来说，`module`、`文件名:行号`、`函数名`和`线程ID`不一定全部需要。

原方案采用“新宏 + node 进程级配置”的方式：调用点只决定是否使用精简头，`application.conf` 决定该 node 内所有精简日志共同保留哪些字段。

需求重新评估后，发现同一个 node 内可能同时存在不同场景：

- 极高频周期日志只需要时间；
- 一般状态日志希望保留级别、module 和线程ID；
- 错误路径希望保留级别、module、文件名、行号和函数名；
- 某些并发问题只关心线程ID，不需要级别和源码位置。

进程级统一配置无法同时满足这些调用点。新需求因此调整为：

1. 保留当前完整日志接口，所有存量调用继续输出完整头；
2. 新增一个由业务代码主动选择的精简日志接口；
3. 每个精简日志调用点直接传入自己需要的字段；
4. 没有被传入的可选字段默认关闭；
5. 同一个 node 内，不同精简日志可以使用不同字段组合；
6. 不再修改 proto，不再增加 `application.conf` 配置，也不再保存进程级精简头状态。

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

日志头在 `LogMessage` 构造阶段已经生成，后端只拿到最终字符串。因此，本方案仍然应该在 `LogMessage` 生成日志头时决定字段，而不是让每个 logger 后端重新解析或裁剪字符串。

现有 `header_length_` 也是在日志头生成后，通过 `log_buf_.GetCount()` 获取本条消息的实际头部长度，并不是固定常量。精简头字段数量变化不会破坏缓冲区边界计算。

全仓现有 logger 后端都把日志文本当作完整字符串处理，不依赖固定字段数量。已有完整日志接口仍保持原格式，因此本次变化只影响业务主动使用的新精简接口。

## 三、需求变化与原方案的区别

| 维度 | 原方案：进程级配置 | V2：调用点传字段 |
|---|---|---|
| 是否使用精简头 | 调用点选择 `_BRIEF` | 调用点选择 `_BRIEF` |
| 精简头保留哪些字段 | `application.conf` 统一配置 | 每次调用直接传入 |
| 同一 node 的字段组合 | 所有 brief 日志相同 | 每个调用点可以不同 |
| 默认可选字段 | module + 线程ID | 全部关闭 |
| 是否修改 proto | 是 | 否 |
| 是否修改 `Application` | 是 | 否 |
| 是否需要全局状态 | 是 | 否 |
| 是否支持改配置后恢复源码位置 | 支持，重启生效 | 不支持，需要修改调用点并重新编译 |
| 热路径开销 | 读取进程级掩码 | 调用点常量可在编译期合并 |

V2 更符合“同一 node 内按业务场景分别精简”的新需求，代码范围也更小，不涉及配置加载和运行期共享状态。

需要同时接受一个明确取舍：V2 的字段组合写在代码中，现场不能只修改配置就让某条日志恢复文件名和函数名。如果错误路径需要源码定位信息，应在开发时直接传入对应字段，或者继续使用原有完整日志接口。

## 四、已确认的设计约束

### 4.1 必须满足

1. **现有 `XRLOG_*` 宏行为不变。**
   - 不使用新接口的业务不受任何影响；
   - 现有日志继续输出 `[时间|级别|module|文件:行号|函数名|线程ID]`；
   - 现有 `XRLOG_*_EVERY_N`、`XRLOG_ABORT`、`XRLOG_CHECK` 行为不变。

2. **精简日志必须由调用点主动选择。**
   - 普通调用继续使用 `XRLOG_INFO(module)`；
   - 需要精简头且不保留可选字段时使用 `XRLOG_INFO_BRIEF(module)`；
   - 需要保留字段时使用 `XRLOG_INFO_BRIEF(module, fields...)`；
   - Framework 不会自动把任何现有日志转换为精简日志。

3. **字段组合由每个调用点独立决定。**
   - 同一个 node 内可以并存多种精简头；
   - 一个调用点的字段选择不会影响其他调用点；
   - 不读取 node 级配置，不保存进程级默认值。

4. **只有时间为强制字段。**
   - 所有完整日志和精简日志都必须有时间；
   - 时间不定义为可传入字段，从类型和接口层面禁止关闭；
   - 日志级别是否显示在文本头中由调用点选择。

5. **以下五个字段允许调用点独立选择。**
   - `日志级别`；
   - `module`；
   - `文件名:行号`，作为一个不可拆分的字段；
   - `函数名`；
   - `线程ID`。

6. **五个可选字段默认全部关闭。**

```text
[时间]
```

C++14 已确认为所有相关项目都可使用的通用语言基线。业务不需要传入“无字段”占位值；只传 `module` 就表示五个可选字段全部关闭：

```cpp
XRLOG_INFO_BRIEF(robot_log) << "pack tick";
```

宏实现通过标准 C++14 的总参数数量分派区分“仅 `module`”和“`module` + 1～5 个字段”。公开宏自身只接收 `...`，而每次调用至少包含 `module`，因此不会形成空的 `__VA_ARGS__`，也不需要 C++20 `__VA_OPT__` 或 GNU `, ##__VA_ARGS__` 扩展。

7. **字段输出顺序固定。**

```text
时间 → 级别 → module → 文件名:行号 → 函数名 → 线程ID
```

调用时字段参数可以按任意顺序传入，最终输出顺序仍由 Framework 固定，不按参数书写顺序变化。

8. **业务调用使用逗号分隔字段。**

```cpp
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderModule,
                 xr::frame::kLogHeaderThreadId)
    << "pack tick";
```

业务调用不要求直接书写位或运算符 `|`。

### 4.2 明确不做

1. 不修改 `src/logger` 中独立的 `xr::sdk::logger`；
2. 不修改现有完整日志头；
3. 不迁移现有约 8000 处 `XRLOG_*` 调用；
4. 不新增 proto 配置，不修改任何业务 `application.conf`；
5. 不支持通过配置覆盖调用点字段；
6. 不支持运行时热更新；
7. 不支持按 logger 后端分别格式化；
8. 不新增无头 `RAW` 日志；
9. 不在第一版新增 `_BRIEF_EVERY_N` 宏；
10. 不做时间戳缓存、短日期、级别单字符等其他日志优化；
11. 不把字段顺序交给调用者控制；
12. 不把时间开放为可选字段。

## 五、最终方案：调用点直接传入所需字段

### 5.1 最简调用

所有可选字段关闭时，只传入 `module`，不需要额外占位参数：

```cpp
XRLOG_INFO_BRIEF(robot_log)
    << "pack tick, queue=" << queue_size;
```

输出：

```text
[2026-08-28 14:23:05.123] pack tick, queue=3
```

只有时间固定保留。虽然文本头不显示 `INFO`，这条日志仍然是 `INFO` 级别，照常参与日志级别过滤、stdout 颜色选择和 publisher 的独立级别字段传递。

### 5.2 传入单个字段

只保留日志级别：

```cpp
XRLOG_INFO_BRIEF(robot_log, xr::frame::kLogHeaderLevel)
    << "start pack";
```

输出：

```text
[2026-08-28 14:23:05.123|INFO] start pack
```

只保留 module：

```cpp
XRLOG_INFO_BRIEF(robot_log, xr::frame::kLogHeaderModule)
    << "start pack";
```

输出：

```text
[2026-08-28 14:23:05.123|robot_log] start pack
```

只保留文件名和行号：

```cpp
XRLOG_ERROR_BRIEF(robot_log, xr::frame::kLogHeaderFileLine)
    << "build archive failed";
```

输出：

```text
[2026-08-28 14:23:05.123|packer_component.cpp:755] build archive failed
```

### 5.3 使用逗号传入多个字段

```cpp
XRLOG_WARNING_BRIEF(robot_log,
                    xr::frame::kLogHeaderLevel,
                    xr::frame::kLogHeaderModule,
                    xr::frame::kLogHeaderFileLine,
                    xr::frame::kLogHeaderFuncName)
    << "queue remains blocked";
```

输出：

```text
[2026-08-28 14:23:05.123|WARN|robot_log|packer_component.cpp:755|AppendForceLoggingFiles] queue remains blocked
```

即使调用时交换参数顺序：

```cpp
XRLOG_WARNING_BRIEF(robot_log,
                    xr::frame::kLogHeaderFuncName,
                    xr::frame::kLogHeaderModule,
                    xr::frame::kLogHeaderLevel,
                    xr::frame::kLogHeaderFileLine)
    << "queue remains blocked";
```

输出顺序仍然相同。参数只表示“开启哪些字段”，不表示字段排列顺序。

### 5.4 使用预置常用组合

五个可选字段全部关闭时直接使用 `XRLOG_*_BRIEF(module)`，不定义、也不要求业务传入“无字段”预置值。为了避免相同的非空组合在大量调用点重复书写，第一版提供以下三个预置组合：

```cpp
// 级别 + module + 线程ID，适合一般运行状态和并发场景
kLogHeaderLevelAndModuleAndThreadId

// 级别 + module + 文件名:行号 + 函数名，适合需要源码定位但不关心线程的场景
kLogHeaderLevelAndModuleAndSourceLocation

// 五个可选字段全开，与现有完整日志头字段一致
kFullLogHeaderFields
```

业务调用示例：

```cpp
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderLevelAndModuleAndThreadId)
    << "pack tick";

XRLOG_ERROR_BRIEF(robot_log,
                  xr::frame::kLogHeaderLevelAndModuleAndSourceLocation)
    << "pack failed";
```

对应输出：

```text
[时间|INFO|robot_log|1234567] pack tick
[时间|ERROR|robot_log|packer_component.cpp:755|AppendForceLoggingFiles] pack failed
```

预置组合不是新的日志格式档位，也不会限制自由组合。它们只是常用字段掩码的可读别名。组合名称显式包含 `Level`，避免业务误以为日志级别会被隐式输出。

### 5.5 预置组合和单字段可以混合

```cpp
XRLOG_ERROR_BRIEF(robot_log,
                  xr::frame::kLogHeaderLevelAndModuleAndThreadId,
                  xr::frame::kLogHeaderFileLine)
    << "pack failed";
```

Framework 会把所有参数合并，最终开启级别、module、线程ID和文件名:行号：

```text
[时间|ERROR|robot_log|packer_component.cpp:755|1234567] pack failed
```

重复传入同一个字段也是幂等的，不会重复输出：

```cpp
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderModule,
                 xr::frame::kLogHeaderLevelAndModuleAndThreadId)
    << "pack tick";
```

输出中 module 仍然只出现一次。

## 六、逗号和 `|` 分别解决什么问题

### 6.1 业务调用参数使用逗号更合适

原始位掩码写法可能是：

```cpp
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderModule |
                     xr::frame::kLogHeaderThreadId)
    << "pack tick";
```

这里的 `|` 是 C++ 位或运算符，不是日志文本分隔符。它要求业务调用者理解位掩码，也不利于后续把预置组合和单字段统一处理。

V2 推荐写法是：

```cpp
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderModule,
                 xr::frame::kLogHeaderThreadId)
    << "pack tick";
```

逗号更符合函数参数的阅读习惯：每个参数代表一个要开启的字段或预置组合。内部再由 Framework 统一合并为位掩码。

因此，业务使用规范明确为：

- 字段参数之间使用逗号；
- 不要求业务直接写 `|`；
- 预置组合和单字段使用同一种参数形式；
- 参数顺序不影响输出顺序。

### 6.2 最终日志文本继续使用 `|`

调用代码里的参数分隔方式和最终日志文本的字段分隔符是两个不同层面。

本方案不把日志文本改成逗号。被选择的字段仍然使用 `|` 与前一字段分隔；五个可选字段全开时，输出格式继续保持：

```text
[时间|级别|module|文件名:行号|函数名|线程ID] 正文
```

五个可选字段全关时则为 `[时间] 正文`，不会产生多余的 `|`。

原因如下：

1. 现有 Framework 完整日志一直使用 `|`，继续沿用可以保持格式一致；
2. 普通日志和精简日志会出现在同一文件中，使用同一种分隔符更易阅读；
3. 正文和业务数据中经常包含逗号，日志头继续使用 `|` 更容易区分头部字段；
4. 修改现有完整日志分隔符会影响存量日志、工具和人工检索，超出本需求边界；
5. 本需求只解决“哪些字段输出”，不同时重构日志文本协议。

所以最终约定是：

```text
调用参数：使用逗号
日志文本：继续使用 |
```

## 七、业务方如何使用

### 7.1 引入头文件

业务只需要包含现有日志公共头：

```cpp
#include "frame/log/logging.h"
```

不需要包含 proto 生成头，不需要读取配置，也不需要手动初始化精简头状态。

### 7.2 原有完整日志继续使用原接口

```cpp
XRLOG_INFO(robot_log) << "start pack";
```

输出保持不变：

```text
[2026-08-28 14:23:05.123|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] start pack
```

### 7.3 高频日志使用最简头

```cpp
XRLOG_DEBUG_BRIEF(robot_log)
    << "pack tick, queue=" << queue_size;
```

输出：

```text
[2026-08-28 14:23:05.123] pack tick, queue=3
```

这里省略的只是日志文本中的 `DEBUG` 字段，日志级别过滤仍按 `XRLOG_DEBUG_BRIEF` 的 `DEBUG` 语义执行。

### 7.4 一般状态日志使用预置组合

```cpp
XRLOG_INFO_BRIEF(robot_log, xr::frame::kLogHeaderLevelAndModuleAndThreadId)
    << "worker heartbeat";
```

输出：

```text
[2026-08-28 14:23:05.123|INFO|robot_log|1234567] worker heartbeat
```

### 7.5 错误路径保留源码位置

```cpp
XRLOG_ERROR_BRIEF(robot_log,
                  xr::frame::kLogHeaderLevelAndModuleAndSourceLocation,
                  xr::frame::kLogHeaderThreadId)
    << "archive failed, task_id=" << task_id;
```

输出：

```text
[2026-08-28 14:23:05.123|ERROR|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] archive failed, task_id=42
```

如果错误日志本来就需要全部定位字段，继续使用 `XRLOG_ERROR(robot_log)` 更直接，不必为了使用新接口而使用 `kFullLogHeaderFields`。

### 7.6 同一个 node 使用不同组合

```cpp
void PackerComponent::OnTimer()
{
    XRLOG_DEBUG_BRIEF(robot_log)
        << "tick, queue=" << queue_size_;
}

void PackerComponent::ReportWorkerState()
{
    XRLOG_INFO_BRIEF(robot_log, xr::frame::kLogHeaderLevelAndModuleAndThreadId)
        << "worker running";
}

void PackerComponent::HandleFailure(int error_code)
{
    XRLOG_ERROR_BRIEF(robot_log,
                      xr::frame::kLogHeaderLevelAndModuleAndSourceLocation,
                      xr::frame::kLogHeaderThreadId)
        << "pack failed, error_code=" << error_code;
}
```

三条日志属于同一个 node，但字段组合互不影响。这是 V2 相比进程级配置方案的核心价值。

### 7.7 支持的日志级别

第一版计划提供六个级别的宏，每个宏都同时支持“仅 `module`”和“`module` + 字段”两种形式：

```cpp
XRLOG_VERBOSE_BRIEF(module)
XRLOG_VERBOSE_BRIEF(module, field1, ...)

XRLOG_DEBUG_BRIEF(module)
XRLOG_DEBUG_BRIEF(module, field1, ...)

XRLOG_INFO_BRIEF(module)
XRLOG_INFO_BRIEF(module, field1, ...)

XRLOG_WARNING_BRIEF(module)
XRLOG_WARNING_BRIEF(module, field1, ...)

XRLOG_ERROR_BRIEF(module)
XRLOG_ERROR_BRIEF(module, field1, ...)

XRLOG_FATAL_BRIEF(module)
XRLOG_FATAL_BRIEF(module, field1, ...)
```

其中每次调用最多传入五个字段或预置组合参数。

`XRLOG_FATAL_BRIEF` 只是 fatal 级别日志，行为与现有 `XRLOG_FATAL` 对齐。真正会终止进程的 `XRLOG_ABORT` 和 `XRLOG_CHECK` 不增加 brief 版本，并继续使用完整日志头。

宏名称决定这条日志的真实级别，并用于 `Logging::IsLogLevelEnabled()`、stdout 颜色和 publisher 的 `log_level` 字段；`kLogHeaderLevel` 只决定是否把该级别文本写进日志头。即使不选择 `kLogHeaderLevel`，日志也不会失去过滤和级别语义。

## 八、接口和字段设计

### 8.1 单字段定义

建议新增：

```text
src/framework/src/frame/log/log_header_fields.h
```

C++ 内部使用一个 `uint8_t` 位掩码表达五个可选字段：

```cpp
using LogHeaderFields = uint8_t;

enum LogHeaderField : LogHeaderFields
{
    kLogHeaderLevel = 1U << 0,
    kLogHeaderModule = 1U << 1,
    kLogHeaderFileLine = 1U << 2,
    kLogHeaderFuncName = 1U << 3,
    kLogHeaderThreadId = 1U << 4,
};
```

只有时间不在枚举中，因此调用者无法通过字段参数关闭时间。日志级别进入字段枚举后，只控制级别文本是否写入日志头，不改变 `LogMessage` 内部保存的真实级别。

### 8.2 预置组合定义

```cpp
// 级别 + module + 线程ID
constexpr LogHeaderFields kLogHeaderLevelAndModuleAndThreadId =
    kLogHeaderLevel | kLogHeaderModule | kLogHeaderThreadId;

// 级别 + module + 文件名:行号 + 函数名
constexpr LogHeaderFields kLogHeaderLevelAndModuleAndSourceLocation =
    kLogHeaderLevel | kLogHeaderModule |
    kLogHeaderFileLine | kLogHeaderFuncName;

// 五个可选字段全部输出，与现有完整头一致
constexpr LogHeaderFields kFullLogHeaderFields =
    kLogHeaderLevel | kLogHeaderModule | kLogHeaderFileLine |
    kLogHeaderFuncName | kLogHeaderThreadId;
```

`|` 只出现在 Framework 内部的非空组合常量定义中。业务调用使用预置组合或逗号参数，不需要自行做位运算。零字段不定义公共占位常量，由 `XRLOG_*_BRIEF(module)` 的单参数分支直接生成 `0U` 掩码。

第一版只提供上述三个语义明确、使用频率高的非空组合，不为所有 32 种可能组合建立别名，避免常量数量膨胀。没有预置的组合直接通过逗号传单字段即可。

### 8.3 逗号参数转换为掩码

C++14 已确认为所有相关项目都可使用的通用语言基线。工作区中的具体 target 可能使用 C++14、C++17 或 C++20，但 Framework 安装出去的公共头应只依赖 C++14 及以下语法，确保这些项目都能包含和使用。

因此，`log_header_fields.h` 不使用 C++17 fold expression，也不使用 `std::is_same_v`，而采用 C++14 可编译的递归变参模板。

概念实现如下：

```cpp
constexpr LogHeaderFields MakeLogHeaderFields()
{
    return 0U;
}

template <typename T>
struct IsLogHeaderField
    : std::integral_constant<
          bool,
          std::is_same<typename std::decay<T>::type,
                       LogHeaderField>::value ||
              std::is_same<typename std::decay<T>::type,
                           LogHeaderFields>::value>
{
};

template <typename Field>
constexpr LogHeaderFields MakeLogHeaderFields(Field field)
{
    static_assert(IsLogHeaderField<Field>::value,
                  "unsupported log header field");
    return static_cast<LogHeaderFields>(field);
}

template <typename First, typename Second, typename... Rest>
constexpr LogHeaderFields MakeLogHeaderFields(
    First first, Second second, Rest... rest)
{
    static_assert(IsLogHeaderField<First>::value,
                  "unsupported log header field");
    return static_cast<LogHeaderFields>(
        static_cast<LogHeaderFields>(first) |
        MakeLogHeaderFields(second, rest...));
}
```

这个实现满足：

- 零参数重载返回 `0U`，供只传 `module` 的宏分支生成仅时间日志头；
- 一个或多个字段通过逗号传入；
- 单字段、预置组合以及二者混合都可以使用；
- 不接受无关类型；
- 业务传入 `constexpr` 字段时，编译器可以在编译期合并掩码；
- 运行时的 `LogMessage` 仍只接收一个 `uint8_t` 掩码。

本需求不修改 Framework 或全工作区的 C++ 标准设置；新增公共接口本身严格限制在已确认通用的 C++14 语法范围内。

### 8.4 新宏接口

公开接口必须同时支持：

```cpp
XRLOG_INFO_BRIEF(robot_log)
XRLOG_INFO_BRIEF(robot_log, xr::frame::kLogHeaderLevel)
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderLevel,
                 xr::frame::kLogHeaderModule)
```

严格 C++14 下，不把宏定义成 `XRLOG_INFO_BRIEF(module, ...)` 后再省略 `...`，因为这种空变参调用需要更高标准或编译器扩展。改为让公开宏只接收 `...`，调用实参中始终至少存在一个 `module`，再按总参数数量分派到 `_1`～`_6`：

```cpp
#define XRLOG_BRIEF_WITH_FIELDS(level, module, fields)                    \
    if (xr::frame::Logging::IsLogLevelEnabled(level))                     \
        xr::frame::LogMessage(                                            \
            level, #module, __FILE__, __LINE__, __FUNCTION__,             \
            xr::frame::Logging::Log, fields)

#define XRLOG_BRIEF_1(level, module)                                      \
    XRLOG_BRIEF_WITH_FIELDS(                                              \
        level, module, xr::frame::MakeLogHeaderFields())

#define XRLOG_BRIEF_2(level, module, field1)                              \
    XRLOG_BRIEF_WITH_FIELDS(                                              \
        level, module, xr::frame::MakeLogHeaderFields(field1))

#define XRLOG_BRIEF_3(level, module, field1, field2)                      \
    XRLOG_BRIEF_WITH_FIELDS(                                              \
        level, module, xr::frame::MakeLogHeaderFields(field1, field2))

#define XRLOG_BRIEF_4(level, module, field1, field2, field3)              \
    XRLOG_BRIEF_WITH_FIELDS(                                              \
        level, module,                                                    \
        xr::frame::MakeLogHeaderFields(field1, field2, field3))

#define XRLOG_BRIEF_5(level, module, field1, field2, field3, field4)      \
    XRLOG_BRIEF_WITH_FIELDS(                                              \
        level, module,                                                    \
        xr::frame::MakeLogHeaderFields(                                   \
            field1, field2, field3, field4))

#define XRLOG_BRIEF_6(                                                    \
    level, module, field1, field2, field3, field4, field5)                \
    XRLOG_BRIEF_WITH_FIELDS(                                              \
        level, module,                                                    \
        xr::frame::MakeLogHeaderFields(                                   \
            field1, field2, field3, field4, field5))

#define XRLOG_BRIEF_SELECT(                                               \
    _1, _2, _3, _4, _5, _6, selected, ...) selected

#define XRLOG_BRIEF_DISPATCH(level, ...)                                  \
    XRLOG_BRIEF_SELECT(                                                   \
        __VA_ARGS__,                                                      \
        XRLOG_BRIEF_6, XRLOG_BRIEF_5, XRLOG_BRIEF_4,                     \
        XRLOG_BRIEF_3, XRLOG_BRIEF_2, XRLOG_BRIEF_1,                     \
        XRLOG_BRIEF_UNUSED)(level, __VA_ARGS__)

#define XRLOG_INFO_BRIEF(...)                                             \
    XRLOG_BRIEF_DISPATCH(xr::frame::LogLevel::kInfo, __VA_ARGS__)
```

其他五个日志级别宏只替换 `LogLevel`，复用同一套 `_1`～`_6` 分派，不复制 36 份构造逻辑。

这套分派的语义是：

- 1 个总参数：`module`，调用零参数 `MakeLogHeaderFields()`，掩码为 `0U`；
- 2～6 个总参数：`module` + 1～5 个字段或预置组合；
- 五个独立可选字段最多正好需要 5 个字段参数；
- 选择宏末尾额外放置 `XRLOG_BRIEF_UNUSED`，保证其自身的变参部分也不为空；
- 全程不使用 C++20 `__VA_OPT__`，也不使用 GNU `, ##__VA_ARGS__` 吞逗号扩展。

因此，x86_64 和 ARM64 都可以在严格 C++14 模式下使用无字段默认调用，并得到一致语义：

```cpp
XRLOG_INFO_BRIEF(module)
```

### 8.5 保留旧构造函数，新增带字段掩码的重载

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

旧构造函数固定使用 `kFullLogHeaderFields`，从而保证所有旧宏和直接构造调用继续生成完整头。

### 8.6 不把字段掩码保存为长期成员

字段掩码只在构造阶段生成日志头时使用，日志头写入 `LogBuf` 后不再需要。因此 V2 建议：

- 新构造函数把 `header_fields` 直接传给日志头生成函数；
- 不在 `LogMessage` 中新增 `header_fields_` 成员；
- 保持 `LogMessage` 的对象布局不变，减少 ABI 和下游重建风险。

可以保留现有无参 `GenerateHeader()`，让它继续生成完整头，再新增内部重载：

```cpp
void LogMessage::GenerateHeader()
{
    GenerateHeader(kFullLogHeaderFields);
}

void LogMessage::GenerateHeader(LogHeaderFields header_fields)
{
    // 根据掩码生成头部
}
```

具体可见性可在实现时根据现有测试决定：现有公开无参接口保持不变，带掩码版本可以设为 private。

### 8.7 `GenerateHeader()` 只强制输出时间

核心生成逻辑为：

```cpp
void LogMessage::GenerateHeader(LogHeaderFields header_fields)
{
    if (XR_UNLIKELY(header_length_ > 0))
    {
        return;
    }

    log_stream_ << "[";
    AppendLogTimeForHeader();

    if ((header_fields & kLogHeaderLevel) != 0U)
    {
        log_stream_ << "|" << LogLevelToString(level_);
    }
    if ((header_fields & kLogHeaderModule) != 0U)
    {
        log_stream_ << "|" << module_;
    }
    if ((header_fields & kLogHeaderFileLine) != 0U)
    {
        log_stream_ << "|" << file_name_ << ":" << line_;
    }
    if ((header_fields & kLogHeaderFuncName) != 0U)
    {
        log_stream_ << "|" << func_name_;
    }
    if ((header_fields & kLogHeaderThreadId) != 0U)
    {
        log_stream_ << "|" << thread_id_;
    }

    log_stream_ << "] ";
}
```

只有时间不参与掩码，任何字段组合都无法关闭时间。级别与其他四个字段一样按掩码决定是否写入文本头；但 `level_` 仍始终保存在 `LogMessage` 中，用于过滤、颜色和 publisher 元数据。

### 8.8 不增加 `Logging` 全局状态

V2 不需要以下接口：

```cpp
// V2 不增加
Logging::SetBriefLogHeaderFields(...)
Logging::GetBriefLogHeaderFields()
```

也不在 `logging.cpp` 中保存进程级掩码。

这样可以避免：

- 启动阶段写、运行阶段读的共享状态；
- 未来热更新导致的数据竞争问题；
- 单元测试之间重置全局字段配置；
- 一条日志的输出格式受远处配置影响。

每条日志的字段选择在调用点可见，代码阅读和审查更直接。

### 8.9 不修改 proto 和 `Application`

V2 不新增：

```proto
BriefLogHeaderConfig
brief_log_header
```

也不修改：

```text
src/frame/proto/application_config.proto
src/frame/application/application.cpp
```

业务不需要在 `config/application.conf` 添加任何内容。现有配置加载、节点启动和 proto 生成链路保持不变。

### 8.10 构建系统原则上无需修改

`framework/CMakeLists.txt` 已使用递归 glob 收集 `.cpp` 和 `.h`，测试目录也会收集新增测试文件；头文件安装规则会安装新增 `log_header_fields.h`。

预计无需修改任何 CMake 文件。但新增测试文件后，首次构建需要强制 CMake 重新配置，因为当前 glob 没有使用 `CONFIGURE_DEPENDS`：

```bash
colcon build --packages-select framework \
    --cmake-force-configure \
    --cmake-args -DBUILD_TEST=ON
```

## 九、输出效果示例

同一个 node 内可以出现：

| 调用点字段 | 输出 |
|---|---|
| 无字段参数：`XRLOG_INFO_BRIEF(module)` | `[时间] start pack` |
| `kLogHeaderLevel` | `[时间|INFO] start pack` |
| `kLogHeaderModule` | `[时间|robot_log] start pack` |
| `kLogHeaderThreadId` | `[时间|1234567] start pack` |
| `kLogHeaderFileLine` | `[时间|packer_component.cpp:755] start pack` |
| `kLogHeaderFuncName` | `[时间|AppendForceLoggingFiles] start pack` |
| `kLogHeaderLevelAndModuleAndThreadId` | `[时间|INFO|robot_log|1234567] start pack` |
| module + file:line | `[时间|robot_log|packer_component.cpp:755] start pack` |
| `kLogHeaderLevelAndModuleAndSourceLocation` | `[时间|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles] start pack` |
| `kFullLogHeaderFields` | `[时间|INFO|robot_log|packer_component.cpp:755|AppendForceLoggingFiles|1234567] start pack` |

无论字段参数如何排列：

1. 时间始终是第一个字段；
2. 其余可选字段始终按 `级别 → module → 文件:行号 → 函数名 → 线程ID` 排列；
3. 未选择级别时，其他字段直接跟在时间之后；
4. 不会产生连续的 `||` 或多余的尾部分隔符；
5. 同一个字段即使被重复包含，也只输出一次。

## 十、兼容性与影响评估

### 10.1 对现有调用的影响

无行为变化：

- 不修改现有公开宏的参数和定义；
- 保留旧 `LogMessage` 构造函数；
- 旧构造函数固定使用完整字段；
- 不修改任何现有业务调用点；
- 不修改现有业务配置。

只有新写的 `XRLOG_*_BRIEF(module)` 或 `XRLOG_*_BRIEF(module, fields...)` 调用会生成可变字段头。

### 10.2 对旧方案本地分支的影响

现有本地分支：

```text
feature/configurable-brief-log-header
```

保留为原“进程级配置”方案的完整备份，不 reset、不删除、不覆盖，也不推送远程。

V2 从 `main` 新建独立分支，不以旧分支为开发基线。这样最终 Diff 中不会残留已经取消的 proto、`Application` 和 `Logging` 全局配置代码。

### 10.3 对现有配置的影响

无影响：

- `application_config.proto` 不变；
- 所有业务 `application.conf` 不变；
- 不存在字段名拼错导致节点启动失败的新风险；
- 不需要重启节点来“应用格式配置”，字段组合由编译后的调用点决定。

### 10.4 对日志后端的影响

无接口变化：

- `ILogger::Log(LogMessage&)` 不变；
- `StdoutLogger` 不变；
- `RotateFileLogger` 不变；
- `PublisherLogger` 不变；
- `framework::msg::LogMessage` 消息结构不变。

后端继续接收一条已经拼好的字符串，不需要知道它是完整头还是精简头。

### 10.5 对日志解析和查看工具的影响

现有完整日志保持原样，因此现有解析链路不会自动发生变化。

当业务主动使用 `_BRIEF` 后，同一文件里可能同时存在不同字段数量的日志：

```text
[时间|INFO|robot_log|packer_component.cpp:755|DoPack|1234567] start pack
[时间] tick
[时间|INFO|robot_log|1234567] worker running
```

全仓现有 Framework logger、文件轮转和日志打包链路都把日志行当作文本处理，不依赖固定字段数。

`robot_debug_platform` 的日志查看器存在完整六字段正则，但匹配失败时会进入通用 token 高亮分支，不会丢日志或抛异常。精简日志可能失去部分专属颜色，不影响文本展示、关键词检索或文件上传。

未来如果需要稳定结构化解析，应单独设计带 schema/version 的消息格式，不应通过可变文本头的位置反推字段语义。

### 10.6 对排障能力的影响

V2 没有“改配置并重启即可恢复源码位置”的能力。字段在调用点编译确定。

因此建议：

- 极高频、低价值、正文上下文和级别语义已由调用场景明确的日志可以直接使用 `XRLOG_*_BRIEF(module)`；
- 一般运行状态使用 `kLogHeaderLevelAndModuleAndThreadId`；
- 如果日志阅读者需要直接判断严重程度，至少传入 `kLogHeaderLevel`；
- 关键错误直接使用原有 `XRLOG_ERROR`，或显式传入级别和源码位置字段；
- 崩溃、断言和初始化失败路径继续使用完整头；
- 不要为了减少几十字节，把所有错误日志无差别改成最简头。

### 10.7 对二进制和性能的影响

字段参数通常是 `constexpr`，逗号参数在编译期合并为一个 `uint8_t` 掩码。运行时只增加最多五次位判断，并减少未选择字段的 stream 输出。

新宏仍会传入 `__FILE__`、`__LINE__` 和 `__FUNCTION__`，因为同一个接口需要支持任意字段组合。因此本方案主要减少：

- 运行日志大小；
- 文件写入量；
- publisher 传输量；
- stdout 输出量。

它不承诺减少二进制中的源码字符串 `.rodata`。

### 10.8 ABI 和下游构建影响

V2 建议不在 `LogMessage` 中新增成员，只增加构造函数和内部生成函数重载，尽量保持对象布局不变。

即便如此，Framework 是公共静态库且头文件发生变化，正式验收仍应统一重新构建 Framework 和代表性业务包，不复用陈旧对象文件判断兼容性。

## 十一、主要风险与控制措施

| 风险 | 影响 | 控制措施 |
|---|---|---|
| 调用点误传错误字段组合 | 日志缺少排障信息 | 提供语义明确的预置组合；关键错误优先使用完整宏 |
| 最简头缺少级别和 module | 聚合日志中难以直接判断严重程度和来源 | 只用于上下文明确的高频日志；一般状态使用 level + module + tid 预置组合 |
| 业务继续直接书写位或 `|` | 调用风格不统一 | 文档和代码评审统一要求字段参数使用逗号 |
| 误认为参数顺序决定输出顺序 | 实际输出与预期不同 | 文档明确顺序由 Framework 固定；增加顺序测试 |
| 调用点传入任意整数 | 未知位被静默接受 | `MakeLogHeaderFields` 增加编译期类型约束，限制字段类型 |
| 公共头误用高于 C++14 的语法 | 部分业务包无法编译 | 公共接口以 C++14 为通用基线，并增加 C++14 严格编译验证 |
| 同一文件混合多种头格式 | 固定列解析失效 | 新接口显式 opt-in；文本工具使用兜底解析，不以列号反推语义 |
| 现场希望临时恢复源码位置 | 无法只改配置完成 | 关键路径预先选择源码字段，或继续使用完整宏 |
| 可选字段宏在不同编译器上的空变参语义不一致 | x86/ARM 编译差异 | 公开宏只接收总参数列表且始终至少含 `module`；使用 1～6 参数数量分派和末尾哨兵，不产生空 `__VA_ARGS__`，并做严格 C++14 编译验证 |
| 预置组合过多 | API 难以理解和维护 | 第一版只保留 2 个常用组合和 1 个完整组合，其他场景使用逗号自由组合 |
| 中断构建留下陈旧中间产物 | 出现误导性的链接错误 | 正式验收使用干净、不中断的目标包重建，并记录环境既有失败 |

## 十二、测试与验收方案

### 12.1 单元测试

建议新增 `test/log/log_header_fields_test.cpp`，并扩展 `logging_test.cpp`：

1. **旧构造函数完整头测试**
   - 使用旧构造函数生成日志；
   - 验证时间、级别、module、file:line、func、tid 全部存在；
   - 验证字段顺序和当前实现一致。

2. **旧公开宏兼容测试**
   - 调用不同字段组合的 `_BRIEF` 宏后，再调用普通 `XRLOG_INFO`；
   - 验证普通日志仍输出完整头；
   - 证明不存在影响旧接口的全局状态。

3. **最简头测试**
   - 使用 `XRLOG_*_BRIEF(module)`，不传任何字段参数；
   - 验证输出只包含时间；
   - 验证没有 `||` 和尾部多余 `|`。

4. **五个单字段测试**
   - level 单独开启；
   - module 单独开启；
   - file:line 单独开启；
   - func 单独开启；
   - tid 单独开启；
   - 验证未选择 level 时，其他字段仍能紧跟时间正常输出。

5. **逗号多参数测试**
   - 同时传入多个单字段；
   - 验证参数被正确合并；
   - 验证调用点不需要直接写位或表达式。

6. **固定顺序测试**
   - 用非默认顺序传入字段；
   - 验证最终输出仍按固定顺序排列。

7. **预置组合测试**
   - 验证每个预置组合包含的字段与文档一致；
   - 验证 `kFullLogHeaderFields` 与现有完整头一致。

8. **预置组合与单字段混合测试**
   - 同时传预置组合和额外字段；
   - 验证结果为所有字段的并集；
   - 验证重复字段不重复输出。

9. **同一进程不同调用点测试**
   - 连续打印仅时间、level + module + tid 和 level + 源码定位头；
   - 验证三条日志互不影响。

10. **六个日志级别宏测试**
    - 至少完成编译覆盖；
    - 传入 `kLogHeaderLevel`，验证 `VERBOSE/DEBUG/INFO/WARN/ERROR/FATAL` 的级别文本正确；
    - 不传 `kLogHeaderLevel`，验证级别文本不进入日志头。

11. **日志级别语义和过滤测试**
    - 验证 `_BRIEF` 宏和原有宏一样遵守 `Logging::IsLogLevelEnabled()`；
    - 验证是否选择 `kLogHeaderLevel` 不影响过滤结果；
    - 被过滤日志不构造正文、不输出。

12. **缓冲区边界回归**
    - 现有 `LogMessage` buffer 满、剩一字节和溢出测试继续通过；
    - 精简头的实际 `header_length_` 参与计算，不依赖固定长度。

13. **C++14 公共接口验证**
    - 用 `-std=c++14 -Wall -Wextra -Werror -pedantic-errors` 编译最小调用样例；
    - 覆盖无字段默认调用、单字段、五字段、预置组合与单字段混合；
    - 覆盖六个日志级别宏复用同一套 1～6 参数分派；
    - 确认公共头不使用 C++17 或更高版本语法，也不依赖 GNU 空变参扩展。

### 12.2 构建与测试命令

在容器 `xr_core-env-1` 中执行：

```bash
docker exec -w /home/xr/workspace xr_core-env-1 bash -lc '
source /opt/xr/setup_env.sh &&
colcon build --packages-select framework \
    --cmake-force-configure \
    --cmake-args -DBUILD_TEST=ON'
```

目标日志测试：

```bash
docker exec -w /home/xr/workspace xr_core-env-1 bash -lc '
source /opt/xr/setup_env.sh &&
source install/setup.bash &&
./build/framework/test/framework_test \
    --gtest_filter=LogHeaderFieldsTest.*:LoggingTest.*:LogMessageTest.*'
```

完整测试建议直接运行测试二进制，避免项目既有 CTest 60 秒固定超时：

```bash
docker exec -w /home/xr/workspace xr_core-env-1 bash -lc '
source /opt/xr/setup_env.sh &&
source install/setup.bash &&
./build/framework/test/framework_test --gtest_brief=1'
```

代表性业务包编译：

```bash
docker exec -w /home/xr/workspace xr_core-env-1 bash -lc '
source /opt/xr/setup_env.sh &&
colcon build --packages-select framework robot_log'
```

格式和 Diff 检查：

```bash
git diff --check
git clang-format --diff main
```

### 12.3 验收标准

1. 不修改任何业务代码和配置时，现有日志输出与改动前一致；
2. 所有原有日志宏继续编译并保持原语义；
3. `XRLOG_*_BRIEF(module)` 不传字段时只输出时间，且业务不需要“无字段”占位参数；
4. level、module、file:line、func 和 tid 五个可选字段都能通过逗号参数独立开启；
5. 同一个 node 内不同调用点可以输出不同字段组合；
6. 参数书写顺序不改变最终字段顺序；
7. 预置组合与文档定义一致，并能和单字段混合；
8. 时间在所有组合中始终存在，日志级别可以独立开启或关闭；
9. 是否显示级别文本不影响日志级别过滤、stdout 颜色和 publisher 级别字段；
10. 不新增 proto 字段，不修改 `Application::InitLogger()`；
11. 不新增 `Logging` 精简头全局状态；
12. stdout、文件和 publisher 对同一条 brief 日志接收相同文本；
13. 原有 Framework 测试全部通过；
14. 至少一个代表性业务包完成编译验证；
15. 公共头和字段组合接口通过严格 C++14 编译验证；
16. 不修改 `framework::msg::LogMessage`、`ILogger` 和三个 logger 后端；
17. 最终工作树只包含方案内文件，没有旧方案配置代码残留。

## 十三、预计开发计划

### 13.1 旧分支保留策略

保留现有本地备份分支：

```text
feature/configurable-brief-log-header
```

该分支包含原进程级配置方案的两个本地提交：

```text
f7984f5 <feat>:新增可配置精简日志头接口
bf59e00 <docs>:补充精简日志头配置和使用说明
```

处理原则：

- 不 reset；
- 不删除；
- 不 force push；
- 不作为 V2 开发基线；
- 在 V2 验证完成前保留，便于比较或回退讨论。

### 13.2 新开发分支

建议从干净的 `src/framework` `main` 新建：

```text
feature/per-call-brief-log-header
```

该命名明确表达“每次调用独立选择精简头字段”，与旧分支的“configurable”进程级配置语义区分开。

### 13.3 Commit 数量和信息

建议拆成 2 个 commit。功能实现和对应单元测试放在同一个原子提交中，保证该提交自身可构建、可验证；使用说明单独提交。

#### Commit 1：功能实现与测试

```text
<feat>:新增调用点可选字段精简日志头接口
```

包含：

- 新增日志头单字段和常用组合定义；
- 新增逗号参数到字段掩码的 `constexpr` 转换；
- 保留旧 `LogMessage` 构造函数并新增带掩码重载；
- 调整 `GenerateHeader()` 支持调用点字段；
- 新增六个支持 `XRLOG_*_BRIEF(module)` 和 `XRLOG_*_BRIEF(module, fields...)` 的宏，并复用标准 C++14 的 1～6 参数数量分派；
- 补充旧接口兼容、仅时间最简头、五个单字段、逗号组合、预置组合、固定顺序、不同调用点、级别显示与过滤解耦及 C++14 公共接口测试。

#### Commit 2：使用说明

```text
<docs>:补充调用点精简日志头使用说明
```

包含：

- 在 Framework README 中说明普通宏和 `_BRIEF` 宏的区别；
- 说明字段参数使用逗号、日志文本继续使用 `|`；
- 列出单字段和预置组合；
- 提供同一 node 内多种字段组合示例；
- 明确只有时间强制输出，日志级别和其他字段均由调用点选择；
- 明确公共接口使用 C++14 通用语法；
- 明确不需要 `application.conf` 配置。

不添加 `Co-authored-by`、工具署名或其他无关 trailer。

### 13.4 预计文件范围

预计新增 2 个文件：

```text
src/frame/log/log_header_fields.h
test/log/log_header_fields_test.cpp
```

预计修改 4 个文件：

```text
src/frame/log/log_message.h
src/frame/log/log_message.cpp
src/frame/log/logging.h
test/log/logging_test.cpp
```

如把使用说明同步进 Framework README，再增加：

```text
README.md
```

预计不修改：

```text
src/frame/proto/application_config.proto
src/frame/application/application.cpp
src/frame/log/logging.cpp
src/frame/log/logger/*
msg/*
CMakeLists.txt
所有业务 application.conf
所有现有业务调用点
src/logger 独立 SDK 日志模块
```

### 13.5 预计代码规模

V2 不包含 proto、配置映射和 `Application` 接入，规模小于原方案：

| 类型 | 预计规模 |
|---|---:|
| 生产代码新增 | 约 100～150 行 |
| 生产代码修改 | 约 30～50 行 |
| 单元测试新增 | 约 160～240 行 |
| README 使用说明 | 约 60～100 行 |
| 总 diff | 约 350～540 行，6～7 个文件 |

不生成或提交 protobuf 自动生成文件。

### 13.6 预计执行顺序

1. 确认旧分支工作树干净，并保留其两个本地提交；
2. 切回 `main`，创建 `feature/per-call-brief-log-header`；
3. 新增字段定义、预置组合和逗号参数转换函数；
4. 保留旧构造函数，实现带字段掩码的新构造重载；
5. 调整日志头生成逻辑，不增加长期字段成员；
6. 新增六个调用点传字段的 `_BRIEF` 宏；
7. 强制重新配置并构建 Framework；
8. 补充并运行目标日志测试；
9. 用严格 C++14 参数编译公共接口最小样例；
10. 运行 Framework 完整测试二进制；
11. 构建 `framework + robot_log` 做代表性兼容验证；
12. 执行格式检查、诊断和最终 Diff 审查；
13. 按上述两个 commit 提交；
14. 确认新分支工作树干净；
15. 未经新的明确授权，不推送远程、不创建 MR。

### 13.7 预计工作量

在容器和依赖环境保持可用的前提下：

- 代码实现：约 0.5 个工程日；
- 单元测试和完整回归：约 0.5 个工程日；
- 代表性业务包构建、Diff 审查和文档：约 0.5 个工程日；
- 合计：约 1～1.5 个工程日。

如果后续追加调用点级 `_BRIEF_EVERY_N`、运行时覆盖开关、按 logger 后端格式化或结构化日志协议，应单独评估，不纳入本次预计。

## 十四、方案取舍结论

### 14.1 为什么推荐 V2

V2 直接满足新需求的核心：

1. **同一个 node 内可以按调用点选择不同字段。**
2. **存量行为零侵入。**原有宏、配置、logger 后端和完整日志格式都不变。
3. **接口更直观。**调用者通过逗号列出需要的字段，不需要理解位运算。
4. **没有运行期全局状态。**字段选择在调用点可见，不存在配置覆盖和并发读写问题。
5. **实现边界更小。**不修改 proto 和 `Application`，生产代码改动集中在日志消息和宏层。
6. **常见场景足够简洁。**预置组合减少重复书写，自由字段仍能覆盖特殊需求。

### 14.2 为什么日志文本仍保留 `|`

逗号解决的是 C++ 调用接口的可读性；`|` 解决的是日志文本中字段的视觉和格式分隔。两者不是同一个问题。

把调用参数改成逗号是接口改进；把日志文本改成逗号则会扩大成存量格式变更，没有必要，也会增加工具和人工阅读风险。因此 V2 只修改调用方式，不修改文本分隔符。

### 14.3 与原配置方案相比的最终取舍

原方案的优势是可以在现场改配置并重启，统一恢复源码定位字段；缺点是同一个 node 内所有 brief 日志只能使用一套字段。

V2 的优势是每个调用点精确表达所需字段；缺点是字段组合编译确定，现场不能只改配置。

新需求已经明确优先解决“同一 node 不同业务场景使用不同字段”，因此推荐 V2，不建议同时保留进程级配置和调用点字段两套控制源。两者叠加会引入“配置覆盖还是调用点优先”的额外规则，降低可预测性，也超出当前需求。

## 十五、最终结论

推荐按本 V2 方案实施。

最终接口遵循以下简单规则：

```text
原有 XRLOG_*：始终输出完整日志头
新增 XRLOG_*_BRIEF：无可选字段时调用只传 module；需要字段时通过逗号逐项传入
时间：始终输出，不可关闭
级别、module、文件:行号、函数名、线程ID：未传入即关闭
日志真实级别：始终保留并参与过滤，不受文本头字段选择影响
公共接口语言基线：C++14
日志文本分隔符：继续使用 |
```

典型调用如下：

```cpp
// 最简头：[时间]
XRLOG_DEBUG_BRIEF(robot_log) << "tick";

// 只显示级别：[时间|INFO]
XRLOG_INFO_BRIEF(robot_log, xr::frame::kLogHeaderLevel) << "worker tick";

// 常用预置：[时间|级别|module|线程ID]
XRLOG_INFO_BRIEF(robot_log,
                 xr::frame::kLogHeaderLevelAndModuleAndThreadId)
    << "worker running";

// 自由组合：[时间|级别|module|文件:行号|函数名]
XRLOG_ERROR_BRIEF(robot_log,
                  xr::frame::kLogHeaderLevel,
                  xr::frame::kLogHeaderModule,
                  xr::frame::kLogHeaderFileLine,
                  xr::frame::kLogHeaderFuncName)
    << "pack failed";

// 原有完整头不变
XRLOG_ERROR(robot_log) << "critical failure";
```

第一版应保持边界克制：只实现调用点可选字段、常用预置组合和完整兼容测试，不同时引入配置覆盖、热更新、按 sink 格式化或结构化日志。这样可以让行为清晰、代码范围集中，也便于通过真实调用反馈决定后续扩展方向。
