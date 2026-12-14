# 临时注释辅助审查示例

示例用于说明人工 Review 所需的信息和注释布局。以下接口、数据类型、单位及业务规则均为虚构示例的约定，不代表实际项目。代码片段假定相关类型和依赖已定义，不是独立工程。实际补充注释时，只新增注释，不按示例改写代码。

## 1. 推荐的注释布局

| 位置 | 信息 | 推荐方式 |
| --- | --- | --- |
| 函数头部 | 功能、参数、返回、必要异常或调用条件 | 简短标签，参数逐项说明 |
| 变量声明 | 内容、来源、单位、索引关系或用途 | 短行尾注释或声明前注释 |
| 成员及字段 | 数据含义、状态、生命周期、锁保护关系 | 紧邻声明 |
| 关键逻辑块 | 业务步骤、判断目的、数据流、失败行为 | 一至两句为主，复杂时展开 |

函数头部负责解释接口，变量注释负责解释数据，逻辑块注释负责解释实现。不在三个位置重复同样的信息。允许详细覆盖，但优先使用短而明确的说明，避免连续的大段文字。

## 2. C++：读取关节状态

场景：底层持续发布整机关节状态，服务端从缓存中提取指定手臂的状态。示例约定位置单位为 rad，缓存接收时间使用 steady_clock。

```cpp
struct JointStateSnapshot {
    std::vector<std::string> names;       // 整机关节名称
    std::vector<double> positions;        // 关节位置，rad，与 names 按下标对应
    std::chrono::steady_clock::time_point received_at;  // 服务端接收时间
};

// 功能：读取指定手臂的关节位置，并按 SDK 配置顺序输出。
// 参数：
//   side     - 目标手臂标识，用于选择机型中的关节配置。
//   response - 输出参数，positions 保存目标手臂的位置数组，单位 rad。
// 返回：true 表示所有目标关节均有效；false 表示读取失败，response 保持原值。
bool ArmService::GetJointState(ArmSide side, JointStateResponse& response) {
    const auto& joint_names = profile_.GetJointNames(side);  // SDK 关节顺序
    if (joint_names.empty()) {
        return false;  // 当前手臂未配置关节列表
    }

    // 在缓存锁内复制整帧状态，后续映射和校验使用同一份快照。
    JointStateSnapshot snapshot;
    {
        std::lock_guard<std::mutex> lock(cache_mutex_);
        if (!latest_state_) {
            return false;  // 尚未收到状态消息
        }
        snapshot = *latest_state_;
    }

    // 使用接收时间判断缓存是否过期，不使用设备采样时间。
    const auto age = std::chrono::steady_clock::now() - snapshot.received_at;
    if (age > profile_.state_timeout) {
        return false;
    }

    // 名称与位置必须按下标一一对应，否则无法安全提取数据。
    if (snapshot.names.size() != snapshot.positions.size()) {
        return false;
    }

    // 映射：关节名称 -> 整机状态数组下标；重复名称保留首次出现的下标。
    std::unordered_map<std::string, std::size_t> index_by_name;
    for (std::size_t i = 0; i < snapshot.names.size(); ++i) {
        index_by_name.emplace(snapshot.names[i], i);
    }

    std::vector<double> positions;  // 本次提取结果，按 SDK 顺序排列
    positions.reserve(joint_names.size());

    // 按配置顺序提取目标手臂的关节，缺失任意一个关节即返回失败。
    for (const auto& name : joint_names) {
        const auto it = index_by_name.find(name);  // 目标关节在整机状态中的位置
        if (it == index_by_name.end()) {
            return false;
        }

        const double position = snapshot.positions[it->second];  // 当前关节位置，rad
        if (!std::isfinite(position)) {
            return false;  // 拒绝 NaN 和无穷大，不进行限位校验
        }
        positions.push_back(position);
    }

    // 全部关节通过检查后才写入输出参数，失败时不会留下部分结果。
    response.positions = std::move(positions);
    return true;
}
```

审查者可以从函数头部明确 `side`、`response` 和返回值语义，从变量注释识别两套关节顺序，从逻辑块注释理解缓存锁、有效期和输出时机。无需在每个位置重复整个流程。

## 3. C++：控制接口及参数校验

