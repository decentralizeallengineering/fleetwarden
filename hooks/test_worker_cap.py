"""Tests for worker_cap.py. Run: python3 -m unittest -v test_worker_cap (from this dir).
Each case runs the hook as a subprocess with WORKER_CAPS, WORKER_CAP_STATE and HOOK_FIRES_LOG in a temp dir
and a fake subagent transcript."""
import json
import os
import resource
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker_cap.py")
REG = {"t": {"base": 100000, "step": 50000, "max": 200000}, "old": 80000}


def asst(tokens, tool=None, inp=None):
    c = [{"type": "tool_use", "id": "x", "name": tool, "input": inp or {}}] if tool else [{"type": "text", "text": "hi"}]
    return json.dumps({"type": "assistant", "message": {"content": c, "usage": {
        "input_tokens": 1, "cache_read_input_tokens": tokens - 1, "cache_creation_input_tokens": 0}}})


def user(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}})


def cpu():
    """Processor seconds of the finished child processes: a busy machine does not count."""
    u = resource.getrusage(resource.RUSAGE_CHILDREN)
    return u.ru_utime + u.ru_stime


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        d = self.td.name
        self.reg, self.state, self.log, self.tr = (os.path.join(d, x) for x in ("reg.json", "state", "fires.log", "agent-a1.jsonl"))
        self.setreg(REG)
        self.aid = "a1"

    def tearDown(self):
        self.td.cleanup()

    def setreg(self, r):
        with open(self.reg, "w") as f:
            f.write(r if isinstance(r, str) else json.dumps(r))

    def transcript(self, *lines, prompt="do work"):
        self.first = user(prompt)
        with open(self.tr, "w") as f:
            f.write(self.first + "\n")
        self.append(*lines)

    def append(self, *lines):
        """Add lines; a Write/Edit/Bash tool call line also fires the hook for that call, as Claude Code does."""
        for l in lines:
            with open(self.tr, "a") as f:
                f.write(l + "\n")
            for b in (json.loads(l).get("message") or {}).get("content") or []:
                if b.get("type") == "tool_use" and b["name"] in ("Write", "Edit", "Bash"):
                    self.run_hook(b["name"], b["input"].get("command"))

    def pin(self, typ):
        """A worker's state exists from its first call; make it so, on a tiny copy of the transcript."""
        pt = os.path.join(self.td.name, "pin.jsonl")
        with open(pt, "w") as f:
            f.write(getattr(self, "first", user("x")) + "\n" + asst(1000) + "\n")
        self.run_hook(typ=typ, path=pt, nopin=True)

    def run_hook(self, tool="Read", cmd=None, typ=None, path=None, reg=None, raw_in=None, nopin=False):
        typ = typ or getattr(self, "typ", "t")
        if not nopin and self.aid and raw_in is None and not os.path.exists(os.path.join(self.state, self.aid + ".json")):
            self.pin(typ)
        p = {"hook_event_name": "PreToolUse", "agent_id": self.aid, "agent_type": typ, "tool_name": tool,
             "tool_input": {"command": cmd} if cmd else {}, "agent_transcript_path": path or self.tr}
        env = dict(os.environ, WORKER_CAPS=reg or self.reg, WORKER_CAP_STATE=self.state, HOOK_FIRES_LOG=self.log)
        t0 = cpu()
        r = subprocess.run([sys.executable, HOOK], input=raw_in if raw_in is not None else json.dumps(p),
                           capture_output=True, text=True, env=env, timeout=20)
        self.elapsed = cpu() - t0
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None
        return out

    def fires(self):
        try:
            with open(self.log) as f:
                return [l.split("\t")[2] for l in f.read().splitlines()]
        except OSError:
            return []

    def kinds(self):
        return [f.split(":")[0] for f in self.fires()]


