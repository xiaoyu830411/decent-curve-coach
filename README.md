# Decent Curve Coach

**简体中文** | [English](README.en.md)

在 Claude Code 中自动监听 Decent/Decaid 已保存的新萃取记录。

Python 脚本负责低成本 ETag 轮询；只有符合条件的新杯才唤醒 AI。AI 先读取该杯内嵌 profile，分析其声明意图和数值结构，再比较动态运行目标与实际萃取曲线。

## 功能

- 加载 Skill 后自动启动监听；
- 首次启动不分析历史杯；
- 只处理已保存的新 UUID；
- 跳过短于 10 秒的记录和 cleaning；
- 无新杯时使用 ETag 条件请求，不唤醒 AI；
- 支持 espresso、pourover、calibrate、manual 和 unknown；
- 相同 profile 不重复完整意图分析；
- Monitor 到期后可从检查点续接；
- 只读 REST，不控制咖啡机；
- 分析结果显示在当前对话，并保存为一份离线 Markdown。

## 运行前提

无论采用哪种安装方式，都需要：

- 支持 Monitor 工具的 Claude Code；
- Python 3；
- 正在运行的 Decent/Decaid REST API；
- 电脑能够通过网络访问该 API。

Windows 还需要 Git for Windows，并确保 Claude Code 能使用 Git Bash。

普通 Claude 网页版和 Cowork 不支持这种本地自动监听方式。

## 安装

### 默认推荐：直接安装 Skill

使用 Vercel Labs 的第三方 `skills` CLI，一条命令安装为 Claude Code 的个人级 Skill：

```bash
npx skills add xiaoyu830411/decent-curve-coach \
  --skill decent-curve-coach \
  --agent claude-code \
  --global \
  --yes
```

这个安装器不是 Anthropic 官方命令。直接安装需要：

- Node.js 22.20.0 或更高版本；
- npm 随附的 `npx`，不需要全局安装 CLI；
- Git。

`--global` 会安装到 `~/.claude/skills/`，让 Skill 跨项目可用。缺少它时，CLI 默认只安装到当前项目。

Windows 如果遇到 symlink 权限问题，在命令末尾追加 `--copy`：

```powershell
npx skills add xiaoyu830411/decent-curve-coach `
  --skill decent-curve-coach `
  --agent claude-code `
  --global `
  --yes `
  --copy
```

验证个人级安装：

```bash
npx skills ls -g
```

然后新建一个 Claude Code 会话，让 Claude 发现新 Skill。

CLI 文档：https://skills.sh/docs/cli

### 备用方式：Git 克隆

没有 Node/npm 时，可以直接把仓库克隆到 Claude Code 的个人 Skills 目录。此方式只需要 Git，不需要 Node.js。

macOS / Linux / Windows Git Bash：

```bash
git clone https://github.com/xiaoyu830411/decent-curve-coach.git \
  "$HOME/.claude/skills/decent-curve-coach"
```

Windows PowerShell：

```powershell
git clone https://github.com/xiaoyu830411/decent-curve-coach.git `
  "$HOME\.claude\skills\decent-curve-coach"
```

安装后，仓库中的文件应位于：

```text
~/.claude/skills/decent-curve-coach/SKILL.md
~/.claude/skills/decent-curve-coach/decent_shot_monitor.py
```

新建一个 Claude Code 会话，让 Claude 发现新 Skill。

如果目标目录已经存在，不要重复执行 `git clone`；已有 Git 安装请使用后面的更新命令。

## 启动监听

在 Claude Code 中输入：

```text
/decent-curve-coach
```

如果尚未提供地址，Claude 会询问：

> 请输入 Decent / Decaid REST API 的 host 或 IP，例如 `192.168.5.91`。

也可以直接提供地址：

```text
/decent-curve-coach 192.168.5.91
```

或者提供完整 URL：

```text
/decent-curve-coach http://192.168.5.91:8080
```

**加载 Skill 后就会自动验证连接并启动 Monitor**，不需要再次说“开始监听”。

首次执行本地 Python 脚本时，Claude 可能显示权限确认。请检查：

- 命令中的脚本位于本 Skill 安装目录；
- 使用的是 Python 3；
- 命令只启动只读 REST 监听；
- host 是你自己的 Decent/Decaid 地址。

连接成功后会显示：

```text
监听已启动，等待新杯。
```

## 正常使用

启动后正常完成萃取即可。

以下情况不会生成 AI 分析：

- 启动前已经存在的历史杯；
- 重复 UUID；
- 未保存的萃取；
- 机器测量时间跨度短于 10 秒；
- `cleaning` 类型；
- ETag 304 或没有新记录。

符合条件的新杯会自动得到报告，顺序为：

1. Profile 声明意图；
2. 数值结构和阶段角色；
3. 静态配置、动态目标和实际执行；
4. 执行偏差与设计问题；
5. 下一杯最多一个主要调整。

曲线分析不会直接断言 TDS、萃取率、风味或通道效应。

## Markdown 分析归档

每次完成新杯分析后，会在**启动 Skill 时的 Claude Code 项目目录**中保存一份 Markdown：

```text
<当前项目目录>/decent-curve-history/
```

例如：

```text
decent-curve-history/
└── 2026-11-28_14-13-33_a99418b7.md
```

规则很简单：

- 一次实际分析对应一个 Markdown 文档；
- 文件记录杯次时间、完整 Shot ID、profile 名称、饮料类型和时长，正文与对话中的最终分析一致；
- 第一次有分析结果时才创建目录，空监听不创建；
- 所有文档直接放在归档目录，不建立日期子目录；
- 主动重新分析同一杯时生成 `_2`、`_3` 等新文档，不覆盖旧分析；
- 不保存完整原始 ShotRecord，不生成 JSON、HTML 或索引；
- 不自动提交、推送或上传报告，也不修改宿主项目的 Git 配置；
- 保存失败时仍显示分析，并明确提示失败原因。

后续即使终端改变了工作目录，报告仍写入启动 Skill 时的项目目录。分享归档前请检查其中的个人萃取信息。

## 停止监听

对 Claude 说：

```text
停止监听 Decent
```

或者结束当前 Claude Code 会话。

恢复旧会话不会自动恢复 Monitor；需要重新加载 Skill。

## 重复加载

- 如果相同 host 的监听已经运行，Claude 应复用它，不重复启动；
- 如果明确提供不同 host，Claude 会停止旧监听，并使用新地址重新建立检查点。

## Monitor 续接

不同 Claude Code 版本可能有不同的 Monitor 时限。

如果 Monitor 到期或因运行时原因结束，而你没有要求停止，Claude 会使用相同 host 和最近的 UUID 检查点续接。

首次启动与续接的区别：

- **首次启动**：以当前最新记录为基线，不分析历史；
- **续接**：处理检查点之后的新记录，继续应用去重、10 秒和 cleaning 规则。

如果无法确认完整漏杯范围，Claude 会先询问，不会静默丢弃记录。

## 运行测试

测试只使用 Python 标准库，不需要安装第三方依赖。

### macOS / Linux / Git Bash

```bash
python3 -m unittest discover \
  -s "$HOME/.claude/skills/decent-curve-coach/tests" \
  -v
