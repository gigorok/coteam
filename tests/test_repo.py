"""The repo itself: syntax, the docs, the parallel runner: python3 tests/par.py -k test_repo."""
# Before you change this, read docs/dev/tests.md.
from base import *


class SyntaxTest(unittest.TestCase):
    def test_parses_on_the_oldest_python_here(self):
        # f-string rules changed in 3.12: code that parses there can be a SyntaxError on the 3.9 most Macs ship.
        old = next((p for p in ("/usr/bin/python3", "/usr/bin/python3.9") if os.path.exists(p)), None)
        if not old or old == sys.executable:
            self.skipTest("no other python3 to parse with")
        for f in (COTEAM, *sorted(ROOT.glob("coteam_lib/*.py")), *sorted(ROOT.glob("tests/*.py"))):
            r = subprocess.run([old, "-c", "import sys; compile(open(sys.argv[1]).read(), sys.argv[1], 'exec')", str(f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class DevDocsTest(unittest.TestCase):
    def test_agents_md_stays_small_and_maps_every_area_file(self):
        # It goes into every session's context: details belong in docs/dev, read when needed.
        core = (ROOT / "AGENTS.md").read_bytes()
        self.assertLessEqual(len(core), 12 * 1024)
        table = re.findall(r"^\|.*\|$", core.decode(), re.M)
        self.assertEqual(set(re.findall(r"`([\w-]+\.md)`", "\n".join(table))) - {"README.md"}, {f.name for f in ROOT.glob("docs/dev/*.md")})

    def test_every_module_names_its_area_file(self):
        mods = [f for g in ("coteam", "coteam_lib/*.py", "*.js", "app/*.swift", "plugins/*/*.py", "plugins/*/*.mjs") for f in ROOT.glob(g) if f.name != "__init__.py"]
        self.assertGreater(len(mods), 20)
        for f in mods:
            named = re.findall(r"docs/dev/[\w-]+\.md", "\n".join(f.read_text().split("\n")[:15]))
            self.assertTrue(named, f"{f}: no docs/dev pointer near the top")
            for n in named:
                self.assertTrue((ROOT / n).is_file(), f"{f} names {n}")


class ParTest(unittest.TestCase):
    def par(self, source, *args):
        """Runs a copy of tests/par.py over one made-up test file."""
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        shutil.copy(ROOT / "tests" / "par.py", d)
        (d / "test_made_up.py").write_text("import os, unittest\n" + source)
        return subprocess.run([sys.executable, str(d / "par.py"), "-j", "3", *args], capture_output=True, text=True, timeout=60)

    def test_parallel_runner_reports_like_unittest(self):
        head = "class T(unittest.TestCase):\n"
        # print() is buffered, so it reaches the output after unittest's own footer
        ok = ("    def test_ok(self): print('quiet noise\\nRan 99 tests in 1.0s\\n\\nFAILED (failures=9)')\n"
              "    @unittest.skip('no')\n    def test_skip(self): pass\n")
        res = self.par(head + ok)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stderr, r"Ran 2 tests in [\d.]+s \(-j 3\)\n\nOK \(skipped=1\)\n$")
        self.assertNotIn("quiet noise", res.stdout + res.stderr)
        res = self.par(head + ok + "    def test_bad(self): self.assertEqual(1, 2)\n    def test_boom(self): raise KeyError('boom')\n"
                       "    def test_dies(self): print('last words', flush=True); os._exit(7)\n"
                       "    def test_dies_late(self): import atexit; atexit.register(os._exit, 3)\n")
        self.assertEqual(res.returncode, 1, res.stderr)
        for want in ("FAIL: test_bad (", "AssertionError: 1 != 2", "ERROR: test_boom (", "KeyError: 'boom'",
                     "ERROR: test_made_up.T.test_dies: the test process exited 7", "last words",
                     "ERROR: test_made_up.T.test_dies_late: the test process exited 3", "Ran 6 tests"):
            self.assertIn(want, res.stderr)
        self.assertRegex(res.stderr, r"\nFAILED \((?=.*failures=1)(?=.*errors=3)(?=.*skipped=1).*\)\n$")
        res = self.par(head + "    def test_bad_exit_0(self):\n        import atexit; atexit.register(os._exit, 0); self.fail('hidden')\n")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("AssertionError: hidden", res.stderr)
        self.assertRegex(res.stderr, r"\nFAILED \(failures=1\)\n$")
        res = self.par(head + "    @classmethod\n    def setUpClass(cls): raise unittest.SkipTest('no tool')\n"
                       "    def test_a(self): pass\n    def test_b(self): pass\n")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stderr, r"Ran 2 tests in [\d.]+s \(-j 3\)\n\nOK \(skipped=2\)\n$")
        res = self.par("import no_such_module\n")  # nothing loads: not a pass, and the real reason is shown
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("No module named 'no_such_module'", res.stderr)

    def test_parallel_runner_runs_only_what_k_matches(self):
        source = ("class T(unittest.TestCase):\n    def test_apple(self): pass\n    def test_banana(self): pass\n"
                  "    def test_cherry(self): self.fail('not picked')\n")
        res = self.par(source, "-k", "apple", "-k", "*.T.test_ban*")  # a substring of the id, or a glob
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stderr, r"Ran 2 tests in [\d.]+s \(-j 3\)\n\nOK\n$")
        res = self.par(source, "-k", "plum", "-k", "test_ban")
        self.assertRegex(res.stderr, r"Ran 1 tests ")
        res = self.par(source, "-k", "plum")
        self.assertEqual((res.returncode, res.stderr), (1, "FAILED: no test matches -k *plum*\n"))



