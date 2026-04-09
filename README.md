# push-codex

[中文说明](./README_CN.md)

`push-codex` is a small utility that periodically sends a prompt into a user-controlled `tmux` pane. It is mainly intended for long-running coding-agent sessions in terminal UIs such as OpenAI Codex CLI or Claude Code.

This repository is unofficial. It is not affiliated with, endorsed by, or sponsored by OpenAI or Anthropic.

## Why this exists

In the author's own workflow, Claude Code often stays on longer execution paths with less nudging. Some Codex sessions, by contrast, have occasionally appeared to remain in a monitoring or waiting state without making further concrete progress when left unattended. This tool was written to periodically push a short follow-up prompt into a `tmux` pane so the session can continue.

That description is an anecdotal workflow observation, not a claim about the general performance, quality, or reliability of any vendor's product or service.

## What it does

- Watches a target `tmux` pane on a fixed interval
- Optionally waits until the pane has been stable for a configured amount of time
- Optionally checks `pane_current_command` before sending
- Sends a prompt from a literal string, a file, or a built-in preset
- Uses a temporary attached `tmux` client for Codex / Claude-like TUIs when needed, because plain `tmux send-keys` is not always equivalent to a real human keypress in those interfaces

## Repository layout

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

## Requirements

- Linux or macOS with `tmux`
- Python 3.10+
- `pexpect` for the temporary-client input path

## Install

```bash
git clone <your-repo-url>
cd push-codex
python3 -m pip install -r requirements.txt
chmod +x push_codex.py
```

## Quick start

```bash
./push_codex.py \
  --target mysession:0.0 \
  --preset codex-cn \
  --interval 900 \
  --stable-for 120 \
  --expect-command 'node|claude'
```

What this example means:

- check every `900` seconds
- only send after the pane has been unchanged for `120` seconds
- only send when `pane_current_command` matches `node` or `claude`

Note: in many Codex panes, `pane_current_command` shows `node`, not `codex`.

## Common examples

Custom prompt:

```bash
./push_codex.py \
  --target mysession:0.0 \
  --prompt "Continue the current task and take the next concrete step. Do not stay idle." \
  --interval 600
```

Prompt from file:

```bash
./push_codex.py \
  --target mysession:0.0 \
  --prompt-file ./prompt.txt \
  --interval 600
```

Dry run:

```bash
./push_codex.py \
  --target mysession:0.0 \
  --preset codex-cn \
  --interval 60 \
  --dry-run
```

Run in background:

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

## Important options

- `--target`: target `tmux` pane such as `mysession:0.0`
- `--prompt`: literal prompt text
- `--prompt-file`: read prompt text from a file
- `--preset`: built-in prompt preset
- `--interval`: seconds between checks
- `--stable-for`: require the pane content to stay unchanged before sending
- `--expect-command`: regex matched against `pane_current_command`
- `--input-mode`: `auto`, `type`, `paste`, or `client`
- `--submit-keys`: submission key sequence such as `Enter` or `Escape,Enter`
- `--clear-before-send`: clear the current draft input before sending a new prompt
- `--no-enter`: send the prompt without submission keys

## Notes on Codex and Claude Code

For Codex / Claude-like TUIs, `push-codex` defaults to `client` mode when it detects an agent UI in the pane snapshot. That mode attaches a temporary `tmux` client and types into the pane in a way that more closely matches real interactive usage.

This project does not reverse engineer, patch, or modify those products. It only automates input to a terminal pane that you already control.

## Testing

```bash
python3 -m unittest discover -s tests
```

## Compliance, naming, and trademark notice

- This repository uses third-party product names only to describe compatibility.
- Do not use OpenAI or Anthropic logos in this repository unless you have permission and comply with their current brand rules.
- If you publish a public fork, a neutral repository name such as `tmux-agent-push` or `tmux-agent-nudge` is lower-risk than building your own branding around third-party marks.
- You are responsible for ensuring that your use of any third-party client or service complies with that provider's terms and policies.
- In particular, if you automate a hosted client rather than using an official API, review the terms that apply to your exact plan and access path before public release or production use.

Relevant official references:

- OpenAI Brand Guidelines: <https://openai.com/brand/>
- OpenAI Terms of Use: <https://openai.com/policies/terms-of-use/>
- Anthropic Claude Code legal and compliance: <https://code.claude.com/docs/en/legal-and-compliance>
- Anthropic Consumer Terms: <https://www.anthropic.com/legal/consumer-terms>

## License

This repository is licensed under Apache-2.0. See [LICENSE](./LICENSE).

Third-party dependency notices are in [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md).
