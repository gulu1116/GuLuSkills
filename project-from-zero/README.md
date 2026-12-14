# project-from-zero · 项目从 0 到 1

版本：3.0.0。用于完整项目的总体设计、规划、分阶段开发、审查、验收及交付；复用已有全局开发、Git、测试和文档 Skill。

## 安装与使用

在目标项目中，把压缩包或解压目录交给 Agent，按需复制下面的一句话。

**安装 / 升级**

> 请按 project-from-zero 压缩包的 README.md，将全部 8 个 Skill 安装或更新到当前项目，核对安装结果，先不要开始开发。

**启动项目**

> 使用 project-orchestrator 统筹本项目，先阅读相关资料并完成总体方案设计，暂不制定总体开发规划或开发代码。

**卸载**

> 请卸载当前项目的 project-from-zero 套件，保留项目文档、代码和其他 Skill，告诉我哪些修改已备份。

## 整体开发流程

```mermaid
flowchart TD
    O[00 项目总控：调度、文档、进度] --> D[01 总体方案设计]
    D --> DR{总体方案审查通过？}
    DR -->|否：获授权修订并复审| D
    DR -->|是且获授权| P[02 总体开发规划]
    P --> PR{规划审查通过？}
    PR -->|否：获授权修订并复审| P
    PR -->|是且获授权| SD[03 阶段需求设计]
    SD --> SR{需求方案审查通过？}
    SR -->|否：获授权修订并复审| SD
    SR -->|是且获授权| DEV[04 需求开发与自测]
    DEV -->|获审查授权| R[05 代码审查与独立测试]
    R --> CLEAN[归档验证结果并清理临时测试代码]
    CLEAN --> RR{审查及验证满足要求？}
    RR -->|实现问题：获授权修复| DEV
    RR -->|方案问题：获授权修订| SD
    RR -->|是| NEXT{阶段内需求已完成？}
    NEXT -->|否且获授权：下一需求| SD
    NEXT -->|是且获验收授权| A[06 阶段综合验收]
    A --> AR{阶段验收通过？}
    AR -->|否：获授权排查修复与复验| DEV
    AR -->|是| DONE{还有其他开发阶段？}
    DONE -->|是且获授权：下一阶段| SD
    DONE -->|否且获交付授权| F[07 项目整体验收与交付]
```

上图表示通常的依赖关系，不是自动执行流水线。**每次只执行用户指定的环节，未获下一步授权时停止；设计、规划、需求方案通过审查后，才可开展分别依赖它们的下游工作。** 按规划允许独立需求并行，外部非阻塞待办不必阻塞无关工作。复核可复用有效证据；需要独立全验时重新执行指定范围。

## 包内 Skill 与一句话调用

| 编号 | Skill（安装后的名称） | 指令示例 |
| --- | --- | --- |
| 00 | [project-orchestrator](skills/00-project-orchestrator/SKILL.md) | 继续统筹当前项目，核对进度并给出下一步安排 |
| 01 | [project-design](skills/01-project-design/SKILL.md) | 进行整体方案设计 / 审查总体设计方案 |
| 02 | [project-plan](skills/02-project-plan/SKILL.md) | 制定整体开发规划 / 审查总体规划 |
| 03 | [stage-design](skills/03-stage-design/SKILL.md) | 设计 P01-01 需求 / 审查该需求方案 |
| 04 | [stage-development](skills/04-stage-development/SKILL.md) | 按已审查通过的方案开发 P01-01 |
| 05 | [stage-review](skills/05-stage-review/SKILL.md) | 审查这一需求的代码实现 |
| 06 | [stage-acceptance](skills/06-stage-acceptance/SKILL.md) | 对 P01 进行阶段最终完成确认 |
| 07 | [project-delivery](skills/07-project-delivery/SKILL.md) | 进行项目最终验收与交付准备 |

编号仅用于包内展示顺序；安装后目录和 `name` 使用无编号的标准名称。Agent 可按自然语言选择对应 Skill，也可显式指定名称。单需求代码审查默认包含必要独立测试、临时测试清理和文档归档，不擅自修改业务代码；可明确限定为静态审查，或授权修复后复验。

## 项目文档

```text
docs/
├── reference/
├── 项目总体设计方案.md
├── 项目总体开发规划.md
└── stage/
    ├── P01/
    │   ├── P01-01_功能方案.md
    │   ├── P01-01_开发与验证记录.md
    │   ├── P01-01_代码审查记录.md
    │   ├── P01_阶段测试方案.md
    │   └── P01_阶段验收记录.md
    ├── P02/
    └── ...
```

总体设计与规划分别维护审查结论，阶段文档随实际任务生成。每个需求的设计、开发验证和代码审查均有可追溯记录，多轮更新已有文件。总体规划是唯一总体进度依据；明确要求只读时不写文件。

## 给 Agent 的操作说明

仅执行用户指定的操作。安装时先记下当前项目根目录的绝对路径，把包解压到独立目录。在本 README 所在目录用 Python 3.9+ 执行以下命令，替换示例路径。

```sh
python3 skills/00-project-orchestrator/scripts/manage.py install --project "/目标项目绝对路径"
python3 skills/00-project-orchestrator/scripts/manage.py status --project "/目标项目绝对路径"
```

看到 `8/8` 后报告安装位置 `.agents/skills/`。支持旧受管版本直接升级；遇到同名占用或本地修改时保留原件并报告，不强制覆盖。仅在用户明确要求迁移内容与原包完全一致的手动安装旧版时，给安装命令加 `--migrate`。环境若需刷新 Skill 列表或重新打开会话，按该 Agent 的方式刷新；实际自然语言识别由 Agent 环境决定。

卸载时在目标项目根目录执行 `python3 .agents/skills/project-orchestrator/scripts/manage.py uninstall`。本地改过的受管目录会移至 `.project-from-zero-backups/`。卸载无需保留原压缩包，不删除项目文档、代码、其他 Skill 或全局配置。安装和卸载可加 `--dry-run` 预览。管理程序离线运行，无第三方依赖。