class PageHarnessTest(CoteamTest):
    def test_the_fake_page_says_what_it_cannot_do(self):
        self.assertEqual(self.page("""
const box = h("div", { class: "a b", "data-x": "1" }, h("p", null, "one ", h("b", null, "<two>")), h("a", { href: "#/x" }, h("img")));
const n = s => box.querySelectorAll(s).length;
return [box.outerHTML, n("p > b"), n("div.a b"), n(":scope > b"), n("a:has(> img), p:not(.c)"), $("log").closest("#v-team").hidden];"""),
                         ['<div class="a b" data-x="1"><p>one <b>&lt;two></b></p><a href="#/x"><img></a></div>', 1, 1, 0, 2, True])
        # lists as a browser gives them: live (removing in the loop skips every second one), without an array's map
        self.assertEqual(self.page("""
const box = h("div", null, h("p"), h("p"), h("p")), all = box.querySelectorAll("p"), kinds = [box.children, box.childNodes, all].map(l => [typeof l.map, typeof l.forEach]);
for (const p of box.children) p.remove();
return [kinds, box.children.length, all.length];"""), [[["undefined", "undefined"], ["undefined", "function"], ["undefined", "function"]], 1, 3])
        # a select: the value set, "" for one that no option has, the marked or first option while none is set or the options are new
        self.assertEqual(self.page("""
const opts = (...v) => v.map(x => h("option", { value: x }, x)), s = h("select", null, opts("a", "b")), out = [s.value];
for (const v of ["b", "nope"]) { s.value = v; out.push(s.value); }
s.replaceChildren(...opts("c", "d")); out.push(s.value);
return out;"""), ["a", "b", "", "c"])
        self.assertIn("null", self.page("await guard(() => null.x)(); return fake.error();"))
        # options is live: a saved list sees what is added later
        self.assertEqual(self.page("const s = h('select'), all = s.options; s.append(h('option')); return all.length;"), 1)
        # focus: not for what is disabled, inert, hidden or inside such an element
        self.assertEqual(self.page("""
const b = h("button"), box = h("div", null, b), out = [], got = () => { document.activeElement?.blur?.(); b.focus(); out.push(document.activeElement === b); };
document.body.append(box); got();
for (const n of [b, box]) for (const k of ["hidden", "inert"]) { n.toggleAttribute(k, true); got(); n.toggleAttribute(k, false); }
b.disabled = true; got(); b.disabled = false; got();
return out;"""), [True, False, False, False, False, False, True])
        for js, says in (("document.querySelector('p:first-child')", "doesn't know :first-child"), ("document.querySelector('p ~ b')", "can't read the selector"),
                         ("document.querySelector('p >')", "can't read the selector"), ("document.querySelector('p,')", "can't read the selector"),
                         ("document.body.innerHTML = 'x'", "no innerHTML"), ("await api('/api/x')", "never ended"),
                         ("await guard(() => null.x)()", "showed an error the test didn't take"),
                         # reading the line, as the page's poll() does, doesn't take it; one shown after the code returned counts too
                         ("await guard(() => null.x)(); return $('err').textContent;", "showed an error the test didn't take"),
                         ("fake.settle().then(guard(() => null.x)); return 1;", "showed an error the test didn't take"),
                         ("h('div').querySelector('p:first-child')", "doesn't know :first-child"), ("return nope", "nope is not defined")):
            with self.assertRaisesRegex(AssertionError, says):
                self.page(js)


if __name__ == "__main__":
    unittest.main()
