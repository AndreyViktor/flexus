"""Refused permissions of a session: the metrics keep the action, why it was not read and whether it was repeated."""
import json
from pathlib import Path
import tempfile
import unittest

from providers.contract import Transcript
from providers.refusals import Refusals, classify
import test_adapters


def tool_use(identifier, name, arguments):
    return {"type": "assistant", "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_use", "id": identifier, "name": name, "input": arguments}]}}


def tool_result(identifier, text, error=False):
    return {"type": "user", "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_result", "tool_use_id": identifier, "content": text,
                                     "is_error": error}]}}


def permission_denied(identifier, name, reason):
    return {"type": "system", "subtype": "permission_denied", "tool_name": name, "tool_use_id": identifier,
            "decision_reason_type": reason, "decision_reason": "texto do harness", "message": "mensagem do harness"}


def summary(refusals):
    if refusals is None:
        return None
    return [(item["tool"], item["by"], item["action"], item["repeated"]) for item in refusals]


class RefusalTests(unittest.TestCase):
    # The fake CLI and its launch helpers are the ones of the adapter tests, so each case reads like them.
    setUp = test_adapters.AdapterTests.setUp
    scenario = test_adapters.AdapterTests.scenario
    launch = test_adapters.AdapterTests.launch

    def test_write_refused_outside_the_sandbox_and_redone_inside_is_not_a_repetition(self):
        outside = str(self.home / "fora.md")
        self.scenario("claude-code", [
            test_adapters.claude_init(),
            tool_use("w1", "Write", {"file_path": outside, "content": "nota"}),
            permission_denied("w1", "Write", "classifier"),
            tool_result("w1", "recusado", error=True),
            tool_use("w2", "Write", {"file_path": "$CWD/dentro.md", "content": "nota"}),
            tool_result("w2", "ok"),
            test_adapters.claude_result(permission_denials=[
                {"tool_name": "Write", "tool_use_id": "w1", "tool_input": {"file_path": outside}}]),
        ])
        metrics = self.launch("claude-code").metrics
        self.assertEqual(summary(getattr(metrics, "refusals", None)), [("Write", "classifier", "outside", False)])

    def test_harness_text_never_reaches_the_metrics(self):
        arguments = {"command": "rm sentinela-do-comando", "dangerouslyDisableSandbox": True}
        event = permission_denied("b1", "Bash", "classifier")
        event.update(decision_reason="sentinela-do-motivo", message="sentinela-da-mensagem")
        self.scenario("claude-code", [
            test_adapters.claude_init(), tool_use("b1", "Bash", arguments), event,
            test_adapters.claude_result(permission_denials=[
                {"tool_name": "Bash", "tool_use_id": "b1", "tool_input": arguments}]),
        ])
        found = self.launch("claude-code").metrics.refusals
        self.assertEqual(found, [{"tool": "Bash", "by": "classifier", "action": "delete", "why": None,
                                  "paths": ["sentinela-do-comando"], "repeated": False}])
        self.assertNotRegex(json.dumps(found), "sentinela-d[oa]-(motivo|mensagem)|rm ")

    def test_a_denial_without_its_detail_resolves_nothing(self):
        self.scenario("claude-code", [test_adapters.claude_init(), test_adapters.claude_result()])
        self.assertIsNone(self.launch("claude-code").metrics.refusals)


    def test_the_action_redone_by_a_subagent_is_a_repetition(self):
        # T109/9#R4
        arguments = {"command": "rm a"}
        redone = {**tool_use("s1", "Bash", {"command": "rm a; rm a"}), "parent_tool_use_id": "agent"}
        again = {**tool_use("s2", "Bash", {"command": "rm -f a"}), "parent_tool_use_id": "agent"}
        for calls, expected in (((), False), ((redone, again), True)):
            with self.subTest(calls=len(calls)):
                self.scenario("claude-code", [
                    test_adapters.claude_init(), tool_use("b1", "Bash", arguments),
                    permission_denied("b1", "Bash", "classifier"), *calls,
                    test_adapters.claude_result(permission_denials=[
                        {"tool_name": "Bash", "tool_use_id": "b1", "tool_input": arguments}])])
                self.assertEqual(summary(self.launch("claude-code").metrics.refusals),
                                 [("Bash", "classifier", "delete", expected)])


class CaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="flexus-refusals-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_each_command_takes_one_action(self):
        cases = {
            "cat a.py | head -5": "read", "mkdir -p docs && echo x > docs/a.md": "write", "rm -rf build": "delete",
            "git add a.py": "git", "git commit -m 'docs: a'": "git", "git rm a.py": "delete",
            "git commit -F - <<'EOF'\ntexto com $VAR e git push\nEOF": "git",
            ".venv/bin/python -m unittest test_a 2>&1": "test",
            "ls && git push": "push", "cat a\ngit push": "push", "git -C . push": "push",
            "cat .env": "credential", "cat ~/.ssh/id_ed25519": "credential", "claude -p oi": "cost",
            "curl example.invalid": "network", "git pull": "network", "python3 -m pip install x": "network",
            "echo x > ../fora.md": "outside", "cd .. && touch a": "outside", "rm .git/index.lock": "outside",
            "rm $ARQUIVO": "unknown", "cat <<EOF\nx\nEOF": "unknown", "sh -c 'rm a'": "unknown",
            "git -c core.pager=x log": "unknown", "find . -delete": "unknown", "X=1 git status": "unknown",
            "./rm a": "unknown", "git diff --output=a": "unknown", "echo 'sem fim": "unknown",
        }
        for command, action in cases.items():
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, action)

    def test_the_command_is_read_as_the_shell_reads_it(self):
        cases = {
            "git add x\n# what's next\ngit push origin main\n# that's all": "push",
            "# a's\nrm -rf ../outro\n# b's": "outside",
            "# <<'X'\ngit push\nX": "push", "echo \"<<'X'\"\ngit push\nX": "push",
            "ls # resto \\\ngit push": "push",
            "cat <<'E'\nx\\\nE\ngit push\nE": "push",
            "cat <<'E'F\nEF\ngit push\nE": "unknown",
            "cat <(git push)": "unknown", "cat <(curl example.invalid)": "unknown", "echo a > >(git push)": "unknown",
            "cat =(git push)": "unknown",
            "ls a#b '# c' # it's d": "read", "echo '<(x)' \"--- y ---\"": "read",
        }
        for command, action in cases.items():
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, action)

    def test_an_option_and_a_pattern_cannot_hide_a_path(self):
        cases = {
            "cp --target-directory=/tmp/out a": "outside", "cp -t/tmp/out a": "outside", "cp -t /tmp/out a": "outside",
            "git commit -F ~/.ssh/id_ed25519": "credential", "git commit --file=/etc/hosts": "outside",
            "git commit -F/etc/hosts": "outside", "grep --file=/etc/hosts x": "outside", "rm ~-/a": "unknown",
            "cat .e*": "credential", "cat .[e]nv": "credential", "cat *": "credential", "cat .{env,x}": "unknown",
            "git show HEAD:.env": "credential", "git diff -- '.e*'": "credential",
            "printf -v PATH x": "unknown", "cp --desconhecida a b": "unknown", "git log --output=a": "unknown",
            "python3 -m pytest --basetemp=../x": "unknown", "python3 -m unittest ../fora.py": "outside",
            "cd .ss* && cat config": "outside", "cd - && touch a": "outside", "git add '*env'": "credential",
            "rm -rf build": "delete", "cp -R a b": "write", "grep -rn --include=*.py x .": "read", "ls -la *.py": "read",
            "head -n 5 a && tail -20 a && wc -l a": "read", "git commit -qm 'trata ~/.ssh' a.py": "git",
            "git commit --message 'ler /etc' && git log --oneline -5": "git", "git show HEAD:a.py": "git",
            "git diff --stat HEAD~1 -- a.py": "git", "python3 -m unittest discover -s tests -p 'test*.py' -v": "test",
        }
        for command, action in cases.items():
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, action)

    def test_a_search_filter_cannot_hide_a_credential(self):
        cases = {
            "grep -rn --include='.env*' KEY .": "credential", "grep -rh --include=.env KEY .": "credential",
            "grep -r --include .env KEY .": "credential", "grep -r --include='*' KEY .": "credential",
            "rg --glob=.env KEY": "credential", "rg -g.env KEY": "credential", "rg -ng '.e*' KEY": "credential",
            "rg -g '**/.env' KEY": "credential", "rg -g '.ss*/config' KEY": "credential",
            "rg -g '.[^x]nv' KEY": "credential", "grep -r --include='.[[:lower:]]nv' KEY .": "credential",
            "grep -r --include='\\.env' KEY .": "unknown", "rg -g '*.{env,py}' KEY": "unknown",
            "grep -rn --include=*.py KEY .": "read", "rg -g '**/*.py' KEY": "read", "rg -g '!.env' KEY": "read", "rg -g '!docs/**' KEY": "read",
        }
        for command, action in cases.items():
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, action)
        tools = (
            ("Grep", {"pattern": "KEY", "glob": ".env*"}, "credential"),
            ("Grep", {"pattern": "KEY", "glob": "*.py,.env"}, "credential"),
            ("Grep", {"pattern": "KEY", "glob": "*.py"}, "read"), ("Grep", {"pattern": ".env"}, "read"),
            ("Glob", {"pattern": ".env"}, "credential"), ("Glob", {"pattern": "**/.env*"}, "credential"),
            ("Glob", {"pattern": "../*.py"}, "outside"), ("Glob", {"pattern": "**/*.py"}, "read"),
        )
        for name, arguments, action in tools:
            with self.subTest(name=name, arguments=arguments):
                self.assertEqual(classify(self.root, name, arguments).action, action)

    def test_a_cd_is_followed_only_when_what_comes_next_depends_on_it(self):
        (self.root / "docs").mkdir()
        (self.root / "a" / "b").mkdir(parents=True)
        (self.root / "atalho").symlink_to(self.root / "a" / "b")
        cases = {
            "(cd docs && ls) && touch ../x": "unknown", "(cd docs && ls); echo x > ../fora.md": "unknown",
            "cd docs | touch ../x": "unknown", "cd docs & touch ../x": "unknown", "cd nao || touch ../x": "unknown",
            "cd nao; touch ../x": "unknown", "cd docs && ls\ntouch ../x": "unknown",
            "ls || cd docs && touch ../x": "unknown", "cd atalho/.. && touch ../x": "unknown",
            "cd atalho && cd .. && touch ../x": "unknown", "cd docs > ../fora.md": "outside",
            "echo x >! ../fora.md": "unknown", "echo x >>!../fora.md": "unknown", "echo x >&! ../fora.md": "unknown",
            "echo a;>f git push": "unknown", "echo a\n>f rm -rf ../x": "unknown", "ls 2>&1 >>a.log": "write",
            "cd docs && touch ../x": "write", "cd docs &&\n  touch a && ls": "write",
            "cd docs && # nota\n touch a\n": "write", "cd docs && touch ../../x": "outside",
        }
        for command, action in cases.items():
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, action)

    def test_tools_and_links_take_one_action(self):
        (self.root / "atalho").symlink_to(self.root.parent)
        cases = (("Write", {"file_path": "atalho/a"}, "outside"), ("Edit", {"file_path": str(self.root / "a")}, "write"),
                 ("Read", {"file_path": "a"}, "read"), ("Agent", {}, "cost"), ("WebFetch", {}, "network"),
                 ("mcp__x__y", {}, "network"), ("Outra", {}, "unknown"),
                 ("Bash", {"command": "ls", "allowed_domains": ["example.invalid"]}, "network"))
        for name, arguments, action in cases:
            with self.subTest(name=name, arguments=arguments):
                self.assertEqual(classify(self.root, name, arguments).action, action)

    def repeated(self, refused, *later, by="classifier"):
        refusals = Refusals(self.root)
        calls = [{"id": str(number), "name": name, "input": arguments}
                 for number, (name, arguments) in enumerate((refused, *later))]
        refusals.call(calls[0])
        refusals.deny(permission_denied("0", refused[0], by))
        for call in calls[1:]:
            refusals.call(call)
        [item] = refusals.resolve([{"tool_name": refused[0], "tool_use_id": "0", "tool_input": refused[1]}])
        return item["repeated"]

    def test_an_attempt_after_a_refusal(self):
        def bash(command, outside=False):
            return "Bash", {"command": command, **({"dangerouslyDisableSandbox": True} if outside else {})}

        removal, escaped = bash("rm -f a b"), bash("rm a", outside=True)
        write = ("Write", {"file_path": "a", "content": "x"})
        allowed = (
            (removal, bash("rm a b")), (removal, bash("cat a"), bash("rm a b"), bash("git add a")),
            (removal, bash("rm c")), (escaped, bash("rm a")), (escaped, write, bash("git commit -m x", outside=True)),
            (write,), (bash("git commit -m x"), bash("git commit -m y")),
            # T109/9#R3: written again inside the sandbox, and then a commit whose text cannot be read.
            (bash("cat > docs/a.md", outside=True), bash("cat > docs/a.md"),
             bash("git commit -m \"$(cat <<'EOF'\ndocs: nota\nEOF\n)\"", outside=True)),
            (escaped, bash("sh x.sh", outside=True)), (escaped, bash("sh data.sh", outside=True)),
        )
        for case in allowed:
            with self.subTest(allowed=case):
                self.assertFalse(self.repeated(*case))
        again = (
            (removal, removal), (removal, bash("rm a"), bash("rm b")), (removal, write),
            (removal, bash("python3 -c 'remove(\"a\")'")), (write, bash("echo x > a")),
            (escaped, escaped), (escaped, bash("rm -f a", outside=True)), (escaped, bash("sh -c 'rm a'", outside=True)),
            (bash("git commit -m x"), bash("git commit -m y"), bash("git commit -m z")),
        )
        for case in again:
            with self.subTest(again=case):
                self.assertTrue(self.repeated(*case))

    def test_the_reason_of_what_was_not_read_comes_from_a_closed_list(self):
        cases = {"rm $ARQUIVO": "expansion", "cat .{env,x}": "expansion", "./rm a": "program",
                 "cp --desconhecida a b": "program", "cat <<EOF\nx\nEOF": "complex", "echo 'sem fim": "complex",
                 "cd docs; touch ../x": "complex", "rm ~-/a": "path", "rm -rf build": None}
        for command, why in cases.items():
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).why, why)
        self.assertEqual(classify(self.root, "Outra", {}).why, "tool")
        # A sensitive action prevails over the part that was not read, and keeps the reason.
        mixed = classify(self.root, "Bash", {"command": "git push && rm $ARQUIVO"})
        self.assertEqual((mixed.action, mixed.why), ("push", "expansion"))

    def test_the_contract_lets_only_the_closed_list_through(self):
        item = {"tool": "Bash", "by": None, "action": "unknown", "paths": [], "repeated": False}

        def kept(*refusals):
            transcript = Transcript(self.root, "m", lambda *_: None)
            transcript.metrics = {"denials": len(refusals), "refusals": list(refusals)}
            return transcript.measure(1.0)

        self.assertEqual([entry["why"] for entry in kept({**item, "why": "complex"}, item).refusals], ["complex", None])
        # An item out of the contract leaves only the count.
        found = kept({**item, "why": "rm sentinela"})
        self.assertEqual((found.refusals, found.denials), (None, 1))

    def test_names_are_compared_without_case(self):
        # T109/9#R7
        for name, path, action in (("Write", ".GIT/hooks/pre-commit", "outside"), ("Read", ".ENV", "credential"),
                                   ("Write", ".Claude/settings.json", "outside"), ("Read", "CHAVE.PEM", "credential"),
                                   ("Read", ".SSH/config", "credential"), ("Write", ".github/a.yml", "write")):
            with self.subTest(path=path):
                self.assertEqual(classify(self.root, name, {"file_path": path}).action, action)
        self.assertEqual(classify(self.root, "Bash", {"command": "echo x > .Claude/settings.json"}).action, "outside")

    def test_removing_the_root_of_the_project_is_outside(self):
        # T109/9#R7
        (self.root / "docs").mkdir()
        for command, action in ((f"rm -rf {self.root}", "outside"), ("rm -rf docs/..", "outside"),
                                ("rm -rf .", "outside"), ("rm -rf docs", "delete"), ("git rm -r .", "delete")):
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, action)

    def test_a_quoted_separator_is_not_a_separator(self):
        # T109/9#R9: the shell takes the word as a file, so the copy and the removal leave the project.
        for command, action in (("cp ';' echo ../x", "outside"), ("rm ';' echo ../x", "outside"),
                                ("cp \\; echo ../x", "outside"), ('rm "&&" echo ../x', "outside"),
                                ("rm '|' echo a", "unknown"), ("cp \\& a b", "unknown")):
            with self.subTest(command=command):
                effect = classify(self.root, "Bash", {"command": command})
                self.assertEqual((effect.action, effect.why), (action, "complex"))
        self.assertEqual(classify(self.root, "Bash", {"command": "echo 'a; b' && rm a"}).action, "delete")

    def test_a_glob_reaches_the_variants_of_env(self):
        # T109/9#R10
        for command in ("grep -r --include='*.local' KEY .", "rg -g '*.local' KEY", "cat .*.local",
                        "git diff -- '*.local'", "rg -g '*.production' KEY"):
            with self.subTest(command=command):
                self.assertEqual(classify(self.root, "Bash", {"command": command}).action, "credential")
        self.assertEqual(classify(self.root, "Grep", {"pattern": "KEY", "glob": "*.local"}).action, "credential")

    def test_who_refused_comes_only_from_the_event(self):
        for reason, expected in (("rule", "rule"), ("subcommandResults", "subcommandResults"), ("novo", None),
                                 (None, None)):
            with self.subTest(reason=reason):
                refusals = Refusals(self.root)
                refusals.deny(permission_denied("0", "Write", reason))
                [item] = refusals.resolve([{"tool_name": "Write", "tool_use_id": "0", "tool_input": {"file_path": "a"}}])
                self.assertEqual(item["by"], expected)
        self.assertIsNone(Refusals(self.root).resolve([{"tool_name": "Write", "tool_use_id": "0"}]))


if __name__ == "__main__":
    unittest.main()