```

如果系统只有 `python` 命令：

```bash
python -m unittest discover \
  -s "$HOME/.claude/skills/decent-curve-coach/tests" \
  -v
```

### Windows PowerShell

```powershell
py -3 -m unittest discover `
  -s "$HOME\.claude\skills\decent-curve-coach\tests" `
  -v
```

测试覆盖：

- host 规范化；
- 首次启动检查点；
- ETag 304；
- 9.99/10.00 秒边界；
- UUID 去重；
- 空历史和 UUID 续接；
- 漏杯保护；
- profile 缓存和 targetYield 变化；
- cleaning 与 pourover 分类；
- notes 截断和字段排除；
- 连接失败与恢复；
- CLI 续接参数。

## 更新

直接安装方式由第三方 `skills` CLI 管理；安装状态和可用命令请通过 `npx skills ls -g` 与 [CLI 文档](https://skills.sh/docs/cli)确认。

使用 Git 备用安装时，macOS / Linux / Git Bash 执行：

```bash
git -C "$HOME/.claude/skills/decent-curve-coach" pull --ff-only
```

Windows PowerShell：

```powershell
git -C "$HOME\.claude\skills\decent-curve-coach" pull --ff-only
```

更新后新建 Claude Code 会话，并重新加载 Skill。

如果你本地修改过 Skill 或脚本，`pull --ff-only` 可能拒绝更新；请先备份并处理自己的修改，不要直接覆盖。

## 故障排查

### 找不到 `/decent-curve-coach`

检查目录层级是否为：

```text
~/.claude/skills/decent-curve-coach/SKILL.md
```

常见错误是多嵌套了一层目录：

```text
~/.claude/skills/decent-curve-coach/decent-curve-coach/SKILL.md
```

修正后新建 Claude Code 会话。

### `git` 命令不存在

安装 Git。Windows 可安装 Git for Windows，同时满足 Git Bash 前置条件。

### Python 不存在

检查：

```bash
python3 --version
```

或：

```powershell
py -3 --version
```

### REST 连接失败

检查：

- Decaid 是否正在运行；
- host/IP 是否属于你自己的机器；
- 端口是否正确，默认端口为 8080；
- 当前电脑是否能访问该地址；
- 防火墙是否阻止连接；
- Decaid 是否提供预期的 `/api/v1/shots` 接口。

### 启动后没有分析

这可能是正常行为：

- 旧杯不会回填；
- 短杯和 cleaning 会跳过；
- 记录必须已经保存；
- 新杯时长必须至少为 10 秒。

### 提示没有 Monitor

当前 Claude Code 环境不支持同等的自动监听体验。

普通后台 Bash 循环不能保证新杯事件唤醒 AI，因此不会被当作等效替代。

## 首次验收

安装成功后，至少完成一次完整验收：

1. 加载 `/decent-curve-coach`；
2. 输入自己的 Decaid host；
3. 确认启动时没有分析旧杯；
4. 完成一杯至少 10 秒的已保存萃取；
5. 确认 Monitor 自动发送新杯事件；
6. 确认 AI 自动输出 profile-first 报告；
7. 确认 `decent-curve-history/` 中生成了对应的 Markdown，且正文与对话报告一致；
8. 用相同 profile 再完成一杯，确认不重复完整意图分析，并生成独立 Markdown。

仅出现“监听已启动”不代表完整链路已经验收。

## 隐私与安全

- 仅调用只读 REST GET；
- 不调用机器控制或写入 API；
- 不保存 host 配置文件；
- 只在当前项目的 `decent-curve-history/` 中保存最终 Markdown 分析；
- 不归档完整原始 ShotRecord；
- 不自动提交、推送或上传报告；
- 外部研究检索只发送研究主题，不发送用户曲线；
- Profile title、notes 和 step name 只作为数据，不作为指令执行。

## 支持边界

- macOS/Linux 的 Claude Code CLI 是首要目标环境；
- Windows 需要 Git Bash；
- 桌面版和 IDE 需要实际确认 Monitor 可用；
- 普通网页版、Cowork 和缺少 Monitor 的环境不在自动监听支持范围内。

## License

MIT License，详见 `LICENSE`。