class Marks(Base):
    def test_quiet_below_60(self):
        self.transcript(asst(50000))
        self.assertIsNone(self.run_hook())
        self.assertEqual(self.fires(), [])

    def test_mark_60_once(self):
        self.transcript(asst(61000))
        o = self.run_hook()
        self.assertIn("61K used, 39K left of 100K", o["additionalContext"])
        self.assertIn("checkpoint: put done steps and exact next steps in your result file now, then keep working", o["additionalContext"])
        self.assertNotIn("reply now", o["additionalContext"])
        self.append(asst(70000))
        self.assertIsNone(self.run_hook())
        self.assertEqual(self.kinds(), ["warn60"])

    def test_mark_85_once_after_60(self):
        self.transcript(asst(61000))
        self.run_hook()
        self.append(asst(86000))
        o = self.run_hook()
        self.assertIn("86K used, 14K left", o["additionalContext"])
        self.append(asst(90000))
        self.assertIsNone(self.run_hook())
        self.assertEqual(self.kinds(), ["warn60", "warn85"])

    def test_jump_past_both_marks_says_once(self):
        self.transcript(asst(90000))
        self.assertIsNotNone(self.run_hook())
        self.append(asst(92000))
        self.assertIsNone(self.run_hook())
        self.assertEqual(self.kinds(), ["warn85"])

    def test_marks_repeat_at_each_level(self):
        self.transcript(asst(90000), asst(100000, "Write", {"file_path": "r"}))  # the Write call at 100K extends to 150K
        self.assertIn("extend", self.kinds())
        self.append(asst(101000))
        self.assertIn("101K used, 49K left of 150K", self.run_hook()["additionalContext"])  # mark 60 of the new level
        self.append(asst(130000))
        self.assertIn("130K used, 20K left of 150K", self.run_hook()["additionalContext"])  # mark 85 of the new level


class Limit(Base):
    def test_extend_with_write(self):
        self.transcript(asst(90000, "Write", {"file_path": "r"}), asst(100500))
        o = self.run_hook()
        self.assertIn("limit raised 100K to 150K", o["additionalContext"])
        self.assertIn("checkpoint", o["additionalContext"])
        self.assertNotIn("permissionDecision", o)
        self.assertIn("extend", self.kinds())

    def test_extend_with_edit_and_git_commit(self):
        self.transcript(asst(90000, "Edit", {}), asst(100500))
        self.assertIn("raised", self.run_hook()["additionalContext"])
        self.tearDown()
        self.setUp()
        self.transcript(asst(90000, "Bash", {"command": "cd x && git commit -m y"}), asst(100500))
        self.assertIn("raised", self.run_hook()["additionalContext"])

    def test_no_extend_without_write(self):
        self.transcript(asst(90000, "Read", {"file_path": "r"}), asst(90000, "Bash", {"command": "git status"}), asst(100500))
        o = self.run_hook()
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertIn("give the final reply with what is left", o["permissionDecisionReason"])
        self.assertEqual([k for k in self.kinds() if k != "warn85"], ["deny"])

    def test_deny_still_allows_write_edit_and_git_commit(self):
        self.transcript(asst(100500))
        self.assertEqual(self.run_hook()["permissionDecision"], "deny")
        self.assertIsNone(self.run_hook("Write"))
        self.assertIsNone(self.run_hook("Edit"))
        self.assertIsNone(self.run_hook("Bash", "git add -A && git commit -m x"))
        self.assertEqual(self.run_hook("Bash", "cat f")["permissionDecision"], "deny")

    def test_write_after_deny_does_not_extend(self):
        self.transcript(asst(100500))
        self.run_hook()
        self.append(asst(101000, "Write", {"file_path": "r"}), asst(102000))
        self.assertEqual(self.run_hook()["permissionDecision"], "deny")
        self.assertNotIn("extend", self.kinds())

    def test_write_before_last_limit_point_not_counted(self):
        self.transcript(asst(90000, "Write", {"file_path": "r"}), asst(100500))
        self.run_hook()  # extends to 150K
        self.append(asst(120000, "Read", {}), asst(151000))
        self.assertEqual(self.run_hook()["permissionDecision"], "deny")

    def test_second_extension_needs_new_write(self):
        self.transcript(asst(90000, "Write", {"file_path": "r"}), asst(100500))
        self.run_hook()
        self.append(asst(140000, "Edit", {}), asst(151000))
        self.assertIn("raised 150K to 200K", self.run_hook()["additionalContext"])

    def test_stop_at_max_even_with_write(self):
        self.setreg({"t": {"base": 100000, "step": 50000, "max": 150000}})
        self.transcript(asst(90000, "Write", {"file_path": "r"}), asst(100500))
        self.run_hook()  # to 150K = max
        self.append(asst(140000, "Write", {}), asst(151000))
        o = self.run_hook()
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertIn("(max)", o["permissionDecisionReason"])

    def test_extension_capped_at_max(self):
        self.setreg({"t": {"base": 100000, "step": 80000, "max": 150000}})
        self.transcript(asst(90000, "Write", {"file_path": "r"}), asst(100500))
        self.assertIn("raised 100K to 150K", self.run_hook()["additionalContext"])