场景：服务端接收指定手臂的关节目标，通过机型能力、运行模式及限位校验后发布控制指令。示例约定位置和限位单位均为 rad。

```cpp
// 功能：校验手臂关节位置控制请求，并向底层 ROS 接口发布目标。
// 参数：
//   request.side()      - 目标手臂标识。
//   request.positions() - 目标关节位置数组，rad，按 SDK 关节顺序排列。
// 返回：OK 表示 Publish 调用成功，不表示机器人已到达目标；失败返回对应状态码。
Status ArmService::SetJointPosition(const JointPositionRequest& request) {
    const auto side = request.side();  // 当前请求控制的手臂

    // 检查机型是否提供目标手臂的位置控制能力。
    if (!profile_.SupportsPositionControl(side)) {
        return Status::Unsupported();
    }

    // 检查 SDK 工作模式及手臂位置控制模式，本接口不负责切换模式。
    if (!mode_manager_.IsSdkMode()) {
        return Status::InvalidState("SDK mode is required");
    }
    if (!mode_manager_.IsPositionMode(side)) {
        return Status::InvalidState("Position mode is required");
    }

    const auto& joint_names = profile_.GetJointNames(side);  // 目标关节名称及顺序
    if (request.positions_size() != static_cast<int>(joint_names.size())) {
        return Status::InvalidArgument("Invalid joint count");  // 请求与配置数量不一致
    }

    // 构造完整控制消息；任一关节校验失败时不会进入发布步骤。
    JointCommand command;
    command.names = joint_names;
    command.positions.reserve(joint_names.size());

    for (std::size_t i = 0; i < joint_names.size(); ++i) {
        const double position = request.positions(static_cast<int>(i));  // 第 i 个关节目标，rad
        const auto& limit = profile_.GetJointLimit(joint_names[i]);       // 对应关节的上下限，rad

        // 非有限值或超限目标直接拒绝，不截断为限位值。
        if (!std::isfinite(position) || position < limit.min || position > limit.max) {
            return Status::InvalidArgument("Joint position out of range");
        }
        command.positions.push_back(position);
    }

    const auto& topic = profile_.GetCommandTopic(side);  // 目标手臂的 ROS 控制话题

    // 将完整目标交给底层发布接口；发布失败直接返回，不自动重试。
    if (!ros_bridge_.Publish(topic, command)) {
        return Status::Internal("Failed to publish joint command");
    }
    return Status::Ok();
}
```

审查重点：两个模式检查不是与发布合并的原子操作；不能把检查通过解释为后续模式必然不变。返回 OK 仅说明此处 Publish 返回成功。若接口是否需要更强的运行条件尚不明确，应单独提出，而不是通过注释替代码做保证。

## 4. C++：成员变量、数据结构、缓存回调

场景：同一把互斥锁保护状态缓存的读写，接收回调替换旧快照。示例假设 `snapshot` 已由底层消息转换完成，`received_at` 已由接收方填写。

```cpp
class ArmService {
public:
    void OnJointState(JointStateSnapshot snapshot);

private:
    RobotProfile profile_;  // 当前机型的关节、限位及话题配置

    std::mutex cache_mutex_;  // 保护 latest_state_ 的读取与更新
    std::optional<JointStateSnapshot> latest_state_;  // 最近接收的整机状态，初始为空
};

// 功能：接收一帧整机关节状态，替换旧的状态缓存。
// 参数：snapshot - 已转换的整机状态快照，包含名称、位置及接收时间。
// 返回：无；调用后缓存保存本次传入的快照。
void ArmService::OnJointState(JointStateSnapshot snapshot) {
    // 与读取侧使用同一把锁，避免读写同一缓存对象时发生数据竞争。
    std::lock_guard<std::mutex> lock(cache_mutex_);
    latest_state_ = std::move(snapshot);  // 替换整帧缓存，不累积历史帧
}
```

这里不需要为 `lock` 变量机械添加“互斥锁变量”说明，而应说明锁保护什么，以及与读取侧的关系。也不应声称整套 SDK 已实现线程安全。

## 5. Python：客户端 RPC 请求

场景：Python 客户端通过 gRPC 同步调用服务端。示例约定 timeout 单位为秒，positions 单位为 rad；服务端响应可能包含业务状态。

