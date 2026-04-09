#!/usr/bin/env python3
"""Unit tests for push_codex.py."""

import os
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import push_codex


class TestResolvePrompt(unittest.TestCase):
    def test_prompt_argument_wins(self):
        args = Namespace(prompt="hello\n", prompt_file=None, preset="codex-cn")
        self.assertEqual(push_codex.resolve_prompt(args), "hello")

    def test_reads_prompt_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            prompt_path = Path(tmpdir) / "prompt.txt"
            prompt_path.write_text("from file\n", encoding="utf-8")
            args = Namespace(prompt=None, prompt_file=str(prompt_path), preset="codex-cn")
            self.assertEqual(push_codex.resolve_prompt(args), "from file")

    def test_uses_preset_by_default(self):
        args = Namespace(prompt=None, prompt_file=None, preset="generic-en")
        self.assertEqual(
            push_codex.resolve_prompt(args),
            push_codex.PRESETS["generic-en"],
        )

    def test_empty_prompt_raises(self):
        args = Namespace(prompt=" \n", prompt_file=None, preset="codex-cn")
        with self.assertRaises(push_codex.PushCodexError):
            push_codex.resolve_prompt(args)


class TestSnapshotLogic(unittest.TestCase):
    def test_snapshot_change_sets_last_change_time(self):
        state = push_codex.LoopState()
        push_codex.update_snapshot(state, "a", 10.0)
        self.assertEqual(state.last_snapshot, "a")
        self.assertEqual(state.last_change_at, 10.0)

    def test_stable_enough_false_until_threshold(self):
        state = push_codex.LoopState(last_snapshot="x", last_change_at=5.0)
        self.assertFalse(push_codex.stable_enough(state, 10.0, 12.0))
        self.assertTrue(push_codex.stable_enough(state, 10.0, 15.0))

    def test_stability_disabled(self):
        state = push_codex.LoopState()
        self.assertTrue(push_codex.stable_enough(state, 0, 0))


class TestInputHelpers(unittest.TestCase):
    def test_parse_key_sequence(self):
        self.assertEqual(push_codex.parse_key_sequence("Escape, Enter"), ["Escape", "Enter"])

    def test_parse_key_sequence_rejects_empty(self):
        with self.assertRaises(push_codex.PushCodexError):
            push_codex.parse_key_sequence(" , ")

    def test_resolve_input_mode_auto(self):
        self.assertEqual(push_codex.resolve_input_mode("single line", "auto"), "type")
        self.assertEqual(push_codex.resolve_input_mode("line1\nline2", "auto"), "paste")

    def test_resolve_input_mode_prefers_client_for_codex_screen(self):
        self.assertEqual(
            push_codex.resolve_input_mode(
                "single line",
                "auto",
                snapshot="OpenAI Codex (v0.118.0)",
                command="node",
            ),
            "client",
        )

    def test_resolve_client_bytes(self):
        self.assertEqual(push_codex.resolve_client_bytes(["Escape", "Enter"]), b"\x1b\r")

    def test_resolve_client_bytes_rejects_unknown_key(self):
        with self.assertRaises(push_codex.PushCodexError):
            push_codex.resolve_client_bytes(["F13"])


class TestTmuxIntegrationHelpers(unittest.TestCase):
    @patch("push_codex.run_tmux")
    def test_require_tmux_target_success(self, mock_run_tmux):
        mock_run_tmux.return_value = MagicMock(returncode=0, stdout="%3\n", stderr="")
        push_codex.require_tmux_target("work:0.1")

    @patch("push_codex.run_tmux")
    def test_require_tmux_target_failure(self, mock_run_tmux):
        mock_run_tmux.return_value = MagicMock(returncode=1, stdout="", stderr="can't find pane")
        with self.assertRaises(push_codex.PushCodexError):
            push_codex.require_tmux_target("missing")

    @patch("push_codex.run_tmux")
    def test_send_prompt_types_single_line(self, mock_run_tmux):
        mock_run_tmux.side_effect = [
            MagicMock(returncode=0, stdout="", stderr=""),
            MagicMock(returncode=0, stdout="", stderr=""),
        ]
        push_codex.send_prompt("work:0.1", "continue", input_mode="auto", submit_keys=["Enter"])
        self.assertEqual(mock_run_tmux.call_count, 2)
        self.assertEqual(mock_run_tmux.call_args_list[0][0][0], ["send-keys", "-l", "-t", "work:0.1", "continue"])
        self.assertEqual(mock_run_tmux.call_args_list[1][0][0], ["send-keys", "-t", "work:0.1", "Enter"])

    @patch("push_codex.send_prompt_via_client")
    def test_send_prompt_uses_client_mode_for_codex_screen(self, mock_send_prompt_via_client):
        push_codex.send_prompt(
            "work:0.1",
            "continue",
            input_mode="auto",
            submit_keys=["Enter"],
            snapshot="OpenAI Codex (v0.118.0)",
            command="node",
            attach_wait=0.2,
            submit_delay=0.0,
            clear_before_send=False,
        )
        mock_send_prompt_via_client.assert_called_once_with(
            "work:0.1",
            "continue",
            submit_keys=["Enter"],
            attach_wait=0.2,
            submit_delay=0.0,
            clear_before_send=False,
        )

    @patch("push_codex.run_tmux")
    def test_send_prompt_uses_buffer_for_multiline(self, mock_run_tmux):
        mock_run_tmux.side_effect = [
            MagicMock(returncode=0, stdout="", stderr=""),
            MagicMock(returncode=0, stdout="", stderr=""),
            MagicMock(returncode=0, stdout="", stderr=""),
            MagicMock(returncode=0, stdout="", stderr=""),
        ]
        push_codex.send_prompt("work:0.1", "line1\nline2", input_mode="auto", submit_keys=["Escape", "Enter"])
        self.assertEqual(mock_run_tmux.call_count, 4)
        self.assertEqual(mock_run_tmux.call_args_list[0][0][0][0], "load-buffer")
        self.assertEqual(mock_run_tmux.call_args_list[1][0][0][0], "paste-buffer")
        self.assertEqual(mock_run_tmux.call_args_list[2][0][0][0], "delete-buffer")
        self.assertEqual(mock_run_tmux.call_args_list[3][0][0], ["send-keys", "-t", "work:0.1", "Escape", "Enter"])