class CtxLine(Base):
    def test_ctx_line_sets_start(self):
        self.transcript(asst(61000), prompt="Do it.\nctx: 180K\nmore")
        o = self.run_hook()
        self.assertIsNone(o)  # 61K is under 60% of 180K
        self.append(asst(111000))
        self.assertIn("111K used, 69K left of 180K", self.run_hook()["additionalContext"])

    def test_ctx_line_bounded_by_max(self):
        self.transcript(asst(130000), prompt="ctx: 900K")
        self.assertIn("left of 200K", self.run_hook()["additionalContext"])

    def test_ctx_line_lower_than_base(self):
        self.transcript(asst(31000), prompt="ctx: 50K")
        self.assertIn("19K left of 50K", self.run_hook()["additionalContext"])

    def test_ctx_in_block_content_and_m_suffix(self):
        with open(self.tr, "w") as f:
            self.first = json.dumps({"type": "user", "message": {"content": [{"type": "text", "text": "x ctx: 0.1M"}]}})
            f.write(self.first + "\n" + asst(61000) + "\n")
        self.assertIn("left of 100K", self.run_hook()["additionalContext"])

    def test_no_ctx_line_uses_base(self):
        self.transcript(asst(61000), prompt="the word ctx alone, or myctx: 9K")
        self.assertIn("left of 100K", self.run_hook()["additionalContext"])

    def test_ctx_read_once(self):
        self.transcript(asst(10000), prompt="ctx: 180K")
        self.run_hook()
        self.transcript(asst(61000), prompt="ctx: 20K")  # prompt changed: state wins
        self.assertIsNone(self.run_hook())


class Registry(Base):
    def test_old_plain_number_is_base(self):
        self.transcript(asst(47000))
        self.assertIsNone(self.run_hook(typ="old"))
        self.append(asst(50000))
        self.assertIn("50K used, 30K left of 80K", self.run_hook(typ="old")["additionalContext"])

    def test_old_format_extends_by_quarter_to_double(self):
        self.typ = "old"
        self.transcript(asst(70000, "Write", {}), asst(80500))
        self.assertIn("raised 80K to 100K", self.run_hook(typ="old")["additionalContext"])

    def test_unknown_type_untouched(self):
        self.transcript(asst(900000))
        self.assertIsNone(self.run_hook(typ="nobody"))
        self.assertEqual(self.fires(), [])

    def test_main_session_untouched(self):
        self.transcript(asst(900000))
        self.aid = ""
        self.assertIsNone(self.run_hook())


class FailOpen(Base):
    def test_missing_transcript(self):
        self.assertIsNone(self.run_hook(path=os.path.join(self.td.name, "none.jsonl")))
        self.assertTrue(self.fires()[0].startswith("failopen"))

    def test_garbled_transcript(self):
        with open(self.tr, "wb") as f:
            f.write(b"\xff\xfe{{{ not json\n\x00\x00\n" * 50)
        self.assertIsNone(self.run_hook())

    def test_garbled_registry(self):
        self.transcript(asst(900000))
        self.setreg("{ nope")
        self.assertIsNone(self.run_hook())
        self.assertTrue(self.fires()[0].startswith("failopen"))

    def test_missing_registry(self):
        self.transcript(asst(900000))
        self.assertIsNone(self.run_hook(reg=os.path.join(self.td.name, "none.json")))
        self.assertTrue(self.fires()[0].startswith("failopen"))

    def test_bad_registry_entry(self):
        self.transcript(asst(900000))
        self.setreg({"t": {"base": "lots"}})
        self.assertIsNone(self.run_hook())
        self.assertTrue(self.fires()[0].startswith("failopen"))

    def test_garbled_stdin(self):
        self.assertIsNone(self.run_hook(raw_in="not json"))

    def test_unwritable_state_dir(self):
        self.transcript(asst(61000))
        with open(self.state, "w") as f:
            f.write("a file where the state dir should be")
        self.assertIsNone(self.run_hook(nopin=True))
        self.assertTrue(self.fires()[0].startswith("failopen"))

    def test_garbled_state_file_restarts(self):
        os.makedirs(self.state)
        with open(os.path.join(self.state, "a1.json"), "w") as f:
            f.write("{{")
        self.transcript(asst(61000))
        self.assertIsNotNone(self.run_hook())