```python
# 功能：通过 gRPC 向服务端发送指定手臂的关节位置控制请求。
# 参数：
#   side      - 目标手臂标识，与 protobuf 枚举定义一致。
#   positions - 目标关节位置序列，rad，顺序与 SDK 关节定义一致。
#   timeout   - 本次 RPC 超时（秒），None 表示使用客户端默认值。
# 返回：服务端的 protobuf 响应，不代表关节已执行到位。
# 异常：RPC 层失败时抛出 SdkError，保留原始状态码与错误详情。
def set_joint_position(self, side, positions, timeout=None):
    rpc_timeout = self._default_timeout if timeout is None else timeout  # 实际 RPC 超时

    # 封装请求，保留调用方传入的关节顺序，不在客户端转换或限位校验。
    request = JointPositionRequest(
        side=side,
        positions=positions,
    )

    try:
        # 同步 RPC 等待服务端响应，不等待底层控制动作完成。
        return self._stub.SetJointPosition(request, timeout=rpc_timeout)
    except grpc.RpcError as exc:
        # 转换为 SDK 异常并保留异常链，不自动重发控制请求。
        raise SdkError(exc.code(), exc.details()) from exc
```

Python 使用普通 `#` 注释，不新增 docstring，以免改变运行时可观察的 `__doc__`。参数标签与 C++ 一致，不需要另外创造复杂文档格式。

## 6. 简单函数：适度说明参数与返回值

```cpp
// 功能：根据关节名称查询其在底层状态数组中的下标。
// 参数：name - 目标关节名称。
// 返回：找到时返回下标，未找到时返回 std::nullopt。
std::optional<std::size_t> JointIndex::FindJointIndex(const std::string& name) const {
    const auto it = index_by_name_.find(name);
    if (it == index_by_name_.end()) {
        return std::nullopt;
    }
    return it->second;
}
```

函数已经足够短，头部说明可以完整表达语义，无需对每条语句再次注释。对于无参数、语义直观的 Getter，可仅添加一行必要说明或保持原样。

## 7. 不推荐与推荐的对比

不推荐：大段注释混合函数职责、参数、变量、处理步骤；需要阅读整段文字才能定位关键信息。

```cpp
// 本方法主要用于将当前系统的所有状态数据进行处理。在进行处理时会先从配置
// 中获取关节名称列表，接着遍历输入数组并完成匹配。整个过程中会不断检查数值
// 是否有效，并且当出现不合法情况时返回失败，只有全部处理结束后才返回成功。
bool ExtractPositions(const JointStateSnapshot& state,
                      const std::vector<std::string>& names,
                      std::vector<double>& output);
```

推荐：在相同声明前，按功能、参数、返回值组织信息（假设实际实现确实满足如下契约）。

```cpp
// 功能：从整机状态中按指定名称顺序提取关节位置。
// 参数：
//   state  - 输入的整机关节状态，包含关节名称和位置数组。
//   names  - 目标关节名称列表，决定输出顺序。
//   output - 输出的目标关节位置，rad。
// 返回：true 表示全部提取成功；false 表示失败，output 保持原值。
bool ExtractPositions(const JointStateSnapshot& state,
                      const std::vector<std::string>& names,
                      std::vector<double>& output);
```

不推荐：变量注释只翻译名字或解释语法。

```cpp
// 创建一个 map。
std::unordered_map<std::string, std::size_t> index_by_name;
// 定义一个 vector。
std::vector<double> positions;
```

推荐：直接说明变量保存什么，以及它们之间的关系。

```cpp
std::unordered_map<std::string, std::size_t> index_by_name;  // 关节名称到整机数组下标
std::vector<double> positions;  // 按 SDK 顺序提取的位置结果，rad
```

## 8. 阅读效果检查

注释完成后快速浏览本轮代码：函数头部是否能直接回答参数和返回值是什么？关键变量是否能直接看出数据含义、来源或索引关系？是否能顺着简洁的逻辑块说明读完整个业务流程？重要失败路径和副作用是否明确？

如有必要信息缺失，补充到对应位置；如多个位置重复同一说明，保留最适合阅读的位置。不要为了控制行数省略关键语义，也不要为了覆盖率添加无意义文字。