class TestMaybeSendPrompt(unittest.TestCase):
    @patch("push_codex.log")
    @patch("push_codex.current_command")
    @patch("push_codex.capture_pane")
    @patch("push_codex.send_prompt")
    def test_sends_when_conditions_match(self, mock_send_prompt, mock_capture, mock_command, mock_log):
        mock_capture.return_value = "steady"
        mock_command.return_value = "codex"
        state = push_codex.LoopState(last_snapshot="steady", last_change_at=0.0)
        with patch("push_codex.time.monotonic", return_value=100.0):
            sent = push_codex.maybe_send_prompt(
                target="work:0.1",
                prompt="go",
                state=state,
                tail_lines=50,
                stable_for=10.0,
                expect_command="codex|claude",
                input_mode="auto",
                submit_keys=["Enter"],
                attach_wait=0.2,
                submit_delay=0.0,
                clear_before_send=False,
                dry_run=False,
                log_file=None,
            )
        self.assertTrue(sent)
        self.assertEqual(state.sent_count, 1)
        mock_send_prompt.assert_called_once_with(
            "work:0.1",
            "go",
            input_mode="auto",
            submit_keys=["Enter"],
            snapshot="steady",
            command="codex",
            attach_wait=0.2,
            submit_delay=0.0,
            clear_before_send=False,
        )

    @patch("push_codex.log")
    @patch("push_codex.current_command")
    @patch("push_codex.capture_pane")
    @patch("push_codex.send_prompt")
    def test_skips_when_command_mismatches(self, mock_send_prompt, mock_capture, mock_command, mock_log):
        mock_capture.return_value = "steady"
        mock_command.return_value = "bash"
        state = push_codex.LoopState(last_snapshot="steady", last_change_at=0.0)
        with patch("push_codex.time.monotonic", return_value=100.0):
            sent = push_codex.maybe_send_prompt(
                target="work:0.1",
                prompt="go",
                state=state,
                tail_lines=50,
                stable_for=10.0,
                expect_command="codex|claude",
                input_mode="auto",
                submit_keys=["Enter"],
                attach_wait=0.2,
                submit_delay=0.0,
                clear_before_send=False,
                dry_run=False,
                log_file=None,
            )
        self.assertFalse(sent)
        self.assertEqual(state.sent_count, 0)
        mock_send_prompt.assert_not_called()

    @patch("push_codex.log")
    @patch("push_codex.capture_pane")
    @patch("push_codex.send_prompt")
    def test_skips_when_not_stable_yet(self, mock_send_prompt, mock_capture, mock_log):
        mock_capture.return_value = "changed"
        state = push_codex.LoopState(last_snapshot="old", last_change_at=90.0)
        with patch("push_codex.time.monotonic", return_value=100.0):
            sent = push_codex.maybe_send_prompt(
                target="work:0.1",
                prompt="go",
                state=state,
                tail_lines=50,
                stable_for=30.0,
                expect_command=None,
                input_mode="auto",
                submit_keys=["Enter"],
                attach_wait=0.2,
                submit_delay=0.0,
                clear_before_send=False,
                dry_run=False,
                log_file=None,
            )
        self.assertFalse(sent)
        self.assertEqual(state.last_snapshot, "changed")
        self.assertEqual(state.last_change_at, 100.0)
        mock_send_prompt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
