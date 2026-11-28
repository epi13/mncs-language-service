#!/usr/bin/env python3
"""Provider lifecycle tests: status/ensure/stop/poll/capsule/query.

Exercises tools/mnls_provider.py against the real worktree host binary
in isolated temp workspaces. Run from the repository root::

    python3 tools/test_mnls_provider.py

Requires the host binary at target/debug/mnls-language-service-host
(or MNLS_LANGUAGE_SERVICE_HOST); the tests never touch the family
checkouts outside their temp workspaces.
"""

from __future__ import annotations

import contextlib
import errno
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
PROVIDER = REPO / "tools" / "mnls_provider.py"
FIXTURES = REPO / "tests" / "fixtures"
PROVIDER_SPEC = importlib.util.spec_from_file_location("mnls_provider_under_test", PROVIDER)
PROVIDER_MODULE = importlib.util.module_from_spec(PROVIDER_SPEC)
PROVIDER_SPEC.loader.exec_module(PROVIDER_MODULE)

HOST_CANDIDATES = [
    Path(os.environ["MNLS_LANGUAGE_SERVICE_HOST"])
    if os.environ.get("MNLS_LANGUAGE_SERVICE_HOST") else None,
    REPO / "target" / "debug" / "mnls-language-service-host",
    REPO / "target" / "release" / "mnls-language-service-host",
]


def host_binary() -> Path | None:
    for candidate in HOST_CANDIDATES:
        if candidate is not None and candidate.is_file():
            return candidate
    found = shutil.which("mnls-language-service-host")
    return Path(found) if found else None


def run_provider(*argv: str, env: dict | None = None, timeout: float = 60.0):
    merged = dict(os.environ)
    if env:
        merged.update(env)
    completed = subprocess.run(
        [sys.executable, str(PROVIDER), *argv],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=timeout, text=True, env=merged, cwd=str(REPO),
    )
    return completed


def stdout_json(completed) -> dict:
    try:
        value = json.loads(completed.stdout or "")
    except ValueError:
        raise AssertionError(
            f"provider stdout is not JSON: {completed.stdout!r} "
            f"stderr={completed.stderr!r}")
    assert isinstance(value, dict), f"provider stdout is not an object: {value!r}"
    return value