class Round2(Base):
    def test_write_at_5pct_then_40mb_reads_then_limit_extends(self):
        self.transcript(asst(5000, "Write", {"file_path": "r"}))
        line = asst(60000, "Read", {"file_path": "x" * 12000}) + "\n"
        with open(self.tr, "a") as f:
            for _ in range(3600):
                f.write(line)
            f.write(asst(100500) + "\n")
        self.assertGreater(os.path.getsize(self.tr), 40 << 20)
        o = self.run_hook()
        self.assertIn("limit raised 100K to 150K", o["additionalContext"])

    def test_old_write_flag_survives_reads_but_clears_on_extend(self):
        self.transcript(asst(5000, "Write", {"file_path": "r"}), asst(100500))
        self.run_hook()  # extend, flag cleared
        self.append(asst(151000))
        self.assertEqual(self.run_hook()["permissionDecision"], "deny")

    def _lost_state(self, how):
        self.transcript(asst(90000, "Write", {"file_path": "r"}), asst(100500))
        self.run_hook()  # real limit now 150K
        sf = os.path.join(self.state, "a1.json")
        if how == "garbled":
            with open(sf, "w") as f:
                f.write("{{ nope")
        elif how == "list":
            with open(sf, "w") as f:
                f.write("[1]")
        else:
            os.remove(sf)
        self.append(asst(120000))
        self.assertIsNone(self.run_hook(nopin=True))  # allowed, no deny on the rebuilding call
        self.assertTrue(any(k == "rebuild" for k in self.kinds()))
        with open(sf) as f:
            self.assertEqual(json.load(f)["limit"], 150000)
        self.append(asst(151000))
        self.assertEqual(self.run_hook()["permissionDecision"], "deny")  # rebuilt state, no write since

    def test_garbled_state_over_base_rebuilds_limit(self):
        self._lost_state("garbled")

    def test_non_dict_state_over_base_rebuilds_limit(self):
        self._lost_state("list")

    def test_missing_state_over_base_rebuilds_limit(self):
        self._lost_state("missing")

    def test_rebuild_bounded_by_max(self):
        self.transcript(asst(300000))
        self.assertIsNone(self.run_hook(nopin=True))
        with open(os.path.join(self.state, "a1.json")) as f:
            self.assertEqual(json.load(f)["limit"], 200000)

    def test_stdin_valid_json_not_object(self):
        for raw in ("[]", "null", "1", '"x"', "true"):
            self.assertIsNone(self.run_hook(raw_in=raw))

    def test_base_zero_or_negative_means_no_cap(self):
        for reg in ({"t": {"base": 0, "max": 5}}, {"t": {"base": -5}}, {"t": 0}, {"t": -1}):
            self.setreg(reg)
            self.transcript(asst(900000))
            self.assertIsNone(self.run_hook())
            self.assertTrue(self.fires()[-1].startswith("nocap"))

    def test_stop_refuses_process_substitution_and_subshell(self):
        self.transcript(asst(100500))
        self.assertEqual(self.run_hook()["permissionDecision"], "deny")
        for c in ("git commit -F <(echo hi)", "git add >(sh)", "git commit -m $(id)", "git commit -m `id`"):
            self.assertEqual(self.run_hook("Bash", c)["permissionDecision"], "deny", c)
        self.assertIsNone(self.run_hook("Bash", "git commit -m ok"))


class Speed(Base):
    def test_100mb_transcript_under_100ms(self):
        line = asst(60000, "Read", {"file_path": "x" * 3000}) + "\n"
        with open(self.tr, "w") as f:
            self.first = user("ctx: 150K")
            f.write(self.first + "\n")
            blk = line * 10000  # ~33 MB each
            for _ in range(4):
                f.write(blk)
            f.write(asst(95000) + "\n")
        self.assertGreater(os.path.getsize(self.tr), 100 << 20)
        self.run_hook()  # first call: reads head once, writes state
        best = 1e9
        for _ in range(5):
            o = self.run_hook()
            best = min(best, self.elapsed)
        self.assertIsNone(o)  # 95K under 60% of... 150K*0.6=90K: mark said already
        print("best of 5: %.0f ms on %d MB" % (best * 1000, os.path.getsize(self.tr) >> 20))
        self.assertLess(best, 0.100, "best of 5 runs: %.3f s processor time" % best)


if __name__ == "__main__":
    unittest.main()
