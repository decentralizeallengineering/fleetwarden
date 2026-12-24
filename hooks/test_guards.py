"""Tests for kill_guard, and for the cases that joined rm_guard, wait_guard and worker_cap: each runs on the hook that
stays and on the forwarder with the old name. Run: python3 -m unittest -q test_guards"""
import json, os, subprocess, sys, tempfile, unittest

D = os.path.dirname(os.path.abspath(__file__))


def run(hook, payload, **env):
    e = dict(os.environ, HOOK_FIRES_LOG=os.path.join(tempfile.gettempdir(), "fw-test-fires.log"), **env)
    return subprocess.run([sys.executable, os.path.join(D, hook)], input=json.dumps(payload),
                          capture_output=True, text=True, env=e, timeout=10)


def bash(cmd, **kw):
    return dict({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/tmp"}, **kw)


def denied(r):
    return r.returncode == 2 or '"deny"' in r.stdout


class RmCatastrophe(unittest.TestCase):
    def test_blocks(self):
        for c in ["rm -rf /", "rm -rf ~", "rm -rf ~/*", "rm -rf $DIR", "sudo rm -rf /etc/x", "rm -r /usr/local/lib",
                  "su -c 'rm -rf /etc/x'", "rm -rf /home", "rm -rf /srv/a/b"]:
            for h in ("rm_guard.py", "rm_catastrophe_guard.py"):
                self.assertTrue(denied(run(h, bash(c))), (h, c))

    def test_allows(self):
        for c in ["rm -rf /tmp/build", "rm -f /tmp/a.txt", 'rm -rf "${D:?}/x"', "ls -la", "echo rm -rf /"]:
            for h in ("rm_guard.py", "rm_catastrophe_guard.py"):
                self.assertFalse(denied(run(h, bash(c))), (h, c))


    def test_allowed_roots(self):
        self.assertFalse(denied(run("rm_guard.py", bash("rm -rf /srv/a/b"), RM_GUARD_ALLOWED="/srv")))


class Hang(unittest.TestCase):
    def test_blocks(self):
        for c in ["sleep 1000", "tail -f /var/log/syslog", "watch ls", "vim x", "top", "make & wait", "less a.txt", "sleep 4m 2m"]:
            for h in ("wait_guard.py", "hang_guard.py"):
                self.assertTrue(denied(run(h, bash(c))), (h, c))

    def test_allows(self):
        for c in ["sleep 5", "timeout 20 tail -f x", "tail -n 20 x", "echo 'sleep 1000'", "top -b -n 1"]:
            for h in ("wait_guard.py", "hang_guard.py"):
                self.assertFalse(denied(run(h, bash(c))), (h, c))


class Kill(unittest.TestCase):
    def test_pid1(self):
        self.assertEqual(run("kill_guard.py", bash("kill -9 1")).returncode, 2)

    def test_allows_unknown_pid(self):
        self.assertEqual(run("kill_guard.py", bash("kill 999999")).returncode, 0)


class HaikuCap(unittest.TestCase):
    def test_denies_over_cap(self):
        with tempfile.TemporaryDirectory() as d:
            sub = os.path.join(d, "s", "subagents"); os.makedirs(sub)
            tp = os.path.join(sub, "agent-abc.jsonl")
            open(tp, "w").write(json.dumps({"message": {"model": "claude-haiku-x", "usage": {"input_tokens": 90000, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}) + "\n")
            p = {"hook_event_name": "PreToolUse", "agent_id": "abc", "agent_type": "none", "agent_transcript_path": tp, "transcript_path": d + "/s.jsonl"}
            for h in ("worker_cap.py", "haiku_cap.py"):
                r = run(h, p, WORKER_CAP_STATE=d)
                self.assertEqual(r.returncode, 0)
                self.assertTrue(denied(r), h)
                self.assertFalse(denied(run(h, p, WORKER_CAP_STATE=d, HAIKU_CAP="95000")), h)
            self.assertFalse(denied(run("worker_cap.py", p, WORKER_CAP_STATE=d, HAIKU_CAP="0")))

    def test_other_models_are_not_capped(self):
        with tempfile.TemporaryDirectory() as d:
            tp = os.path.join(d, "a.jsonl")
            open(tp, "w").write(json.dumps({"message": {"model": "claude-sonnet-x", "usage": {"input_tokens": 90000}}}) + "\n")
            p = {"hook_event_name": "PreToolUse", "agent_id": "abc", "agent_type": "none", "agent_transcript_path": tp}
            self.assertFalse(denied(run("worker_cap.py", p, WORKER_CAP_STATE=d)))

    def test_silent_for_main_session(self):
        for h in ("worker_cap.py", "haiku_cap.py"):
            self.assertEqual(run(h, {"tool_name": "Bash"}).stdout, "")


class Forwarders(unittest.TestCase):
    def test_the_old_names_say_what_replaced_them(self):
        for old, new in (("hang_guard", "wait_guard"), ("rm_catastrophe_guard", "rm_guard"),
                         ("protected_dir_guard", "protected_set_guard"), ("haiku_cap", "worker_cap")):
            self.assertIn("%s.py is replaced by %s.py" % (old, new), run(old + ".py", bash("ls")).stderr)


if __name__ == "__main__":
    unittest.main()
