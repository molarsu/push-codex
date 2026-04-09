#!/usr/bin/env python3
"""Periodically send a prompt into a tmux pane to nudge Codex or Claude Code.

Examples:
    ./push_codex.py --target work:0.1 --preset codex-cn --interval 900
    ./push_codex.py --target work:0.1 --prompt "继续当前任务并直接执行下一步。" --interval 600
    ./push_codex.py --target work:0.1 --prompt-file prompt.txt --interval 300 --stable-for 120
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pexpect


PRESETS = {
    "codex-cn": (
        "继续当前任务并直接推进下一步。不要停在纯分析上；先读代码、跑命令、自查并尝试替代方案。"
        "如果没有阻塞，就继续干活。"
    ),
    "claude-cn": (
        "继续当前任务，不要因为我没盯着就停下。先拆任务、自己排查并执行；"
        "只有在确实卡住时再简洁说明阻塞点。"
    ),
    "generic-cn": (
        "继续推进当前工作。先自己判断下一步并执行，不要停在等待状态。"
    ),
    "generic-en": (
        "Continue the current task. Pick the next concrete step and execute it instead of waiting idle."
    ),
}


class PushCodexError(RuntimeError):
    """Raised when tmux interaction fails."""


@dataclass
class LoopState:
    last_snapshot: Optional[str] = None
    last_change_at: Optional[float] = None
    sent_count: int = 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Periodically send a prompt to a tmux pane.",
    )
    parser.add_argument(
        "--target",
        required=True,
        help="tmux target pane, for example work:0.1 or %%3",
    )
    prompt_group = parser.add_mutually_exclusive_group()
    prompt_group.add_argument("--prompt", help="literal prompt text to send")
    prompt_group.add_argument("--prompt-file", help="read prompt text from a file")
    prompt_group.add_argument(
        "--preset",
        choices=sorted(PRESETS),
        default="codex-cn",
        help="built-in prompt preset (default: %(default)s)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=900,
        help="seconds between checks/sends (default: %(default)s)",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=0,
        help="number of prompts to send before exit; 0 means forever",
    )
    parser.add_argument(
        "--initial-delay",
        type=float,
        default=None,
        help="seconds to wait before first check; default matches --interval",
    )
    parser.add_argument(
        "--stable-for",
        type=float,
        default=0,
        help=(
            "only send when pane content has stayed unchanged for this many seconds; "
            "0 disables stability gating"
        ),
    )
    parser.add_argument(
        "--tail-lines",
        type=int,
        default=80,
        help="how many pane lines to inspect for stability checks (default: %(default)s)",
    )
    parser.add_argument(
        "--expect-command",
        help="optional regex that must match tmux pane_current_command before sending",
    )
    parser.add_argument(
        "--input-mode",
        choices=("auto", "type", "paste", "client"),
        default="auto",
        help=(
            "how to inject the prompt into tmux: auto uses client mode for Codex/Claude-like "
            "TUI panes, otherwise types single-line prompts and pastes multi-line prompts; "
            "default: %(default)s"
        ),
    )
    parser.add_argument(
        "--attach-wait",
        type=float,
        default=0.2,
        help="seconds to wait after attaching a temporary tmux client (default: %(default)s)",
    )
    parser.add_argument(
        "--submit-delay",
        type=float,
        default=0.0,
        help="seconds to wait between typing the prompt and sending submit keys (default: %(default)s)",
    )
    parser.add_argument(
        "--clear-before-send",
        action="store_true",
        help="clear the current input box before typing the new prompt",
    )
    parser.add_argument(
        "--submit-keys",
        default="Enter",
        help=(
            "comma-separated keys sent after the prompt, for example 'Enter', 'Escape,Enter', "
            "or 'C-m' (default: %(default)s)"
        ),
    )
    parser.add_argument(
        "--no-enter",
        action="store_true",
        help="paste prompt without sending Enter afterwards",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print decisions without touching tmux",
    )
    parser.add_argument(
        "--log-file",
        help="append loop events to this file",
    )
    parser.add_argument(
        "--print-prompt",
        action="store_true",
        help="print the resolved prompt before the loop starts",
    )
    args = parser.parse_args()

    if args.interval <= 0:
        parser.error("--interval must be > 0")
    if args.count < 0:
        parser.error("--count must be >= 0")
    if args.stable_for < 0:
        parser.error("--stable-for must be >= 0")
    if args.tail_lines <= 0:
        parser.error("--tail-lines must be > 0")
    if args.initial_delay is not None and args.initial_delay < 0:
        parser.error("--initial-delay must be >= 0")
    if args.attach_wait < 0:
        parser.error("--attach-wait must be >= 0")
    if args.submit_delay < 0:
        parser.error("--submit-delay must be >= 0")
    return args


def resolve_prompt(args: argparse.Namespace) -> str:
    if args.prompt is not None:
        prompt = args.prompt
    elif args.prompt_file is not None:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    else:
        prompt = PRESETS[args.preset]

    prompt = prompt.rstrip("\n")
    if not prompt.strip():
        raise PushCodexError("resolved prompt is empty")
    return prompt


def timestamp() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def log(message: str, log_file: Optional[str] = None) -> None:
    line = f"[{timestamp()}] {message}"
    print(line, flush=True)
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        with Path(log_file).open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def run_tmux(args: list[str], *, input_text: Optional[str] = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["tmux", *args],
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise PushCodexError("tmux is not installed or not in PATH") from exc


def require_tmux_target(target: str) -> None:
    result = run_tmux(["display-message", "-p", "-t", target, "#{pane_id}"])
    if result.returncode != 0 or not result.stdout.strip():
        stderr = result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"tmux target not found: {target} ({stderr})")


def capture_pane(target: str, tail_lines: int) -> str:
    result = run_tmux(["capture-pane", "-p", "-t", target, "-S", f"-{tail_lines}"])
    if result.returncode != 0:
        stderr = result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to capture pane {target}: {stderr}")
    return result.stdout


def current_command(target: str) -> str:
    result = run_tmux(["display-message", "-p", "-t", target, "#{pane_current_command}"])
    if result.returncode != 0:
        stderr = result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to read pane_current_command for {target}: {stderr}")
    return result.stdout.strip()


def target_metadata(target: str) -> tuple[str, str, str]:
    result = run_tmux(
        ["display-message", "-p", "-t", target, "#{session_name}\t#{window_index}\t#{pane_index}"]
    )
    if result.returncode != 0:
        stderr = result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to read tmux target metadata for {target}: {stderr}")

    parts = result.stdout.rstrip("\n").split("\t")
    if len(parts) != 3 or not all(parts):
        raise PushCodexError(f"unexpected tmux target metadata for {target}: {result.stdout!r}")
    return parts[0], parts[1], parts[2]


def session_active_target(session_name: str) -> tuple[str, str]:
    result = run_tmux(
        ["display-message", "-p", "-t", f"{session_name}:", "#{window_index}\t#{pane_index}"]
    )
    if result.returncode != 0:
        stderr = result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to read active tmux target for session {session_name}: {stderr}")

    parts = result.stdout.rstrip("\n").split("\t")
    if len(parts) != 2 or not all(parts):
        raise PushCodexError(
            f"unexpected active tmux target metadata for session {session_name}: {result.stdout!r}"
        )
    return parts[0], parts[1]


def update_snapshot(state: LoopState, snapshot: str, now: float) -> None:
    if state.last_snapshot != snapshot:
        state.last_snapshot = snapshot
        state.last_change_at = now
    elif state.last_change_at is None:
        state.last_change_at = now


def stable_enough(state: LoopState, stable_for: float, now: float) -> bool:
    if stable_for <= 0:
        return True
    if state.last_change_at is None:
        return False
    return (now - state.last_change_at) >= stable_for


def parse_key_sequence(raw: str) -> list[str]:
    parts = [part.strip() for part in raw.split(",")]
    keys = [part for part in parts if part]
    if not keys:
        raise PushCodexError("submit key sequence is empty")
    return keys


def resolve_client_bytes(keys: list[str]) -> bytes:
    mapping = {
        "Enter": b"\r",
        "C-m": b"\r",
        "C-j": b"\n",
        "Escape": b"\x1b",
        "Tab": b"\t",
        "Backspace": b"\x7f",
        "C-u": b"\x15",
    }
    try:
        return b"".join(mapping[key] for key in keys)
    except KeyError as exc:
        raise PushCodexError(
            f"client mode does not support submit key '{exc.args[0]}'; supported keys: {sorted(mapping)}"
        ) from exc


def looks_like_agent_tui(snapshot: str) -> bool:
    return "OpenAI Codex" in snapshot or "Claude Code" in snapshot


def resolve_input_mode(prompt: str, requested_mode: str, snapshot: str = "", command: str = "") -> str:
    if requested_mode != "auto":
        return requested_mode
    if looks_like_agent_tui(snapshot):
        return "client"
    if command == "claude":
        return "client"
    return "paste" if "\n" in prompt else "type"


def send_prompt(
    target: str,
    prompt: str,
    input_mode: str,
    submit_keys: list[str],
    *,
    snapshot: str = "",
    command: str = "",
    attach_wait: float = 0.2,
    submit_delay: float = 0.0,
    clear_before_send: bool = False,
) -> None:
    resolved_mode = resolve_input_mode(prompt, input_mode, snapshot=snapshot, command=command)

    if resolved_mode == "type":
        if clear_before_send:
            clear_result = run_tmux(["send-keys", "-t", target, "C-u"])
            if clear_result.returncode != 0:
                stderr = clear_result.stderr.strip() or "unknown tmux error"
                raise PushCodexError(f"failed to clear prompt in {target}: {stderr}")
        type_result = run_tmux(["send-keys", "-l", "-t", target, prompt])
        if type_result.returncode != 0:
            stderr = type_result.stderr.strip() or "unknown tmux error"
            raise PushCodexError(f"failed to type prompt into {target}: {stderr}")
    elif resolved_mode == "paste":
        if clear_before_send:
            clear_result = run_tmux(["send-keys", "-t", target, "C-u"])
            if clear_result.returncode != 0:
                stderr = clear_result.stderr.strip() or "unknown tmux error"
                raise PushCodexError(f"failed to clear prompt in {target}: {stderr}")
        send_prompt_via_paste(target, prompt)
    elif resolved_mode == "client":
        send_prompt_via_client(
            target,
            prompt,
            submit_keys=submit_keys,
            attach_wait=attach_wait,
            submit_delay=submit_delay,
            clear_before_send=clear_before_send,
        )
        return
    else:
        raise PushCodexError(f"unsupported input mode: {resolved_mode}")

    if submit_keys:
        send_result = run_tmux(["send-keys", "-t", target, *submit_keys])
        if send_result.returncode != 0:
            stderr = send_result.stderr.strip() or "unknown tmux error"
            raise PushCodexError(
                f"failed to submit prompt in {target} with keys {submit_keys}: {stderr}"
            )


def send_prompt_via_paste(target: str, prompt: str) -> None:
    buffer_name = f"push-codex-{int(time.time() * 1000)}"
    load_result = run_tmux(["load-buffer", "-b", buffer_name, "-"], input_text=prompt)
    if load_result.returncode != 0:
        stderr = load_result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to load tmux buffer: {stderr}")

    try:
        paste_result = run_tmux(["paste-buffer", "-d", "-b", buffer_name, "-t", target])
        if paste_result.returncode != 0:
            stderr = paste_result.stderr.strip() or "unknown tmux error"
            raise PushCodexError(f"failed to paste prompt into {target}: {stderr}")
    finally:
        run_tmux(["delete-buffer", "-b", buffer_name])


def select_tmux_target(session_name: str, window_index: str, pane_index: str) -> None:
    window_target = f"{session_name}:{window_index}"
    pane_target = f"{window_target}.{pane_index}"

    window_result = run_tmux(["select-window", "-t", window_target])
    if window_result.returncode != 0:
        stderr = window_result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to select tmux window {window_target}: {stderr}")

    pane_result = run_tmux(["select-pane", "-t", pane_target])
    if pane_result.returncode != 0:
        stderr = pane_result.stderr.strip() or "unknown tmux error"
        raise PushCodexError(f"failed to select tmux pane {pane_target}: {stderr}")


def send_prompt_via_client(
    target: str,
    prompt: str,
    *,
    submit_keys: list[str],
    attach_wait: float,
    submit_delay: float,
    clear_before_send: bool,
) -> None:
    session_name, window_index, pane_index = target_metadata(target)
    restore_window, restore_pane = session_active_target(session_name)
    submit_text = resolve_client_bytes(submit_keys).decode("latin1")

    child = None
    try:
        select_tmux_target(session_name, window_index, pane_index)

        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        child = pexpect.spawn(
            "tmux",
            ["attach-session", "-t", session_name],
            env=env,
            encoding="utf-8",
            timeout=max(attach_wait, 3.0),
        )
        child.delaybeforesend = 0.05
        child.expect(["OpenAI Codex", "Claude Code", pexpect.TIMEOUT], timeout=max(attach_wait, 3.0))

        if clear_before_send:
            child.sendcontrol("u")
        child.send(prompt)
        if submit_delay > 0:
            time.sleep(submit_delay)
        if submit_text:
            child.send(submit_text)
        child.expect([pexpect.TIMEOUT], timeout=max(attach_wait, 2.0))
        child.sendcontrol("b")
        child.send("d")
        child.expect([pexpect.EOF, pexpect.TIMEOUT], timeout=1)
    except (OSError, pexpect.ExceptionPexpect) as exc:
        raise PushCodexError(f"failed to use temporary tmux client for {target}: {exc}") from exc
    finally:
        if child is not None and child.isalive():
            child.close(force=True)
        try:
            select_tmux_target(session_name, restore_window, restore_pane)
        except Exception:
            pass


def maybe_send_prompt(
    *,
    target: str,
    prompt: str,
    state: LoopState,
    tail_lines: int,
    stable_for: float,
    expect_command: Optional[str],
    input_mode: str,
    submit_keys: list[str],
    attach_wait: float,
    submit_delay: float,
    clear_before_send: bool,
    dry_run: bool,
    log_file: Optional[str],
) -> bool:
    now = time.monotonic()
    snapshot = capture_pane(target, tail_lines)
    update_snapshot(state, snapshot, now)

    if not stable_enough(state, stable_for, now):
        remaining = stable_for - (now - state.last_change_at)
        log(
            f"skip send to {target}: pane changed recently, need {max(remaining, 0):.1f}s more stability",
            log_file,
        )
        return False

    command = current_command(target)
    if expect_command and not re.search(expect_command, command):
        log(
            f"skip send to {target}: current command '{command}' does not match /{expect_command}/",
            log_file,
        )
        return False

    if dry_run:
        log(f"dry-run: would send prompt to {target} (command={command or 'unknown'})", log_file)
    else:
        resolved_mode = resolve_input_mode(prompt, input_mode, snapshot=snapshot, command=command)
        send_prompt(
            target,
            prompt,
            input_mode=input_mode,
            submit_keys=submit_keys,
            snapshot=snapshot,
            command=command,
            attach_wait=attach_wait,
            submit_delay=submit_delay,
            clear_before_send=clear_before_send,
        )
        log(
            (
                f"sent prompt to {target} (command={command or 'unknown'}, "
                f"input_mode={resolved_mode}, submit_keys={submit_keys or ['<none>']})"
            ),
            log_file,
        )

    state.sent_count += 1
    return True


def sleep_with_interrupt(seconds: float) -> None:
    if seconds <= 0:
        return
    time.sleep(seconds)


def main() -> int:
    args = parse_args()

    try:
        prompt = resolve_prompt(args)
        submit_keys = [] if args.no_enter else parse_key_sequence(args.submit_keys)
        if args.print_prompt:
            print(prompt, flush=True)

        require_tmux_target(args.target)
        state = LoopState()
        initial_delay = args.interval if args.initial_delay is None else args.initial_delay
        log(
            (
                f"watching {args.target}: interval={args.interval}s, initial_delay={initial_delay}s, "
                f"stable_for={args.stable_for}s, count={args.count or 'forever'}, "
                f"input_mode={resolve_input_mode(prompt, args.input_mode)}, "
                f"submit_keys={submit_keys or ['<none>']}"
            ),
            args.log_file,
        )

        sleep_with_interrupt(initial_delay)

        while True:
            maybe_send_prompt(
                target=args.target,
                prompt=prompt,
                state=state,
                tail_lines=args.tail_lines,
                stable_for=args.stable_for,
                expect_command=args.expect_command,
                input_mode=args.input_mode,
                submit_keys=submit_keys,
                attach_wait=args.attach_wait,
                submit_delay=args.submit_delay,
                clear_before_send=args.clear_before_send,
                dry_run=args.dry_run,
                log_file=args.log_file,
            )

            if args.count and state.sent_count >= args.count:
                log(f"reached requested send count ({args.count}), exiting", args.log_file)
                return 0

            sleep_with_interrupt(args.interval)
    except KeyboardInterrupt:
        log("received Ctrl-C, exiting", args.log_file)
        return 130
    except PushCodexError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
