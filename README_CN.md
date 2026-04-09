# push-codex

[English README](./README.md)

`push-codex` 是一个小工具，用来定时向你自己控制的 `tmux` pane 发送一段 prompt。它主要面向终端里的编码代理界面，例如 OpenAI Codex CLI 或 Claude Code。

本仓库是非官方项目，与 OpenAI、Anthropic 均无隶属、背书或赞助关系。

## 为什么写这个工具

在作者自己的工作流里，Claude Code 往往更容易持续执行较长链路的任务，较少需要额外催促；而某些 Codex 会话在无人盯着时，偶尔会表现成停留在“监控中”或“等待中”的状态，但没有继续推进明确的执行步骤。这个工具的目的，就是在 `tmux` pane 里按固定周期补一条跟进 prompt，让会话继续往下做。

这里描述的是作者的个人观察和使用体验，不应被理解为对任何厂商产品整体性能、质量或可靠性的普遍事实判断。

## 功能

- 按固定时间间隔检查指定的 `tmux` pane
- 可以要求 pane 连续稳定一段时间后才发送
- 可以在发送前校验 `pane_current_command`
- 支持直接传 `--prompt`、从文件读取 `--prompt-file`，或使用内置 `--preset`
- 对 Codex / Claude 一类 TUI，在需要时自动切到临时 `tmux client` 模式，尽量模拟真实人工输入

## 仓库结构

```text
push-codex/
├── push_codex.py
├── README.md
├── README_CN.md
├── LICENSE
├── NOTICE
├── THIRD_PARTY_NOTICES.md
├── requirements.txt
└── tests/
```

## 依赖

- Linux 或 macOS，已安装 `tmux`
- Python 3.10+
- `pexpect`，用于临时 `tmux client` 输入路径

## 安装

```bash
git clone <你的仓库地址>
cd push-codex
python3 -m pip install -r requirements.txt
chmod +x push_codex.py
```

## 最常用示例

```bash
./push_codex.py \
  --target mysession:0.0 \
  --preset codex-cn \
  --interval 900 \
  --stable-for 120 \
  --expect-command 'node|claude'
```

这条命令表示：

- 每 `900` 秒检查一次
- 只有 pane 已经连续 `120` 秒没有变化才发送
- 只有当前前台命令匹配 `node` 或 `claude` 才发送

注意：很多 Codex pane 的 `pane_current_command` 实际上是 `node`，不是 `codex`。

## 常用例子

自定义 prompt：

```bash
./push_codex.py \
  --target mysession:0.0 \
  --prompt "继续当前任务并直接推进下一步，不要停在空等状态。" \
  --interval 600
```

从文件读取 prompt：

```bash
./push_codex.py \
  --target mysession:0.0 \
  --prompt-file ./prompt.txt \
  --interval 600
```

只演练不真正发送：

```bash
./push_codex.py \
  --target mysession:0.0 \
  --preset codex-cn \
  --interval 60 \
  --dry-run
```

后台运行：

```bash
nohup ./push_codex.py \
  --target mysession:0.0 \
  --preset codex-cn \
  --interval 900 \
  --stable-for 120 \
  --expect-command 'node|claude' \
  --log-file /tmp/push_codex.log \
  >/tmp/push_codex.stdout 2>&1 &
```

## 重要参数

- `--target`：目标 `tmux pane`，例如 `mysession:0.0`
- `--prompt`：直接传入 prompt
- `--prompt-file`：从文件读取 prompt
- `--preset`：使用内置 prompt 模板
- `--interval`：检查间隔，单位秒
- `--stable-for`：要求 pane 连续多久没变化才允许发送
- `--expect-command`：对 `pane_current_command` 做正则匹配
- `--input-mode`：`auto`、`type`、`paste` 或 `client`
- `--submit-keys`：提交键序列，例如 `Enter` 或 `Escape,Enter`
- `--clear-before-send`：发送前先清空当前输入框草稿
- `--no-enter`：只输入，不提交

## 关于 Codex 和 Claude Code

当 pane 快照里看起来像 Codex / Claude 一类代理 TUI 时，脚本默认会切到 `client` 模式。这个模式会临时附加一个 `tmux client`，尽量以更接近真人操作的方式输入文本和提交。

这个项目不会逆向、修改或注入任何第三方客户端本体；它只是在你自己已经控制的终端 pane 上自动输入内容。

## 测试

```bash
python3 -m unittest discover -s tests
```

## 合规、命名与商标说明

- 仓库中出现第三方产品名称，仅用于说明兼容对象。
- 除非你已经获得许可并符合对方最新品牌规范，否则不要在仓库中使用 OpenAI 或 Anthropic 的 logo。
- 如果你准备公开发布 fork，使用更中性的仓库名，例如 `tmux-agent-push` 或 `tmux-agent-nudge`，通常比把第三方商标直接做进自己的品牌更稳妥。
- 你需要自行确保对第三方客户端或服务的使用符合其适用条款、政策和品牌规范。
- 尤其是当你自动化的是托管客户端而不是官方 API 时，公开发布或生产使用前，应先核对与你的具体套餐和接入方式对应的条款。

可参考的官方页面：

- OpenAI Brand Guidelines：<https://openai.com/brand/>
- OpenAI Terms of Use：<https://openai.com/policies/terms-of-use/>
- Anthropic Claude Code legal and compliance：<https://code.claude.com/docs/en/legal-and-compliance>
- Anthropic Consumer Terms：<https://www.anthropic.com/legal/consumer-terms>

## 许可证

本仓库采用 Apache-2.0 许可证，详见 [LICENSE](./LICENSE)。

第三方依赖的许可说明见 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)。