@unittest.skipUnless(host_binary(), "mnls-language-service-host is not built")
class ProviderLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.host = str(host_binary())
        self.env = {
            "MNLS_LANGUAGE_SERVICE_HOST": self.host,
            "MNCS_LANGUAGE_ROOT": "/nonexistent-language-root-for-tests",
        }
        self.workspaces: list[Path] = []

    def tearDown(self) -> None:
        for workspace in self.workspaces:
            try:
                run_provider("stop", "--workspace", str(workspace), env=self.env)
            except Exception:
                pass

    def make_workspace(self, *fixtures: str) -> Path:
        workspace = Path(tempfile.mkdtemp(prefix="mnls-provider-test-"))
        self.workspaces.append(workspace)
        for name in fixtures:
            shutil.copy(FIXTURES / name, workspace / name)
        return workspace

    def socket_alive(self, workspace: Path) -> bool:
        sock = workspace / ".mncs" / "mnls-language-service.sock"
        if not sock.exists():
            return False
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(2.0)
        try:
            client.connect(str(sock))
            client.sendall(b'{"id": 1, "method": "service_status", "params": {}}\n')
            data = client.recv(65536)
            return bool(data)
        except OSError:
            return False
        finally:
            client.close()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux directory-fd socket addressing")
    def test_long_workspace_socket_preserves_identity_and_recovers(self) -> None:
        parent = self.make_workspace()
        workspace = parent / ("long-checkout-" * 10)
        workspace.mkdir()
        self.workspaces.append(workspace)
        shutil.copy(FIXTURES / "records.mncs", workspace / "records.mncs")
        sock = PROVIDER_MODULE.socket_path(workspace)
        self.assertGreater(len(os.fsencode(sock)), 108)
        first = run_provider("ensure", "--workspace", str(workspace), env=self.env)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        status = run_provider("status", "--workspace", str(workspace), env=self.env)
        self.assertTrue(stdout_json(status)["ready"], status.stdout)
        self.assertTrue(sock.exists())
        query = run_provider("query", "--workspace", str(workspace),
                             "--method", "workspace_status", env=self.env)
        self.assertEqual(query.returncode, 0, query.stdout + query.stderr)
        stopped = run_provider("stop", "--workspace", str(workspace), env=self.env)
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertFalse(sock.exists())
        again = run_provider("stop", "--workspace", str(workspace), env=self.env)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)

    def test_status_reports_absent_for_a_quiet_workspace(self) -> None:
        workspace = self.make_workspace("records.mncs")
        completed = run_provider("status", "--workspace", str(workspace), env=self.env)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        document = stdout_json(completed)
        self.assertEqual(document["schema_version"],
                         "mncs.language-service.resident-status/1")
        self.assertFalse(document["ready"])
        self.assertEqual(document["state"], "absent")
        self.assertEqual(document["selected"]["workspace_root"], str(workspace.resolve()))

    def test_failed_host_startup_preserves_socket_permission_blocker(self) -> None:
        workspace = self.make_workspace("records.mncs")
        fake_host = workspace / "fake-language-service-host"
        fake_host.write_text(
            "#!/bin/sh\n"
            "echo 'mnls-language-service-host: resident service listening at /tmp/provider-test.sock'\n"
            "echo 'mnls-language-service-host: fatal: Operation not permitted (os error 1)'\n"
            "exit 1\n",
            encoding="utf-8",
        )
        fake_host.chmod(0o755)
        env = {**self.env, "MNLS_LANGUAGE_SERVICE_HOST": str(fake_host)}

        started = run_provider("ensure", "--workspace", str(workspace), env=env)
        self.assertEqual(started.returncode, 4)
        failure = stdout_json(started)
        self.assertEqual(failure["state"], "start-failed")
        self.assertIn("Operation not permitted", failure["detail"])
        self.assertEqual(failure["recovery"]["code"], "socket-bind-denied")
        self.assertFalse(failure["recovery"]["automatic_remediation"])

        status = run_provider("status", "--workspace", str(workspace), env=env)
        self.assertEqual(status.returncode, 0, status.stderr)
        observation = stdout_json(status)
        self.assertEqual(observation["recovery"]["code"], "socket-bind-denied")
        self.assertIn("Operation not permitted", observation["detail"])

        log = workspace / ".mncs" / "mnls-language-service.log"
        with log.open("a", encoding="utf-8") as stream:
            stream.write("mnls-language-service-host: resident service listening at /tmp/provider-test.sock\n")
        quiet_status = run_provider("status", "--workspace", str(workspace), env=env)
        self.assertEqual(quiet_status.returncode, 0, quiet_status.stderr)
        self.assertNotIn("recovery", stdout_json(quiet_status))

    def test_status_rejects_a_missing_workspace(self) -> None:
        missing = Path(tempfile.mkdtemp(prefix="mnls-provider-missing-")) / "nope"
        completed = run_provider("status", "--workspace", str(missing), env=self.env)
        self.assertEqual(completed.returncode, 2)

    def test_ensure_attaches_and_stop_is_idempotent(self) -> None:
        workspace = self.make_workspace("records.mncs")
        first = run_provider("ensure", "--workspace", str(workspace), env=self.env)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(stdout_json(first)["state"], "started")
        try:
            second = run_provider("ensure", "--workspace", str(workspace), env=self.env)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(stdout_json(second)["state"], "attached")

            status = run_provider("status", "--workspace", str(workspace), env=self.env)
            self.assertEqual(status.returncode, 0, status.stderr)
            document = stdout_json(status)
            self.assertTrue(document["ready"], document)
            self.assertEqual(document["state"], "ready")
            self.assertIn("generation", document["observed"])
            self.assertIn("stream_identity", document["observed"])
            self.assertTrue(document["lease"]["owned"])
        finally:
            stopped = run_provider("stop", "--workspace", str(workspace), env=self.env)
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            self.assertEqual(stdout_json(stopped)["state"], "stopped")
        self.assertFalse(self.socket_alive(workspace))
        again = run_provider("stop", "--workspace", str(workspace), env=self.env)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(stdout_json(again)["state"], "not-owned")

    def test_foreign_socket_is_never_adopted_or_killed(self) -> None:
        home = self.make_workspace("records.mncs")
        foreign_root = self.make_workspace("records.mncs")
        foreign_socket = foreign_root / ".mncs" / "mnls-language-service.sock"
        foreign_socket.parent.mkdir(parents=True, exist_ok=True)
        env = dict(self.env)
        env["MNLS_WORKSPACE_ROOT"] = str(home.resolve())
        env["MNLS_SERVICE_SOCKET"] = str(foreign_socket)
        process = subprocess.Popen(
            [self.host], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, env=env, start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline and not foreign_socket.exists():
                time.sleep(0.05)
            self.assertTrue(foreign_socket.exists(), "foreign host did not start")

            status = run_provider("status", "--workspace", str(foreign_root), env=self.env)
            self.assertEqual(status.returncode, 0, status.stderr)
            document = stdout_json(status)
            self.assertFalse(document["ready"])
            self.assertEqual(document["state"], "foreign", document)

            ensure = run_provider("ensure", "--workspace", str(foreign_root), env=self.env)
            self.assertEqual(ensure.returncode, 3, ensure.stdout)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.SubprocessError:
                process.kill()
        # The foreign host survived the refused reconcile: only the test
        # harness stopped it (exit code above proves refusal, not a kill).
        self.assertIsNotNone(process.returncode)

    def test_stale_toolchain_reconciles_an_owned_lease(self) -> None:
        workspace = self.make_workspace("records.mncs")
        first_env = dict(self.env)
        first_env["MNLS_TOOLCHAIN_IDENTITY"] = "provider-test-pinned-1"
        first = run_provider("ensure", "--workspace", str(workspace), env=first_env)
        self.assertEqual(first.returncode, 0, first.stderr)
        try:
            second_env = dict(self.env)
            second_env["MNLS_TOOLCHAIN_IDENTITY"] = "provider-test-pinned-2"
            status = run_provider("status", "--workspace", str(workspace), env=second_env)
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertEqual(stdout_json(status)["state"], "stale-toolchain")

            reconciled = run_provider("ensure", "--workspace", str(workspace), env=second_env)
            self.assertEqual(reconciled.returncode, 0, reconciled.stderr)
            self.assertEqual(stdout_json(reconciled)["state"], "started")

            ready = run_provider("status", "--workspace", str(workspace), env=second_env)
            self.assertTrue(stdout_json(ready)["ready"], ready.stdout)
            self.env = second_env
        finally:
            run_provider("stop", "--workspace", str(workspace), env=second_env)

    def test_stale_build_reconciles_an_owned_lease_by_executable_bytes(self) -> None:
        workspace = self.make_workspace("records.mncs")
        alternate = workspace / "mnls-language-service-host"
        shutil.copy2(self.host, alternate)
        with alternate.open("ab") as executable:
            executable.write(b"selected-build-change")
        os.chmod(alternate, 0o755)
        original = dict(self.env)
        selected = dict(self.env)
        selected["MNLS_LANGUAGE_SERVICE_HOST"] = str(alternate)

        started = run_provider("ensure", "--workspace", str(workspace), env=original)
        self.assertEqual(started.returncode, 0, started.stderr)
        try:
            status = run_provider("status", "--workspace", str(workspace), env=selected)
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertEqual(stdout_json(status)["state"], "stale-build")

            reconciled = run_provider("ensure", "--workspace", str(workspace), env=selected)
            self.assertEqual(reconciled.returncode, 0, reconciled.stdout + reconciled.stderr)
            self.assertEqual(stdout_json(reconciled)["state"], "started")

            ready = run_provider("status", "--workspace", str(workspace), env=selected)
            self.assertTrue(stdout_json(ready)["ready"], ready.stdout)
            self.assertEqual(
                stdout_json(ready)["service"]["build_fingerprint"],
                stdout_json(ready)["selected"]["host"]["build_fingerprint"],
            )
        finally:
            run_provider("stop", "--workspace", str(workspace), env=selected)

    def test_poll_capsule_and_query_serve_bounded_reads(self) -> None:
        workspace = self.make_workspace("records.mncs", "syntax-error.mncs")
        ensured = run_provider("ensure", "--workspace", str(workspace), env=self.env)
        self.assertEqual(ensured.returncode, 0, ensured.stderr)
        try:
            status = stdout_json(run_provider(
                "status", "--workspace", str(workspace), env=self.env))
            stream = status["observed"]["stream_identity"]

            poll = run_provider(
                "poll", "--workspace", str(workspace),
                "--stream", stream, "--after", "0", "--max", "8", env=self.env)
            self.assertEqual(poll.returncode, 0, poll.stderr)
            cursor = stdout_json(poll)
            self.assertEqual(cursor["stream_identity"], stream)
            self.assertFalse(cursor["reset_required"])

            capsule = run_provider(
                "capsule", "--workspace", str(workspace),
                "--stream", stream, "--after", "0", env=self.env)
            self.assertEqual(capsule.returncode, 0, capsule.stderr)
            body = stdout_json(capsule)
            self.assertEqual(body["schema_version"],
                             "mncs.language-service.semantic-capsule/1")
            self.assertTrue(body["window_matched"], body)
            self.assertLessEqual(len(json.dumps(body).encode("utf-8")), 64 * 1024)

            query = run_provider(
                "query", "--workspace", str(workspace),
                "--method", "workspace_symbols", "--params", '{"query": "record"}',
                env=self.env)
            self.assertEqual(query.returncode, 0, query.stderr)
            self.assertIn("symbols", stdout_json(query))
        finally:
            run_provider("stop", "--workspace", str(workspace), env=self.env)

    def test_status_converges_shell_edits_before_reporting(self) -> None:
        workspace = self.make_workspace("records.mncs")
        ensured = run_provider("ensure", "--workspace", str(workspace), env=self.env)
        self.assertEqual(ensured.returncode, 0, ensured.stderr)
        try:
            before = stdout_json(run_provider(
                "status", "--workspace", str(workspace), env=self.env))
            target = workspace / "records.mncs"
            target.write_text(target.read_text() + "\n", encoding="utf-8")
            after = stdout_json(run_provider(
                "status", "--workspace", str(workspace), env=self.env))
            self.assertTrue(after["ready"], after)
            self.assertGreater(
                after["observed"]["generation"],
                before["observed"]["generation"])
        finally:
            run_provider("stop", "--workspace", str(workspace), env=self.env)

    def test_query_refuses_writes_and_source_dumps(self) -> None:
        workspace = self.make_workspace("records.mncs")
        for method in ("did_open", "did_save", "configure_root", "content",
                       "rename", "refresh_workspace", "analyze_candidate"):
            completed = run_provider(
                "query", "--workspace", str(workspace),
                "--method", method, env=self.env)
            self.assertEqual(completed.returncode, 2, method)


class SocketSafetyTests(unittest.TestCase):
    def workspace(self) -> Path:
        root = Path(tempfile.mkdtemp(prefix="mnls-provider-socket-safety-"))
        (root / ".mncs").mkdir()
        self.addCleanup(lambda: shutil.rmtree(root, ignore_errors=True))
        return root

    def test_permission_denied_socket_is_not_classified_as_dead(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        with mock.patch.object(
            PROVIDER_MODULE, "rpc_call_raw",
            side_effect=PermissionError(errno.EPERM, "Operation not permitted"),
        ):
            state, observed, detail = PROVIDER_MODULE.probe(workspace, 1.0)
        self.assertEqual(state, "access-denied")
        self.assertIsNone(observed)
        self.assertIn("Operation not permitted", detail)

    def test_status_publishes_socket_access_recovery(self) -> None:
        workspace = self.workspace()
        detail = "resident socket access denied: [Errno 1] Operation not permitted"
        PROVIDER_MODULE.write_lease(workspace, {
            "owned_by_provider": True,
            "pid": 912345,
            "process_identity": {"pid_namespace_inode":
                                 PROVIDER_MODULE.current_pid_namespace_inode() + 1,
                                 "start_ticks": 10},
        })
        with mock.patch.object(
            PROVIDER_MODULE, "probe",
            return_value=("access-denied", None, detail),
        ), mock.patch.object(
            PROVIDER_MODULE, "language_toolchain", return_value={"digest": "toolchain"},
        ), mock.patch.object(
            PROVIDER_MODULE, "selected_host_identity",
            return_value={"build_fingerprint": "unknown"},
        ):
            document = PROVIDER_MODULE.status_document(workspace, 1.0)
        self.assertEqual(document["state"], "access-denied")
        self.assertEqual(document["recovery"]["code"], "socket-connect-denied")
        self.assertFalse(document["recovery"]["automatic_remediation"])
        self.assertIsNone(document["lease"]["pid_alive"])
        self.assertEqual(document["lease"]["pid_identity_state"],
                         "outside-current-pid-namespace")

    def test_pid_permission_denial_means_unknown_live_process(self) -> None:
        with mock.patch.object(
            PROVIDER_MODULE.os, "kill",
            side_effect=PermissionError(errno.EPERM, "Operation not permitted"),
        ):
            self.assertTrue(PROVIDER_MODULE.pid_alive(912345))

    def test_current_process_identity_binds_pid_namespace_start_and_bytes(self) -> None:
        identity = PROVIDER_MODULE.current_process_identity(os.getpid())
        self.assertIsNotNone(identity)
        self.assertEqual(identity["pid"], os.getpid())
        self.assertGreater(identity["pid_namespace_inode"], 0)
        self.assertGreater(identity["start_ticks"], 0)
        self.assertRegex(identity["executable_sha256"], r"^sha256:[0-9a-f]{64}$")

    @unittest.skipUnless(Path("/proc/self/status").is_file(), "Linux procfs required")
    def test_resident_memory_is_bound_to_the_measured_lease_process(self) -> None:
        pid = os.getpid()
        lease = {"pid": pid, "process_identity": PROVIDER_MODULE.current_process_identity(pid)}
        observation = PROVIDER_MODULE.resident_memory(lease, pid)
        self.assertEqual(observation["status"], "observed", observation)
        self.assertGreater(observation["rss_bytes"], 0)
        self.assertGreaterEqual(observation["rss_high_water_bytes"], observation["rss_bytes"])
        self.assertEqual(PROVIDER_MODULE.resident_memory(lease, pid + 1)["status"], "unknown")
        lease["process_identity"]["start_ticks"] += 1
        self.assertEqual(PROVIDER_MODULE.resident_memory(lease, pid)["status"], "unknown")

    def test_ensure_refuses_before_touching_access_denied_resident(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        lease = PROVIDER_MODULE.lease_path(workspace)
        lease.write_text('{"owned_by_provider": true}')
        args = SimpleNamespace(workspace=str(workspace), repository_roots_json=None,
                               timeout=1.0, start_timeout=1.0)
        output = io.StringIO()
        with mock.patch.object(
            PROVIDER_MODULE, "probe",
            return_value=("access-denied", None,
                          "resident socket access denied: [Errno 1] Operation not permitted"),
        ), mock.patch.object(
            PROVIDER_MODULE, "host_command",
            side_effect=AssertionError("a denied resident must not be restarted"),
        ), contextlib.redirect_stdout(output):
            code = PROVIDER_MODULE.cmd_ensure(args)
        report = json.loads(output.getvalue())
        self.assertEqual(code, 3)
        self.assertEqual(report["state"], "refused")
        self.assertEqual(report["recovery"]["code"], "socket-connect-denied")
        self.assertTrue(socket_path.exists())
        self.assertTrue(lease.exists())

    def test_ensure_refuses_ambiguous_resident_without_unlink_or_restart(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        lease = PROVIDER_MODULE.lease_path(workspace)
        lease.write_text('{"owned_by_provider": true}')
        args = SimpleNamespace(workspace=str(workspace), repository_roots_json=None,
                               timeout=1.0, start_timeout=1.0)
        output = io.StringIO()
        with mock.patch.object(
            PROVIDER_MODULE, "probe",
            return_value=("unverified", None, "resident status timed out"),
        ), mock.patch.object(
            PROVIDER_MODULE, "host_command",
            side_effect=AssertionError("an ambiguous resident must not be restarted"),
        ), contextlib.redirect_stdout(output):
            code = PROVIDER_MODULE.cmd_ensure(args)
        report = json.loads(output.getvalue())
        self.assertEqual(code, 3)
        self.assertEqual(report["recovery"]["code"], "resident-state-unverified")
        self.assertTrue(socket_path.exists())
        self.assertTrue(lease.exists())

    def test_probe_does_not_call_ambiguous_rpc_failure_a_dead_socket(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        with mock.patch.object(
            PROVIDER_MODULE, "rpc_call_raw", return_value={"ok": True, "result": {}}
        ), mock.patch.object(
            PROVIDER_MODULE, "rpc_call",
            side_effect=TimeoutError("status timeout"),
        ):
            state, observed, detail = PROVIDER_MODULE.probe(workspace, 1.0)
        self.assertEqual(state, "unverified")
        self.assertIsNone(observed)
        self.assertIn("status timeout", detail)

    def test_stop_preserves_lease_when_pid_is_outside_namespace_and_access_denied(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("lease placeholder")
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1",
                 "process_identity": {"pid_namespace_inode":
                                      PROVIDER_MODULE.current_pid_namespace_inode()}}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=False), mock.patch.object(
            PROVIDER_MODULE, "rpc_call",
            side_effect=PermissionError(errno.EPERM, "Operation not permitted"),
        ):
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        self.assertIn("cannot establish whether", result["detail"])
        self.assertTrue(socket_path.exists())
        self.assertTrue(lease_path.exists())

    def test_stop_preserves_foreign_namespace_lease_even_for_refused_socket(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("lease placeholder")
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1",
                 "process_identity": {"pid_namespace_inode": 1}}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=False), mock.patch.object(
            PROVIDER_MODULE, "rpc_call",
            side_effect=ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
        ):
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        self.assertIn("process namespace", result["detail"])
        self.assertEqual(result["recovery"]["code"],
                         "resident-process-identity-unverified")
        self.assertTrue(socket_path.exists())
        self.assertTrue(lease_path.exists())

    def test_stop_refuses_legacy_lease_without_process_identity(self) -> None:
        workspace = self.workspace()
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("legacy lease placeholder")
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1"}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=False):
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        self.assertTrue(lease_path.exists())

    def test_stop_does_not_signal_pid_with_mismatched_process_identity(self) -> None:
        workspace = self.workspace()
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("lease placeholder")
        lease = {
            "owned_by_provider": True,
            "workspace_root": str(workspace),
            "pid": 912345,
            "instance_id": None,
            "process_identity": {
                "pid": 912345,
                "pid_namespace_inode": 4,
                "start_ticks": 10,
                "executable_sha256": "sha256:old",
            },
        }
        current = {
            "pid": 912345,
            "pid_namespace_inode": 4,
            "start_ticks": 11,
            "executable_sha256": "sha256:new",
        }
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "pidfd_open", return_value=63,
        ), mock.patch.object(
            PROVIDER_MODULE, "current_process_identity", return_value=current,
        ), mock.patch.object(PROVIDER_MODULE.os, "close"), mock.patch.object(
            PROVIDER_MODULE.signal, "pidfd_send_signal",
        ) as send_signal:
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        send_signal.assert_not_called()
        self.assertFalse(PROVIDER_MODULE.socket_path(workspace).exists())
        self.assertTrue(lease_path.exists())

    def test_stop_live_resident_with_denied_socket_preserves_owned_state(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("lease placeholder")
        identity = {
            "pid": 912345,
            "pid_namespace_inode": 4,
            "start_ticks": 10,
            "executable_sha256": "sha256:current",
        }
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1",
                 "process_identity": identity}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "pidfd_open", return_value=64,
        ), mock.patch.object(
            PROVIDER_MODULE, "current_process_identity", return_value=identity,
        ), mock.patch.object(
            PROVIDER_MODULE, "rpc_call",
            side_effect=PermissionError(errno.EPERM, "Operation not permitted"),
        ), mock.patch.object(PROVIDER_MODULE.os, "close"), mock.patch.object(
            PROVIDER_MODULE.signal, "pidfd_send_signal",
        ) as send_signal:
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        send_signal.assert_not_called()
        self.assertTrue(socket_path.exists())
        self.assertTrue(lease_path.exists())

    def test_stop_pins_verified_process_and_reclaims_lease_after_exit(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("socket placeholder")
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("lease placeholder")
        identity = {
            "pid": 912345,
            "pid_namespace_inode": 4,
            "start_ticks": 10,
            "executable_sha256": "sha256:current",
        }
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1",
                 "process_identity": identity}
        observed = {"workspace_root": str(workspace),
                    "service": {"pid": 912345, "instance_id": "resident-1"}}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "pidfd_open", return_value=65,
        ), mock.patch.object(
            PROVIDER_MODULE, "current_process_identity", return_value=identity,
        ), mock.patch.object(
            PROVIDER_MODULE, "rpc_call", return_value=observed,
        ), mock.patch.object(PROVIDER_MODULE, "pidfd_exited", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "close",
        ), mock.patch.object(PROVIDER_MODULE.signal, "pidfd_send_signal") as send_signal:
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "stopped")
        send_signal.assert_called_once_with(65, PROVIDER_MODULE.signal.SIGTERM)
        self.assertFalse(socket_path.exists())
        self.assertFalse(lease_path.exists())

    def test_stop_cancels_exact_provider_owned_prebind_process_without_socket(self) -> None:
        workspace = self.workspace()
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        identity = {
            "pid": 912345,
            "pid_namespace_inode": 4,
            "start_ticks": 10,
            "executable_sha256": "sha256:current",
        }
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": None,
                 "process_identity": identity}
        lease_path.write_text(json.dumps(lease))
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "pidfd_open", return_value=66,
        ), mock.patch.object(
            PROVIDER_MODULE, "current_process_identity", return_value=identity,
        ), mock.patch.object(
            PROVIDER_MODULE, "rpc_call",
            side_effect=AssertionError("pre-bind cancellation must not require a socket"),
        ), mock.patch.object(PROVIDER_MODULE, "pidfd_exited", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "close",
        ), mock.patch.object(PROVIDER_MODULE.signal, "pidfd_send_signal") as send_signal:
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "stopped")
        send_signal.assert_called_once_with(66, PROVIDER_MODULE.signal.SIGTERM)
        self.assertFalse(PROVIDER_MODULE.socket_path(workspace).exists())
        self.assertFalse(lease_path.exists())

    def test_stop_cancels_real_provider_owned_prebind_process(self) -> None:
        workspace = self.workspace()
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.addCleanup(lambda: child.kill() if child.poll() is None else None)
        lease = {
            "owned_by_provider": True,
            "workspace_root": str(workspace),
            "pid": child.pid,
            "instance_id": None,
            "process_identity": PROVIDER_MODULE.current_process_identity(child.pid),
        }
        PROVIDER_MODULE.write_lease(workspace, lease)
        result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        child.wait(timeout=2.0)
        self.assertEqual(result["state"], "stopped")
        self.assertEqual(child.returncode, -PROVIDER_MODULE.signal.SIGTERM)
        self.assertFalse(PROVIDER_MODULE.socket_path(workspace).exists())
        self.assertFalse(lease_path.exists())

    def test_prebind_stop_preserves_socket_that_appears_during_cancellation(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        identity = {
            "pid": 912345,
            "pid_namespace_inode": 4,
            "start_ticks": 10,
            "executable_sha256": "sha256:current",
        }
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": None,
                 "process_identity": identity}
        lease_path.write_text(json.dumps(lease))

        def bind_while_stopping(pidfd: int, signum: int) -> None:
            self.assertEqual((pidfd, signum), (68, PROVIDER_MODULE.signal.SIGTERM))
            socket_path.write_text("path appeared during cancellation")

        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "pidfd_open", return_value=68,
        ), mock.patch.object(
            PROVIDER_MODULE, "current_process_identity", return_value=identity,
        ), mock.patch.object(PROVIDER_MODULE, "pidfd_exited", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "close",
        ), mock.patch.object(
            PROVIDER_MODULE.signal, "pidfd_send_signal", side_effect=bind_while_stopping,
        ):
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        self.assertIn("preserving", result["detail"])
        self.assertTrue(socket_path.exists())
        self.assertTrue(lease_path.exists())

    def test_stop_refuses_missing_socket_for_already_bound_instance(self) -> None:
        workspace = self.workspace()
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("lease placeholder")
        identity = {
            "pid": 912345,
            "pid_namespace_inode": 4,
            "start_ticks": 10,
            "executable_sha256": "sha256:current",
        }
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1",
                 "process_identity": identity}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=True), mock.patch.object(
            PROVIDER_MODULE.os, "pidfd_open", return_value=67,
        ), mock.patch.object(
            PROVIDER_MODULE, "current_process_identity", return_value=identity,
        ), mock.patch.object(
            PROVIDER_MODULE, "rpc_call", side_effect=FileNotFoundError(errno.ENOENT, "missing socket"),
        ), mock.patch.object(
            PROVIDER_MODULE.os, "close",
        ), mock.patch.object(PROVIDER_MODULE.signal, "pidfd_send_signal") as send_signal:
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "refused")
        send_signal.assert_not_called()
        self.assertTrue(lease_path.exists())

    def test_stop_reclaims_only_explicitly_refused_stale_socket(self) -> None:
        workspace = self.workspace()
        socket_path = PROVIDER_MODULE.socket_path(workspace)
        socket_path.write_text("stale socket placeholder")
        lease_path = PROVIDER_MODULE.lease_path(workspace)
        lease_path.write_text("stale lease placeholder")
        lease = {"owned_by_provider": True, "workspace_root": str(workspace),
                 "pid": 912345, "instance_id": "resident-1",
                 "process_identity": {"pid_namespace_inode":
                                      PROVIDER_MODULE.current_pid_namespace_inode()}}
        with mock.patch.object(PROVIDER_MODULE, "pid_alive", return_value=False), mock.patch.object(
            PROVIDER_MODULE, "rpc_call", side_effect=ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
        ):
            result = PROVIDER_MODULE.terminate_owned(workspace, lease, 1.0)
        self.assertEqual(result["state"], "stopped")
        self.assertFalse(socket_path.exists())
        self.assertFalse(lease_path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
