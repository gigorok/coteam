"""The page: routes, the rail, dashboard, settings and the rest outside a chat: python3 tests/par.py -k test_page."""
# Before you change this, read docs/dev/tests.md and docs/dev/page.md.
from base import *


# A browser's history for node: entries with their state, hashchange with oldURL; `location`, `history` and `window` for the page.
FAKE_HISTORY = """let stack = [{ url: "", state: null }], at = 0, listeners = [];
const fire = old => listeners.forEach(f => f({ oldURL: "http://x/" + old }));
const move = n => { const old = stack[at].url; at += n; fire(old); };
const goTo = (url, push) => { const old = stack[at].url; if (url === old && push) return; if (push) stack.splice(++at, stack.length); stack[at] = { url, state: null }; fire(old); };
const location = { get hash() { return stack[at].url; }, set hash(v) { goTo(v, true); }, replace: v => goTo(v, false) };
const history = { get state() { return stack[at].state; }, replaceState: (state, _, url) => { stack[at] = { url: url ?? stack[at].url, state }; }, go: move, back: () => move(-1) };
const window = { addEventListener: (type, f) => listeners.push(f), scrollTo() {} };
const urls = () => stack.slice(0, at + 1).map(e => e.url);
"""


class PageTest(CoteamTest):
    def test_favicon(self):
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()
        self.assertIn('<link rel="icon" href="/app/icon.png">', (ROOT / "index.html").read_text())
        for p in ("/app/icon.png", "/favicon.ico"):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{p}", timeout=5) as r:
                self.assertEqual((r.status, r.headers["Content-Type"], r.read()), (200, "image/png", (ROOT / "app" / "icon.png").read_bytes()))

    def test_page_is_served_with_its_content_security_policy(self):
        with socket.socket() as sk:
            sk.bind(("127.0.0.1", 0))
            port = sk.getsockname()[1]
        server = subprocess.Popen([sys.executable, str(COTEAM), "ui", "--port", str(port)], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        server.stdout.readline()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            csp = r.headers["Content-Security-Policy"]
            self.assertEqual(r.read(), (ROOT / "index.html").read_bytes())
        for rule in ("require-trusted-types-for 'script'", "trusted-types 'none'", "connect-src 'self'", "default-src 'self'",
                     "img-src 'self' blob: data:", "media-src 'self' blob:",
                     "script-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline'"):  # the startup script and style attributes are inline
            self.assertIn(rule, csp.split("; "))
        self.assertNotIn("*", csp)  # no source from elsewhere
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/app.js", timeout=5) as r:
            self.assertIsNone(r.headers["Content-Security-Policy"])  # only the document carries it

    def test_page_checkboxes_and_radios_keep_their_own_width(self):
        css = re.sub(r"/\*.*?\*/", "", (ROOT / "app.css").read_text(), flags=re.S)
        # the text fields' width: 100% makes a box vanish in a flex row in WebKit (the app); Chrome hides it
        self.assertLess(css.index("input, textarea, select { width: 100%;"), css.index("input[type=checkbox], input[type=radio] { width: auto; }"))

    def test_the_assistant_tabs_settings_groups_are_spaced_like_a_teams(self):
        css = re.sub(r"/\*.*?\*/", "", (ROOT / "app.css").read_text(), flags=re.S)
        # the groups sit in a div inside the form (settings.js), which is no `form.grid`: without its own rule their borders touch
        self.assertIn(":is(#tab-settings, #asst-form > .grid) { display: grid; gap: 16px; }", css)
        self.assertIn('h("div", { class: "grid" }, gs)', (ROOT / "settings.js").read_text())

    def test_the_assistant_cards_needs_you_line_reads_on_the_selected_card(self):
        css = re.sub(r"/\*.*?\*/", "", (ROOT / "app.css").read_text(), flags=re.S)
        # the bare light amber is 2.86:1 on the selected card's tint; mixed with the text colour (65%) it is 4.87:1
        self.assertIn("#tree a.m.asst.un small { color: color-mix(in srgb, var(--work) 65%, var(--text));", css)

    def test_page_colours_are_variables_a_theme_can_set(self):
        css = re.sub(r"/\*.*?\*/", "", (ROOT / "app.css").read_text(), flags=re.S)
        dark = re.search(r"^\s*:root \{(.*?)\}", css, re.S | re.M)
        light = re.search(r"^\s*:root\[data-theme=light\] \{(.*?)\}", css, re.S | re.M)
        names = [set(re.findall(r"(--[\w-]+):\s*#", block.group(1))) for block in (dark, light)]
        self.assertLessEqual({"--on-work", "--on-color"}, names[0])
        self.assertIn("::placeholder { color: var(--muted); opacity: 1; }", css)  # a theme's colour, not the browser's grey
        # fixed on purpose: shadows and masks, the picture viewer, the turn map's always-dark tooltip, the members' own hues
        rest = css.replace(dark.group(0), "").replace(light.group(0), "")
        rest += "".join(p.read_text() for p in sorted(ROOT.glob("plugins/*/page.css")))
        rest = re.sub(r"(box-shadow|mask(-image)?):[^;}]*", "", rest)
        rest = re.sub(r"[^\n{}]*(#lightbox|#turnpop|::backdrop)[^{}]*\{[^}]*\}", "", rest)
        rest = rest.replace("hsl(var(--hue)", "")
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{3,8}\b(?![^{};]*\{)|\b(?:rgba?|hsla?)\(|:\s*(?:white|black)\b", rest), [])

    def test_page_colors_a_member_by_the_given_hue(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page, css = page_text(), (ROOT / "app.css").read_text()
        js = page[page.index("const HUES"):page.index("// The member's emoji")] + """
const hues = [...HUES.keys()].map(i => hueOf({name: "qa", hue: i}));
console.log(JSON.stringify([hues, hueOf({name: "qa"}) === HUES[3600 % 12]]));"""
        hues, hashed = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual((len(set(hues)), hashed), (12, True))  # the given slot, else the name hash, over the same 12
        self.assertIn('const author = e.from !== "coteam" && members.find(', page)  # system entries stay uncoloured
        self.assertIn("`entry ${e.kind}${from}`, style: author && `--hue: ${hueOf(author)}` },", page)
        self.assertIn(".entry.peer .body { padding-left: 10px; border-left: 2px solid var(--who, var(--queue)); }", css)
        self.assertNotIn("color: var(--who)", css)  # names are in the text colour

    def test_page_pages_files_links_and_activity_with_one_helper(self):
        page = page_text()
        self.assertEqual(page.count("function paged("), 1)
        for call in ('paged("files", artTeam + "|" + artKind', 'paged("journal", journalTeam + "|" + who + "|" + mode, lines'):
            self.assertIn(call, page)  # key = team + filter, so a poll keeps the count and a change resets it
        self.assertIn("`Show ${Math.min(PAGE, items.length - n)} more`", page)
        self.assertIn("if (seq !== journalSeq) return;", page)  # a late journal reply never replaces a newer one
        self.assertIn('const rows = paged("journal"', page)  # drawn even for no lines, so the count resets

    def test_page_activity_merges_every_teams_journal(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        self.assertIn("showJournal(was !== view)", rail)  # opening the page loads, a filter change within it doesn't
        src = (ROOT / "members.js").read_text()
        js = r"""
const els = {}, $ = id => els[id] ||= {value: "", kids: [], replaceChildren(...k) { this.kids = k; }};
$("a-mode").value = "by";
let focused;
const h = (tag, props, ...kids) => ({tag, props: props || {}, kids: kids.flat(Infinity).filter(Boolean), focus() { focused = this; }}), el = (tag, cls, text) => h(tag, {class: cls}, text);
const document = {addEventListener() {}}, listedIn = (m, t) => m.state !== "fired" || t === "b";  // team b is archived
const over = {teams: [{id: "a", name: "A", members: []}, {id: "b", name: "B", archived: "2026-01-01", members: []}, {id: "c", name: "C", members: []}]};
let pageN = 99, showMore;
const byFolder = ts => [["", ts]], paged = (id, key, items, draw, redraw) => (showMore = redraw, items.slice(0, pageN).map(draw)), history = {replaceState() {}};
const mention = (name, text, team) => `<${team}/${name}>`, mentions = s => s;
const logs = {a: "# Team log\n- 2026-01-01 lead: a1\n- 2026-01-03 qa: a3\ncontinued\n  - more", b: "- 2026-01-02 lead: b2, ask @qa"};
let calls = 0;
const poll = fn => () => fn();
const api = async (url, body, t) => { calls++; if (t === "c") throw new Error("boom"); return url === "/api/journal" ? {text: logs[t]} : [{name: "lead", display: "lead", state: "fired"}, ...t === "a" ? [{name: "qa", display: "qa", state: "active"}] : []]; };
""" + page_assistant(page_text()) + src[src.index("// ---------- activity page"):src.index("// ---------- live page")] + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const shown = () => $("journal").kids.flat().map(li => li.props.class === "day" ? "--" : text(li));
const options = id => $(id).kids.map(text);
(async () => {
  await loadJournal();
  const out = [options("a-team"), shown(), options("a-who"), $("a-note").textContent];
  $("a-who").value = "lead"; drawJournal(); out.push(shown());
  journalTeam = "b"; $("a-who").value = ""; drawJournal(); out.push(shown(), options("a-who"));
  journalTeam = ""; $("a-who").value = "qa"; drawJournal(); out.push(shown());
  $("a-mode").value = "named"; drawJournal(); out.push(shown());
  $("a-who").value = ""; journalTeam = "nope"; drawJournal(); out.push($("a-note").textContent, shown().length);
  calls = 0; journalTeam = "b"; showJournal(false); out.push(shown(), calls);  // a filter change: at once, from what is loaded
  showJournal(true); out.push(calls);
  await new Promise(setImmediate); calls = 0; over.teams.push({id: "d", name: "D", members: []}); journalTeam = "d"; showJournal(false);
  out.push(shown(), calls);  // a new team: nothing of another team's meanwhile, and it loads
  const rows = () => $("journal").kids.flat().filter(li => li.props.class !== "day");
  $("journal").querySelectorAll = () => rows().map(li => ({querySelector: () => li.kids[0]}));
  journalTeam = ""; $("a-who").value = ""; pageN = 1; drawJournal(); pageN = 3; showMore(); out.push([rows().length, focused === rows()[1].kids[0]]);  // Show more: the first new line
  console.log(JSON.stringify(out));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        a3, b2, a1 = "A<a/qa>: a3\ncontinued\n  - more", "B (archived)<b/lead>: b2, ask @qa", "Alead: a1"  # an entry keeps its lines; a fired lead of a live team has no author chip
        every = ["--", a3, "--", b2, "--", a1]  # by day
        self.assertEqual(out, [
            ["Everyone", "A", "B (archived)", "C"], every,
            ["All members", "qa", "lead (fired)"], "Not loaded: C (boom)",
            ["--", b2],  # the lead of the archived team only: a live team's fired lead is not offered
            ["--", b2], ["All members", "lead (fired)"],
            ["--", a3],  # by an author: the whole entry
            ["--", a3, "--", b2],  # mentioning: also in a team that has no such member
            'No team "nope": showing all teams. Not loaded: C (boom)', 6,
            ["--", b2], 0, 6,
            ["Loading…"], 8, [3, True]])

    def test_page_dashboard_tapes_list_only_members_active_in_the_last_24_hours(self):
        page = page_text()
        self.assertIn('all.filter(m => m.tape.some(Boolean) || m.state === "working" || m.state === "queued")', page)
        self.assertIn("Nobody worked in the last 24 hours.", page)

    def test_page_dashboard_cuts_the_tapes_to_eight_and_shows_the_tokens_card(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        js = """
const h = (tag, props, ...kids) => ({ tag, props: props || {}, kids: kids.flat(Infinity).filter(k => k != null && k !== false) }), el = (t, c, x) => h(t, { class: c }, x);
const box = h("div"); box.replaceChildren = (...k) => { box.kids = k; };
const $ = () => box, keepFocus = (v, f) => f(), st = () => null, ago = () => "13 min ago", stamp = String, time = String, feedTime = String, usd = String, tok = String;
const CLI_NAMES = { claude: "Claude", codex: "Codex" }, modelLabel = (c, m) => "M-" + m, teamOf = id => over.teams.find(t => t.id === id);
const stalled = () => null, span = String, agoShort = () => ago().replace(/ ago$/, ""), meter = () => h("meter"), spendText = () => "$", planCard = () => null, nextCard = () => null, ESTIMATE = "";
let needs = [];
const needsYou = () => needs;
// m0 is the newest, m9 the oldest and working: it stays, m7 goes
const member = i => ({ name: "m" + i, display: "m" + i, state: i === 9 ? "working" : "idle", last: "2026-01-0" + (9 - i), tape: ["d"], queued: 0 });
const team = (id, week_usd, more) => ({ id, name: id, week_usd, members: [], cap_usd: null, cap_tokens: null, total: { cost_usd: 100, tokens_in: 1, tokens_out: 2 }, ...more });
const row = (cli, model, t, member, n, c) => ({ cli, model, team: t, member, new: n, cached: c });
const over = { now: "2026-01-10T00:00:00Z", feed: [], days: ["2026-01-04", "2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09", "2026-01-10"], today: {},
  tokens: [row("claude", "m1", "a", "m0", [0, 0, 0, 0, 0, 10, 5], [0, 0, 0, 0, 0, 100, 50]), row("claude", null, "a", "m1", [0, 0, 0, 0, 0, 2, 1], [0, 0, 0, 0, 0, 0, 0]), row("codex", "g", "b", "x", [0, 0, 0, 0, 0, 3, 0], [0, 0, 0, 0, 0, 0, 0])], teams: [
  team("quiet", null), team("old", 9, { archived: "x" }), team("a", 1, { members: [...Array(10).keys()].map(member) }), team("b", 2), team("c", 3), team("d", 4), team("e", 5, { cap_usd: 200 }), team("f", 6), team("broken", undefined, { unreadable: true })] };
""" + page_assistant(page) + page[page.index("// The server's flat token list"):page.index("const tok = n =>")] + page[page.index("const tokOpen"):page.index("function drawTeams() {")] + """
const all = (n, f) => (typeof n === "string" ? [] : [...(f(n) ? [n] : []), ...n.kids.flatMap(k => all(k, f))]);
const cls = c => all(box, n => n.props.class === c), text = n => typeof n === "string" ? n : n.kids.map(text).join("");
const read = () => ({ tapes: cls("tape-row").map(r => r.props["data-k"].split("/")[1]), more: cls("allrow").map(text),
  total: text(cls("total")[0]), bars: cls("bars")[0].kids.map(b => b.props.style), zero: cls("bars")[0].kids.map(b => b.props.class.includes("zero")), models: cls("tk tk-mod").length, members: cls("tk tk-m").map(text), count: ["count", "count bad"].map(c => cls(c).length), when: cls("when").map(text) });
needs = [{ st: "needs", t: { id: "a", name: "a" }, m: { name: "m0" }, when: "t" }];
drawDash(); const first = read();
needs[0].st = "failed";
cls("allrow")[0].props.onclick();
console.log(JSON.stringify([first, read()]));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        first, opened = json.loads(res.stdout)
        self.assertEqual(first["tapes"], ["m9", "m0", "m1", "m2", "m3", "m4", "m5", "m6"])
        self.assertEqual((first["more"], opened["more"], len(opened["tapes"])), (["Show all 10"], ["Show fewer"], 10))
        # the Tokens card: the week's new tokens with the cached ones in brackets, a bar a day, a row per model
        self.assertIn("21", first["total"])
        self.assertIn("(+150 cached)", first["total"])
        self.assertEqual((len(first["bars"]), first["models"]), (7, 3))
        self.assertEqual(first["zero"], [True] * 5 + [False] * 2)  # no turns: the slot stays, nothing is drawn
        self.assertEqual((first["count"], opened["count"], first["when"]), ([1, 0], [0, 1], ["13 min"]))

    def test_page_tokens_are_the_new_ones_with_the_cached_beside_and_no_dollars_in_the_chat_header(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        js = "const tok = n => n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : String(n);" + page[page.index("// The server's flat token list"):page.index("const tok = n =>")] + """
const rows = [{ new: [0, 5e6, 1e6], cached: [0, 500e6, 40e6] }, { new: [0, 0, 6.4e6], cached: [0, 0, 0] }];
console.log(JSON.stringify([tokText(tokSum(rows)), tokText(tokSum(rows, 2)), tokText(tokSum([]))]));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), ["12.4M (+540.0M cached)", "7.4M (+40.0M cached)", "0"])
        self.assertIn("today ${tok(tokSum(mine, 6).n)}", page)
        self.assertNotIn("tokens, $", page)

    def test_page_dashboard_tape_scale_labels_keep_their_spacing(self):
        css = (ROOT / "app.css").read_text()
        self.assertRegex(css, r"\.tape-scale div \{[^}]*gap: 8px; white-space: nowrap;")  # '15:33', '03:33', 'now' ran together at a narrow card

    def test_page_dashboard_feed_shows_only_the_short_date_for_older_entries(self):
        page = page_text()
        self.assertIn("feedTime(e.ts)", page)
        feed = page[page.index("function feedTime(ts) {"):page.index("function drawDash(")]
        self.assertNotIn("year", feed)  # a previous-year date would overflow the phone-width column

    def test_page_has_no_dollar_code_and_no_daily_limit(self):
        page = page_text()
        for gone in ("usd(", "ESTIMATE", "spendText", "capText", "capTokens", "usdHelps", "cap_usd", "cap_tokens", "cost_usd", "by_member", "spend cap"):
            self.assertNotIn(gone, page)
        for gone in ("cap_day", "Daily token limit", "daily limit", "capUsed", "spendUnknown", "overNote"):
            self.assertNotIn(gone, page)  # the team's daily limit is gone from the page

    def test_page_never_opens_or_lists_a_fired_members_chat_in_a_live_team(self):
        page = page_text()
        self.assertIn('const listedIn = (m, t) => m.state !== "fired" || !!teamOf(t)?.archived;', page)
        self.assertIn("const listed = m => listedIn(m, team);", page)  # one parameter: members.filter(listed) passes an index
        self.assertIn("if (want && !listed(want)) current && history.replaceState(", page)  # the router: a fired member's link keeps the shown chat and its URL
        self.assertIn('if (want && (want.state !== "fired" || teamOf(team))) {', page)  # a fired one is dropped once the team's archived state is known, not kept for a rehire
        self.assertIn("${t.members.map(m => m.name)}", page)  # Activity reloads when someone is hired or fired
        self.assertIn("members.some(m => m.name === current && listed(m))", page)
        self.assertIn('(list.value || []).filter(m => m.state !== "fired" || t.archived)', page)  # Activity: no chip, no filter entry
        self.assertIn("...t.members.map(m => ({ m, t, href: `#/teams/${t.id}/chat/${m.name}`", page)  # Go to or message…: the overview's active members only
        self.assertNotIn("firedOpen", page)
        self.assertNotIn('"Fired"', page)  # the tree's group is gone

    def test_page_settings_groups_hold_every_field(self):
        page = page_text()
        keys = re.findall(r'^  \["(\w+)", "', page[page.index("const FIELDS = ["):page.index("const nLines")], re.M)
        groups = page[page.index("const GROUPS = ["):page.index("// The inputs by key")]
        self.assertGreaterEqual(len(keys), 10)
        for k in keys + ["name"]:
            self.assertEqual(groups.count(f'"{k}"'), 1, k)  # in exactly one folded group, on both pages

    # The Assistant tab holds all its settings; the team form's fields without folder, repo, groups; model and effort go through the member calls.
    ASST_TAB = r"""
const sandbox = (on) => ({ allow_domains: on ? "github.com" : "" });
modelList = { cli: { claude: { default: { id: "opus-x", name: "Opus 5.5", effort: "high" }, models: [{ id: "opus-x", alias: "opus", name: "Opus 5.5", effort: "high", efforts: ["low", "high"] }, { id: "son-x", alias: "sonnet", name: "Sonnet 5.5", effort: "medium", efforts: ["low", "medium", "high"] }] } } };
effortList = { claude: ["low", "medium", "high"], codex: [] };
const settings = { name: "Sam", character: "Calm.", context: "# Shared context for every member\n", lead_instructions: "Short.", autocompact: "", sandbox: "off", allow_domains: "", unsandboxed: "", mcp: "" };
const base = fake.answer, posted = [];
fake.answer = (url, body) => url.startsWith("/api/settings") && !body ? settings : url.startsWith("/api/mcp") ? [{ name: "git", source: "user" }]
  : url === "/api/archive" ? (old = true, posted.push([url, body]), { notes: [] }) : url === "/api/restore" ? (old = false, posted.push([url, body]), {})
  : body ? (posted.push([url, body]), {}) : base(url, body);
const open = async hash => { location.hash = hash; route(); await fake.settle(); };
const form = () => $("asst-form");
const vals = () => ["as-name", "as-character", "as-lead_instructions", "as-model", "as-effort"].map(id => $(id).value);
const opts = id => [...$(id).options].map(o => o.textContent);
const out = {};
await loadOverview(); await fake.settle();
"""

    def test_page_assistant_tab_holds_its_whole_form_and_saves_only_what_changed(self):
        out = self.page(self.ASST_PAGE + self.ASST_TAB + r"""
await open("#/settings/assistant");
out.groups = [...form().querySelectorAll("summary b")].map(e => e.textContent);
out.missing = ["as-folder", "as-repo", "as-base", "as-template", "as-context", "as-sandbox", "as-allow_domains", "as-unsandboxed"].filter(id => $(id));  // the team form's, not here
out.fields = vals();
// Advanced is closed and holds Auto-compact
const adv = form().querySelector("details.adv");
out.adv = [adv.open, [...adv.querySelectorAll("input")].map(e => e.id), adv.contains($("as-name"))];
out.menus = [opts("as-model"), opts("as-effort")];
out.summary = [...form().querySelectorAll(".grp > summary")].map(e => e.textContent);
// Instructions are in the first card, with the name and character
out.card = [...$("as-card").children].map(e => e.querySelector("textarea, input").id);
$("as-autocompact").value = "50000"; $("as-model").value = "sonnet"; $("as-effort").value = "low"; $("as-name").value = "Pip";
await form().onsubmit({ preventDefault() {} }); await fake.settle();
out.saved = posted.splice(0);
out.asked = fake.asked.filter(a => a[1]).map(a => [a[0], a[1]]);
// nothing changed: nothing sent
fake.asked.length = 0; await open("#/settings/assistant");
fake.asked.length = 0; await form().onsubmit({ preventDefault() {} }); out.again = fake.asked.filter(a => a[1]);
return out;""")
        self.assertEqual(out["groups"], ["Runs on", "Limits", "MCP servers"])
        self.assertEqual(out["missing"], [])
        self.assertEqual(out["fields"], ["Sam", "Calm.", "Short.", "", ""])
        self.assertEqual(out["adv"], [False, ["as-autocompact"], False])
        self.assertEqual(out["menus"], [["Default (Opus 5.5)", "Opus 5.5", "Sonnet 5.5"], ["Default (high)", "low", "high"]])
        self.assertEqual(out["card"], ["as-name", "as-character", "as-lead_instructions"])
        self.assertEqual(out["summary"], ["Runs onClaude, default model", "Limitsdefault", "MCP serversall servers"])
        self.assertEqual(out["saved"], [["/api/settings", {"team": "assistant", "name": "Pip", "autocompact": "50000"}], ["/api/model", {"team": "assistant", "name": "lead", "model": "sonnet"}], ["/api/effort", {"team": "assistant", "name": "lead", "effort": "low"}]])
        self.assertEqual(out["again"], [])

    def test_page_assistant_tab_moves_its_context_into_the_instructions_when_saved(self):
        out = self.page(self.ASST_PAGE + self.ASST_TAB + r"""
const note = () => [...form().querySelectorAll("small")].find(e => e.textContent.startsWith("Team context is now")).hidden;
const was = fake.answer; fake.answer = (url, body) => { if (url.startsWith("/api/settings") && body) Object.assign(settings, body); return was(url, body); };  // the server keeps what it was sent
const save = async () => { posted.length = 0; await form().onsubmit({ preventDefault() {} }); await fake.settle(); return posted.splice(0); };
// only the default heading: no field, no note, nothing to send
await open("#/settings/assistant");
out.heading = [$("as-context"), note(), $("as-lead_instructions").value, await save()];
// context somebody wrote: after the instructions, with the note; Save sends the box and an empty context together, once
settings.context = "# Shared context for every member\n\nOld team text"; await open("#/settings/assistant"); await fake.settle();
out.prefilled = [note(), $("as-lead_instructions").value];
out.saved = await save();
out.after = [note(), $("as-lead_instructions").value, settings.context, await save()];
// an edit of the box goes along; a first line that only starts like the heading is text; no instructions yet: just the context
settings.context = "# Shared context for every member, mine\nLine two"; settings.lead_instructions = ""; await open("#/settings/assistant"); await fake.settle();
out.lookalike = $("as-lead_instructions").value;
$("as-lead_instructions").value = "Rewritten."; $("as-lead_instructions").oninput?.(); out.edited = await save();
settings.context = "Plain text"; await open("#/settings/assistant"); await fake.settle(); out.plain = $("as-lead_instructions").value;
return out;""")
        self.assertEqual(out["heading"], [None, True, "Short.", []])
        self.assertEqual(out["prefilled"], [False, "Short.\n\nOld team text"])
        self.assertEqual(out["saved"], [["/api/settings", {"team": "assistant", "lead_instructions": "Short.\n\nOld team text", "context": ""}]])
        self.assertEqual(out["after"], [True, "Short.\n\nOld team text", "", []])
        self.assertEqual(out["lookalike"], "# Shared context for every member, mine\nLine two")
        self.assertEqual(out["edited"], [["/api/settings", {"team": "assistant", "lead_instructions": "Rewritten.", "context": ""}]])
        self.assertEqual(out["plain"], "Rewritten.\n\nPlain text")

    def test_page_assistant_tab_effort_menu_follows_the_model_and_a_cli_switch_drops_unsaved_picks(self):
        out = self.page(self.ASST_PAGE + self.ASST_TAB + r"""
modelList.cli.codex = { default: { id: "gpt-a", name: "GPT A", effort: "low" }, models: [{ id: "gpt-a", name: "GPT A", effort: "low", efforts: ["low", "xhigh"] }] };
const efforts = () => opts("as-effort");
await open("#/settings/assistant");
out.start = efforts();
$("as-model").value = "sonnet"; $("as-model").onchange(); out.sonnet = [efforts(), $("as-effort").value];  // its levels and its default
$("as-effort").value = "low"; $("as-model").value = "opus"; $("as-model").onchange(); out.kept = [efforts(), $("as-effort").value];  // low is in both menus: kept
$("as-effort").value = "low"; $("as-model").value = "sonnet"; $("as-model").onchange(); $("as-effort").value = "medium"; $("as-model").value = "opus"; $("as-model").onchange(); out.dropped = $("as-effort").value;  // medium is no level of opus (its default)
$("as-effort").value = "high"; $("as-model").value = "sonnet"; $("as-model").onchange(); const hi = $("as-effort").value;
$("as-model").value = "opus"; $("as-model").onchange(); const back = $("as-effort").value;
$("as-effort").value = ""; $("as-model").value = "sonnet"; $("as-model").onchange();
out.explicit = [hi, back, $("as-effort").value, $("as-effort").options[0].textContent];
// another window switches the CLI: the pending Claude picks are gone, the menus are Codex's, and a save sends nothing
$("as-model").value = "sonnet"; $("as-effort").value = "low";
teamOf("assistant").members[0].cli = "codex"; drawAsst();
out.codex = [opts("as-model"), efforts(), $("as-model").value, $("as-effort").value];
fake.asked.length = 0; await form().onsubmit({ preventDefault() {} }); out.sent = fake.asked.filter(a => a[1]);
return out;""")
        self.assertEqual(out["start"], ["Default (high)", "low", "high"])
        self.assertEqual(out["sonnet"], [["Default (medium)", "low", "medium", "high"], ""])
        self.assertEqual(out["kept"], [["Default (high)", "low", "high"], "low"])
        self.assertEqual(out["explicit"], ["high", "high", "", "Default (medium)"])  # an explicit level stays across models; a default one follows the model
        self.assertEqual(out["dropped"], "")
        self.assertEqual(out["codex"], [["Default (GPT A)", "GPT A"], ["Default (low)", "low", "xhigh"], "", ""])
        self.assertEqual(out["sent"], [])

    def test_page_assistant_save_pressed_before_a_cli_switch_never_saves_the_model_onto_the_new_cli(self):
        out = self.page(self.ASST_PAGE + self.ASST_TAB + r"""
modelList.cli.codex = { default: { id: "gpt-a", name: "GPT A" }, models: [{ id: "gpt-a", name: "GPT A" }] };
let serverCli = "claude"; const was = fake.answer;
fake.answer = (url, body) => url.startsWith("/api/members") && !body ? [{ ...sams(), cli: serverCli }] : was(url, body);
await open("#/settings/assistant");
$("as-autocompact").value = "50000"; $("as-model").value = "sonnet";
const done = form().onsubmit({ preventDefault() {} });  // the settings go first: the CLI is switched while they are on their way
serverCli = "codex"; teamOf("assistant").members = [{ ...teamOf("assistant").members[0], cli: "codex" }]; drawAsst();
await done; await fake.settle();
return [posted.filter(p => p[0] === "/api/model"), $("as-err").textContent];""")
        self.assertEqual(out, [[], "lead switched to Codex: nothing was saved"])

    def test_page_assistant_turns_off_and_on_from_its_tab_and_is_listed_nowhere_while_off(self):
        out = self.page(self.ASST_PAGE + self.ASST_TAB + r"""
await open("#/settings/assistant");
const zone = () => [$("asst-offzone").hidden, form().hidden, $("asst-off").hidden, $("asst-off").textContent];
out.on = [zone(), $("asst-offbtn").textContent];
$("asst-offbtn").click(); out.armed = [$("asst-offbtn").textContent, posted.length];  // the first press asks
$("asst-offbtn").click(); $("asst-offbtn").click(); $("asst-offbtn").click(); await fake.settle();  // a double press sends one request
out.off = [zone(), posted.splice(0), [...$("rail-asst").querySelectorAll("a")].map(a => [a.textContent, a.getAttribute("href")]), $("rail-teams").querySelectorAll(".archived").length];
out.teams = (view = "teams", drawTeams(), $("v-teams").textContent.includes("Sam"));
teamOf("assistant").turned_off = true; view = "settings"; drawAsst(); out.marked = $("asst-off").textContent; delete teamOf("assistant").turned_off;
view = "settings";
$("asst-on").click(); $("asst-on").click(); await fake.settle();
out.back = [zone(), posted.splice(0), $("rail-asst").querySelectorAll("a").length];
return out;""")
        self.assertEqual(out["on"], [[False, False, True, ""], "Turn off"])
        self.assertEqual(out["armed"], ["Turn off? Click again", 0])
        self.assertEqual(out["off"][0], [True, True, False, "Sam is off. Turn on brings it back with its chat and files, as a new conversation. Turn on"])  # archived before Turn off existed
        self.assertEqual(out["marked"], "Sam is off. Turn on continues the same conversation; nothing was deleted. Turn on")
        self.assertEqual(out["off"][1:], [[["/api/archive", {"team": "assistant"}]], [["SamTurned off", "#/settings/assistant"]], 0])  # its row's place leads to the tab; no Archived group
        self.assertFalse(out["teams"])
        self.assertEqual(out["back"], [[False, False, True, ""], [["/api/restore", {"team": "assistant"}]], 1])

    def test_page_assistant_team_forms_are_the_tab(self):
        out = self.page(self.ASST_PAGE + self.ASST_TAB + r"""
await open("#/settings/assistant");
for (const t of ["settings", "hire"]) { location.hash = `#/teams/assistant/${t}`; route(); out[t] = [location.hash, view]; }
return out;""")
        self.assertEqual((out["settings"], out["hire"]), (["#/settings/assistant", "settings"], ["#/settings/assistant", "settings"]))

    def test_page_assistant_chat_has_one_details_part_no_star_and_no_folder_or_members_in_the_hint(self):
        out = self.page(self.ASST_PAGE + r"""
modelList = { cli: {} };
const base = fake.answer;
const usage = { lead: { turns: 2, tokens_in: 1000, tokens_out: 500, cost_usd: 1.5 } };
fake.answer = (url, body) => /^\/api\/(pins|topics)/.test(url) ? [] : url.startsWith("/api/log") ? { entries: [], more: false }
  : url.startsWith("/api/overview") ? (o => (o.teams.forEach(t => { t.by_member = usage; }), o))(base(url, body)) : base(url, body);
const lookAt = async (hash, late) => {  // late: the overview comes after the chat was drawn
  location.hash = hash; route(); await fake.settle(); await loadMembers(); await fake.settle();
  if (late) { await loadOverview(); await fake.settle(); await loadMembers(); await fake.settle(); }
  fit();
  const insp = $("insp-member");
  return { head: $("insp-mh").textContent, team: $("insp-team").hidden, facts: $("t-facts").parentNode.id, set: $("insp-set").parentNode.id,
    rows: [...insp.querySelectorAll("dt")].map(e => e.textContent), star: $("t-fav").hidden, hint: ($("msg").clientWidth = 600, fit(), $("msg").placeholder), short: ($("msg").clientWidth = 300, fit(), $("msg").placeholder),
    under: [...$("under").children].map(e => e.textContent), status: ($("lead-status").querySelector(".shead") || {}).textContent, own: insp.classList.contains("own"), dz: $("dzone").hidden };
};
innerWidth = 1200;
const out = { asst: await lookAt("#/teams/assistant/chat/lead", true) };
out.team = await lookAt("#/teams/web/chat/lead");
out.again = await lookAt("#/teams/assistant/chat/lead");
old = true; await loadOverview(); out.gone = location.hash;  // turned off while its chat is open: its tab is the one place for it
return out;""")
        a = out["asst"]
        self.assertEqual((a["head"], a["team"], a["facts"], a["set"], a["own"]), ("About SamSettings", True, "insp-member", "insp-mh", True))
        self.assertEqual(a["rows"], ["Runs on", "Tokens", "Sandbox", "Usage"])
        self.assertEqual((a["star"], a["dz"]), (True, True))
        self.assertEqual(a["hint"], "Message (Enter sends, Shift+Enter new line, / skills; paste or drop files)")
        self.assertEqual(a["short"], "Message (/ skills)")
        self.assertEqual(a["under"], ["no sandbox"])
        self.assertEqual(a["status"][:6], "Status")
        t = out["team"]  # a team's are as before
        self.assertEqual((t["head"], t["team"], t["facts"], t["set"], t["own"]), ("This member", False, "insp-team", "insp-th", False))
        self.assertEqual(t["rows"], ["Runs on", "Folder", "Tokens"])
        self.assertFalse(t["star"])
        self.assertIn("@ members", t["hint"] + t["short"])
        self.assertEqual(t["status"][:11], "Team status")
        self.assertEqual(out["again"], a)
        self.assertEqual(out["gone"], "#/settings/assistant")

    def test_page_settings_mcp_field_reads_and_writes_the_mcp_setting(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        js = r"""
const made = [], mk = tag => made[made.push({ tag, attrs: {}, kids: [], _c: false, disabled: false, value: "",
  get checked() { return this._c; }, set checked(v) { if (v && this.attrs.type === "radio") made.forEach(r => { if (r.attrs.name === this.attrs.name) r._c = false; }); this._c = v; },
  setAttribute(k, v) { this.attrs[k] = v; if (k === "checked") this.checked = true; if (k === "disabled") this.disabled = true; if (k === "value") this.value = v; },
  append(...k) { this.kids.push(...k); }, replaceChildren(...k) { this.kids = k; }, setCustomValidity(m) { this.invalid = m; }, dispatchEvent(e) { this.sent = e.type; },
  querySelectorAll(sel) { return all(this).filter(e => e.tag === "input" && match(e, sel)); }, querySelector(sel) { return this.querySelectorAll(sel)[0] || null; } }) - 1];
const all = (e, out = []) => { for (const k of e.kids || []) if (k && typeof k !== "string") { out.push(k); all(k, out); } return out; };
const match = (e, sel) => sel.replace(":not(:disabled)", "[enabled]").split(/(?=\[|:)/).slice(1).every(p => p === ":checked" ? e.checked : p === "[enabled]" ? !e.disabled
  : p.startsWith("[type=") ? e.attrs.type === p.slice(6, -1) : p.startsWith("[value=") ? e.value === p.slice(7, -1) : true);
const document = { createElement: mk }, text = e => typeof e === "string" ? e : (e.kids || []).filter(Boolean).map(text).join(" ");
""" + page[page.index("function h("):page.index("\n}\n", page.index("function h(")) + 3] + page[page.index("const el = "):page.index("\n", page.index("const el = ")) + 1] \
    + page[page.index("const nLines"):page.index("\n", page.index("const nLines")) + 1] \
    + page[page.index("let mcpList = [], asstMcp = [];"):page.index("const setField = ")] + r"""
const GROUPS = [""" + re.search(r'^  (\["MCP servers".*\]),$', page, re.M).group(1) + r"""], sum = GROUPS[0][3];
mcpList = [{ name: "alpha", source: "user" }, { name: "beta", source: "project" }, { name: "claude.ai Docs", source: "claude.ai" }];
const f = mcpField("s-mcp", "Servers", "help"), w = f.kids[2], radio = v => w.querySelector(`input[value=${v}]`);
const rows = () => all(w).filter(e => e.attrs.type === "checkbox").map(e => [e.value, e.checked, e.disabled]);
const out = { start: [w.value, sum({ mcp: w.value })] };
w.value = "alpha\ngone"; out.only = [w.value, rows(), sum({ mcp: w.value }), text(w).includes("not found"), text(w).includes("only with All servers")];
w.value = "none"; out.none = [w.value, radio("none").checked, rows().filter(r => r[1]).length, sum({ mcp: w.value })];
radio("none").checked = false; radio("only").checked = true; radio("only").oninput(); out.picked = [w.value, sum({ mcp: w.value })];
w.querySelectorAll("input:checked").forEach(i => { if (i.attrs.type === "checkbox") i.checked = false; }); out.empty = w.value;
w.value = ""; out.all = [w.value, radio("all").checked];
// a stored order reads back unchanged after /api/mcp lists them the other way round, new picks go after
w.value = "beta\nalpha"; mcpList = [...mcpList].reverse(); w.value = w.value; out.order = w.value;
mcpList.push({ name: " ", source: "user" }, { name: "x-y", source: "local" }); w.value = w.value;
w.querySelectorAll("input").forEach(i => { if (i.value === "x-y") i.checked = true; }); out.added = w.value;
// a name the server would refuse (" " trims to "" = every server) is greyed out and never auto-checked
w.value = ""; radio("all").checked = false; radio("only").checked = true; radio("only").oninput(); out.bad = [w.value, rows().find(r => r[0] === " ")];
mcpList = []; const n = mcpField("n-mcp", "Servers", "help").kids[2]; n.value = "x"; out.newTeam = all(n).filter(e => e.attrs.type === "checkbox").map(e => e.value);
const add = n.kids[2]; add.value = "y, bad name\nz,x"; add.onchange(); out.typed = [n.value, add.value, n.kids[3].textContent, add.invalid, n.sent];
n.value = n.value; out.redrawn = [add.value, add.invalid];  // the /api/mcp list arriving redraws: refused text left keeps its error
add.value = "github"; add.onchange(); out.fixed = [n.value, add.invalid, n.kids[3].textContent];
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["start"], ["", "all servers"])
        # a stored name /api/mcp no longer lists stays checked; claude.ai connectors can't be picked
        self.assertEqual(out["only"], ["alpha\ngone", [["alpha", True, False], ["gone", True, False], ["beta", False, False], ["claude.ai Docs", False, True]], "2 servers", True, True])
        self.assertEqual(out["none"], ["none", True, 0, "no servers"])
        self.assertEqual(out["picked"], ["alpha\nbeta", "2 servers"])  # Only these starts from every server it can pick
        self.assertEqual(out["empty"], "none")  # nothing checked must not read as "" (every server)
        self.assertEqual(out["all"], ["", True])
        self.assertEqual(out["newTeam"], ["x"])
        # typed names join the picks and the summary hears of it; what the rule refuses stays in the box, named, and blocks the form
        bad = "Not a server name: bad name. Use letters, digits, - and _ only."
        self.assertEqual(out["typed"], ["x\ny\nz", "bad name", bad, bad, "input"])
        self.assertEqual(out["redrawn"], ["bad name", bad])
        self.assertEqual(out["fixed"], ["x\ny\nz\ngithub", "", ""])
        self.assertEqual(out["order"], "beta\nalpha")
        self.assertEqual(out["added"], "beta\nalpha\nx-y")
        self.assertEqual(out["bad"], ["beta\nalpha\nx-y", [" ", False, True]])
        self.assertIn('api("/api/mcp", undefined, t)', page)

    def test_page_new_team_create_waits_for_a_pending_template(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("let tplSeq = 0;"):page.index("});", page.index("let tplSeq = 0;")) + 3]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", hidden: false, button: { disabled: false }, querySelector() { return this.button; }, selectedOptions: [{ hasAttribute: () => false }] };
const FIELDS = [["mcp"]], setField = (id, v) => { $(id).value = v ?? ""; }, refresh = () => {}, drawTplMembers = () => {}, disarm = () => {}, guard = f => f, held = [];
const lock = (on, ...ids) => ids.forEach(id => { $(id).querySelector(".primary").disabled = on; });
let tplMembers = null;
const api = url => new Promise(ok => held.push({ url, ok }));
""" + code + """
const tick = () => new Promise(r => setTimeout(r));
(async () => {
  const out = {};
  $("n-template").value = "a"; const a = $("n-template").onchange(); out.pending = $("new-form").button.disabled;
  $("n-template").value = "b"; const b = $("n-template").onchange();
  held[1].ok({ settings: { mcp: "none" }, members: null }); await b; out.b = [$("n-mcp").value, $("new-form").button.disabled];
  held[0].ok({ settings: { mcp: "" }, members: null }); await a; out.lateA = [$("n-mcp").value, $("new-form").button.disabled];
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # Create can't send the fields from before the pick; an older pick answering late changes nothing
        self.assertEqual(out, {"pending": True, "b": ["none", False], "lateA": ["none", False]})

    def test_page_new_team_marks_template_members_whose_cli_is_off(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page_model_names(page) + page[page.index("const cliOk = "):page.index("async function loadTemplates")] + 'tplMembers = [{ name: "c", cli: "codex" }, { name: "k", cli: "claude", model: "claude-opus-5-5" }];\n'
        js = """
const box = { kids: [], replaceChildren(...k) { this.kids = k; }, append(...k) { this.kids.push(...k); } }, $ = () => box;
const h = (tag, p, ...k) => k.flat().filter(x => x != null && x !== false).map(x => typeof x === "string" ? x : x.join ? x.join("") : x).join(""), el = (t, c, x) => x;
const permTag = () => "", first = r => r || "";
let cfg, modelList = { cli: {} };
""" + code + """
const out = [];
for (const c of [{ codex: { on: false }, claude: { on: true } }, { codex: { on: true, installed: false }, claude: { on: true, installed: true } }, { codex: { on: true } },
  { codex: { on: false }, claude: { on: false } }, { codex: { on: false }, claude: { on: true, installed: false } }, {}]) { cfg = c; drawTplMembers(); out.push(box.kids); }
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        mark = "codex → Claude (off)"
        self.assertIn(mark, out[0][0]); self.assertNotIn("→", out[0][1])  # only the codex member
        self.assertIn("claude Opus 5.5", out[0][1])  # the name, not the id
        self.assertIn("codex → Claude (not installed)", out[1][0])  # on but its binary missing: new_team moves it too
        for o in out[2:]:  # codex on, both off or claude not installed (creation refused), config not loaded: no mark
            self.assertNotIn("→", "".join(o))
        # a config arriving after the template pick redraws the members; opening New team reloads it
        load = page[page.index("let cfgLast"):page.index("function hireClis")]
        js2 = js.split("const out = [];")[0] + "let effortList, cfgSent = 0, cfgLoad = 0; const paintUpdDot = () => {};\nconst api = u => Promise.resolve(u === \"/api/config\" ? { codex: { on: false } } : {});\n" + load + """
cfg = {}; drawTplMembers(); const before = box.kids.join(""); loadCfg().then(() => console.log(JSON.stringify([before, box.kids.join("")])));
"""
        before, after = json.loads(subprocess.run(["node", "-e", js2], capture_output=True, text=True, check=True).stdout)
        self.assertNotIn("→", before); self.assertIn(mark, after)
        self.assertIn("poll(loadCfg)()", page[page.index("async function drawNewTeam"):page.index("let tplSeq")])

    def test_page_save_as_template_keeps_the_team_and_name_it_was_clicked_with(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index('$("tpl-form").onsubmit'):page.index('$("settings-form").onsubmit')]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", textContent: "", querySelectorAll: () => [{ value: "ann" }] };
let team = "a", tplNames = [], job, sent; const guard = f => f, tplLabel = () => {};
const tplWrite = j => new Promise(r => { job = () => r(j()); }), api = (u, body, t) => (sent = [u, body, t], Promise.resolve({ name: body.name }));
""" + code + """
$("tpl-name").value = "kit"; const done = $("tpl-form").onsubmit({ preventDefault() {} });
team = "b"; $("tpl-name").value = "other"; job(); done.then(() => console.log(JSON.stringify(sent)));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["/api/template-save", {"name": "kit", "members": ["ann"]}, "a"])

    def test_page_template_editor_builds_the_put_body_and_saves_one_at_a_time(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("let tplList = []"):page.index("async function openTpl")]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", hidden: true, textContent: "", children: [], querySelector: () => els.btn ??= { textContent: "" }, replaceChildren(...k) { this.children = k; }, append() {} };
const FIELDS = [["context"], ["repo"], ["base"], ["autocompact"], ["sandbox"]], values = p => Object.fromEntries(FIELDS.map(([k]) => [k, $(p + k).value]));
const h = () => ({}), el = h, held = [], lists = [];
const api = (u, body) => new Promise((ok, no) => held.push({ u, body, ok, no })), poll = f => () => lists.push(1), location = { hash: "#/settings/templates/web-app" }, history = { replaceState: (_, __, u) => held.url = location.hash = u };
""" + code + """
const tick = () => new Promise(r => setTimeout(r));
const row = m => { const r = { querySelector: s => r.f[s.slice(8, -1)], f: {} };
  for (const [k, v] of Object.entries(m)) r.f[k] = k === "permanent" ? { checked: v } : { value: v }; return r; };
const save = () => { ed.next = tplBody(ed); if (!ed.busy) { const e = ed; e.busy = true; tplWrite(() => tplSave(e)); } };  // as the editor's onsubmit
(async () => {
  const out = {};
  $("e-context").value = "ctx"; $("e-repo").value = ""; $("e-base").value = ""; $("e-autocompact").value = "5"; $("e-sandbox").value = "on"; $("e-name").value = " Web app ";
  $("e-mems").children = [row({ name: " dev ", role: "codes", cli: "codex", model: " o3 ", effort: "", groups: "a, b,,", permanent: true, icon: "" })];
  // settings the editor doesn't edit go back as loaded
  ed = { old: "web-app", settings: { repo: "~/r", base: "main", extra: "x", sandbox: "true" }, busy: false, next: null };
  out.body = tplBody(ed);
  // three Saves while the first is in flight: two puts, the second with the latest state and the name the first gave
  save(); await tick(); $("e-context").value = "v2"; save(); $("e-context").value = "v3"; save(); await tick();
  out.inFlight = held.length;
  held.shift().ok({ name: "web-app-2" }); await tick(); out.midUrl = held.url;  // the rename shows at once, while the next save waits
  out.second = [held.length, held[0].body.settings.context, held[0].body.old_name];
  held.shift().ok({ name: "web-app-2" }); await tick(); out.done = [held.length, ed.busy, lists.length, els.btn.textContent, $("tpl-title").textContent, held.url];
  // a new one: no old_name; a refused save shows the server's error
  ed = { old: null, settings: {}, busy: false, next: null }; save(); await tick(); out.fresh = "old_name" in held[0].body;
  held.shift().no(new Error("a template named web-app already exists")); await tick(); out.err = $("tpl-err").textContent;
  // switching editors while a write runs: the answer touches only its own editor, the list still refreshes
  const a = ed; save(); await tick(); $("tpl-err").textContent = ""; ed = { old: "bravo", settings: {}, busy: false, next: null }; els.btn.textContent = "";
  held.shift().ok({ name: "alpha" }); await tick(); out.switched = [a.old, ed.old, els.btn.textContent, $("tpl-err").textContent, lists.length];
  // reopened while an old save is in flight: the new editor's save waits for it, so the newer text lands last
  ed = { old: "bravo", settings: {}, busy: false, next: null }; $("e-context").value = "old"; save();
  ed = { old: "bravo", settings: {}, busy: false, next: null }; $("e-context").value = "new"; save(); await tick();
  out.reopen = [held.length]; held.shift().ok({ name: "bravo" }); await tick(); out.reopen.push(held.length, held[0].body.settings.context); held.shift().ok({ name: "bravo" }); await tick();
  // a list load answering after a newer one is dropped
  drawTplList(); drawTplList(); const [l1, l2] = held.splice(0); l2.ok([{ name: "new", members: 0 }]); await tick(); l1.ok([{ name: "old", members: 0 }]); await tick();
  out.list = tplList.map(t => t.name);
  // a save answering after the human left that editor's URL leaves the URL and heading alone
  ed = { old: "carol", settings: {}, busy: false, next: null }; location.hash = "#/settings/templates/carol"; $("tpl-title").textContent = "carol"; save(); await tick();
  location.hash = "#/"; held.shift().ok({ name: "carol-2" }); await tick(); out.left = [location.hash, $("tpl-title").textContent, ed.old];
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out["body"], {"name": "Web app", "settings": {"repo": "~/r", "base": "main", "extra": "x", "sandbox": "on", "context": "ctx", "autocompact": "5"},
                                       "members": [{"name": "dev", "role": "codes", "cli": "codex", "model": "o3", "effort": "", "groups": ["a", "b"], "permanent": True, "icon": ""}]})
        self.assertEqual(out["inFlight"], 1)
        self.assertEqual(out["second"], [1, "v3", "web-app-2"])
        self.assertEqual(out["done"], [0, False, 2, "Saved", "web-app-2", "#/settings/templates/web-app-2"])
        self.assertEqual(out["midUrl"], "#/settings/templates/web-app-2")
        self.assertEqual(out["left"], ["#/", "carol", "carol-2"])  # the header and the route follow a rename
        self.assertEqual([out["fresh"], out["err"]], [False, "a template named web-app already exists"])
        self.assertEqual(out["switched"], ["alpha", "bravo", "", "", 3])
        self.assertEqual(out["reopen"], [1, 1, "new"])
        self.assertEqual(out["list"], ["new"])
        # every template write on the page shares the queue, and opening one loads what the queued writes leave
        self.assertIn('tplWrite(() => api("/api/template-save"', page)
        self.assertIn('tplWrite(() => api("/api/template-delete"', page)
        self.assertIn("await tplQ.catch(() => {});", page[page.index("async function openTpl"):])
        self.assertIn('$("new-form").reset(); setField("n-mcp", "");', page)
        # templates are all alike now: no starter flag, Delete for every one
        self.assertNotIn("starter", page)
        self.assertIn('$("tpl-del").hidden = !name;', page)

    def test_page_team_head_of_an_unreadable_team_shows_only_the_name_and_a_muted_fact(self):
        page = page_text()
        facts = page[page.index("function drawFacts"):page.index("function drawTeamHead")]
        head = page[page.index("function drawTeamHead"):]
        head = head[:head.index("\n}\n")]
        self.assertIn('t.unreadable ? [el("span", "muted", "unreadable files")]', facts)
        self.assertIn('$("dzone").hidden = old || !!t.unreadable', head)
        self.assertIn("#v-team.unreadable", page)  # hides Hire like an archived team

    def test_page_missing_team_hides_every_panel(self):
        page = page_text()
        head = page[page.index("function drawTeamHead"):]
        # before the early return, so it is also removed when a real team is drawn again; no values of the last team, nothing to save
        self.assertIn('$("v-team").classList.toggle("missing", !!over && !t)', head[:head.index("if (!t)")])
        self.assertIn("#v-team.missing > [data-panel], #v-team.missing :is(#t-back, #t-gear) { display: none !important; }", page)

    def test_page_settings_loads_keep_to_their_team_and_keep_unsaved_edits(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        schedules = page[page.index("let setFor = null;"):page.index("let tplMembers = null;")]
        groups = page[page.index("const mgDrafts = "):page.index('$("mg-new").onsubmit')]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", button: { disabled: false }, querySelector() { return this.button; }, querySelectorAll: () => [], reset() {}, replaceChildren(...k) { this.kids = k; } };
const resets = { "settings-form": ["s-context", "s-name"], "mg-new": [] };
for (const [f, ids] of Object.entries(resets)) $(f).reset = () => ids.forEach(i => $(i).value = "");
const values = () => ({ context: $("s-context").value }), setField = (id, v) => { $(id).value = v ?? ""; }, FIELDS = [["context"]];
const refresh = () => {}, tplLabel = () => {}, mgSum = {}, members = [], h = (tag, p, ...k) => k, el = h, permTag = () => "", guard = f => f, poll = f => f, loadOverview = () => {};
const mgForm = g => "new " + g.name, mgMembers = () => "", mgCount = () => {}, held = [];
let team = "a", tplNames = [], mcpList = [];
const api = (url, body, t) => new Promise((ok, no) => held.push({ url, t, ok, no }));
""" + groups + schedules + """
const tick = () => new Promise(r => setTimeout(r));
const answer = async (url, data, t) => { const i = held.findIndex(x => x.url === url && (!t || x.t === t)); held.splice(i, 1)[0].ok(data); await tick(); };
const load = async (ctx) => { await answer("/api/settings", { context: ctx, name: "N" }); };
const state = () => [$("s-context").value, $("settings-form").button.disabled, $("tpl-form").button.disabled];
(async () => {
  const out = {};
  held.length = 0; fillSettings(); await tick(); await load("a1");
  out.beforeTemplates = state();
  await answer("/api/templates", []); await answer("/api/members", [{ name: "dev", display: "Dev", state: "active" }]); await answer("/api/mcp", [{ name: "a-server" }]);
  out.filled = [...state(), $("tpl-members").kids.length];
  // same team again: an edited field stays, an untouched one is refilled
  $("s-context").value = "typed"; held.length = 0; fillSettings(); await tick(); await load("a2");
  out.edited = [$("s-context").value, $("s-name").value];
  // a -> b: b's form is empty and locked, a late a reply changes nothing
  held.length = 0; team = "b"; fillSettings(); await tick(); out.loading = [...state(), mcpList.length];
  const oldB = held.splice(0);
  // b -> a -> b: the older b load answers after the newer one filled and the user typed
  team = "a"; fillSettings(); await tick(); held.length = 0;
  team = "b"; fillSettings(); await tick(); await load("b-new"); $("s-context").value = "b typed";
  held.length = 0; held.push(...oldB.filter(x => x.url === "/api/settings")); await answer("/api/settings", { context: "old b" });
  out.older = [$("s-context").value, held.some(x => x.url === "/api/settings")];
  // templates failing: the template form stays locked
  held.length = 0; team = "c"; fillSettings().catch(() => {}); await tick(); await load("c");
  held.find(x => x.url === "/api/templates").no(new Error("x")); await tick(); out.noTemplates = state();
  // groups: a box with unsaved text survives a refill
  const box = { dataset: { group: "g" }, querySelector: s => s === "textarea" ? { value: "draft", defaultValue: "saved" } : {} };
  $("mg-list").querySelectorAll = () => [box]; held.length = 0; fillMemberGroups(() => false); await tick();
  await answer("/api/groups", [{ name: "g" }, { name: "other" }]);
  out.groups = $("mg-list").kids.map(k => k === box ? "kept" : k);
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"beforeTemplates": ["a1", False, True], "filled": ["a1", False, False, 1], "edited": ["typed", "N"],
                               "loading": ["", True, True, 0], "older": ["b typed", False], "noTemplates": ["c", False, True],
                               "groups": ["kept", "new other"]})

    def test_page_settings_drops_loads_older_than_a_save_and_errors_of_other_teams(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index("let setFor = null;"):page.index("let tplMembers = null;")]
        js = """
const els = {}, $ = id => els[id] ??= { value: "", button: { disabled: false }, querySelector() { return this.button; }, querySelectorAll: () => [], reset() { this.value = ""; }, replaceChildren() {} };
const values = () => ({ context: $("s-context").value }), setField = (id, v) => { $(id).value = v ?? ""; }, FIELDS = [["context"]];
const refresh = () => {}, tplLabel = () => {}, mgSum = {}, members = [], h = () => 0, permTag = h, guard = f => f, loadOverview = async () => {};
const fillMemberGroups = () => {}, errors = [], held = [];
const poll = fn => () => fn().catch(e => errors.push(e.message));
let team = "a", tplNames = [];
const api = (url, body, t) => new Promise((ok, no) => held.push({ url, body, ok, no }));
""" + code + """
const tick = () => new Promise(r => setTimeout(r)), take = (url, post) => held.splice(held.findIndex(x => x.url === url && !!x.body === !!post), 1)[0];
const answer = async (x, data) => { x.ok(data); await tick(); };
const finish = async ctx => { await answer(take("/api/settings"), { context: ctx }); await answer(take("/api/templates"), []); await answer(take("/api/members"), []); };
(async () => {
  const out = {};
  poll(fillSettings)(); await tick(); await finish("old");
  // a load is in flight, a save succeeds, then the load answers with the old value
  poll(fillSettings)(); await tick(); const late = take("/api/settings");
  $("s-context").value = "new"; $("settings-form").onsubmit({ preventDefault() {} }); const save = take("/api/settings", true); await answer(save, {});
  out.sent = save.body;  // the edited field only, not the name
  await answer(late, { context: "old" }); out.afterLate = $("s-context").value;
  await finish("new"); out.afterSave = $("s-context").value;
  // a refresh whose templates request fails: the template form stays locked
  held.length = 0; poll(fillSettings)(); await tick(); await answer(take("/api/settings"), { context: "new" });
  take("/api/templates").no(new Error("tpl")); await tick(); out.tpl = [$("tpl-form").button.disabled, errors.splice(0)];
  // a rejected load of a team the page has left shows nothing
  held.length = 0; poll(fillSettings)(); await tick(); const old = take("/api/settings");
  team = "b"; poll(fillSettings)(); await tick(); old.no(new Error("from a")); await tick(); out.left = errors;
  console.log(JSON.stringify(out));
})();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, {"sent": {"context": "new"}, "afterLate": "new", "afterSave": "new", "tpl": [True, ["tpl"]], "left": []})

    def test_page_settings_form_saves_only_edited_fields(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        code = page[page.index('$("settings-form").onsubmit = guard'):page.index("const cliOk")]
        js = """
const els = {}, $ = id => els[id] ??= { value: "main", querySelector: () => ({}) }, guard = f => f, poll = () => () => {};
const loadOverview = () => {}, fillSettings = () => {}, setTimeout = () => {}, team = "a", posts = [];
let during;  // typed while the save is on its way
const api = async (url, body) => { posts.push(body); during?.(); };
const filled = { autocompact: "10", folder: "", repo: "/r", base: "main", name: "N" };
let was, form;
const formValues = () => ({ ...form });
""" + code + """
(async () => {
  for (const edit of [{ folder: "Apps" }, { autocompact: "" }, { repo: "/s" }]) {
    was = { ...filled }; form = { ...filled, ...edit };
    await $("settings-form").onsubmit({ preventDefault() {} });
  }
  was = { ...filled }; form = { ...filled, folder: "Apps" }; during = () => { form.folder = ""; };
  await $("settings-form").onsubmit({ preventDefault() {} });
  console.log(JSON.stringify([posts.slice(0, 3), was.folder]));
})();
"""
        posts, baseline = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # a stale cap isn't written back; "" still clears; a new repo takes the base along, for the server to check
        self.assertEqual(posts, [{"folder": "Apps"}, {"autocompact": ""}, {"repo": "/s", "base": "main"}])
        self.assertEqual(baseline, "Apps")  # so the old value typed back meanwhile is an edit, not refilled over

    def test_page_a_missing_team_that_appears_loads_the_open_panel(self):
        page = page_text()
        head = page[page.index("let missingTeam = null;"):]
        head = head[:head.index("// ---------- routing")]
        self.assertIn("const appeared = !!t && missingTeam === team;", head)
        self.assertIn("else if (appeared) drawPanel();", head)

    def test_page_archive_is_in_the_settings_danger_zone(self):
        page = page_text()
        settings = page[page.index('<div id="tab-settings"'):]
        self.assertLess(settings.index('id="dzone"'), settings.index('id="archive"'))
        self.assertNotIn('id="archive"', page[:page.index('<div id="tab-settings"')])
        self.assertIn('$("tab-settings").append($("dzone"))', page)
        head = page[page.index("function drawTeamHead"):]
        self.assertIn('$("dzone").hidden = $("restore").hidden', head[:head.index("return;")])  # a missing team

    def test_page_team_status_panel_is_on_the_chat_only(self):
        page = page_text()
        chat = page[page.index('<div id="tab-chat"'):page.index('id="tab-hire"')]
        self.assertIn('id="lead-status"', chat)

    def test_page_folder_field_suggests_existing_folders(self):
        page = page_text()
        self.assertIn('<datalist id="folders">', page)
        self.assertIn('list: "folders"', page)  # both forms: it is in fields()
        self.assertIn('filter(t => !t.archived && t.folder)', page)

    def test_page_marks_sandboxed_teams_in_teams_list_and_head(self):
        page = page_text()
        self.assertIn('const sbx = t => t.allow_domains && !t.unreadable ?', page)  # null allow_domains = sandbox off
        self.assertIn('"aria-label": "sandbox on: network only to allowed domains"', page)
        self.assertIn('el("span", "nm", t.name), mark)', page)  # not in the tree: the name needs the room
        self.assertIn('h("h3", null, t.name, sbx(t))', page)  # Teams page
        head = page[page.index("function drawFacts"):]
        self.assertLess(head.index('"no sandbox"'), head.index('"No default repo"'))  # first fact: survives truncation on a phone
        self.assertRegex(page, r"#tree \.bdot \{ flex: none;")  # the dots keep their size beside a long name and the pill
        self.assertRegex(page, r"#tree \.attn \{ flex: none;")

    def test_page_marks_teams_that_need_you_in_the_rail_and_the_title_counts_unread_lead_answers(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        self.assertIn('class: mark ? "un" : false', page)
        self.assertIn('mark = shut ? attn(list) : null', page)  # a folded folder carries the mark of its teams
        src, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        cut = lambda s, a, b: s[s.index(a):s.index(b, s.index(a)) + len(b)]  # noqa: E731
        js = """const unread = (t, m) => !!m.answer, first = s => s, h = (tag, a, text) => [a.class, text, a["aria-label"]];
let over, document = {};
""" + cut(app, "const needsOf", "\n};\n") + cut(app, "const unreadForYou", "\n") + cut(src, "const leadUnread", "\n") + cut(src, "let baseTitle", "\n") + cut(src, "function setTitle", "\n") + cut(src, "const ATTN", "\n") + cut(src, "function attn", "\n}\n") + cut(src, "function needsYou", "\n}\n") + """
const m = o => ({name: "lead", display: "lead", queued: 0, state: "idle", ...o});
const team = (name, o, more = {}) => ({name, members: [m(o)], ...more});
const need = team("a", {last: "0", status_ts: "2", status_text: "idle\\n**Needs you:** pick one"}), blue = team("b", {answer: {ts: "1", text: "t"}}), red = team("c", {state: "blocked", status: "blocked"});
const quiet = team("d", {status_text: "idle\\nNeeds you: none"}), other = team("e", {name: "rita", status_text: "idle\\nNeeds you: x"}), old = team("f", {state: "failed", error: {text: "x"}}, {archived: true});
over = {teams: [need, blue, red, quiet, other, old]};
setTitle("coteam");
console.log(JSON.stringify([needsYou([need]).map(i => [i.st, i.what, i.quote, i.when]), attn([need]), attn([blue]), attn([need, blue]), attn([need, blue, red]), attn([quiet, other, old]), document.title]));"""
        items, a, b, ab, abc, none, title = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(items, [["needs", "lead needs you", "pick one", "2"]])  # when the status was written, not the last log line
        self.assertEqual(a, ["attn amber", "1", "1 needs you: lead needs you"])
        self.assertEqual(b[:2], ["attn blue", "1"])
        self.assertEqual(ab, ["attn amber", "2", "2 need you: lead needs you in a, lead answered in b"])  # newest first
        self.assertEqual(abc[:2], ["attn red", "3"])
        self.assertIsNone(none)  # "none", a member's own line and archived teams don't count
        self.assertEqual(title, "(1) coteam")  # the Dock badge: only teams with an unread lead answer

    def test_page_quick_switcher_filters_by_name_and_puts_who_needs_you_first(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        cut = lambda s, a, b: s[s.index(a):s.index(b, s.index(a)) + len(b)]  # noqa: E731
        js = """const unread = (t, m) => !!m.answer, first = s => s;
let over = null, view = "dash", team = null;
""" + cut(app, "const needsOf", "\n};\n") + cut(app, "const unreadForYou", "\n") + page_assistant(app) + "let order = {folders: [], teams: []};" + cut(src, "const ordAt", "\n") + cut(src, "const ARCH", "\n") + cut(src, "function byFolder", "\n}\n") + cut(src, "function needsYou", "\n}\n") + cut(app, "const PAGES", "\n") + cut(app, "function switchItems", "\n}\n") + """
const m = (name, o) => ({name, display: name, queued: 0, state: "idle", ...o});
const pages = switchItems("").map(i => i.name);
over = {teams: [
  {id: "old", name: "Old web", archived: "1", members: []},
  {id: "web", name: "Web team", members: [m("lead", {status_text: "idle\\nNeeds you: pick", status_ts: "1"}), m("qa", {display: "Quality Ann", answer: {ts: "9", text: "t"}})]},
  {id: "ops", name: "Ops", members: [m("lead"), m("rita", {state: "blocked", status: "blocked", last: "3"}), m("bob", {state: "failed", error: {ts: "2", text: "x"}}), m("webby")]}]};
const got = (q, to) => switchItems(q, to).map(i => i.sub === "page" ? i.name : [i.href.slice(8), i.mark || "", ...i.text ? [i.name, i.text] : []].join(" ").trim());
const out = {pages, every: got("  ").slice(0, 13), web: got("WEB"), act: got("act"), ann: got("ann"), qa: got("QA"), none: got("zzz"), at: got("@le"),
  space: got("@lead "), msg: got("@Lead  hi there "), picked: got("@lead hi", {team: "web", name: "lead"}), other: got("@qa hi", {team: "ops", name: "lead"}), partial: got("@le hi")};
view = "team"; team = "web"; out.here = got("@lead hi");
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        pages = ["Dashboard", "Teams", "Activity", "Live", "Artifacts", "Automations", "Plugins", "Settings", "New team"]
        self.assertEqual(out["pages"], pages)  # also before the first overview
        # newest need first; an unread answer is no need; then pages, then live teams with their members
        self.assertEqual(out["every"], ["ops/chat/rita blocked", "ops/chat/bob failed", "web/chat/lead needs", *pages, "web"])
        # typed: the plain order; a team's name finds its members too; archived teams are left out
        self.assertEqual(out["web"], ["web", "web/chat/lead needs", "web/chat/qa", "ops/chat/webby"])
        self.assertEqual((out["act"], out["ann"], out["qa"], out["none"]), (["Activity", "Artifacts"], ["web/chat/qa"], ["web/chat/qa"], []))
        # "@name": members; with a space, that name only; with text, a message to them
        self.assertEqual(out["at"], ["web/chat/lead needs", "ops/chat/lead"])
        self.assertEqual(out["space"], out["at"])
        web, ops = "web/chat/lead needs Message lead hi", "ops/chat/lead  Message lead hi"
        self.assertEqual(out["msg"], [web + " there", ops + " there"])
        self.assertEqual((out["picked"], out["here"], out["partial"]), ([web], [web, ops], []))  # Tab's pick; the open team first
        self.assertEqual(out["other"], ["web/chat/qa  Message Quality Ann hi"])  # a pick of another name is ignored
        self.assertIn("if (i.text) return message(i);", app)
        self.assertIn("await sendTo(i.t.id, i.m.name, i.text);", app)  # the composer's sender
        self.assertIn("location.hash = canon(i.href);", app)

    def test_page_palette_keeps_the_recipient_while_the_text_is_edited_and_sends_once(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        cut = lambda a, b: app[app.index(a):app.index(b, app.index(a))]  # noqa: E731
        js = """const h = (tag, p, ...kids) => ({value: "", ...p, attrs: {}, children: kids.flat(), isConnected: true,
  setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute() {}, scrollIntoView() {}, focus() {},
  replaceChildren(...k) { for (const c of this.children) if (c) c.isConnected = false; this.children = k; }, showModal() { this.open = true; }, close() { this.open = false; }});
const el = (tag, c, text) => h(tag, {class: c}, text), st = () => null, toast = () => {}, needsYou = () => [], byFolder = t => [["", t]];
const document = {body: {append() {}}}, view = "dash", team = null, sent = [];
let release;
const sendTo = (t, name, text) => (sent.push([t, name, text]), new Promise(ok => release = ok));
const over = {teams: ["demo", "other"].map(id => ({id, name: id, members: ["lead", "rita"].map(name => ({name, display: name}))}))};
""" + page_assistant(app) + cut("const PAGES", "// Mac: Cmd only") + """
openSwitcher();
let [input, list] = switcher.children;
const type = v => { input.value = v; input.oninput(); };
const key = k => input.onkeydown({key: k, preventDefault() {}});
const picked = () => list.children[+input.attrs["aria-activedescendant"].slice(3)].children.at(-2).children[0];  // its team
const out = [];
type("@lead check docs"); key("ArrowDown"); type("@lead check docs!"); out.push(picked());
type("@le"); key("ArrowDown"); key("Tab"); type(input.value + "x"); out.push(picked(), list.children.length);
type("@rita"); type("@lead"); out.push(list.children.length, picked());  // the pin is gone
type("@lead hi"); key("Enter"); out.push(input.readOnly);
key("Tab"); out.push(input.value);
switcher.close(); openSwitcher(); [input, list] = switcher.children; type("@lead again"); key("Enter"); out.push(sent.length);
release(); setImmediate(() => { key("Enter"); out.push(sent.length, switcher.open); console.log(JSON.stringify(out)); });"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["other", "other", 1, 2, "demo", True, "@lead hi", 1, 2, True])

    def test_page_rail_order_from_drag_and_drop(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "rail.js").read_text()
        cut = lambda a, b: src[src.index(a):src.index(b, src.index(a)) + len(b)]  # noqa: E731
        js = "let drawn = [], order = {folders: [], teams: []};\n" + cut("const ordAt", "\n") + cut("const ARCH", "\n") + cut("function byFolder", "\n}\n") + cut("function placeOrder", "\n}\n") + """
const T = (id, folder, archived) => ({id, folder, archived});
const over = {teams: [T("a", ""), T("b", "Work"), T("c", "Work"), T("d", "Home"), T("e", ""), T("old", "Work", 1), T("f", "Zed")]};
const show = () => byFolder(over.teams).map(([f, l]) => f.trim() + ":" + l.map(t => t.id).join(""));
const out = [show()];
drawn = over.teams;
order = {folders: ["Zed", "Gone"], teams: ["c", "nope", "b", "e", "a"]};
out.push(show());
over.teams.push(T("n", "Work"), T("m", ""));
out.push(show());
const dr = id => ({kind: "team", id}), ids = (id, d) => placeOrder(dr(id), d).teams.join("");
out.push(ids("a", {id: "e", pos: "after", folder: ""}), ids("m", {pos: "in", folder: "Work"}), ids("b", {pos: "in", folder: ""}));
out.push(placeOrder({kind: "folder", id: "Work"}, {pos: "before", folder: "Zed"}).folders.join(","), placeOrder({kind: "folder", id: "Zed"}, {pos: "after", folder: "Work"}).folders.join(","));
const shown = over.teams.map(x => ({...x})); drawn = shown; over.teams.find(x => x.id === "b").folder = "Home";
out.push(placeOrder(dr("a"), {id: "b", pos: "after", folder: "Work"}).teams.join(""));
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        # no order: no folder first, folders by name, archived last
        self.assertEqual(out[0], [":ae", "Home:d", "Work:bc", "Zed:f", "Archived:old"])
        # an order: listed folders first (Gone is ignored), then the rest by name; listed teams first, unknown ids ignored
        self.assertEqual(out[1], [":ea", "Zed:f", "Home:d", "Work:cb", "Archived:old"])
        self.assertEqual(out[2], [":eam", "Zed:f", "Home:d", "Work:cbn", "Archived:old"])  # new teams at the end of their folder
        # drops: after a team, onto a folder header (its top), onto "Your teams" (the top of no folder); folders before and after
        self.assertEqual(out[3:6], ["eamfdcbn", "eafdmcbn", "beamfdcn"])
        self.assertEqual(out[6:8], ["Work,Zed,Home", "Home,Work,Zed"])
        self.assertEqual(out[8], "emfdcban")  # a poll moved b to Home, but the rail still shows it under Work: a lands after b there (the drawn teams)

    def test_page_clock_is_24_hour_in_a_12_hour_locale(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        js = app[app.index("const stamp"):app.index("function ago")] + """
const today = new Date(); today.setHours(15, 9, 0, 0);
console.log(JSON.stringify([time(today), time(today, true), time("2020-01-05T15:09:00"), stamp("2020-01-05T00:09:00")]));"""
        env = {**os.environ, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True, env=env).stdout)
        self.assertEqual(got[:2], ["15:09", "15:09"])
        self.assertIn("15:09", got[2])
        self.assertIn("00:09", got[3])
        self.assertNotRegex(" ".join(got), "[AP]M")

    def test_page_tree_lists_each_teams_members_and_a_row_opens_that_chat(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        page = page_text()
        rail, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        line = lambda a: page[page.index(a):page.index("\n", page.index(a)) + 1]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean)}), el = (tag, cls, text) => ({...h(tag, {class: cls}, text), textContent: text});
let view = "team", tab = "chat", team = "web", current = "lead", blocked = 0, seen = new Set(["bob"]), saved = "";
const localStorage = {getItem: () => null, setItem: (k, v) => saved = v}, st = s => h("i", {class: "st " + s}), avatar = () => "av", permTag = m => m.permanent ? "perm" : null;
const nBlocked = (t, o) => o.name === "blk" ? 1 : blocked, unread = (t, m) => seen.has(m.name), openBlocks = () => [], bdot = () => null, attn = () => null, sbx = () => null, drawRail = () => {};
const span = () => "4 min", ago = ts => ts + " ago", shownModel = () => "opus", modelLabel = () => "Opus";
""" + line("const stateOf") + line("const asOf") + line("const teamState") + app[app.index("const needsOf"):app.index("\n};\n", app.index("const needsOf")) + 4] + line("let skew") + line("const stalled") + line("const subs") + line("const tok =") + line("const outTok") + line("const compacting") + app[app.index("const unreadForYou"):app.index("\n", app.index("const unreadForYou")) + 1] + \
            rail[rail.index("const TREE"):rail.index("function drawRail()")] + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).join(" ").replace(/ +/g, " ").trim();
const all = (n, f, out = []) => { if (typeof n !== "string") { if (f(n)) out.push(n); n.kids.forEach(k => all(k, f, out)); } return out; };
const m = (name, o) => ({name, display: name, cli: "claude", state: "idle", queued: 0, status: "", status_text: "", answer: {to: "you"}, ...o});
const T = (id, o) => ({id, name: id, members: [m("lead"), m("bob", {state: "working", since: {ts: 1}, queued: 2, status: "working: x", step: "Bash: ls"})], fired: [{name: "ann", display: "ann"}], ...o});
const rows = t => all(teamNode(t), n => ["m", "m un", "act"].includes(n.a.class)).map(n => [n.a.href || "button", text(n)]);
const web = T("web"), out = [rows(web), rows(T("ops"))];
const tips = t => all(teamNode(t), n => /chat\/(lead|bob)$/.test(n.a.href)).map(n => n.a.title.split("\n").pop());
out.push(all(teamNode(web), n => n.a["aria-current"] === "page").map(n => n.a.href));  // the member on screen
out.push(all(teamNode(web), n => n.a.href === "#/teams/web/chat/bob")[0].a.title);
all(teamNode(T("ops")), n => n.a.class === "tw")[0].a.onclick(); out.push(JSON.parse(saved));  // opening another team is remembered
out.push(rows(T("ops")).length);
out.push(all(teamNode(web), n => n.a["data-k"] === "x:web").length);  // a fired member of a live team is not listed (the fixture still sends one)
out.push(rows(T("old", {archived: "1", members: []})));  // folded: not the one on screen
treeShut.old = false; out.push(rows(T("old", {archived: "1", members: []})));
const stopped = {status: "working: y", status_ts: "T"};  // the lead's holds while anyone in the team is at work
out.push(tips(T("web", {members: [m("lead", stopped), m("bob", stopped)]})), tips(T("web", {members: [m("lead", stopped), m("bob", {state: "working"})]})));
out.push([teamNode(web).a.class, teamNode(T("new")).a.class]);  // the CSS rules off an open team only (no :has in the Mac app's WebKit)
out.push(all(teamNode(T("web", {members: [m("bob", {state: "working", last: "2000-01-01", queued: 2})]})), n => n.a.href === "#/teams/web/chat/bob")[0].a.title);
out.push(all(teamNode(T("web", {members: [m("bob", {state: "working", out_tokens: 1234})]})), n => n.a.href === "#/teams/web/chat/bob")[0].a.title);
const crew = T("web", {members: [m("lead"), m("qa", {state: "done"}), m("run", {state: "working"}), m("wait", {state: "queued"}), m("err", {state: "failed"}),
  m("stop", {state: "blocked"}), m("blk"), m("news", {answer: {to: "you"}}), m("docs"), m("here", {state: "done"})]});
seen = new Set(["news"]); current = "here"; const names = t => rows(t).map(r => r[0].split("/").pop());
const press = () => all(teamNode(crew), n => n.a["data-k"] === "i:web")[0].a.onclick();
out.push(rows(crew).map(r => r[0] === "button" ? r[1] : r[0].split("/").pop()));
press(); out.push(names(crew)); press(); out.push(names(crew));
current = "docs"; out.push(names(crew));  // on screen: above the fold
let focused; const document = {get activeElement() { return focused; }};
const refocus = (had, t) => {  // where keyboard focus goes when a redraw no longer has the focused row
  let got = null; focused = {dataset: {k: had}};
  const nodes = all(teamNode(t), n => n.a["data-k"]).map(n => ({dataset: {k: n.a["data-k"]}, focus() { got = this.dataset.k; }}));
  keepFocus({contains: () => true, querySelectorAll: () => nodes}, () => {});
  return got;
};
out.push([refocus("m:web/qa", crew), refocus("i:web", web), refocus("m:web/gone", web)]);
console.log(JSON.stringify(out));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        web, ops, current, tip, saved, opened, unfolded, shut, archived, alone, busy, classes, stuck, counting, idle, idle_open, idle_shut, moved, focus = out
        above = ["lead", "run", "wait", "err", "stop", "blk", "news", "here"]
        self.assertEqual(idle, above + ["▸ Idle (2)", "hire"])  # fired members are not listed
        self.assertEqual(idle_open, above + ["button", "qa", "docs", "hire"])
        self.assertEqual(idle_shut, above + ["button", "hire"])
        self.assertEqual(moved[:9], ["lead", "run", "wait", "err", "stop", "blk", "news", "docs", "button"])
        # folded under Idle: its row; no Idle row any more (the last idle one is working), or no member: the team's arrow
        self.assertEqual(focus, ["i:web", "c:web", "c:web"])
        self.assertEqual(counting, "bob\nOpus\n↓ 1.2k tokens")  # the tooltip only: the row is full
        self.assertEqual(classes, ["team open", "team"])
        self.assertEqual(stuck, "bob\nno step for 4 min · 2 queued\nOpus")  # the row can cut its note
        self.assertEqual(alone, ["working: y · as of T ago"] * 2)
        self.assertEqual(busy[0], "working: y")  # bob is at work
        self.assertEqual(web, [["#/teams/web/chat/lead", "lead"], ["#/teams/web/chat/bob", "bob 4 min · 2 queued"],
                               ["#/teams/web/hire", "+ Hire"]])  # no Fired group
        self.assertEqual((ops, current, shut), ([], ["#/teams/web/chat/lead"], []))  # only the open team is expanded
        self.assertEqual(tip, "bob\n4 min · 2 queued\nOpus, Bash: ls\nworking: x")
        self.assertEqual((saved, opened), ({"ops": False}, 3))
        self.assertEqual(unfolded, 0)  # no Fired group to unfold
        self.assertEqual(archived, [["#/teams/old/chat/ann", "ann"]])  # everybody is fired: no + Hire, no fold
        css = (ROOT / "app.css").read_text()  # blocked and failed have their own icons
        self.assertNotIn(".st.blocked, .st.failed", css)
        for state in ("blocked", "failed"):
            self.assertRegex(css, rf"\n  \.st\.{state} \{{")
        self.assertRegex(css, r"\.st\.blocked \{ border: solid")  # borders survive forced colors, a gradient doesn't

    # The assistant is stored as a team and shown as one member: its `lead` goes by its name, and no list of teams has it.
    # A real team's members named "lead" and "assistant" are left alone.
    ASST_PAGE = r"""
const TS = n => `2026-12-14T10:00:0${n}+00:00`;
const M = (name, o) => ({ name, display: name, state: "idle", queued: 0, status_text: "", status: "", cli: "claude", groups: [], workdir: "/h/" + name, branch: name === "lead" ? "" : "b", tape: Array(48).fill(""), last: TS(1), topics: [], ...o });
const T = (id, name, members, o) => ({ id, name, members, fired: [], folder: "", home: "/h/" + id, total: { tokens_in: 0, tokens_out: 0, cost_usd: 0 }, by_member: {}, week_usd: 1, context: "", last: TS(1), ...o });
const sams = () => M("lead", { state: "working", since: { ts: TS(1) }, answer: { ts: TS(5), text: "done" }, tape: Array(48).fill("done") });
let old = false, asstCalled = "Sam";  // the assistant archived
const overview = () => ({ now: TS(9), limits: {}, version: "v1", today: { turns: 1, cost_usd: 0, from_you: 0, failed: 0 },
  week: [1, 2, 3, 4, 5, 6, 7].map(d => ({ day: `2026-12-0${d}`, cost_usd: 0, tokens: 0 })),
  teams: [T("web", "Web", [M("lead", { tape: Array(48).fill("done"), answer: { ts: TS(4), text: "yo" } }), M("assistant")]), T("assistant", asstCalled, old ? [] : [sams()], old ? { archived: TS(2) } : {})],
  feed: [{ team: "assistant", team_name: "Sam", member: "lead", who: "lead", kind: "answer", text: "hi", ts: TS(5), n: 1 }, { team: "web", team_name: "Web", member: "lead", who: "lead", kind: "answer", text: "yo", ts: TS(4), n: 1 }] });
const schedules = [{ id: "1", team: "web", to: "lead", name: "Evening", text: "e", days: "daily", at: "17:00", next: "2026-12-15T17:00+00:00" },
  { id: "2", team: "assistant", to: "lead", name: "Morning", text: "m", days: "mon-fri", at: "08:30", next: "2026-12-15T08:30+00:00" }];
const files = t => [{ path: `/h/${t}/drafts/a.md`, exists: true, size: 1, by: "lead", ts: TS(1) }];
const live = () => ({ since: TS(0), now: TS(9), messages: [], teams: [T("web", "Web", [M("lead", { turns: [] })]), T("assistant", "Sam", [M("lead", { turns: [] })], old ? { archived: true } : {})] });
fake.answer = url => {
  const [path, q] = url.split("?"), t = new URLSearchParams(q).get("team");
  return path === "/api/overview" ? overview() : path === "/api/members" ? (t === "assistant" ? [sams()] : [M("lead"), M("assistant")])
    : path === "/api/schedules" ? schedules : path === "/api/journal" ? { text: `2026-12-14 lead: note from ${t}` }
    : path === "/api/files" ? files(t) : path === "/api/links" ? [] : path === "/api/live" ? live() : {};
};
const texts = (box, sel) => [...$(box).querySelectorAll(sel)].map(e => e.textContent);
"""

    def test_page_assistant_is_one_member_in_the_tree_dashboard_teams_and_palette(self):
        out = self.page(self.ASST_PAGE + r"""
seen = {}; view = "dash"; await loadOverview(); await fake.settle(); await loadNext(); await fake.settle();
const tree = () => [texts("rail-asst", ".nm"), texts("rail-teams", ".th .nm")];
const out = { tree: tree(), tab: $("kbar").parentNode.nextElementSibling.id };
out.needs = [...$("v-dash").querySelectorAll(".need")].map(n => n.firstElementChild.nextElementSibling.textContent.trim());
out.tapes = texts("v-dash", ".tape-who"); out.feed = texts("v-dash", ".feed a"); out.next = texts("v-dash", "#next-card small");
view = "teams"; drawTeams(); out.teams = [texts("v-teams", ".lede"), texts("v-teams", ".trow h3")];
limOpen = "working"; drawLimits(); out.working = texts("lims", ".limpanel a");
out.palette = switchItems("").filter(i => i.sub !== "page").map(i => [i.name, i.sub]);
out.typed = switchItems("sam").map(i => [i.name, i.sub]);
// its chat lights nothing on the rail; a team's lights Teams
const lit = () => [...document.querySelectorAll("a[data-view]")].filter(a => a.getAttribute("aria-current")).map(a => a.dataset.view);
view = "team"; team = "assistant"; drawRail(); out.lit = [lit()]; team = "web"; drawRail(); out.lit.push(lit());
old = true; await loadOverview(); out.archived = [tree(), over.teams[1].members];
return out;""")
        self.assertEqual(out["tree"], [["Sam"], ["Web"]])
        self.assertEqual(out["tab"], "rail-asst")  # in the keyboard's order: after the palette's button, before the teams
        self.assertEqual(out["needs"], ["Sam answered", "lead answered in Web"])
        self.assertEqual(out["tapes"], ["Sam", "leadWeb"])
        self.assertEqual(out["feed"], ["Sam ", "lead Web"])
        self.assertEqual(out["next"], ["to Sam", "to lead, Web"])
        self.assertEqual(out["teams"], [["1 team, 2 members."], ["Web"]])
        self.assertEqual(out["working"], ["Sam"])
        self.assertEqual(out["palette"][:3], [["Sam", ""], ["Web", "team"], ["lead", "Web"]])
        self.assertEqual(out["typed"], [["Sam", ""]])  # once: no team of that name beside it
        self.assertEqual(out["lit"], [[], ["teams"]])
        self.assertEqual(out["archived"], [[["Sam"], ["Web"]], []])  # turned off: its row says so (a link to its tab), and nothing under Archived

    def test_page_assistant_is_one_member_in_chat_activity_artifacts_live_and_automations(self):
        out = self.page(self.ASST_PAGE + r"""
await loadOverview(); const out = {};
view = "team"; tab = "chat"; team = "assistant"; render = loadTails = select = () => {}; await loadMembers(); out.members = members.map(m => m.display);
// an old quote of "[lead]" still reads as one
out.quote = [quoteParts("> [lead] hi\nok").length, quoteParts("> [Sam] hi\nok").length];
view = "activity"; await loadJournal(); await fake.settle();
const lines = () => [...$("journal").querySelectorAll("li")].filter(li => li.className !== "day").map(li => li.textContent);
out.journal = [texts("a-team", "option"), texts("a-who", "option"), lines()];
$("a-who").value = "lead"; drawJournal(); out.leads = lines(); $("a-who").value = "";
journalTeam = "assistant"; drawJournal(); out.own = [texts("a-who", "option"), lines()]; journalTeam = "";
view = "artifacts"; await loadArtifacts(); await fake.settle();
out.arts = [texts("f-team", "option"), [...$("f-list").children].map(tr => [...tr.children].slice(1, 3).map(td => td.textContent))];
view = "live"; await loadLive(); await fake.settle();
out.live = [texts("lv-team", "option"), texts("lv-tl", ".lv-grp .lv-name"), [...$("lv-tl").querySelectorAll("[data-lane]")].map(r => r.dataset.lane), texts("lv-tl", "a.lv-name")];
old = true; await loadOverview(); await loadLive(); await fake.settle();  // turned off: its lane goes with its place in the picker
out.liveOff = [texts("lv-team", "option"), texts("lv-tl", ".lv-grp .lv-name"), [...$("lv-tl").querySelectorAll("[data-lane]")].map(r => r.dataset.lane)];
old = false; await loadOverview(); await loadLive(); await fake.settle();
view = "automations"; team = null; await drawAutomations();
out.autos = [texts("v-automations", ".folder-h"), texts("v-automations", "li .muted").filter(t => !t.startsWith("next"))];
openAutomation(asstFirst(over.teams));
const form = document.querySelector(".autodlg"), field = () => [...form.querySelectorAll(".autoside label")].map(l => [l.firstChild.textContent, l.hidden]).slice(0, 2);
const to = form.querySelector(".autoside select");
out.form = [[...to.options].map(o => o.textContent), field()];
to.value = "web"; to.onchange(); out.form.push(field());
return out;""")
        self.assertEqual(out["members"], ["Sam"])
        self.assertEqual(out["quote"], [2, 2])
        self.assertEqual(out["journal"], [["Everyone", "Sam", "Web"], ["All members", "lead", "assistant"],
                                          ["Sam: note from assistant", "Weblead: note from web"]])  # its name once
        self.assertEqual(out["leads"], ["Weblead: note from web"])  # a filter by "lead" is about leads
        self.assertEqual(out["own"], [["All members", "Sam"], ["Sam: note from assistant"]])
        self.assertEqual(out["arts"][0], ["Everyone", "Sam", "Web"])
        self.assertEqual(sorted(out["arts"][1]), [["", "Sam"], ["Web", "lead"]])
        self.assertEqual(out["liveOff"], [["Everyone", "Web"], ["Web"], []])  # no lane for it, and no heading
        self.assertEqual(out["live"], [["Everyone", "Sam", "Web"], ["Web"], ["assistant/lead"], ["Sam"]])  # its lane first, no heading, never folded
        self.assertEqual(out["autos"], [["Sam", "Web"], ["mon-fri · 08:30", "Web · lead · daily · 17:00"]])
        self.assertEqual(out["form"], [["Sam", "Web"], [["To", False], ["Member", True]], [["To", False], ["Member", False]]])

    def test_page_assistant_in_activity_mentions_and_paging_and_in_run_now(self):
        out = self.page(self.ASST_PAGE + r"""
asstCalled = "Pip (";  // a name may hold what a RegExp reads
const logs = { assistant: "2026-12-14 lead: asked assistant to check\n2026-12-13 told Pip (x) too\n2026-12-12 the Pipper (y), a xPip (z)", web: "2026-12-14 lead: note" };
const base = fake.answer;
let run = { ok: true, to: "rita", started: true, team: "assistant" };
fake.answer = url => { const [path, q] = url.split("?"), t = new URLSearchParams(q).get("team");
  return path === "/api/journal" ? { text: logs[t] } : path === "/api/schedule-run" ? run : base(url); };
await loadOverview(); const out = {};
view = "activity"; $("v-activity").hidden = false; await loadJournal(); await fake.settle();
const lines = () => [...$("journal").querySelectorAll("li:not(.day, .pager)")].map(li => li.textContent);
const named = who => { $("a-who").value = who; $("a-mode").value = "named"; drawJournal(); return lines(); };
journalTeam = "assistant"; drawJournal(); out.own = named("lead");
journalTeam = ""; $("a-who").value = ""; drawJournal(); out.everyone = named("assistant");
// Show more, where the new rows are the assistant's own, with no team link
logs.assistant = Array.from({ length: 52 }, (_, i) => `2026-12-14 lead: line ${i}`).join("\n");
$("a-who").value = ""; $("a-mode").value = "by"; journalTeam = "assistant"; await loadJournal(); await fake.settle();
$("journal").querySelector(".pager button").click();
out.more = [lines().length, document.activeElement.textContent, document.activeElement.closest("li").textContent];
const said = []; toast = (t, m) => said.push(m.answer.text);
view = "automations"; journalTeam = ""; team = null; await drawAutomations();
const now = async () => { $("v-automations").querySelector("li button").click(); await fake.settle(); };
await now(); run = { ...run, to: "lead" }; await now();
out.said = said;
return out;""")
        self.assertEqual(out["own"], ["Pip (: asked assistant to check", "Pip (told Pip (x) too"])  # not "Pipper (" or "xPip ("
        self.assertEqual(out["everyone"], ["Pip (: asked assistant to check"])  # its journal is searched
        self.assertEqual(out["more"], [52, "Pip (", "Pip (: line 1"])  # the first new row's author
        self.assertEqual(out["said"], ["Sent to rita", "Sent to Pip ("])

    def test_page_assistant_has_its_own_row_and_pip_says_what_all_teams_do(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        cut = lambda src, a, b: src[src.index(a):src.index(b, src.index(a)) + len(b)]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean)}), el = (tag, cls, text) => h(tag, {class: cls}, text);
let over, tree = [], drag = null, heldPtr = false, heldKey = false, dragLate = false, drawn = [], folded = {}, view = "team", team = "assistant", tab = "chat", current = "lead";
const boxes = {}, $ = id => ({replaceChildren: (...k) => { boxes[id] = k; tree = [...boxes["rail-asst"] || [], ...boxes["rail-teams"] || []]; }}), document = {querySelectorAll: () => []}, keepFocus = (box, f) => f(), setTitle = () => {};
let mark = null; const attn = () => mark, bdot = () => null, openBlocks = () => [], span = () => "4 min", pipArt = p => h("svg", {class: p}), teamNode = t => h("div", {team: t.id}), order = {folders: [], teams: []};
""" + cut(app, "const needsOf", "\n};\n") + cut(app, "const compacting", "\n") + page_assistant(app) + cut(app, "const pipState", "\n};\n") + cut(app, "const PIP_SAYS", "\n") + \
            cut(rail, "const ordAt", "\n") + cut(rail, "const ARCH", "\n") + cut(rail, "function byFolder", "\n}\n") + cut(rail, "function asstRow", "\n}\n") + cut(rail, "let settingUp", "\n}\n") + cut(rail, "function asstSlot", "\n}\n") + cut(rail, "function drawRail", "\n}\n") + \
            cut((ROOT / "chat.js").read_text(), "const whoOf", "\n") + r"""
const teamOf = id => over?.teams.find(t => t.id === id), nameOf = id => id, guard = f => f, location = {hash: ""}, poll = f => async () => { try { await f(); } catch (e) {} };
let loadOverview = async () => {};
const calls = [], api = async (...a) => { calls.push(a); return {id: "assistant"}; };
const m = (name, o) => ({name, state: "idle", queued: 0, status_text: "", ...o});
const T = (id, o) => ({id, name: id, folder: "", members: [m("lead")], ...o});
const asks = {status_text: "waiting\nNeeds you: a review"}, held = T("c", {members: [m("lead", {queued: 1})]});
const busy = T("b", {members: [m("lead", {state: "working"})]}), packing = T("p", {members: [m("bob", {state: "working", compacting: "2026-01-01T00:00:00Z"})]}), ask = T("n", {members: [m("lead", asks)]});
const out = [[T("a")], [T("a"), busy], [busy, packing], [packing, held, busy], [held, ask, packing],
  [T("o")], [T("w", {members: [m("bob", asks)]})], [{...ask, archived: "1"}, {...held, archived: "1"}]].map(pipState);
out.push(Object.keys(PIP_SAYS));
const shown = () => tree.map(n => n.a.team || (n.a.class || "").split(" ").pop());
const asst = T("assistant", {folder: "Work", favorite: true});
over = {teams: [T("a"), asst, T("b", {favorite: true})]}; drawRail();
const row = tree[0]; out.push(shown(), [row.a.href, row.a["aria-current"], row.kids[0].a.class]);
const marked = (t, c) => { tab = t; current = c; drawRail(); return tree[0].a["aria-current"]; };
out.push([marked("settings", "lead"), marked("hire", "lead"), marked("chat", "bob"), marked("chat", "lead")]);
asst.members = [m("lead", {state: "working", since: {ts: 1}})]; view = "dash"; drawRail(); const said = () => { const t = n => typeof n === "string" ? n : n.kids.map(t).join(""); return t(tree[0].kids[1].kids[1]); };  // the card's second line
out.push([tree[0].a["aria-current"], tree[0].kids[0].a.class, said()]);
over = {teams: [T("a")]}; drawRail(); out.push(shown());
folded[ARCH] = false; over = {teams: [T("assistant", {archived: "1"})]}; drawRail(); out.push(shown());
over = {teams: [asst, T("a")]}; const who = t => { team = t; return [whoOf("lead"), whoOf("you")]; }; out.push([who("assistant"), who("a")]);
asst.name = "Sam Vimes"; team = "assistant"; drawRail(); const named = [tree[0].a.title, tree[0].kids[1].kids[0].kids, whoOf("lead")];
asst.name = "Assistant"; drawRail(); named.push(tree[0].kids[1].kids[0].kids, asstName({id: "assistant", name: "assistant"}), asstName(undefined)); asst.name = "assistant"; out.push(named);
// the card's states: Pip's face, the class, the words, the badge after them
const card = () => [tree[0].a.class, tree[0].kids[0].a.class, said(), tree[0].kids[1].kids[1].kids[0]?.a?.class || null, tree[0].kids.length, tree[0].a.title];
asst.members = [m("lead")]; drawRail(); const cards = [card()];
asst.members = [m("lead", {state: "working", since: {ts: 1}})]; drawRail(); cards.push(card());
mark = h("i", {class: "attn amber"}, "1"); drawRail(); cards.push(card(), tree[0].kids.at(-1).a.class);  // needs you wins over working
mark = null; asst.name = "Igor's very long personal assistant"; drawRail(); cards.push(tree[0].kids[1].kids[0].kids, tree[0].a.title); asst.name = "assistant";  // the whole name is there: CSS cuts it
over = {teams: [T("assistant", {archived: "1", name: "Igor's very long personal assistant"})]}; drawRail(); cards.push(card()); over = {teams: [asst, T("a")]};
out.push(cards);
over = null; drawRail(); out.push(shown());  // no overview yet: nothing is offered
over = {teams: []}; drawRail(); const setup = tree[0];
Promise.all([setup.a.onclick(), setup.a.onclick()]).then(async () => {
  out.push([setup.kids, calls.slice(), location.hash, setup.a["data-k"] === row.a["data-k"]]);
  location.hash = ""; loadOverview = async () => { throw new Error("down"); }; await setup.a.onclick(); out.push(location.hash);  // made, but the refresh failed
  console.log(JSON.stringify(out)); });"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[:8], ["idle", "working", "compact", "compact", "needs", "idle", "idle", "idle"])
        says, shown, row, elsewhere, awake, without, archived, names, named, cards, loading, setup, offline = out[8:]
        self.assertEqual(named, ["Sam Vimes: Working, 4 min", ["Sam Vimes"], "Sam Vimes", ["Assistant"], "Assistant", "Assistant"])  # its name, else Assistant
        self.assertEqual(cards, [  # [row class, Pip, the second line, its mark, children]: idle, working, needs you (amber Pip and line, the count), turned off
            ["m asst", "av idle", "Personal assistant", None, 2, "Assistant: Personal assistant"], ["m asst", "av", "Working, 4 min", "st working", 2, "Assistant: Working, 4 min"],
            ["m asst un", "av", "Needs you", None, 3, "Assistant: Needs you"], "attn amber", ["Igor's very long personal assistant"], "Igor's very long personal assistant: Working, 4 min",
            ["m asst off", "av idle", "Turned off", None, 2, "Turn it on in Settings"]])
        css = (ROOT / "app.css").read_text()  # a long name ends in an ellipsis at the card's edge, in the turned-off card too (same rules)
        self.assertRegex(css, r"#tree a\.m\.asst \.a2 \{[^}]*min-width: 0; overflow: hidden;")
        self.assertRegex(css, r"#tree a\.m\.asst \.nm \{[^}]*overflow: hidden; text-overflow: ellipsis; white-space: nowrap;")
        self.assertRegex(css, r"#tree a\.m\.asst small \{[^}]*overflow: hidden;")
        self.assertEqual(elsewhere, [False, False, False, "page"])  # current only on its lead's chat
        self.assertEqual(names, [["Assistant", "you"], ["lead", "you"]])  # its lead goes by the row's name, nobody else's does
        self.assertEqual(shown, ["asst", "favs", "a"])  # pinned above everything, and nowhere else though starred
        self.assertEqual(row, ["#/teams/assistant/chat/lead", "page", "av idle"])
        self.assertEqual(awake, [False, "av", "Working, 4 min"])
        # no assistant: the slot offers to make one; a turned-off one is a link to its tab; two presses make one team and open its chat
        self.assertEqual((loading, without, archived), ([], ["asst-setup", "a"], ["off"]))
        self.assertEqual(setup, [["Set up assistant"], [["/api/teams", {"name": "Assistant"}, None]], "#/teams/assistant/chat/lead", True])  # same focus key as the row
        self.assertEqual(offline, "#/teams/assistant/chat/lead")
        # a drawing for every state and both faces, in the page's template
        art = cut((ROOT / "index.html").read_text(), '<template id="pip-art">', "</template>")
        self.assertEqual(re.findall(r'class="pet pip ([^"]+)"', art), ["idle", "working", "needs", "compact", "av", "av idle"])
        self.assertEqual(sorted(says), sorted(["idle", "working", "needs", "compact"]))

    def test_page_assistant_chat_says_what_it_is_for_until_the_first_message(self):
        page = (ROOT / "index.html").read_text()
        hint = page[page.index('<div id="asst-hint">'):page.index('<div id="turnmap"')]
        self.assertEqual([t.strip() for t in re.findall(r"<(?:p|li)>(.*?)</(?:p|li)>", hint)], [
            "<b>Your assistant</b>",
            "One chat for everything, across all your teams.",
            '<b>Ask what\'s going on.</b> "What needs me today?" "How far is web-app with the login page?"',
            '<b>Hand work to a team.</b> "Ask api\'s lead to add rate limits." It shows you the team and the exact message, and sends it only after your yes.',
            "<b>Think out loud.</b> Ideas, plans, priorities, or questions that aren't about any team.",
            "It reads every team's status and history, but doesn't write code or change team settings unless you ask. Answers from a team show up in that team's chat."])
        css = (ROOT / "app.css").read_text()
        self.assertIn("#asst-hint { display: none;", css)
        self.assertIn("#conv-head.asst ~ #logbox > #log[data-nomsg] ~ #asst-hint { display: block; }", css)  # when data-nomsg is set: the log test

    def test_page_assistant_chat_folds_each_talk_into_a_row_that_grows_and_can_be_deleted(self):
        out = self.page(self.ASST_PAGE + r"""
modelList = { cli: {} };
const E = (n, from, kind, text, o) => ({ ts: TS(n), from, kind, text, ...o });
const talk = (n, from, text, id = "aaaa1111") => E(n, from, "talk", text, { talk: id });
let LOG = [E(1, "you", "msg", "hi"), talk(2, "you", "what is up"), talk(3, "lead", "All quiet."), E(4, "lead", "msg", "Hello."), talk(5, "you", "other talk", "bbbb2222")];
const base = fake.answer;
fake.answer = (url, body) => {
  if (url.startsWith("/api/log/")) {
    if (!url.includes("team=assistant")) return { entries: [], next: 0, start: 0 };
    const at = +(/after=(\d+)/.exec(url) || [0, 0])[1];
    return { entries: LOG.slice(at), next: LOG.length, start: 0 };
  }
  if (url === "/api/talk-delete") { if (fake.fail) throw new Error(fake.fail); return { ok: true, removed: 2 }; }
  return /^\/api\/(pins|topics)/.test(url) ? [] : base(url, body);
};
innerWidth = 1200;
await loadOverview(); await fake.settle();
location.hash = "#/teams/assistant/chat/lead"; route(); await fake.settle(); await loadMembers(); await fake.settle(); await loadLog(); await fake.settle();
const log = $("log"), rows = () => [...log.children].filter(n => n.classList.contains("talk")), lines = r => [...r.querySelectorAll(".tk-line")].map(n => n.textContent);
const clock = n => time(TS(n), true);
const out = { kids: [...log.children].map(n => n.classList.contains("talk") ? "talk" : n.className) };
const [row, other] = rows();
out.summary = [row.firstElementChild.textContent, other.firstElementChild.textContent];
out.expect = [`Talk ${clock(2)}\u2013${clock(3)} \u00b7 1 phrase`, `Talk ${clock(5)}\u2013${clock(5)} \u00b7 1 phrase`];
out.lines = lines(row);
out.note = row.querySelector(".tk-note").textContent;
out.noacts = [row.querySelectorAll(".acts, .reply-btn, .pin-btn").length, log.querySelectorAll(".unread-line").length, drawnBoxes().length];
// the talk goes on: the open row stays, the line comes in its place, the count follows; no jump for the reader
row.open = true; pinned = false; unseen = false;
LOG.push(talk(6, "you", "and more"), talk(7, "lead", "Sure."));
await loadLog(); await fake.settle();
out.grown = [rows().length, rows()[0] === row, row.open, row.firstElementChild.textContent, lines(row), unseen];
await loadLog(); await fake.settle();  // nothing new: no second copy
out.again = [rows().length, lines(row).length];
LOG.push(E(8, "lead", "msg", "News."));
await loadLog(); await fake.settle();
out.news = unseen;
// a move changes an earlier line: the log is read again from its first line; the rows stay (their lines aren't drawn twice)
getSelection = () => null; LOG[0] = E(1, "you", "msg", "hi!"); movesSeen.set(logKey, 0); members.find(m => m.name === "lead").moves = 5;
await loadLog(); await fake.settle();
out.reread = [rows().length, rows()[0] === row, lines(row).length, drawnBoxes().map(b => b._e.text)];
// Delete: the first click asks, a lapse puts it back, the second click deletes
const del = row.querySelector("button");
fake.asked.length = 0;
del.onclick(); await fake.settle(); out.ask = [del.textContent, fake.asked.length];
fake.run(); out.lapse = del.textContent;
del.onclick(); await fake.settle(); del.onclick(); await fake.settle(); out.sent = fake.asked.filter(a => a[0] === "/api/talk-delete");
out.gone = [rows().length, row.isConnected];
// a failure is said in the row, which stays
const del2 = other.querySelector("button"); fake.fail = "no such talk";
del2.onclick(); del2.onclick(); await fake.settle();
out.failed = [rows().length, other.querySelector(".tk-fail").textContent, del2.disabled, del2.textContent];
// another team's chat never draws them
const web = document.createElement("div");
out.web = (() => { const w = $("log"); draw([talk(9, "you", "x", "cccc3333")], w, "lead", "web", []); return rows().length; })();
return out;""")
        self.assertEqual(out["kids"], ["entry msg you", "talk", "entry msg", "talk"])
        self.assertEqual(out["summary"], out["expect"])
        self.assertEqual(out["lines"], ["You (heard): what is up", "Sam: All quiet."])
        self.assertIn("The assistant is told what was said before its next answer.", out["note"])
        self.assertIn("pause Talk, or delete the talk, when others speak.", out["note"])
        self.assertEqual(out["noacts"], [0, 0, 2])  # not messages: no Reply, Pin or unread line, and not among the drawn boxes
        self.assertEqual(out["grown"][:3], [2, True, True])
        self.assertRegex(out["grown"][3], r"· 2 phrases$")
        self.assertEqual(out["grown"][4], ["You (heard): what is up", "Sam: All quiet.", "You (heard): and more", "Sam: Sure."])
        self.assertFalse(out["grown"][5])  # a talk going on doesn't ask to be read
        self.assertEqual(out["again"], [2, 4])
        self.assertTrue(out["news"])  # a message does
        self.assertEqual(out["reread"], [2, True, 4, ["hi!", "Hello.", "News."]])
        self.assertEqual(out["ask"], ["Delete this talk? Click again", 0])
        self.assertEqual(out["lapse"], "Delete this talk")
        self.assertEqual(out["sent"], [["/api/talk-delete", {"team": "assistant", "talk": "aaaa1111"}]])
        self.assertEqual(out["gone"], [1, False])
        self.assertEqual(out["failed"], [1, "Couldn't delete: no such talk", False, "Delete this talk"])
        self.assertEqual(out["web"], 1)  # the assistant's own row only: web's lead has none

    def test_page_assistant_chat_rereads_when_a_talk_is_deleted_and_counts_alike_phrases_apiece(self):
        out = self.page(self.ASST_PAGE + r"""
modelList = { cli: {} };
const talk = (n, from, text, id) => ({ ts: TS(n), from, kind: "talk", text, talk: id });
const same = talk(2, "you", "yes", "aaaa1111");
let LOG = [talk(1, "you", "hello", "aaaa1111"), same, { ...same }, talk(3, "lead", "Done.", "aaaa1111"), talk(5, "you", "other", "bbbb2222")];
const base = fake.answer;
fake.answer = (url, body) => {
  if (url.startsWith("/api/log/")) {
    const at = +(/after=(\d+)/.exec(url) || [0, 0])[1], kept = LOG.slice(at).filter(e => !e.blank);  // a deleted line is blank: not an entry, the line numbers stay
    return { entries: kept, next: LOG.length, start: 0 };
  }
  return /^\/api\/(pins|topics)/.test(url) ? [] : base(url, body);
};
innerWidth = 1200; getSelection = () => null;
await loadOverview(); await fake.settle();
location.hash = "#/teams/assistant/chat/lead"; route(); await fake.settle(); await loadMembers(); await fake.settle(); await loadLog(); await fake.settle();
const log = $("log"), rows = () => [...log.querySelectorAll(".talk")], lines = r => [...r.querySelectorAll(".tk-line")].map(n => n.textContent);
const lead = () => members.find(m => m.name === "lead"), at = new Map();
const out = { first: rows().map(r => [r.dataset.talk, r.firstElementChild.textContent.replace(/^.* · /, ""), lines(r).length]) };
// another window deleted the first talk: its lines come back blank; the number says so
LOG.forEach(e => { if (e.talk === "aaaa1111") e.blank = true; });
await loadLog(); await fake.settle(); out.unchanged = rows().length;  // nothing says it yet
lead().deleted = 1;
await loadLog(); await fake.settle();
out.after = rows().map(r => [r.dataset.talk, lines(r).length]);
await loadLog(); await fake.settle(); out.again = rows().length;  // read once, not on every poll
return out;""")
        self.assertEqual(out["first"], [["aaaa1111", "3 phrases", 4], ["bbbb2222", "1 phrase", 1]])  # two alike phrases in one second are two
        self.assertEqual(out["unchanged"], 2)
        self.assertEqual(out["after"], [["bbbb2222", 1]])
        self.assertEqual(out["again"], 1)

    def test_page_assistant_chat_keeps_talk_lines_of_one_second_in_log_order_and_new_rows_in_their_place(self):
        out = self.page(self.ASST_PAGE + r"""
modelList = { cli: {} };
const talk = (n, from, text, id) => ({ ts: TS(n), from, kind: "talk", text, talk: id });
const msg = (n, text) => ({ ts: TS(n), from: "you", kind: "msg", text });
// all one second: the log's order is the only order there is
let windowed = true, LOG = [talk(2, "you", "one", "aaaa1111"), talk(2, "lead", "two", "aaaa1111"), talk(2, "you", "three", "aaaa1111"), talk(2, "lead", "four", "aaaa1111")];
const base = fake.answer;
fake.answer = (url, body) => {
  if (url.startsWith("/api/log/")) {
    const at = +(/after=(\d+)/.exec(url) || [0, 0])[1], before = /before=(\d+)/.exec(url), lim = /limit=(\d+)/.exec(url);
    if (before) return { entries: LOG.slice(0, +before[1]), next: LOG.length, start: 0 };
    if (lim && windowed) return { entries: LOG.slice(2), next: LOG.length, start: 2 };  // the window: the last two lines
    return { entries: LOG.slice(at).filter(e => !e.hide), next: LOG.length, start: 0 };
  }
  return /^\/api\/(pins|topics)/.test(url) ? [] : base(url, body);
};
innerWidth = 1200; getSelection = () => null;
await loadOverview(); await fake.settle();
location.hash = "#/teams/assistant/chat/lead"; route(); await fake.settle(); await loadMembers(); await fake.settle(); await loadLog(); await fake.settle();
const log = $("log"), lines = r => [...r.querySelectorAll(".tk-line")].map(n => n.textContent.replace(/^[^:]*: /, ""));
const out = { window: lines(log.querySelector(".talk")) };
await older(); await fake.settle();
out.older = lines(log.querySelector(".talk"));
// a reread that brings a row older than the messages drawn below the others
LOG = [msg(1, "m1"), talk(2, "you", "t1", "aaaa1111"), talk(4, "you", "t2", "bbbb2222"), msg(6, "m2"), talk(8, "you", "t3", "cccc3333")];
windowed = false; LOG[2].hide = true; $("log").replaceChildren(); next = 0; oldest = 0; since = null; await loadLog(); await fake.settle();
const kinds = () => [...log.children].map(n => n.classList.contains("talk") ? "talk:" + n.dataset.talk : n._e?.text || n.className);
out.before = kinds();
delete LOG[2].hide; members.find(m => m.name === "lead").deleted = 1;
await loadLog(); await fake.settle();
out.after = kinds();
return out;""")
        self.assertEqual(out["window"], ["three", "four"])
        self.assertEqual(out["older"], ["one", "two", "three", "four"])  # Show older's lines are before the ones read first
        self.assertEqual(out["before"], ["m1", "talk:aaaa1111", "m2", "talk:cccc3333"])
        self.assertEqual(out["after"], ["m1", "talk:aaaa1111", "talk:bbbb2222", "m2", "talk:cccc3333"])

    def test_page_tree_favorites_group_holds_starred_teams(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        cut = lambda a, b: rail[rail.index(a):rail.index(b, rail.index(a)) + len(b)]  # noqa: E731
        js = r"""const h = (tag, a, ...kids) => ({tag, a: a || {}, kids: kids.flat(Infinity).filter(Boolean)}), el = (tag, cls, text) => h(tag, {class: cls}, text);
let order = {folders: [], teams: []}, folded = {}, treeShut = {}, view = "dash", team = null, tab = "chat", drag = null, dragLate = false, drawn = [], saving = false, heldPtr = false, heldKey = false, dropMark = null, over, tree = [], starred = [], calls = [];
const rt = {contains: () => false, replaceChildren: (...k) => tree = k, addEventListener: (t, f) => on["tree " + t] = f}, $ = () => rt, document = {querySelectorAll: () => [], querySelector: () => null}, localStorage = {setItem() {}};
const attn = ts => ts.map(t => t.alarm || "").join("") || null, bdot = () => null, openBlocks = () => [], setTitle = () => {}, teamRows = () => null, setFav = (...a) => starred.push(a), asstSlot = () => [], isAssistant = () => false, teamsOnly = l => l, teamOf = () => null;
const on = {}, later = [], window = {addEventListener: (t, f) => on[t] = f}, setTimeout = f => later.push(f);
const guard = f => f, lastDraw = {}, loadOverview = async () => {}, api = async (...a) => calls.push(a), placeOrder = (dr, d) => { calls.push(["order", dr.id, d.id]); return order; }, FOLDED = "f", ORDER = "o";
""" + cut("const saveTree", "\n") + cut("const ordAt", "\n") + cut("const ARCH", "\n") + cut("function byFolder", "\n}\n") + cut("function dropAt", "\n}\n") + cut("const dropTeam", "\n});\n") + cut("const favLabel", "\n") + \
            cut("function teamNode", "\n}\n") + cut("function keepFocus", "\n}\n") + cut("function drawRail", "\n}\n") + cut("function dragEnd", "\n}\n") + "{\n" + cut('const nav = $("tree");', "\n}\n") + r"""
const all = (n, f, out = []) => { if (typeof n !== "string") { if (f(n)) out.push(n); n.kids.forEach(k => all(k, f, out)); } return out; };
const T = (id, o) => ({id, name: id, folder: "", members: [], ...o});
const every = f => all({a: {}, kids: tree}, f);
const show = () => tree.map(n => [n.a.class.startsWith("fgroup") ? n.a.class : "team", all(n, x => x.a["data-k"]?.startsWith("t:")).map(x => x.a["data-k"].slice(2))]);
over = {teams: [T("a"), T("b", {folder: "Work", favorite: true}), T("c", {folder: "Work"}), T("old", {archived: "1", favorite: true}), T("bad", {unreadable: true})]};
folded[ARCH] = false;
drawRail();
const out = [show(), every(x => x.a.class === "fav").map(x => [x.a["data-k"], x.a["aria-pressed"], x.a["aria-label"], x.kids[0]])];
every(x => x.a.class === "fav").forEach(x => x.a.onclick()); out.push(starred);
const head = all(tree[0], x => x.a.class === "folder")[0];
out.push([head.a.draggable, all(head, () => 1).flatMap(x => x.kids.filter(k => typeof k === "string"))]);
head.a.onclick(); out.push(show()[0]); folded[FAVS] = false;
const [, b, c] = over.teams;
b.favorite = false; drawRail(); out.push(show());  // unstarred: back in its folder
// Work's teams are all starred: its heading stays (a drop target), with nothing counted or marked
const words = () => { const f = every(x => x.a["data-k"] === "f:Work")[0]; return [f.a.class, ...all(f, () => 1).flatMap(x => x.kids.filter(k => typeof k === "string"))]; };
Object.assign(b, {favorite: true, members: [{state: "working"}], alarm: "!"}); c.favorite = true; folded.Work = true; drawRail(); out.push([show(), words()]);
b.favorite = false; drawRail(); out.push(words()); b.favorite = true; c.favorite = false; delete folded.Work; drawRail();
// drops: on the Favorites group a team is starred; a starred one only changes places with one of its own folder
const row = id => ({dataset: {t: id}, getBoundingClientRect: () => ({top: 0, height: 10})});
const target = {".fgroup.favs": {}}, e = {clientY: 0, target: {closest: s => target[s]}};
const drop = (id, onto) => { drag = {kind: "team", id}; target["a[data-t]"] = onto && row(onto); const d = dropAt(e); return d && [d.folder, d.pos, d.id || null]; };
drag = {kind: "team", id: "c"}; const d = dropAt(e); out.push(d.folder);
const drops = [drop("c", "b"), drop("b"), drop("bad")];
over.teams[0].favorite = c.favorite = true; drawRail(); drops.push(drop("b", "c"), drop("b", "a"), drop("b", "b"));
over.teams[0].favorite = c.favorite = false; drawRail(); delete target[".fgroup.favs"]; drops.push(drop("b", "c"));  // dragged out onto a team: as any
drag = {kind: "folder", id: "Work"}; target[".fgroup"] = {querySelector: () => ({dataset: {folder: FAVS}})}; drops.push(dropAt(e));
out.push(drops);
// its one row folds, is marked and stays in a folded group like any other team's
const at = k => every(x => x.a["data-k"] === k)[0].a, seen = () => { drawRail(); return [at("t:b")["aria-current"], at("c:b")["aria-expanded"], every(x => x.a["data-k"] === "t:b").length]; };
drag = null; view = "team"; team = "b"; const see = [seen()];
tab = "settings"; see.push(seen()); tab = "chat";
at("c:b").onclick(); see.push(seen()); at("c:b").onclick(); see.push(seen());
folded[FAVS] = true; drawRail(); see.push(show()[0]); team = "a"; drawRail(); see.push(show()[0]);
out.push(see);
team = null; view = "dash"; folded[FAVS] = true;  // as the drop below expects it
(async () => {
  await dropTeam({kind: "team", id: "c"}, d); out.push(calls, folded[FAVS]);  // starred and the group opened, not moved
  // a reorder inside Favorites saves the order only and leaves Work folded; one for a team that has since left Work does nothing
  const done = []; c.favorite = true; folded.Work = true; drag = null; drawRail(); target[".fgroup.favs"] = {};
  drag = {kind: "team", id: "c"}; target["a[data-t]"] = row("b"); const r = dropAt(e); drag = null;
  calls = []; await dropTeam({kind: "team", id: "c"}, r); done.push(calls, folded.Work);
  calls = []; c.folder = "Play"; drawRail(); await dropTeam({kind: "team", id: "c"}, r); done.push(calls);
  c.folder = "Work"; c.favorite = false; delete folded.Work; drawRail();
  const btn = (k, ariaPressed) => ({dataset: {k}, ariaPressed, focus() { out.push("focus " + k); }, scrollIntoView(o) { done.push(["scroll", k, o.block]); }});
  let kids = [btn("s:b", "true")]; const box = {contains: () => true, querySelectorAll: () => kids, querySelector: () => kids[0]};
  document.activeElement = kids[0];
  keepFocus(box, () => kids = [btn("c:a"), btn("s:b", "false")]);  // unstarred: the star on its row, wherever that went
  keepFocus(box, () => kids = [btn("c:a")]);  // into a folded folder: the top of the tree
  // only (un)starring scrolls to the star: not the poll's redraw of the same one
  for (const now of ["false", "true"]) { kids = [btn("s:b", "false")]; document.activeElement = kids[0]; keepFocus(box, () => kids = [btn("s:b", now)]); }
  drag = null; const press = [], redrawn = () => { const was = tree; drawRail(); return tree !== was; };
  const release = (t, ev = {}) => { const was = tree; on[t](ev); const early = tree !== was; later.splice(0).forEach(f => f()); return [early, tree !== was]; };
  const space = {key: " "}, down = (button = 0) => on["tree pointerdown"]({button});
  down(); press.push(redrawn(), release("pointerup"));  // waits, then draws after the click
  on["tree keydown"](space);  // Space clicks on release too, and only its own release ends it
  press.push(redrawn(), release("keyup", {key: "Shift"}), release("pointerup"), release("keyup", space));
  down(); press.push(redrawn(), release("keyup", space), release("pointermove", {buttons: 1}), release("pointermove", {buttons: 0}));  // a missed pointerup
  on["tree keydown"](space); down(); press.push(redrawn(), release("blur"));  // ends both
  down(2); press.push(redrawn(), release("pointerup"));  // only the main button holds
  down(); redrawn(); const was = tree; on["tree dragend"](); press.push(tree !== was);  // a drag's end releases the pointer
  out.push(press);
  out.push(done);
  console.log(JSON.stringify(out));
})();"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        shown, stars, clicks, head, shut, unstarred, allstarred, counted, folder, drops, see, calls, folded, own, top, again, same, press, done = out
        group = lambda *ids: ["fgroup favs", list(ids)]  # noqa: E731
        rest = [["team", ["a"]], ["team", ["bad"]]]
        old = ["fgroup archived", ["old"]]
        self.assertEqual(shown, [group("b"), *rest, ["fgroup", ["c"]], old])  # a starred team shows in Favorites only
        # no star on an archived or unreadable team; the name stays, aria-pressed has the state
        self.assertEqual(stars, [["s:b", "true", "Favorite b", "★"], ["s:a", "false", "Favorite a", "☆"], ["s:c", "false", "Favorite c", "☆"]])
        self.assertEqual(clicks, [["b", False], ["a", True], ["c", True]])
        self.assertEqual(head, ["false", ["▾", "Favorites"]])
        self.assertEqual(shut, group())
        self.assertEqual(unstarred, [*rest, ["fgroup", ["b", "c"]], old])  # an archived favorite alone makes no group
        self.assertEqual(allstarred, [[group("b", "c"), *rest, ["fgroup", []], old], ["folder", "▸", "Work"]])
        self.assertEqual(counted, ["folder un", "▸", "Work", "!", "1 working"])
        self.assertEqual(folder, " Favorites")
        starred = [" Favorites", "in", None]
        self.assertEqual(drops, [starred, None, None, ["Work", "before", "c"], None, None, ["Work", "before", "c"], None])
        marked = lambda current, open_: [current, open_, 1]  # noqa: E731
        self.assertEqual(see, [marked(False, "true"), marked("page", "true"), marked("page", "false"), marked(False, "true"), group("b"), group()])
        waited, drawn, still = False, [False, True], [False, False]
        self.assertEqual(press, [waited, drawn, waited, still, still, drawn, waited, still, still, drawn, waited, drawn, True, still, True])
        self.assertEqual((calls, folded), ([["/api/settings", {"favorite": True}, "c"]], False))
        self.assertEqual((own, top, again, same), ("focus s:b", "focus c:a", "focus s:b", "focus s:b"))
        scroll = lambda k: ["scroll", k, "nearest"]  # noqa: E731
        self.assertEqual(done, [[["order", "c", "b"]], True, [], scroll("s:b"), scroll("c:a"), scroll("s:b")])

    def test_page_team_view_is_the_chat_with_settings_and_hire_in_its_place(self):
        page = page_text()
        for gone in ('id="tabs"', "tab-members", 'id="m-rows"', "drawMembersTab"):
            self.assertNotIn(gone, page)
        self.assertIn('id="t-gear" aria-label="Team settings" title="Team settings"', page)
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        js = r"""
const els = {}, $ = id => els[id] ||= {id, attrs: {}, dataset: {}, classList: {toggle(c, on) { this[c] = on; }}, setAttribute(k, v) { this.attrs[k] = v; }, focus() { document.activeElement = this; },
  contains(n) { return n === this; }, append(n) { n.parentNode = this; }, before(n) { n.parentNode = $("conv-head"); }};
const docked = () => false;
const document = {activeElement: null}, location = {hash: "", replace(h) { this.hash = h; }}, window = {scrollTo() {}};
const h = (tag, props, ...kids) => ({props, text: kids.filter(k => typeof k === "string").join(""), kids}), el = (tag, cls, text) => text;
let view = "dash", team = null, tab = "chat", flash = "", wantMember = null, current = null, over = null, topic = ""; const openChat = () => {};
const link = () => ({shown: true, getClientRects() { return this.shown ? [1] : []; }, focus() { document.activeElement = this; }}), hireLink = link(), chevron = link();
let links = {'[data-k="h:t"]': hireLink, '[data-k="c:t"]': chevron};
$("rail-teams").querySelector = q => links[q] || null;
const noop = () => {}, setTitle = noop, switchTeam = t => { team = t; }, fit = noop, restoreScroll = noop, poll = f => f, fillSettings = noop;
const listed = m => !m.fired, drawNewTeam = noop, openAppSettings = noop, render = noop, drawInsp = noop, plugLeave = noop, composerCheck = noop;
let gone; const ASSISTANT = "assistant", teamOf = id => ({id, archived: gone});
""" + rail[rail.index("function route()"):rail.index('window.addEventListener("hashchange", route)')] + \
            rail[rail.index("// The team page shows one of these"):rail.index("function switchTeam")] + \
            r"""
const at = hash => { location.hash = hash; route(); return [tab, ["chat", "settings", "hire"].filter(x => !$("tab-" + x).hidden).join(), $("main").classList.chat, $("t-back").hidden, $("t-gear").attrs["aria-current"], $("t-gear").href, $("t-actions").parentNode.id]; };
const out = ["#/teams/t/chat", "#/teams/t/settings", "#/teams/t/hire", "#/teams/t/members", "#/teams/t/files-links"].map(at);
const landed = () => document.activeElement === $("t-gear") ? "t-gear" : document.activeElement === hireLink ? "+ Hire" : document.activeElement === chevron ? "chevron" : "";
for (const [panel, button] of [["settings", "t-back"], ["hire", "t-back"], ["hire", "hire-cancel"]]) {
  at("#/teams/t/" + panel); document.activeElement = $(button); at("#/teams/t/chat");
  out.push(landed());
}
const cancel = () => { at("#/teams/t/hire"); document.activeElement = $("hire-cancel"); at("#/teams/t/chat"); return landed(); };
delete links['[data-k="h:t"]']; out.push(cancel());  // the team was folded meanwhile
chevron.shown = false; out.push(cancel());  // the whole tree is
at("#/artifacts"); out.push($("main").classList.chat);
// the assistant's chat: the gear, and the panel's Settings link, lead to the app's Assistant tab, turned off too; its team form and hire form are that tab
const gear = p => { at("#/teams/assistant/" + p); return [$("t-gear").href, $("insp-set").href, $("t-gear").attrs["aria-label"]]; };
out.push(gear("chat")); gone = "1"; out.push(gear("chat"));
for (const p of ["settings", "hire"]) { location.hash = "#/teams/assistant/" + p; route(); out.push(location.hash); }
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        chat_view = ["chat", "chat", True, True, "false", "#/teams/t/settings", "conv-head"]  # one header line: the gear is in it
        self.assertEqual(out, [
            chat_view, ["settings", "settings", False, False, "page", "#/teams/t/settings", "t-head"], ["hire", "hire", False, False, "false", "#/teams/t/settings", "t-head"],
            chat_view, chat_view,  # old tab names are just the chat
            "t-gear", "+ Hire", "+ Hire", "chevron", "t-gear", False,
            ["#/settings/assistant"] * 2 + ["Assistant settings"], ["#/settings/assistant"] * 2 + ["Assistant settings"],
            "#/settings/assistant", "#/settings/assistant"])
        css = (ROOT / "app.css").read_text()
        self.assertIn('#v-team[data-tab="chat"]:not(.missing, .unreadable) .thead { display: none; }', css)
        self.assertIn('#v-team.unreadable :is(#c-team, #c-team + span) { display: none; }', css)
        self.assertIn("main.chat { display: flex; flex-direction: column; height: calc(100 * var(--vh));", css)
        self.assertIn('<main id="main">', page)
        self.assertRegex(css, r"#title \{ flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;")  # a long name leaves the buttons alone

    def test_page_late_hire_answer_leaves_another_team_alone(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "members.js").read_text()
        js = r"""
let team, wantMember, resets, loads, answer;
const location = {}, els = {}, $ = id => els[id] ||= {value: "", reset() { resets++; }};
const guard = f => f, api = () => new Promise(r => answer = r), loadMembers = async () => { loads++; }, loadOverview = () => {}, poll = f => f;
""" + src[src.index('$("hire").onsubmit'):src.index("function showModels")] + r"""
const hire = async then => {
  team = "demo"; wantMember = null; location.hash = "#before"; resets = loads = 0;
  const done = $("hire").onsubmit({preventDefault() {}});
  team = then; answer({note: "ann"}); await done;
  return [location.hash, wantMember, resets, loads];
};
(async () => console.log(JSON.stringify([await hire("demo"), await hire("other"), await hire(null)])))();
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        left = ["#before", None, 0, 0]
        self.assertEqual(out, [["#/teams/demo/chat/ann", "ann", 1, 1], left, left])

    def artifacts_js(self, script):
        """Runs `script` over the page's route() and Artifacts code with a fake DOM; it prints JSON."""
        if not shutil.which("node"):
            self.skipTest("node not installed")
        rail = (ROOT / "rail.js").read_text()
        members = (ROOT / "members.js").read_text()
        js = r"""
let focused = null;
const node = (tag, props, kids) => ({tag, props: {...props}, kids: kids.flat(Infinity).filter(k => k !== false && k != null && k !== ""), value: "",
  classList: {add() {}, remove() {}, toggle() {}}, setAttribute(k, v) { this.props[k] = v; }, removeAttribute(k) { delete this.props[k]; },
  append(...k) { this.kids.push(...k); }, replaceChildren(...k) { this.kids = k; }, querySelectorAll() { return []; }, focus() { focused = this; }});
const h = (tag, props, ...kids) => node(tag, props || {}, kids), el = (tag, cls, text) => h(tag, {class: cls}, text);
const els = {}, $ = id => els[id] ||= node("div", {}, []);
$("f-prev").hidden = true;  // as in index.html
let dialog = null;
const keys = [], document = {addEventListener: (type, f) => keys.push(f), querySelector: () => dialog};
// Escape as the page gets it: from body unless a target is given
const esc = more => { const e = {key: "Escape", target: {matches: () => false}, preventDefault() { this.defaultPrevented = true; }, ...more}; keys.forEach(f => f(e)); return !!e.defaultPrevented; };
let pageN = 50, showMore;
const byFolder = ts => [["", ts]], PAGE = 50, paged = (id, key, items, draw, redraw) => (showMore = redraw, items.slice(0, pageN).map(draw)), history = {replaceState(s, t, url) { location.hash = url; }};
const location = {hash: ""}, window = {scrollTo() {}};
const poll = fn => () => fn(), ago = ts => "ago " + ts.slice(8, 10), agoShort = ago, stamp = ts => ts, time = ts => ts, viewImage = () => {}, IMG = /\.png$/, fileUrl = (f, t) => `${t}:${f.path}`;
const md = text => [el("md", "", text)];
""" + page_assistant(page_text()) + members[members.index("let journal = []"):members.index("async function loadJournal")] + members[members.index("// ---------- artifacts page"):members.index("// ---------- live page")] + r"""
let view = "dash", team = null, tab = "chat", flash = "", members = [], current = null, wantMember = null; let topic = ""; const openChat = () => {};
const noop = () => {}, setTitle = noop, switchTeam = t => { team = t; }, drawPanel = noop, drawTeamHead = noop, drawNewTeam = noop, openAppSettings = noop, paintBlocks = noop, drawRail = noop, drawDash = noop, drawTeams = noop, drawAutomations = noop, showJournal = noop, plugLeave = noop, composerCheck = noop;
const TEAM_PANELS = ["chat", "settings", "hire"];
""" + rail[rail.index("function route()"):rail.index('window.addEventListener("hashchange", route)')] + r"""
const text = n => typeof n === "string" ? n : n.kids.map(text).concat(n.textContent || []).join(" ");
const shown = () => $("f-list").kids.length ? $("f-list").kids.map(text) : [$("f-empty").textContent];
const all = (n, tag) => typeof n === "string" ? [] : [...(n.tag === tag ? [n] : []), ...n.kids.flatMap(k => all(k, tag))];
const tick = () => new Promise(r => setTimeout(r));
const show = kind => $("f-kind").onclick({target: {dataset: {kind}}, currentTarget: {children: []}});
""" + script
        return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)

    def test_page_artifacts_merges_every_teams_files_and_links(self):
        page = page_text()
        self.assertIn('const TEAM_PANELS = ["chat", "settings", "hire"]', page)
        for gone in ("tab-files", "Files & links</", '"Files & links"', "loadFiles", "teamFiles"):
            self.assertNotIn(gone, page)
        out = self.artifacts_js(r"""
const over = {teams: [{id: "a", name: "A", members: [{name: "dev", display: "Dev"}]}, {id: "b", name: "B", archived: "2026-01-01", members: []}, {id: "c", name: "C", members: []}]};
let gate;  // holds team c's replies
const api = async (url, body, t) => {
  if (t === "c") { await gate; throw new Error("boom"); }
  if (url === "/api/files") return t === "a" ? [{path: "/w/x/a.png", exists: true, size: 3, by: "dev", ts: "2026-01-01"}] : [];
  return t === "a" ? [{url: "javascript:1", label: "bad", by: "dev", ts: "2026-01-09"}] : [{url: "https://b/pr/1", label: "PR 1", by: "gone", ts: "2026-01-02"}];
};
(async () => {
  location.hash = "#/artifacts/b"; show("links"); route();
  const out = [artTeam, view];
  await loadArtifacts();
  out.push(shown(), $("f-team").kids.map(text), $("nav-artifacts").href);
  location.hash = "#/artifacts"; show(""); route(); out.push(shown(), $("f-note").textContent);
  $("f-team").value = "a"; $("f-team").onchange(); out.push(shown(), location.hash);
  artTeam = "nope"; drawArtifacts(); out.push($("f-note").textContent.split(". ")[0], shown().length);
  location.hash = "#/teams/a/chat"; route(); out.push($("nav-artifacts").href);
  let release; gate = new Promise(r => release = r); artifacts = [];
  const loading = loadArtifacts(); await tick();
  artTeam = "a"; drawArtifacts(); out.push(shown());  // a team shows while another is still loading
  artTeam = "c"; drawArtifacts(); out.push(shown());
  release(); await loading;
  over.teams = over.teams.filter(t => t.id !== "b"); artTeam = "b"; drawArtifacts();  // deleted, not yet reloaded
  out.push($("f-team").kids.map(text), shown());
  console.log(JSON.stringify(out));
})();
""")
        link, file = "↗ PR 1 b/pr/1 B (archived) gone  ago 02", "PNG a.png w/x/ A Dev 3 B ago 01"
        self.assertEqual(out, [
            "b", "artifacts",
            [link], ["Everyone", "A", "B (archived)", "C"], "#/artifacts",
            [link, file], "Not loaded: C (boom)",  # newest first; a javascript: URL is dropped
            [file], "#/artifacts/a",
            'No team "nope": showing all teams', 2,
            "#/artifacts/a",
            [file], ["Loading…"],
            ["Everyone", "A", "C"], [file]])

    def test_page_artifacts_sorts_by_when_and_previews_the_picked_row(self):
        out = self.artifacts_js(r"""
const over = {teams: [{id: "a", name: "A", members: []}]};
const file = (name, day, more) => ({path: "/w/docs/" + name, exists: true, size: 9, by: "dev", ts: "2026-01-0" + day, ...more});
const files = [file("a.png", 1), file("notes.md", 5), file("gone.csv", 4, {exists: false, size: 0}), file("lost.csv", 3), file("paper.pdf", 2), file("huge.html", 7, {size: 2 ** 21})];
const api = async url => url === "/api/files" ? files : [{url: "https://x/pr/1", label: "PR 1", by: "dev", ts: "2026-01-06"}];
const asked = [];
let size = 100, cancelled = 0;
const fetch = async url => (asked.push(url), url.endsWith("lost.csv") ? {ok: false, json: async () => ({error: "not one of the team's files"})}
  : {ok: true, headers: {get: () => String(size)}, body: {cancel: () => cancelled++},
     text: async () => Array.from({length: 40}, (_, i) => "line " + (i + 1)).join("\n")});
const nameOf = tr => text(all(tr, "button")[0]).split(" ")[0];
const names = () => $("f-list").kids.map(nameOf);
const marked = () => $("f-list").kids.filter(tr => tr.props["aria-current"]).map(nameOf);
const row = name => $("f-list").kids.find(tr => nameOf(tr) === name);
const pick = async name => { row(name).props.onclick({target: {closest: () => null}}); await tick(); return text($("f-prev")); };
const opens = () => all($("f-prev"), "a").filter(a => a.props.class === "btn small").map(a => [a.props.href, a.props.onclick === viewImage]);
(async () => {
  route.call(null, location.hash = "#/artifacts");
  await loadArtifacts();
  const out = {newest: names(), sort: $("f-th-when").props["aria-sort"], hidden: $("f-prev").hidden};
  $("f-when").onclick(); out.oldest = names(); out.sortOld = $("f-th-when").props["aria-sort"];
  $("f-when").onclick();
  out.png = await pick("a.png"); out.pngImg = all($("f-prev"), "img").map(i => i.props.src); out.pngOpen = opens(); out.current = marked();
  out.md = await pick("notes.md"); out.mdBody = all($("f-prev"), "md").map(m => text(m).split("\n").slice(-1)[0]); out.mdOpen = opens();
  out.link = await pick("PR"); out.linkOpen = opens(); out.linkImg = all($("f-prev"), "img").length;
  out.missing = await pick("gone.csv"); out.missingOpen = opens(); out.missingRow = text(row("gone.csv"));
  out.lost = await pick("lost.csv");
  out.pdf = await pick("paper.pdf"); out.huge = await pick("huge.html");
  out.asked = asked;
  const kept = $("f-prev").kids; drawArtifacts(); out.kept = $("f-prev").kids === kept;  // a redraw leaves the panel as it is
  show("links"); out.filtered = $("f-prev").hidden;
  show(""); out.back = $("f-prev").hidden;
  dialog = {}; out.kept_open = [esc()]; dialog = null;  // a dialog, a text field or a handler before this one keeps its Escape
  out.kept_open.push(esc({target: {matches: s => s.includes("input")}}), esc({defaultPrevented: true}) && $("f-prev").hidden);
  view = "team"; out.kept_open.push(esc()); view = "artifacts";
  esc(); out.closed = [$("f-prev").hidden, marked(), focused === artRows.get("a /w/docs/huge.html").btn];
  out.kept_open.push(esc());  // nothing open: nothing taken
  out.asked = [...asked]; await pick("notes.md"); asked.length = 0;
  showArtifacts(false); await tick(); out.stayed = asked.length;
  size = 2 ** 21; showArtifacts(true); await tick(); out.reopened = [asked.length, cancelled, text($("f-prev"))];
  pageN = 1; drawArtifacts(); esc();  // the picked row is past the page
  out.offPage = focused === $("f-when");
  drawArtifacts(); pageN = 3; showMore(); out.more = focused === [...artRows.values()][1].btn;
  console.log(JSON.stringify(out));
})();
""")
        self.assertEqual(out["newest"], ["huge.html", "PR", "notes.md", "gone.csv", "lost.csv", "paper.pdf", "a.png"])
        self.assertEqual(out["oldest"], out["newest"][::-1])
        self.assertEqual((out["sort"], out["sortOld"], out["hidden"]), ("descending", "ascending", True))
        self.assertEqual(out["pngImg"], ["a:/w/docs/a.png"])
        self.assertEqual(out["pngOpen"], [["a:/w/docs/a.png", True]])
        self.assertEqual(out["current"], ["a.png"])
        self.assertIn("/w/docs/a.png", out["png"])
        self.assertEqual(out["mdBody"], ["line 30"])  # the first 30 lines, through md()
        self.assertIn("First lines of the file.", out["md"])
        self.assertEqual(out["mdOpen"], [["a:/w/docs/notes.md", False]])
        self.assertIn("https://x/pr/1", out["link"])
        self.assertEqual((out["linkOpen"], out["linkImg"]), ([["https://x/pr/1", False]], 0))
        self.assertIn("This file is missing, last seen ago 04.", out["missing"])
        self.assertEqual(out["missingOpen"], [])
        self.assertIn("missing", out["missingRow"])
        self.assertIn("Could not load: not one of the team's files", out["lost"])
        self.assertIn("No preview for this kind of file.", out["pdf"])
        self.assertIn("Too big to preview.", out["huge"])
        self.assertEqual(out["asked"], ["a:/w/docs/notes.md", "a:/w/docs/lost.csv"])  # only text files that exist and aren't huge
        self.assertEqual((out["kept"], out["filtered"], out["back"]), (True, True, False))
        self.assertEqual(out["closed"], [True, [], True])
        self.assertEqual(out["kept_open"], [False] * 5)
        self.assertEqual(out["stayed"], 0)
        self.assertEqual(out["reopened"][:2], [1, 1])  # opening the page fetches again, and a file that grew is dropped
        self.assertIn("Too big to preview.", out["reopened"][2])
        self.assertTrue(out["offPage"])
        self.assertTrue(out["more"])  # Show more: focus on the first new row

    def test_page_artifacts_names_links_by_their_path_and_shows_paths_from_the_team_folder(self):
        out = self.artifacts_js(r"""
const over = {teams: [{id: "a", name: "A", home: "/h/teams/a", members: []}]};
const link = (url, label) => ({url, label, by: "dev", ts: "2026-01-01"});
const api = async url => url === "/api/files" ? [{path: "/h/teams/a/docs/plan.md", exists: true, size: 2048, by: "dev", ts: "2026-01-02"},
    {path: "/scratch/teams/a/src/notes.md", exists: true, size: 1, by: "dev", ts: "2025-01-01"}]
  : [link("https://x.example/api/issues/7", "x.example"), link("https://docs.google.com/document/d/1abc/edit", "docs.google.com"), link("https://y.example/", "y.example"), link("https://z.example/g/pull/9", "PR #9"), link("http://[bad", "bad")];
(async () => {
  location.hash = "#/artifacts"; route(); await loadArtifacts();
  const names = $("f-list").kids.map(tr => text(all(tr, "button")[0])), count = $("f-count").textContent;
  $("f-list").kids[0].props.onclick({target: {closest: () => null}});
  const shown = [text($("f-prev")), text($("f-list").kids[0])];
  $("f-list").kids.at(-1).props.onclick({target: {closest: () => null}});
  const outside = text($("f-prev")), body = node("div", {}, []);
  globalThis.fetch = async () => ({ok: true, headers: {get: () => "1"}, text: async () => "# T\n\nbody\n```\n# c\n\nd\n```\n## U\n\ne\n```\n# f\n\ng"});
  await previewText("x.md", body, true);
  console.log(JSON.stringify([names, count, ...shown, outside, body.kids[0].kids[0]]));
})();
""")
        names, count, preview, row, outside, markdown = out
        self.assertEqual(names, ["plan.md", "issues/7", "document/1abc", "y.example", "PR #9", "bad", "notes.md"])
        self.assertEqual(count, "7 items")
        self.assertIn(" a/docs/plan.md ", preview)
        self.assertNotIn("/h/teams", preview)
        self.assertIn(" /scratch/teams/a/src/notes.md ", outside)  # not the team's folder, though it looks like one
        self.assertIn("Written by dev, 2026-01-02", preview)
        self.assertEqual(row, "MD plan.md a/docs/ A dev 2 kB ago 02")
        self.assertEqual(markdown, "# T\nbody\n```\n# c\n\nd\n```\n## U\ne\n```\n# f\n\ng")  # fences keep theirs, an unclosed one too

    def test_page_shows_the_logo_inline_and_keeps_its_title(self):
        page = page_text()
        brand = page[page.index('<div class="brand" role="img" aria-label="coteam">'):]  # named once, on the group
        brand = brand[:brand.index("</div>")]
        for line in (ROOT / "logo" / "coteam.svg").read_text().splitlines():  # same drawing as the logo file
            if line.lstrip().startswith(("<rect", "<path")):
                self.assertIn(line.strip(), brand)
        self.assertIn("<title>coteam</title>", page)

    def test_page_toasts_only_other_teams_leads_after_the_first_poll(self):
        page = page_text()
        self.assertIn('role="status" aria-live="polite"', page)
        self.assertIn('m.name === "lead"', page)
        self.assertIn('ts && prev !== undefined && ts > prev && !(looking && view === "team" && team === t.id)', page)
        self.assertIn('leadTs[t.id] = ts || prev || ""', page)  # a baseline even before the lead's first answer

    def test_page_toast_baseline_is_seeded_while_the_page_is_hidden(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        i = app.index("function toastLeads")
        js = """let over, view = "dash", team, shown = [], document = {hidden: true, hasFocus: () => true};
const toast = (t, m) => shown.push(m.answer.ts), window = {};
""" + "\n".join(re.findall("^(?:const leadTs|const appNotify) = .*", app, re.M)) + "\n" + app[i:app.index("\n}\n", i) + 3] + """
const poll = ts => { over = {teams: [{id: "t", members: [{name: "lead", answer: ts && {ts}}]}]}; toastLeads(); };
poll(); poll("1"); const hidden = shown.length;
document.hidden = false; poll("1");
const one = (id, ts, more) => { over = {teams: [{id, members: ts ? [{name: "lead", answer: {ts}}] : [], ...more}]}; toastLeads(); };
document.hidden = true; one("broken", "", {unreadable: true}); one("constructor"); one("constructor", "2");
document.hidden = false; one("broken", "9"); one("constructor", "2"); console.log(JSON.stringify([hidden, shown]));"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), [0, ["1", "2"]])

    def test_page_toasts_stay_clear_of_the_composer_and_cap_the_stack(self):
        page = page_text()
        self.assertIn("#toasts { top: 72px; right: 16px; }", page)  # not bottom-right, where Send is
        self.assertIn("if (box.children.length >= 3) box.firstChild.remove();", page)
        self.assertIn('h("i", { class: "av", "aria-hidden": "true" }', page)  # the initial isn't read out
        self.assertIn(".toast:hover::after { animation: none; }", page)  # the bar restarts with the timer

    def test_page_sidebar_fold_is_a_button_remembered_before_first_paint(self):
        page = page_text()
        self.assertIn('<button id="fold" type="button" aria-label="Fold the teams tree" aria-expanded="true">', page)
        self.assertLess(page.index('localStorage.getItem("coteam.fold")'), page.index("</head>"))  # no flash on reload
        self.assertIn('localStorage.setItem("coteam.fold"', page)

    def test_page_lists_teams_by_folder_and_folds_folders_in_the_rail(self):
        page = page_text()
        self.assertIn('["folder", "Folder"', page)  # a settings field, so the new-team form has it too
        self.assertIn('"aria-expanded": String(!shut)', page)
        self.assertIn('localStorage.setItem(FOLDED', page)
        self.assertIn("keepFocus(rt, () => rt.replaceChildren(...out))", page)  # a redraw keeps keyboard focus in the rail
        self.assertIn('"data-k": `f:${f}`', page)  # a folder named "t:a" isn't team a's link
        self.assertIn("!shut || (view === \"team\" && team === t.id))", page)  # the open team stays visible
        self.assertIn('h("div", { class: f === ARCH ? "fgroup archived" : f === FAVS ? "fgroup favs" : "fgroup" }', page)  # a folder's heading and its teams are one group
        self.assertIn("#tree .fgroup .team { padding-left:", page)  # teams under a folder are indented
        # a current team's bar stands clear of its name, and the link it widens doesn't take the chevron's clicks
        self.assertIn('#tree .th a[aria-current="page"] { margin-left: -4px; padding-left: 8px; }', page)
        self.assertRegex(page, r"#tree \.tw \{[^}]*position: relative;")
        self.assertIn("folded = Object.create(null)", page)  # a folder named __proto__ must work
        self.assertNotIn("list.map(row)", page)  # map would pass the index as a second argument
        self.assertNotIn("infolder", page)  # the old indent rule is gone
        self.assertEqual(page.count("byFolder(teams)"), 4)  # tree, teams page and quick switcher

    def test_page_theme_lives_in_settings_and_is_applied_before_first_paint(self):
        page = page_text()
        self.assertNotIn('id="theme"', page)  # no button in the rail header: the theme is only on the Settings page
        self.assertNotIn("#theme", page)
        self.assertIn('h("input", { type: "radio", name: "theme"', page)
        self.assertNotIn("@media (prefers-color-scheme", page)  # one light palette, under data-theme
        self.assertIn(":root[data-theme=light] { color-scheme: light;", page)
        self.assertLess(page.index('localStorage.getItem("coteam.theme")'), page.index("</head>"))  # no flash on reload
        self.assertIn('matchMedia("(prefers-color-scheme: light)").addEventListener("change"', page)  # Auto follows the OS live
        self.assertIn('localStorage.setItem("coteam.theme"', page)

    def test_page_fields_are_16px_on_a_phone_so_ios_does_not_zoom_in(self):
        # iOS Safari zooms in on focus when a field's font is under 16px and stays zoomed: Send falls off the right edge.
        # The suite can't lay out a page, so this checks the rule sits in the phone media query (the layout was checked in headless Chrome)
        page = page_text()
        phone = page[page.index("@media (max-width: 1000px) {"):page.index("/* plan limits")]
        self.assertIn("input, textarea, select { font-size: 16px; }", phone)

    def test_page_phone_keeps_clear_of_the_status_bar_and_home_indicator(self):
        # layout checked in headless Chrome with safe-area insets; here: the viewport opts in and the phone rules use the insets
        page = page_text()
        self.assertIn("viewport-fit=cover", page)
        phone = page[page.index("@media (max-width: 1000px) {"):page.index("/* plan limits")]
        for rule in ("body { padding-top: env(safe-area-inset-top); }", "height: env(safe-area-inset-top); z-index: 10; background: var(--panel);", "env(safe-area-inset-bottom)"):
            self.assertIn(rule, phone)

    def test_page_agy_is_a_third_cli_with_its_own_name_and_colour(self):
        # Antigravity: offered in a member's switch only while on and installed (its own member keeps it), named in the badge, a colour of its own
        out = self.page("""
cfg = { claude: { on: true, installed: true }, codex: { on: true, installed: true }, agy: { on: false, installed: true } };
const a = [cliChoices("claude")];  // off by default: not offered
cfg.agy.on = true; a.push(cliChoices("claude"), cliChoices("agy"));
cfg.agy.installed = false; a.push(cliChoices("claude"), cliChoices("agy"));
const b = badge({ cli: "agy", model: "", effort: "low" }); a.push(b.className, b.textContent);
effortList.agy = ["low", "medium", "high", "xhigh"];
a.push(["agy", "claude"].flatMap(c => ["", "gemini-helium", "gemini-helium-high", "gemini-4-hydrogen-xhigh"].map(m => effortIgnored(c, m))));
return a;""")
        self.assertEqual(out[:5], [["claude", "codex"], ["claude", "codex", "agy"], ["claude", "codex", "agy"], ["claude", "codex"], ["claude", "codex", "agy"]])
        self.assertEqual(out[5:7], ["badge agy", "Antigravity Default · low"])
        # no effort of its own with no model, or a model whose slug ends in a level; Claude and Codex always have one
        self.assertEqual(out[7], ["Pick a model to set effort", "", "Set by the model", "Set by the model", "", "", "", ""])
        self.assertIn("effortIgnored(cli.value, model.value || cfg[cli.value]?.model)", (ROOT / "settings.js").read_text())  # a blank template model is the app default
        for f in ("settings.js", "members.js", "composer.js"):  # the hint is text only: no effort control is disabled or cleared for agy
            self.assertNotRegex((ROOT / f).read_text(), r"(effort|e)\.disabled = !!why|if \(why\) (e|effort)\.value", f)
        self.assertIn('o.cli === "agy" ? CLI_NAMES.agy', (ROOT / "rail.js").read_text())  # an idle agy member in the tree: its name, not the binary's
        css = (ROOT / "app.css").read_text()
        self.assertIn(".badge.agy { background: var(--agy); }", css)
        self.assertRegex(css, r"--agy: #[0-9a-f]{6};")

    def test_page_app_settings_and_hire_form_follow_the_cli_config(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app, members, settings, html = ((ROOT / f).read_text() for f in ("app.js", "members.js", "settings.js", "index.html"))
        part = lambda src, a, b="\n}\n": src[src.index(a):src.index(b, src.index(a)) + len(b)]
        dom = r"""const focused = [];
const mk = tag => ({tag, attrs: {}, kids: [], value: "", isConnected: true, setAttribute(k, v) { this.attrs[k] = v; }, append(...k) { this.kids.push(...k); },
  replaceChildren(...k) { this.kids = k; this.value = k[0]?.attrs?.value ?? ""; }, focus() { focused.push(this.attrs.id); },
  get disabled() { return this._d ?? "disabled" in this.attrs; }, set disabled(v) { this._d = v; }, querySelector(s) { const f = e => e && typeof e !== "string" ? (e.tag === s ? e : e.kids.map(f).find(Boolean)) : null; return f(this); }, querySelectorAll() { return []; }, closest: () => null,
  get textContent() { return text(this); }, set textContent(v) { this.kids = [v]; }});
const guard = f => f, ago = ts => Math.round((Date.now() - ts) / 3.6e6) + " h ago", time = ts => "T";
const dot = {on: null, title: "", classList: {toggle(c, on) { dot.on = on; }}}, document = {createElement: mk, activeElement: null, documentElement: {dataset: {pref: "dark"}}, querySelector: () => dot};
const text = e => typeof e === "string" ? e : e.kids.map(text).join(" ");
const all = (e, f, out = []) => { if (e && typeof e !== "string") { if (f(e)) out.push(e); e.kids.forEach(k => all(k, f, out)); } return out; };
const els = {}, $ = id => els[id] || all(els["app-form"], e => e.attrs.id === id)[0] || (/^cfg-/.test(id) ? null : els[id] = mk(id));  // a field of a form that is gone isn't there
const poll = () => () => {}, drawTplList = null, tplClose = () => {};  // the templates list loads on its own
const lastDraw = {members: "drawn"};
let tplMembers = null, view = "settings";
const MAC = true, TEXT_SIZES = {ui: [13], chat: [13.5]}, textSize = {ui: 13, chat: 13.5}, chooseTextSize = () => {};
const paintColours = () => {}, readColours = () => {};  // "Colours" has a test of its own
const CHAT_BGS = {dots: "Dots"}, chatBg = "dots", setChatBg = () => {};
const store = {}, localStorage = {getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = v; }};
const realTimeout = setTimeout; setTimeout = (f, ms) => realTimeout(f, ms === 5000 ? 40 : ms);  // loadCfg's 5 s limit, shortened
const showEfforts = () => {}, applyTheme = () => {}, tick = () => new Promise(r => setTimeout(r));
const models = (...ids) => ({models: ids.map(id => ({id, alias: null, name: id.toUpperCase()})), default: null});
let modelList = {cli: {}}, effortList = {claude: [], codex: []};
const calls = [];  // every api call waits until the test settles it
const api = (u, body, t) => new Promise((ok, no) => calls.push({u, body, t, ok, no}));
const answer = (u, v, bad) => { const i = calls.findIndex(c => c.u === u); const [c] = calls.splice(i, 1); bad ? c.no(new Error(v)) : c.ok(v); };
const conf = (on, path = "") => ({claude: {on: false, installed: true, path: ""}, codex: {on, installed: false, path, model: "gpt-a", effort: "high"}});
$("h-cli").value = "claude";
""" + part(app, "function h(", "\n}\n") + part(app, "const el = ", "\n") + part(members, "let cfg = {}", "\n") + part(members, "let cfgLast", "\n}\n") + part(members, "async function loadCfgNow(") \
    + part(members, "const CLI_NAMES", "\n") + part(members, "function hireEffort(", "\n") + part(members, "function hireClis(") + part(members, "function hireDefaults()", "\n") + part(members, "function showModels(", "\n") + page_model_names(app) + part(settings, "let setOpen", "\n") + part(settings, "async function openAppSettings(") + part(settings, "let ownQ", "\n") + part(settings, "function ownModels(") \
    + part(members, "let cfgSent", "\n") + part(settings, "async function saveCfg(") + part(settings, "function saveFailed(", "\n") + part(settings, "const cliUpdating", "function cliState(")[:-len("function cliState(")] + part(settings, "function cliState(") + part(settings, "function drawAppSettings()") + r"""
(async () => {
  const o = {}, hireNow = () => [$("h-cli").kids.map(o => o.attrs.value), $("h-cli").value, $("h-model").value, $("h-effort").value];
  // a failed config: Appearance still draws, the lists that did load are kept
  let open = openAppSettings();
  answer("/api/models", {cli: {claude: models("opus", "sonnet"), codex: models("gpt-a")}}); answer("/api/efforts", {claude: ["low", "high"], codex: ["high"]});
  answer("/api/config", "server down", true); await open;
  o.failed = [$("app-form").kids.map(text), modelList.cli.codex.models.map(m => m.id)];
  // loaded: only CLIs that are on, defaults preselected on first load
  const first = loadCfg(); answer("/api/config", conf(true, "/x/codex")); answer("/api/models", modelList); answer("/api/efforts", effortList); await first;
  hireClis(true); o.hire = hireNow();
  $("h-model").value = "custom"; $("h-effort").value = ""; cfg.claude.on = true; hireClis(); o.kept = hireNow();  // a refresh keeps explicit picks
  cfg.agy = {on: true, installed: true}; hireClis(); o.agy = [hireNow()[0], $("h-cli").kids.map(k => k.kids[0] ?? k.attrs.label ?? text(k))]; cfg.agy.on = false; hireClis(); o.agyOff = hireNow()[0];  // agy: only once switched on
  // agy: its effort is in the model's slug, so the control is off with no model, or one that already ends in a level
  cfg.agy.on = true; cfg.agy.effort = "high"; effortList.agy = ["low", "high"]; hireClis(); $("h-cli").value = "agy"; hireDefaults();
  const eff = () => [$("h-effort").value, !!$("h-effort").disabled, $("h-effort-note").textContent]; o.eff = [eff()];
  $("h-model").value = "gemini-helium"; hireEffort(); o.eff.push(eff());
  $("h-model").value = "gemini-helium-high"; hireEffort(); o.eff.push(eff());
  $("h-cli").value = "claude"; hireDefaults(); o.eff.push(eff());  // the others have none
  $("h-cli").value = "claude";
  delete cfg.agy; hireClis();
  cfg.claude.on = false; hireClis();
  open = openAppSettings(); answer("/api/config", conf(true, "/x/codex")); answer("/api/models", modelList); answer("/api/efforts", effortList); await open; await tick();
  const f = $("app-form"), form = f.kids;
  o.sums = f.kids.map(g => text(g.kids[0])); o.warn = all(f, e => /warn/.test(e.className || "")).map(text);
  o.sel = all(f, e => e.tag === "select").map(e => { const opts = all(e, o => o.tag === "option"); return [e.attrs.id, opts.map(o => o.attrs.value), opts.find(o => "selected" in o.attrs)?.attrs.value ?? ""]; });
  o.groups = all(f, e => e.tag === "optgroup").map(g => [g.attrs.label, g.kids.map(text)]);
  o.radios = all(f, e => e.attrs.type === "radio").map(e => [e.attrs.value, "checked" in e.attrs]);
  // two saves, the older answer last: it is ignored
  const path = $("cfg-codex-path"), on = $("cfg-codex-on"), err = all(form[3], e => e.className === "ferr").at(-1);
  path.value = "/new/codex"; path.onchange({target: path});
  on.checked = false; on.onchange({target: on});
  $("cfg-claude-path").value = "typing";  // unsaved typing elsewhere
  calls.pop().ok(conf(false, "/new/codex")); await tick();  // the newer save (Codex off) answers first
  calls.pop().ok(conf(true, "/new/codex")); await tick();  // the path's answer, from before Codex went off
  o.order = [cfg.codex.on, text($("cfg-codex-sum")), hireNow()[0], $("cfg-claude-path").value, f.kids === form];
  // a refusal: the error next to the field, the field back to the saved value
  path.value = "rel/codex"; path.onkeydown({key: "Enter", target: path});
  answer("/api/config", "a CLI path must be absolute", true); await tick();
  o.refused = [text(err), path.value, calls.length];
  // "Your models": add one, add another before the first save answers, remove one; each save starts from the list the last one left
  calls.length = 0;
  const box = $("cfg-codex-newmodel"), add = v => { box.value = v; box.onkeydown({key: "Enter"}); }, saved = ids => ({...cfg, models: {codex: ids}});
  const reloaded = async ids => { answer("/api/models", {cli: {claude: models(), codex: models("gpt-a", ...ids)}}); await tick(); };
  $("h-cli").value = "codex";  // Hire is on the CLI whose list changes
  let there = [];  // the list on the server
  const read = async () => { calls.shift().ok(saved(there)); await tick(); };
  const sent = [], post = async ids => { await read(); sent.push(calls[0].body); calls.shift().ok(saved(there = ids)); await tick(); await reloaded(ids); };
  add(" gpt-b "); add("gpt-c"); await tick(); o.queued = calls.length;
  await post(["gpt-b"]); await post(["gpt-b", "gpt-c"]);
  o.field = box.value;
  all(form[3], e => e.attrs["aria-label"] === "Remove gpt-b")[0].onclick(); await tick(); await post(["gpt-c"]);
  o.own = [sent, all(form[3], e => e.tag === "li").map(text), $("cfg-codex-model").kids.map(o => o.attrs.value), $("h-model").kids.map(o => o.attrs.value)];
  there = ["gpt-c", "theirs"]; add("gpt-d"); await tick(); await post(["gpt-c", "theirs", "gpt-d"]);  // another client added one meanwhile
  o.theirs = sent.pop();
  add("a b"); await tick(); await read(); answer("/api/config", "bad model id", true); await tick();
  o.bad = [all(form[3], e => e.className === "ferr").map(text), box.value, calls.length];
  // no CLI on: Hire can't be sent
  cfg = {claude: {on: false}, codex: {on: false}}; hireClis(); o.none = [$("h-submit").disabled, $("h-off").hidden];
  // a slow load of one tab answers after another opened (or the page was left): it draws nothing, and until the newer one draws the old form is dead
  const take = () => calls.splice(0, 3), fin = b => { b.find(c => c.u === "/api/config").ok(cfg); b.find(c => c.u === "/api/models").ok(modelList); b.find(c => c.u === "/api/efforts").ok(effortList); };
  cfg = conf(true); calls.length = 0; drawAppSettings(); const general = $("app-form").kids;
  const g = openAppSettings(), bg = take(); const t = openAppSettings("templates"); o.late = [$("app-form").inert, $("app-form").kids === general];
  fin(bg); await g; o.late.push($("app-form").kids === general);  // Templates opened meanwhile: General draws nothing
  await t;
  const x = openAppSettings(), bx = take(); view = "dash"; fin(bx); await x; view = "settings";  // another page
  o.late.push($("app-form").kids === general);
  const y = openAppSettings(), by = take(); fin(by); await y; o.late.push($("app-form").kids !== general, $("app-form").inert);  // and an answer that is current draws
  // a save that ends after its form was left still updates cfg and runs what follows; a failed one says so on the page's error line
  const goneForm = () => all({kids: $("app-form").kids}, () => true).forEach(e => { e.isConnected = false; });
  const cw = path => ({...conf(true), claude: {on: false, installed: true, path}});
  cfg = cw(""); calls.length = 0; drawAppSettings();
  const pth = $("cfg-claude-path"); pth.value = "/p"; pth.onchange({target: pth});
  goneForm(); drawAppSettings();
  calls.shift().ok(cw("/p")); await tick(); await tick();
  o.left = [cfg.claude.path];  // cfg follows
  const py2 = $("cfg-claude-path"); py2.value = "rel/p"; py2.onchange({target: py2});
  goneForm(); drawAppSettings(); $("err").textContent = "";
  calls.shift().no(new Error("a path must be absolute")); await tick();
  o.left.push($("err").textContent);
  cfg = conf(false); drawAppSettings(); const cx = $("cfg-codex-on"); cx.checked = true; cx.onchange({target: cx});
  goneForm(); drawAppSettings(); hireClis();
  calls.pop().ok(conf(true)); await tick(); o.left.push(cfg.codex.on, hireNow()[0]);  // cliState finds no form, hireClis still runs
  drawAppSettings(); const zb = $("cfg-codex-newmodel"); zb.value = "gpt-z"; zb.onkeydown({key: "Enter"}); goneForm(); drawAppSettings();
  await tick(); calls.shift().ok(cfg); await tick(); calls.shift().ok({...cfg, models: {codex: ["gpt-z"]}}); await tick(); await reloaded(["gpt-z"]); await ownQ;
  o.left.push($("h-model").kids.map(k => k.attrs.value));  // Hire's model list follows although General is gone
  // a failed "Your models" save after General was left: the page's error line
  cfg = conf(false); drawAppSettings(); const eb = $("cfg-codex-newmodel"); eb.value = "bad id"; eb.onkeydown({key: "Enter"}); goneForm(); drawAppSettings(); $("err").textContent = "";
  await tick(); calls.shift().ok(cfg); await tick(); calls.shift().no(new Error("bad model id")); await tick(); o.left.push($("err").textContent);
  // a late /api/config answer can't undo a newer load, nor a save sent after it
  const finWith = (b, c) => { b.find(x => x.u === "/api/config").ok(c); b.find(x => x.u === "/api/models").ok(modelList); b.find(x => x.u === "/api/efforts").ok(effortList); };
  calls.length = 0; cfgErr = "";
  const l1 = loadCfg(), c1 = take(), l2 = loadCfg(), c2 = take();
  finWith(c2, cw("/new")); await l2; finWith(c1, cw("/old")); await l1;
  o.loads = [cfg.claude.path];  // the older load came last
  const l3 = loadCfg(), c3 = take(); saveCfg("claude", "path", "/m2", {}, el("span", "ferr", ""));
  calls.shift().ok(cw("/m2")); await tick(); finWith(c3, cw("/older")); await l3;
  o.loads.push(cfg.claude.path);  // the load was sent before the save
  const l4 = loadCfg(), c4 = take(), l5 = loadCfg(), c5 = take();
  c5.find(x => x.u === "/api/config").no(new Error("server down")); c5.find(x => x.u === "/api/models").ok(modelList); c5.find(x => x.u === "/api/efforts").ok(effortList); await l5;
  finWith(c4, cw("/x")); await l4; o.loads.push(cfgErr); cfgErr = "";
  // a settings load overtaken by a focus load: nothing is drawn until the newer one is in, then the form shows its values
  cfg = {}; cfgErr = ""; calls.length = 0;
  const so = openAppSettings(), sb = take(), fo = loadCfg(), fb = take();
  finWith(sb, cw("/old")); await tick(); await tick();  // the older answer first: it is dropped, and waits
  o.focus = [$("app-form").inert, cfg.claude?.path ?? null];
  finWith(fb, cw("/new")); await so; await fo;
  o.focus.push($("app-form").inert, $("cfg-claude-path")?.attrs.value ?? null);
  // a load that starts while a save is on its way sends its GET only after the save (answered or failed), so it can't bring the old config back
  const getsOut = () => calls.filter(c => c.u === "/api/config" && !c.body).length;
  cfg = cw("/old"); calls.length = 0; cfgErr = "";
  saveCfg("claude", "path", "", {}, el("span", "ferr", ""));  // the path cleared, say
  const lp = loadCfg(); await tick(); o.pending = [getsOut()];
  calls.shift().ok(cw("")); await tick(); o.pending.push(getsOut());
  finWith(take(), cw("")); await lp; o.pending.push(cfg.claude.path);
  // leave the tab and come back before the save is done: the form draws the saved path
  cfg = cw(""); calls.length = 0; drawAppSettings();
  saveCfg("claude", "path", "/m/new", $("cfg-claude-path"), el("span", "ferr", ""));
  const back = openAppSettings(); await tick(); o.back = [$("app-form").inert, getsOut()];
  calls.shift().ok(cw("/m/new")); await tick();
  finWith(take(), cw("/m/new")); await back; o.back.push($("app-form").inert, $("cfg-claude-path").attrs.value);
  // a save that fails: the load goes on and the form shows the old value
  cfg = cw("/m/old"); calls.length = 0; drawAppSettings();
  saveCfg("claude", "path", "/m/bad", $("cfg-claude-path"), el("span", "ferr", ""));
  const bad = openAppSettings(); await tick(); o.fail = [getsOut()];
  calls.shift().no(new Error("nope")); await tick(); o.fail.push(getsOut());
  finWith(take(), cw("/m/old")); await bad; o.fail.push($("cfg-claude-path").attrs.value);
  // a save that never answers holds a load for the limit only, then its GET goes
  cfg = cw("/m/old"); calls.length = 0; drawAppSettings();
  saveCfg("claude", "path", "/m/hung", $("cfg-claude-path"), el("span", "ferr", ""));
  const hung = loadCfg(); await tick(); o.hung = [getsOut()];
  await new Promise(r => realTimeout(r, 80)); o.hung.push(getsOut());
  calls.shift(); finWith(take(), cw("/m/old")); await hung; o.hung.push(cfg.claude.path);
  calls.length = 0; cfgSaving.clear();
  // a failed save's error: into the form while it is in use, onto the page's line when the form is inert
  const inertErr = {isConnected: true, closest: () => ({}), textContent: ""}, liveErr = {isConnected: true, closest: () => null, textContent: ""};
  $("err").textContent = ""; saveFailed(inertErr, "the claude setting", new Error("x")); saveFailed(liveErr, "the claude setting", new Error("y"));
  o.errs = [inertErr.textContent, liveErr.textContent, $("err").textContent];
  // "Your models" queues its own saves: a load waits for them too
  cfg = conf(true); calls.length = 0; drawAppSettings();
  { const nb = $("cfg-codex-newmodel"); nb.value = "gpt-q"; nb.onkeydown({key: "Enter"}); }
  const lo = loadCfg(); await tick(); o.ownload = [calls.length];
  calls.shift().ok(cfg); await tick(); calls.shift().ok({...cfg, models: {codex: ["gpt-q"]}}); await tick(); answer("/api/models", modelList); await tick(); o.ownload.push(getsOut());
  finWith(take(), {...conf(true), models: {codex: ["gpt-q"]}}); await lo; o.ownload.push(cfg.models.codex);
  const vt = e => typeof e === "string" ? e : e && e.kids ? e.kids.map(vt).filter(Boolean).join(" ") : "";  // h() drops false kids; this harness's doesn't
  // versions: the line, Update only for a native install with a newer one, a failed update's output, the dot for CLIs that are on
  const ver = (installed, latest, available, method, update = null) => ({installed, latest, available, method, checked: Date.now() / 1000 - 3 * 3600, source: "registry.example/x", update});
  cfg = {...conf(true), claude: {on: true, installed: true, path: "", version: ver("2.1.346", "2.1.353", true, "native")},
    codex: {on: true, installed: true, path: "", version: ver("0.178.0", "0.179.0", true, "npm", {state: "failed", at: 1, out: "EACCES: no write"})}, agy: {on: false, installed: true, version: ver("1.6.1", "1.5.30", false, "native")}};
  calls.length = 0; drawAppSettings();
  o.ver = [vt($("cfg-claude-ver")), !!$("cfg-claude-update"), vt($("cfg-codex-ver")), !!$("cfg-codex-update"), vt($("cfg-agy-ver")), dot.on, dot.title];
  $("cfg-claude-update").onclick(); await tick(); o.upd = calls.map(c => [c.u, c.body]);
  cfg.claude.version = ver("0.179.0", "0.179.0", false, "native"); cfg.codex.version.available = false; cfg.codex.version.update = {state: "running", at: Date.now() / 1000}; drawVersions();
  o.ver.push(vt($("cfg-claude-ver")), dot.on, !!$("cfg-codex-update"), /Updating since/.test(vt($("cfg-codex-ver"))));
  // a redraw while polling keeps an open Output and the focused button
  cfg.codex.version.update = {state: "failed", at: 1, out: "EACCES"}; drawVersions();
  const det = $("cfg-codex-ver").querySelector("details"); det.open = true; document.activeElement = {id: "cfg-claude-check"}; focused.length = 0; drawVersions();
  o.keptOpen = [$("cfg-codex-ver").querySelector("details").open, focused.slice()];
  // the focused control goes away or is disabled: the block's version line (`cfg-<cli>-vline`) takes the focus; the Output summary keeps it
  const lost = (id, change) => { cfg.claude.version = ver("2.1.346", "2.1.353", true, "native"); drawVersions(); change(); document.activeElement = {id}; focused.length = 0; drawVersions(); return focused.slice(); };
  o.lost = [lost("cfg-claude-update", () => { cfg.claude.version.update = {state: "running", at: Date.now() / 1000}; }), lost("cfg-claude-check", () => { cfg.claude.version.checking = true; }), lost("cfg-codex-out", () => {})];
  // Check now checks its own CLI: only that block says Checking… and is disabled; the click names it; the watcher polls while any CLI checks
  cfg.claude.version = {...ver("2.1.346", "2.1.353", true, "native"), checking: true}; cfg.codex.version = ver("0.178.0", "0.179.0", true, "npm"); drawVersions();
  const chk = k => [$(`cfg-${k}-check`).disabled, vt($(`cfg-${k}-check`))];
  o.one = [chk("claude"), chk("codex"), ["claude", "codex"].map(k => Object.keys(CLI_NAMES).some(j => j === k && cliVerBusy(j)))];
  calls.length = 0; $("cfg-codex-check").onclick(); await tick(); o.oneClick = calls.map(c => [c.u, c.body]);
  cfg.claude.version = ver(null, null, false, "native"); drawVersions(); o.unknown = [vt($("cfg-claude-ver")), !!$("cfg-claude-check")];  // an unknown version: still checkable
  cfg.claude.installed = false; drawVersions(); o.unknown.push(!!$("cfg-claude-check"));  // the CLI itself missing: no button
  console.log(JSON.stringify(o));
})();"""
        r = subprocess.run(["node", "-e", dom], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        out = json.loads(r.stdout)
        self.assertEqual(out["failed"], [["Appearance for this browser Theme  Auto  Light  Dark  Interface size The whole page. Also ⌘+, ⌘−, ⌘0.  Small 13 Chat text Messages and the box you type in.  13.5 Chat background  None  Dots", "Can't load the CLI settings: server down"], ["gpt-a"]])
        self.assertEqual(out["hire"], [["codex"], "codex", "gpt-a", "high"])  # only the CLIs that are on; the configured defaults preselected
        self.assertEqual(out["kept"], [["claude", "codex"], "codex", "custom", ""])  # a config refresh keeps what the human picked
        self.assertEqual(out["sums"], ["Appearance for this browser", "Terminal ", "Claude Code off", "Codex on, not found", "Antigravity off"])  # agy: its own row, off until switched on
        self.assertEqual((out["agy"][0], out["agyOff"]), (["claude", "codex", "agy"], ["claude", "codex"]))
        self.assertEqual(out["eff"], [["high", False, "Pick a model to set effort"], ["high", False, "Optional."], ["high", False, "Set by the model"], ["", False, "Optional."]])  # a hint only: the configured effort stays, nothing is disabled
        # [dead while loading, nothing drawn yet; Templates opened meanwhile and another page: nothing drawn; a current answer draws, the form is live]
        self.assertEqual(out["late"], [True, True, True, True, True, False])
        self.assertEqual(out["left"], ["/p", "Couldn't save the claude setting: a path must be absolute", True, ["codex"], ["", "gpt-a", "gpt-z"], "Couldn't save the codex models: bad model id"])
        self.assertEqual(out["ver"][:4], ["Version 2.1.346 · 2.1.353 available Check now Update Latest version from registry.example/x", True,
                                          "Version 0.178.0 · 0.179.0 available Check now Installed with npm: update it there. Update failed. Output EACCES: no write Latest version from registry.example/x", False])  # no button for npm
        self.assertEqual(out["ver"][4:7], ["Version 1.6.1 · up to date, checked 3 h ago Check now Latest version from registry.example/x", True, "Update available: Claude, Codex"])  # the dot; agy is off
        self.assertEqual(out["unknown"][1:], [True, False])
        self.assertEqual(out["upd"], [["/api/cli-update", {"cli": "claude"}]])
        self.assertEqual(out["ver"][7:], ["Version 0.179.0 · up to date, checked 3 h ago Check now Latest version from registry.example/x", False, False, True])  # no dot once nothing is newer
        self.assertEqual(out["keptOpen"], [True, ["cfg-claude-check"]])
        self.assertEqual(out["lost"], [["cfg-claude-vline"], ["cfg-claude-vline"], ["cfg-codex-out"]])
        self.assertEqual(out["one"], [[True, "Checking…"], [False, "Check now"], [True, False]])  # only the block being checked
        self.assertEqual(out["oneClick"], [["/api/cli-check", {"cli": "codex"}]])
        self.assertIn("setInterval(reloadCfg", (ROOT / "members.js").read_text())  # the dot follows a check that ends while the page stays focused
        self.assertEqual(out["focus"], [True, None, False, "/new"])
        self.assertEqual(out["loads"], ["/new", "/m2", "server down"])
        self.assertEqual(out["pending"], [0, 1, ""])  # the GET waits for the save, and so can't bring the old config back
        self.assertEqual(out["back"], [True, 0, False, "/m/new"])  # the form draws the saved path
        self.assertEqual(out["fail"], [0, 1, "/m/old"])  # a failed save doesn't hold the load
        self.assertEqual(out["hung"], [0, 1, "/m/old"])  # a save with no answer holds a load only for the limit
        self.assertEqual(out["errs"], ["", "y", "Couldn't save the claude setting: x"])
        self.assertEqual(out["ownload"], [1, 1, ["gpt-q"]])  # "Your models" saves too
        self.assertIn("#app-form[inert] { opacity: .5; }", (ROOT / "app.css").read_text())
        self.assertEqual(out["warn"], ["not found"])  # on but missing: the warning; off and installed: plain
        self.assertEqual(out["sel"], [["cfg-terminal", ["", "Terminal", "iTerm", "Ghostty", "Alacritty"], ""], ["cfg-claude-model", ["", "opus", "sonnet"], ""], ["cfg-claude-effort", ["", "low", "high"], ""],
                                      ["cfg-codex-model", ["", "gpt-a"], "gpt-a"], ["cfg-codex-effort", ["", "high"], "high"],
                                      ["cfg-agy-model", [""], ""], ["cfg-agy-effort", ["", "low", "high"], ""]])  # CLI default first; agy has no models in this fake list
        self.assertEqual(out["radios"], [["auto", False], ["light", False], ["dark", True], [13, True], [13.5, True], ["", False], ["dots", True]])
        self.assertEqual(out["order"], [False, "off", [], "typing", True])  # the newer answer stands; no redraw over the typing
        self.assertEqual(out["refused"], ["a CLI path must be absolute", "/new/codex", 0])
        self.assertEqual((out["queued"], out["field"]), (1, ""))
        self.assertEqual(out["own"][0], [{"models": {"codex": ids}} for ids in (["gpt-b"], ["gpt-b", "gpt-c"], ["gpt-c"])])
        self.assertEqual(out["own"][1:], [["gpt-c Remove"], ["", "gpt-a", "gpt-c"], ["", "gpt-a", "gpt-c"]])  # the default-model menu and Hire's list follow
        self.assertEqual(out["theirs"], {"models": {"codex": ["gpt-c", "theirs", "gpt-d"]}})
        self.assertEqual(out["bad"], [["bad model id", "a CLI path must be absolute"], "a b", 0])  # refused: what was typed stays
        self.assertEqual(out["none"], [True, False])
        self.assertIn('<a href="#/settings" data-view="settings">', html)
        self.assertIn('page === "settings" ? "settings"', page_text())
        self.assertIn('if (view === "settings") openAppSettings(id, id === "templates" && hash.split("/").length > 3 ? tb : null);', page_text())
        # the tabs; the editor has a route and a way back to the list
        self.assertIn('<a role="tab" href="#/settings">General</a><a role="tab" href="#/settings/templates">Templates</a><a role="tab" href="#/settings/assistant">Assistant</a></div>', html)
        self.assertIn('<a href="#/settings/templates">← Templates</a>', html)
        self.assertIn('For every team.<span id="set-auto"> Changes save as you make them.</span>', html)  # only General saves as you go
        self.assertIn('"#/settings/templates/+new"', settings)
        self.assertIn('effort: $("h-effort").value || "default"', members)  # "CLI default" beats the app default
        self.assertIn('model: $("h-model").value || "default"', members)

    def test_page_teams_tree_has_a_trigger_for_the_palette(self):
        page = page_text()
        self.assertRegex(page, r'<button id="kbar" type="button" aria-haspopup="dialog"><span>Go to or message…</span></button>\s*</div>\s*<div id="rail-asst">')
        self.assertIn('$("kbar").onclick = openSwitcher;', page)

    def test_page_tree_width_is_dragged_or_keyed_and_restored(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        boot = re.search(r"<script>(try \{ if \(localStorage[^\n]*)</script>", src)[1]
        part = src[src.index("// The tree's width"):src.index("// Unread answers are remembered")]
        js = """const store = {}, css = {}, out = [];
const localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); }, removeItem: k => { delete store[k]; } };
const document = { documentElement: { classList: { add() {} }, style: { setProperty: (k, v) => { css[k] = v; }, removeProperty: k => { delete css[k]; } } } };
const tree = { get offsetWidth() { return parseInt(css["--treew"]) || 248; }, getBoundingClientRect: () => ({ left: 72 }) };
let held = false, fits = 0, zoomed = 1; const fit = () => fits++, uiZoom = () => zoomed;
const bar = { attrs: {}, classList: { add() {}, remove() {} }, setAttribute(k, v) { this.attrs[k] = v; }, focus() {}, setPointerCapture() { held = true; }, hasPointerCapture: () => held };
const $ = id => id === "tree" ? tree : bar, state = () => out.push([css["--treew"] ?? null, store["coteam.treew"] ?? null]);
const boot = () => { delete css["--treew"]; """ + boot + """ };
const key = k => bar.onkeydown({ key: k, preventDefault() {} });
""" + part + """
bar.onpointermove({ clientX: 400, pointerId: 1 }); state();  // not pressed: nothing
bar.onpointerdown({ button: 0, pointerId: 1, preventDefault() {} });
for (const x of [472, 2000, 0]) { bar.onpointermove({ clientX: x, pointerId: 1 }); state(); }
zoomed = 1.25; bar.onpointermove({ clientX: 472, pointerId: 1 }); state(); zoomed = 1;  // zoomed: screen px, CSS width
boot(); state();
key("ArrowRight"); state(); key("ArrowLeft"); key("ArrowLeft"); state(); out.push(bar.attrs["aria-valuenow"]);
bar.ondblclick(); state(); boot(); state();
store["coteam.treew"] = "9999"; boot(); out.push(css["--treew"] ?? null);
console.log(JSON.stringify(out));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        w = lambda n: [f"{n}px", str(n)]
        self.assertEqual(json.loads(res.stdout),
                         [[None, None], w(400), w(480), w(200), w(320), w(320), w(336), w(304), 304, [None, None], [None, None], None])
        # the width shown leaves the page 680px whatever was asked for; only the CSS clamps, so the saved one stays for a wider window
        self.assertIn("--tree: max(200px, min(var(--treew, 248px), 100% - 772px))", src)  # %, not vw: WebKit's grid tracks get vw wrong under zoom
        self.assertIn("grid-template-columns: 72px var(--tree) minmax(0, 1fr)", src)
        self.assertIn("left: calc(72px + var(--tree) - 3px)", src)
        self.assertRegex(src, r'<div id="treesize" role="separator" tabindex="0" aria-orientation="vertical"')

    def test_page_text_sizes_are_restored_chosen_and_keyed(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        boot = re.search(r"<script>\n(// Text sizes, kept like the theme.*?)</script>", src, re.S)[1]
        part = src[src.index("// Text sizes (index.html sets them"):src.index("// The lead's \"Needs you:\"")]
        js = """const store = {}, css = {}, out = [], radios = {}; let keydown, resized = 0, MAC = true;
const localStorage = { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } };
const rules = [{ media: { mediaText: "(max-width: 1000px)" } }, {}, { media: { mediaText: "(forced-colors: active)" } }], medias = () => rules.filter(r => r.media).map(r => r.media.mediaText);
const document = { documentElement: { style: { setProperty: (k, v) => { css[k] = v; } } }, styleSheets: [{ href: null }, { href: "http://127.0.0.1/app.css", cssRules: rules }], addEventListener: (type, f) => { keydown = f; } };
const window = { dispatchEvent: () => resized++ }, sizerNow = () => {}, $ = id => radios[id] = radios[id] || {};
class Event {}
store["coteam.uisize"] = "15"; store["coteam.chatsize"] = "999";
""" + boot + part + """
const state = () => out.push([textSize.ui, textSize.chat, store["coteam.uisize"] ?? null]);
const press = (key, more) => { let stopped = false; keydown({ key, metaKey: true, preventDefault: () => { stopped = true; }, ...more }); return stopped; };
state(); out.push({ ...css });  // restored; a value that isn't offered reads as the default
const at15 = medias();
for (const k of ["+", "=", "+"]) press(k); state();  // clamped at the largest
out.push(radios["uisize-16"].checked, uiZoom() === 16 / 13);
for (let i = 0; i < 5; i++) press("-"); state();  // and at the smallest
press("ß", { code: "Minus" }); press("=", { shiftKey: true }); state(); press("0"); state();
press("à", { code: "Digit0" }); out.push([press("+", { metaKey: false }), press("+", { altKey: true }), press("k"), press("+", { metaKey: false, ctrlKey: true })]);
MAC = false; out.push(press("+", { metaKey: false, ctrlKey: true })); state();
chooseTextSize("chat", 18); state(); out.push(store["coteam.chatsize"], css["--chatfs"], resized > 0);
chooseTextSize("ui", 13); const at13 = medias(); chooseTextSize("ui", 16); out.push([at15, at13, medias()]);
// app.css not loaded, or its rules unreadable: the sizes are still defined and applied (the saved 16)
const unread = { href: "/app.css", get cssRules() { throw new Error("SecurityError"); } };
const lost = [[], [unread]].map(styleSheets => new Function("document", """ + json.dumps(boot + "return uiZoom();") + """)({ ...document, styleSheets }));
console.log(JSON.stringify([...out, lost]));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        *got, media, lost = json.loads(res.stdout)
        self.assertEqual(lost, [16 / 13, 16 / 13])
        # media queries ignore zoom: their widths are scaled from the stylesheet's own, so sizes don't compound
        self.assertEqual(media, [[f"(max-width: {n}px)", "(forced-colors: active)"] for n in (15000 / 13, 1000, 16000 / 13)])
        self.assertEqual(got,
                         [[15, 13.5, "15"], {"--z": 15 / 13, "--chatfs": "13.5px"}, [16, 13.5, "16"], True, True, [13, 13.5, "13"], [14, 13.5, "14"], [13, 13.5, "13"],
                          [False, False, False, False], True, [14, 13.5, "14"], [14, 18, "14"], "18", "18px", True])
        css = (ROOT / "app.css").read_text()
        self.assertEqual(re.findall(r"(?<!calc\()(?<![\w.-])\d+v[hw]\b", css.replace("calc(1vh / var(--z))", "").replace("calc(1vw / var(--z))", "")), [])  # vh/vw ignore zoom

    def test_page_scripts_declare_no_global_twice(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        inline = re.findall(r"<script>(.*?)</script>", (ROOT / "index.html").read_text(), re.S)
        js = "\n".join(inline + [(ROOT / f).read_text() for f in PAGE if f.endswith(".js")])  # as the browser's one global scope
        res = subprocess.run(["node", "--check", "-"], input=js, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_page_back_returns_to_the_page_before_a_chat(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        part = src[src.index("// A chat's one URL names"):src.index("// The team page shows one of these")]
        opened = re.search(r"\n(if \(!location\.hash\)[^\n]*)\n", src)[1]  # index.html, before the first route()
        named = re.search(r"\n(  if \(name && view[^\n]*history\.replaceState[^\n]*)\n", src)[1]  # select()'s own line
        mention = re.search(r"\n(const mention = [^\n]*)\n", src)[1]  # md.js
        js = FAKE_HISTORY + """const ASSISTANT = "assistant";
let topic = "", openChat = () => {}, click, view = "dash", tab = "chat", team = null, current = null, wantMember = null, members = [], over = null, flash = "", journalTeam, artTeam;
const document = { addEventListener: (type, f) => { click = f; } }, listed = () => true, listedIn = () => true;
const $ = () => ({ classList: { toggle() {} } }), h = (tag, props) => props, setTitle = () => {}, drawPanel = () => {}, plugLeave = () => {}, composerCheck = () => {}, TEAM_PANELS = ["chat", "settings", "hire"];
const switchTeam = t => { team = t; current = wantMember = null; members = []; };
function select(name) { if (name === current) return; current = name;
""" + named + """ }
const load = () => { members = [{ name: "lead" }, { name: "qa" }]; select(wantMember || "lead"); wantMember = null; };
const clicked = (href, mods) => { let stop = false; click({ ...mods, target: { closest: () => ({ getAttribute: () => href }) }, preventDefault: () => { stop = true; } }); return stop; };
const follow = href => { if (!clicked(href)) location.hash = href; };
""" + part + mention + """
const out = [], seen = () => out.push(urls());
""" + opened + """
route(); follow("#/"); seen();  // the app opens with no hash
follow("#/teams/x"); load(); seen();
history.go(-1); out.push(location.hash); history.go(1); load();
follow("#/teams/x"); follow("#/teams/x/chat"); location.hash = canon("#/teams/x"); seen();  // the page on screen, spelled otherwise
follow("#/teams/x/chat/qa"); follow("#/teams/x/settings"); follow("#/teams/x/chat"); seen();
mention("lead", "@lead").onclick(); out.push(current); history.go(-1); out.push([location.hash, current]);  // an @name is a link: Back to qa
out.push([{ altKey: true }, { metaKey: true }, {}].map(mods => clicked(location.hash, mods)));  // modified clicks are the browser's
console.log(JSON.stringify(out));"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        chat, qa, settings = "#/teams/x/chat/lead", "#/teams/x/chat/qa", "#/teams/x/settings"
        self.assertEqual(json.loads(res.stdout), [["#/"], ["#/", chat], "#/", ["#/", chat], ["#/", chat, qa, settings, qa],
                                                  "lead", [qa, "qa"], [False, False, True]])

    def test_page_template_delete_goes_back_to_the_list_it_came_from(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        listeners = src[src.index("// Each history entry remembers"):src.index("// The team page shows one of these")]
        delete = src[src.index('$("tpl-ed-del").onclick'):]
        delete = delete[:delete.index("\n};\n") + 4]
        self.assertIn('history.replaceState(history.state, "", tplHash(e.old))', src)  # a rename keeps where it was opened from
        js = FAKE_HISTORY + """const list = "#/settings/templates", editor = list + "/web", els = {}, $ = id => els[id] ||= {};
let ed, done;
const arm = () => true, tplWrite = f => { done = f(); }, api = async () => ({}), poll = () => () => {}, drawTplList = () => {};
const follow = url => { location.hash = url; }, remove = async () => { ed = { old: "web" }; els["tpl-ed-del"].onclick(); await done; };
stack[0].url = editor;  // opened by its link, then to the list and Back
""" + listeners + delete + """
(async () => {
  const out = [];
  follow(list); history.go(-1); await remove(); out.push(urls());  // no list before it: the list takes its place
  follow("#/"); follow(list); follow(editor); await remove(); out.push(urls()); history.go(-1); out.push(location.hash);
  history.go(1); follow(editor); follow("#/"); history.go(-1); await remove(); out.push(urls());  // Back to the editor from elsewhere
  follow("#/"); follow(editor); await remove(); out.push(urls());  // opened from the dashboard
  console.log(JSON.stringify(out));
})();"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        lst = "#/settings/templates"
        self.assertEqual(json.loads(res.stdout), [[lst], [lst, "#/", lst], "#/", [lst, "#/", lst], [lst, "#/", lst, "#/", lst]])

    def test_page_reads_the_cli_config_again_on_coming_back(self):
        # a CLI turned on in another window is offered here on returning to this one (focus or the page showing again), not while hidden
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        members = (ROOT / "members.js").read_text()
        part = members[members.index("const reloadCfg"):members.index('"visibilitychange", reloadCfg);') + len('"visibilitychange", reloadCfg);')]
        js = """const on = {}, calls = [], lastDraw = { members: 1 }; let cfg = {}, hidden = false;
globalThis.document = { get hidden() { return hidden; } }; globalThis.addEventListener = (t, f) => on[t] = f;
const poll = f => f, loadCfg = async () => { calls.push("load"); cfg = { codex: { on: true } }; }, hireClis = () => calls.push("hire: " + JSON.stringify(cfg));
""" + part + """
(async () => {
  hidden = true; await on.visibilitychange(); const hid = [calls.slice(), "members" in lastDraw];
  hidden = false; await on.focus(); console.log(JSON.stringify([hid, calls, "members" in lastDraw]));
})();"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), [[[], True], ["load", 'hire: {"codex":{"on":true}}'], False])

    def test_page_core_knows_no_voice(self):
        # voice, Whisper, Silero and the microphone are plugins now (design/plugins/PLAN.md): nothing in the page's own files names them
        # (the localStorage keys an older page left behind are not cleaned up)
        for f in ("index.html", "app.css", "app.js", "rail.js", "md.js", "chat.js", "search.js", "composer.js", "topics.js", "members.js", "settings.js"):
            hit = re.search(r"(?i)voice|whisper|silero|unmic|speech|microphone|\bmic\b|webkitSpeech", (ROOT / f).read_text())
            self.assertIsNone(hit, f"{f}: {hit and hit[0]}")

    def test_page_scripts_share_one_scope_without_clashes(self):
        # the page's scripts are classic ones in one global scope: a top-level name taken twice stops the second script in a browser
        # (a test that slices one script can't see it); the scripts concatenated parse as one script only if no name clashes
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        r = subprocess.run(["node", "-e", "new (require('vm').Script)(require('fs').readFileSync(0, 'utf8'))"], input="\n".join((ROOT / f).read_text() for f in PAGE if f.endswith(".js")), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_page_late_overview_response_does_not_overwrite_a_newer_one(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        quiet = app[app.index("const lastDraw"):app.index("\n}\n", app.index("function unchanged")) + 3]
        src = (ROOT / "rail.js").read_text()
        i = src.index("let overSeq")
        js = quiet + """let over = null, seen = {}, blkGone = {}, tab, team, current, view = "", toasts = 0, resolvers = [], document = {hidden: false};
const api = () => new Promise(r => resolvers.push(r)), $ = () => ({replaceChildren() {}}), h = () => 0;
const markSeen = () => {}, toastLeads = () => toasts++, paintBlocks = () => {}, drawRail = () => {}, drawLimits = () => {}, limitWins = () => [];
""" + src[i:src.index("\n}\n", i) + 3] + """
(async () => {
  const a = loadOverview(), b = loadOverview();
  resolvers[1]({teams: [], v: "new"}); await b;
  resolvers[0]({teams: [], v: "old"}); await a;
  console.log(JSON.stringify([over.v, toasts]));
})();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), ["new", 1])

    def test_page_polls_skip_draws_when_nothing_changed(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        quiet = app[app.index("const lastDraw"):app.index("\n}\n", app.index("function unchanged")) + 3]
        src = (ROOT / "rail.js").read_text()
        i = src.index("let overSeq")
        js = quiet + """let over = null, seen = {}, blkGone = {}, view = "dash", tab = "", team = null, current = null, document = {hidden: false}, now = 0, toasts = 0, draws = 0, data;
Date.now = () => now;
const api = async () => ({...JSON.parse(JSON.stringify(data)), now: String(now + Math.random())}), $ = () => ({replaceChildren() {}}), h = () => 0;
const markSeen = () => {}, toastLeads = () => toasts++, paintBlocks = () => {}, drawRail = () => draws++, drawLimits = () => {}, drawDash = () => {}, drawTeams = () => {}, limitWins = () => [], poll = f => f, loadNext = () => {};
const idle = {teams: [{id: "t", members: [{name: "lead", state: "idle"}]}]}, busy = {teams: [{id: "t", members: [{name: "lead", state: "working"}]}]};
""" + src[i:src.index("\n}\n", i) + 3] + """
(async () => {
  const out = [], go = async () => { await loadOverview(); out.push(draws); };
  data = idle; await go(); await go();  // the same answer: no draw
  data = busy; await go(); now += 3000; await go();  // a change draws; while someone works, every poll does (seconds show)
  data = idle; await go(); now += 30000; await go(); now += 30000; await go();  // idle: once a minute
  view = "teams"; await go(); seen.x = 1; await go(); blkGone.y = 1; await go(); await go();  // a route, a read mark, a dismissal
  console.log(JSON.stringify([out, toasts]));
})();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), [[1, 1, 2, 3, 4, 4, 5, 6, 7, 8, 8], 11])  # toasts are checked on every poll
        chat = (ROOT / "chat.js").read_text()
        i = chat.index("let memSeq")
        js = quiet + """let view = "team", team = "t", tab = "chat", current = "lead", wantMember = null, members = [], seen = {}, blkGone = {}, out = [], modelList = {cli: {}};
const api = async () => [{name: "lead", state: "active"}], teamOf = () => ({members: []}), listed = () => true, select = () => {};
const drawDraft = () => {}, isAssistant = () => false, render = () => out.push("render"), loadTails = () => out.push("tails"), topic = "", plugEmit = () => {}, plugLeave = () => {}, composerCheck = () => {}, noteAsks = () => {}, drawTopics = () => {}, drawChips = () => {};
""" + chat[i:chat.index("\n}\n", i) + 3] + """
(async () => { await loadMembers(); await loadMembers(); delete lastDraw.members; await loadMembers(); console.log(JSON.stringify(out)); })();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout),
                         ["render", "tails", "tails", "render", "tails"])  # the same answer: tails only; a reset key (models arriving) draws
        self.assertIn("delete lastDraw.members; loadMembers(); })();", (ROOT / "members.js").read_text())
        self.assertLess(src.index("drawLimits();"), src.index('if (unchanged("over"'))  # a reset passing mid-minute shows
        self.assertGreater(src.index('$("folders").replaceChildren'), src.index('if (unchanged("over"'))

    def test_page_overview_marks_the_chat_read_only_while_it_shows(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        app = (ROOT / "app.js").read_text()
        quiet = app[app.index("const lastDraw"):app.index("\n}\n", app.index("function unchanged")) + 3]
        src = (ROOT / "rail.js").read_text()
        i = src.index("let overSeq")
        js = quiet + """let over = null, seen = {}, blkGone = {}, view = "team", tab, team = "t", current = "lead", logKey = "t/lead", marked = [], document = {hidden: false};
const api = async () => ({teams: []}), $ = () => ({replaceChildren() {}}), h = () => 0, teamOf = () => ({members: [{name: "lead", answer: {ts: "1"}}]});
const readLog = () => marked.push(tab), toastLeads = () => {}, paintBlocks = () => {}, drawRail = () => {}, drawLimits = () => {}, drawTeamHead = () => {}, limitWins = () => [];
""" + src[i:src.index("\n}\n", i) + 3] + """
(async () => { for (tab of ["members", "chat", "activity"]) await loadOverview(); tab = "chat"; logKey = null; await loadOverview(); console.log(JSON.stringify(marked)); })();"""
        self.assertEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), ["chat"])

    def test_page_needs_you_skips_a_members_answer_to_someone_else(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src, app = (ROOT / "rail.js").read_text(), (ROOT / "app.js").read_text()
        i, j, k = src.index("function needsYou"), app.index("const unreadForYou"), src.index("const onChat")
        js = """const unread = (t, m) => !!m.answer, first = s => s, needsOf = () => "", nBlocked = () => 0, stalled = () => null, subs = () => "", permTag = () => null, st = () => null, modelLabel = () => "", shownModel = () => "", teamState = () => "";
const view = "dash", tab = "", team = "", current = "", h = (tag, a, ...kids) => ({ ...a, kids });
""" + app[j:app.index("\n", j) + 1] + src[k:src.index("\n}\n", src.index("function memberRow", k)) + 3] + """
const m = (name, to) => ({name, display: name, queued: 0, state: "done", answer: {ts: "1", text: "t", to}});
const over = {teams: [{members: [m("lead", "rita"), m("rita", "you"), m("lou", "lead"), m("bob", "rita"), m("pam", null), m("sue")]}]};
""" + src[i:src.index("\n}\n", i) + 3] + """
const dot = o => { const r = memberRow({ id: "t", members: [] }, o); return [o.name, r.class, r.kids.some(k => k?.class === "dot")]; };
console.log(JSON.stringify([needsYou().map(n => n.m.name), over.teams[0].members.map(dot)]));"""
        need, rows = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(need, ["lead", "rita", "pam", "sue"])
        # the tree's blue dot too: not one member's answer to another; an unknown asker (older than the log tail) counts as you
        self.assertEqual(rows, [["lead", "m un", True], ["rita", "m un", True], ["lou", "m", False], ["bob", "m", False], ["pam", "m un", True], ["sue", "m un", True]])

    def test_page_polls_pause_while_hidden(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "app.js").read_text()
        i = src.index("const live")
        js = "const document = {hidden: true}; let n = 0;\n" + src[i:src.index("\n", i)] + """
const f = live(() => n++); f(); document.hidden = false; f(); f(); console.log(n);"""
        self.assertEqual(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip(), "2")
        self.assertIn('document.addEventListener("visibilitychange"', page_text())

    def test_page_terminal_button_posts_the_open_member(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = (ROOT / "chat.js").read_text()
        line = next(l for l in src.splitlines() if l.startswith('$("terminal").onclick'))
        js = """
const calls = [], els = {terminal: {}}, $ = id => els[id], current = "rita", guard = f => f, api = async (...a) => { calls.push(a); };
""" + line + """
els.terminal.onclick().then(() => console.log(JSON.stringify(calls)));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [["/api/terminal", {"name": "rita"}]])

    def test_page_terminal_button_hides_for_fired_members_and_archived_teams(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        line = next(l for l in (ROOT / "chat.js").read_text().splitlines() if l.strip().startswith('$("terminal").hidden'))
        js = """const els = {terminal: {}}, $ = id => els[id];
const hidden = (m, ot) => {
""" + line + """
return els.terminal.hidden; };
console.log(JSON.stringify([hidden(undefined, {}), hidden({state: "active"}, {}), hidden({state: "fired"}, {}), hidden({state: "active"}, {archived: true})]));"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [True, False, True, True])

    def test_page_sets_model_and_effort(self):
        self.coteam("hire", "rita", "--role", "x")
        self.background_api()
        mine = lambda: json.loads((self.home / "roster.json").read_text())["rita"]
        row = lambda: next(m for t in self.get_json("/api/overview")["teams"] for m in t["members"] if m["name"] == "rita")
        self.assertIsNone(row()["model_set"])
        for key, value in (("model", "haiku"), ("effort", "low")):
            self.assertEqual(self.post(f"/api/{key}", {"name": "rita", key: value})[0], 200)
            self.assertEqual(mine()[key], value)
        self.assertEqual((row()["model_set"], row()["effort"]), ("haiku", "low"))
        for key in ("model", "effort"):
            code, body = self.post(f"/api/{key}", {"name": "rita", key: "no such one"})
            self.assertEqual((code, body["error"][:len(key) + 4]), (400, f"bad {key}"))
            self.assertEqual(self.post(f"/api/{key}", {"name": "nobody", key: ""})[0], 400)
            self.assertEqual(self.post(f"/api/{key}", {"name": "rita", key: ""})[0], 200)  # "" is the default choice
            self.assertIsNone(mine()[key])
            self.post(f"/api/{key}", {"name": "rita", key: "haiku" if key == "model" else "low"})
            self.assertEqual(self.post(f"/api/{key}", {"name": "rita"}), (400, {"error": f"no {key} given"}))
            self.assertIsNotNone(mine()[key])  # a missing field is not the default choice

    def test_page_limits_bar_shows_agys_week(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = "let time = x => 'T', over = {limits: {agy: {'gemini-weekly': {label: 'week', used: 37, resets: Date.now() / 1000 + 9e4, at: 'a'}}}};\n" \
             + src[src.index("const limLvl"):src.index("let limOpen")] + "console.log(JSON.stringify(limitWins().map(w => [w.tool, w.label, w.left, w.lvl, w.title])));"
        got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(got, [["agy", "week", 63, "ok", "agy week: 63% left, resets T (as of T)"]])  # "agy week: 63% left"

    def test_page_plan_limits_strip(self):
        # limLvl()/limitWins()/limItem() from app.js under node: one colour rule by unrounded % left, stale windows, no data, reset time
        # and usage known independently (no resets: not "reset"; used unknown: the reset still shows), the
        # markup of one window (a button) and its toggle: a click shows the exact times in a line under the strip, a second hides them;
        # the dashboard card is gone
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        self.assertNotIn("limitsPanel", src)
        self.assertIn('["pointerup", "pointercancel", "blur"]', src)  # a press released elsewhere must not freeze the strip
        self.assertIn('<div id="lims"', src)
        start = src.index("const limLvl")
        js = """let time = x => 'T'; let over = null;
const h = (tag, props, ...kids) => ({tag, props, kids: kids.flat(9).filter(k => k != null && k !== false && k !== "")});
const el = (tag, cls, text) => h(tag, cls ? {class: cls} : null, text);
const first = s => (s || "").split("\\n")[0], st = s => el("span", "st " + s), spin = () => false;
const calls = [], guard = fn => fn; let api = async (...a) => { calls.push(a); }; const loadOverview = async () => { calls.push("overview"); };
let dialog = null; const document = {activeElement: null, body: {}, querySelector: () => dialog}, plug = {bar: {parentNode: null, before(...k) { this.pre = k; }, after(...k) { this.post = k; }}}, lims = {children: [], append(n) { n.parentNode = this; }, get kids() { return [...plug.bar.pre, ...plug.bar.post]; }, querySelectorAll: () => [], querySelector: () => null}, $ = id => lims;
""" + page_assistant(src) + src[start:src.index("// the bar covers the bottom", start)] + """
const now = Date.now() / 1000;
const out = [[19, 20, 39, 40, 100].map(limLvl), limitWins()];
over = {limits: {}}; out.push(limitWins());
over = {limits: {claude: {seven_day: {label: "week", used: 83, resets: now + 9e4, at: "a"},
                          seven_day_overage_included: {label: "seven day overage included", used: 40, resets: now - 60, at: "a"},
                          five_hour: {label: "5h", used: null, resets: now + 60}, a: {label: "a", used: 80.1, resets: now + 60},
                          b: {label: "b", used: 60.1, resets: now + 60}},
                 codex: {primary: {label: "5h", used: 65, resets: now + 60}, secondary: {label: "week", used: 120, resets: now + 60},
                         c: {label: "c", used: 50}}}};
out.push(limitWins().map(w => [w.tool, w.label, w.left, w.gone, w.soon, w.lvl]), limitWins().map(winTitle));
const flat = n => typeof n === "string" ? n : `<${n.tag}${n.props?.class ? "." + n.props.class.replace(" ", ".") : ""}>` + n.kids.map(flat).join("|");
const wins = limitWins(), by = t => wins.filter(w => w.tool === t);
out.push(flat(limItem("Claude", by("Claude"))), flat(limItem("Codex", by("Codex"))), flat(limItem("agy", [])), flat(limItem("Claude", by("Claude").filter(w => w.lvl === "stale"))),
  limItem("Claude", by("Claude")).props.title, flat(limItem("Codex", by("Codex").slice(0, 1))));  // tightest: the least left, none: no figure yet
const note = () => lims.kids.length > 2 ? lims.kids[2].props.class : null, btn = () => lims.kids[0].kids[1];  // Claude's item
drawLimits(); const tog = [note()];
btn().props.onclick(); tog.push(note(), btn().props["aria-expanded"]);
drawLimits(); tog.push(note());  // the next poll keeps it open
const kept = lims.kids[0]; drawLimits(); tog.push(lims.kids[0] === kept);  // a poll with the same data keeps the very buttons
limHeld = true; over.limits.claude.seven_day.used = 84; drawLimits(); tog.push(lims.kids[0] === kept);  // new data while a press is held: not drawn
limHeld = false; drawLimits(); tog.push(lims.kids[0] !== kept);  // released: the skipped update is drawn
btn().props.onclick(); tog.push(note(), btn().props["aria-expanded"]);
out.push(tog);
lims.querySelector = s => s === ".limrow" ? {scrollLeft: 120} : null; limSig = ""; drawLimits(); out.push(lims.kids[0].scrollLeft);  // a poll keeps the row's scroll
// the panel: a heading per CLI, a row per window, a model's own window after the others and set in; the same rows as the dashboard's card
over = {limits: {claude: {f: {label: "Fable week", model: "fable", used: 90, resets: now + 60}, a: {label: "week", used: 10, resets: now + 60}, g: {label: "5h", used: null}}}};
drawLimits(); limOpen = null; btn().props.onclick();
const txt = n => typeof n === "string" ? n : n.kids.map(txt).join(" ");
out.push([txt(lims.kids[2]), lims.kids[2].kids.flat().filter(k => k.props?.class?.startsWith("planwin")).map(k => k.props.class), flat(limItem("Claude", limitWins()))]);
// the visible text is what decides a redraw: a date appearing after midnight (time() changes) redraws, the same text doesn't
const k0 = lims.kids[0]; drawLimits(); const same = lims.kids[0] === k0;
time = x => 'D T'; drawLimits(); out.push([same, lims.kids[0] !== k0]);
// a reset ahead but no figure (Claude's fallback event) shows beside a calm week; all reset says the panel's words; junk entries don't throw
over = {limits: {claude: {w: {label: "week", used: 20, resets: now + 9e4}, f: {label: "5h", used: null, resets: now + 7200}}, codex: {x: {label: "5h", used: 5, resets: now - 5}}}};
const pw = limitWins(), nofig = [flat(limItem("Claude", pw.filter(w => w.tool === "Claude"))), flat(limItem("Codex", pw.filter(w => w.tool === "Codex")))];
over = {limits: {claude: {j: {}, k: {label: "", model: {}, used: 1}, n: null, o: 3, p: {label: 7, model: 5}}}};
const junk = planRows(limitWins()).length; limSig = ""; drawLimits();
out.push([nofig, junk]);
// a focused window keeps focus across a redraw without scrolling the page
const fb = {dataset: {lim: "limits Claude"}, focus(o) { out.push(o); }};
document.activeElement = fb; lims.querySelectorAll = () => [{dataset: {lim: "claude b"}, focus() { out.push("wrong"); }}, fb]; limSig = ""; drawLimits();
// the working count at the right end: shown without any limits, live readable teams only, redrawn when who works or their step changes;
// a button that opens the list of who is working, each a link to their chat
over = null; limOpen = null; limSig = ""; lims.querySelector = () => null; drawLimits(); const work = [lims.hidden];
const team = (name, members, more) => ({id: name.replace(" ", "-"), name, members: members.map(([n, state, display, step]) => ({name: n, state, display, step})), ...more});
over = {limits: {}, teams: [team("web team", [["lead", "idle"]])]};
const item = () => { const a = lims.kids[1]; return [a.tag, a.props.class, a.props["aria-expanded"], flat(a.kids[1]), lims.kids[0].kids.length]; };  // beside the row, not in it
const panel = () => lims.kids[2] ? [lims.kids[2].props.class, ...lims.kids[2].kids.map(a => typeof a === "string" ? a : [a.props.href, a.props["data-lim"], flat(a)])] : null;
drawLimits(); work.push(item(), panel());
lims.kids[1].props.onclick(); work.push(item(), panel());
over.teams = [team("coteam dev", [["qa", "working", "QA", "Bash: ls\\nmore"], ["dev", "queued"]]), team("web team", [["lead", "working"]]),
  team("old", [["x", "working"]], {archived: "t"}), team("bad", [["y", "working"]], {unreadable: true})];
drawLimits(); work.push(item(), panel());
const kw = lims.kids[1]; drawLimits(); work.push(lims.kids[1] === kw);
const a11y = () => [lims.kids[1].props["aria-controls"], ...["id", "role", "aria-label"].map(k => lims.kids[2].props[k])];
const named = a11y();
over.teams[0].members[0].step = "Edit: a.js"; drawLimits(); work.push(lims.kids[1] !== kw, flat(lims.kids[2].kids[0]).includes("Edit: a.js"));
const wb = {dataset: {lim: "working coteam-dev/qa"}, focus() { work.push("focused"); }};
document.activeElement = wb; lims.querySelectorAll = () => [wb]; over.teams[0].members[0].step = null; drawLimits(); document.activeElement = null;
// the focused link goes (its member stopped): focus lands on the count
lims.querySelectorAll = () => [{dataset: {lim: "working"}, focus() { work.push("on the count"); }}];
document.activeElement = {dataset: {lim: "working coteam-dev/gone"}}; limSig = ""; drawLimits(); document.activeElement = null;
lims.querySelectorAll = () => [wb];
lims.kids[2].kids[0].props.onclick(); work.push(panel() !== null);  // still there during the click, so the link is followed
await new Promise(r => setTimeout(r)); work.push(panel(), item()[2]);
// one thing open under the strip: a limit window closes the list, and the list closes the window's line
over.limits = {claude: {a: {label: "a", used: 10}}}; drawLimits(); lims.kids[1].props.onclick(); lims.kids[0].kids[1].props.onclick();
work.push([lims.kids.length, lims.kids[2].props.class, item()[2]]);
lims.kids[1].props.onclick(); work.push([lims.kids.length, lims.kids[2].props.class, lims.kids[0].kids[1].props["aria-expanded"]]);
lims.kids[1].props.onclick(); work.push(panel());
// like a popover: Escape closes either one and focuses its button (not from another field); so do a click or focus leaving the strip
const inStrip = {}, elsewhere = {};
lims.contains = n => n === inStrip;
const esc = (key, more) => limEscape({key, preventDefault() {}, ...more});
const click = inside => limOutside({composedPath: () => inside ? [lims] : []});
const leave = to => limLeave({relatedTarget: to});
const shut = [];
for (const [open, lim] of [[() => lims.kids[1].props.onclick(), "working"], [() => lims.kids[0].kids[1].props.onclick(), "limits Claude"]]) {
  lims.querySelectorAll = () => [{dataset: {lim}, focus() { shut.push("focus " + lim); }}];
  open(); esc("a"); esc("Escape", {defaultPrevented: true}); dialog = {}; esc("Escape"); dialog = null; click(true); leave(null); leave(inStrip); shut.push(limOpen);
  esc("Escape"); shut.push(limOpen, lims.kids.length);
  open(); document.activeElement = elsewhere; esc("Escape"); document.activeElement = null; shut.push(limOpen);
  open(); click(false); shut.push(limOpen, lims.kids.length);
  open(); leave(elsewhere); shut.push(limOpen, lims.kids.length);
}
esc("Escape");  // nothing open: no focus moved
work.push(shut);
// closed, a new step leaves the buttons alone
over.teams[0].members[0].state = "working"; drawLimits(); const idle = lims.kids[1];
over.teams[0].members[0].step = "Bash: pwd"; drawLimits(); work.push(lims.kids[1] === idle, idle.props["aria-controls"] || null);
lims.kids[1].props.onclick(); over.teams.forEach(t => t.members.forEach(m => m.state = "idle")); drawLimits();
work.push(named, lims.kids[2].kids[0].props.role);
out.push(work);
// keep awake: right of the count; its panel opens above, an option posts the mode and reads the overview again
limOpen = null; over.awake = {mode: "off", active: false, supported: true}; drawLimits();
const aw = () => lims.kids[2], opts = () => lims.kids[3].kids.slice(1);
const seen = () => [aw().props.class, flat(aw().kids[1]), aw().props["aria-expanded"], aw().props.disabled, lims.kids.length];
const awake = [seen()];
aw().props.onclick(); awake.push(seen(), flat(lims.kids[3].kids[0]), opts().map(b => [b.props["data-lim"], b.props["aria-pressed"]]));
await opts()[1].props.onclick(); awake.push(calls.splice(0));
over.awake = {mode: "agent", active: true, supported: true}; drawLimits(); awake.push(seen(), flat(lims.kids[3].kids[0]));
over.awake = {mode: "on", active: false, supported: false}; drawLimits(); awake.push(seen(), aw().props.title);
out.push(awake);
// a save still on its way holds the next one back (a late On must not land after Off); a failed one doesn't block it
const held = []; api = (url, body) => new Promise((ok, no) => held.push([body.awake, no]));
const turn = () => new Promise(r => setTimeout(r));
const early = setAwake("on").catch(() => "failed"); setAwake("off"); await turn();
const order = [held.map(h => h[0])]; held[0][1](new Error("x")); await turn(); order.push(held.map(h => h[0]), await early);
out.push(order); calls.length = 0;
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out.pop(), [["on"], ["on", "off"], "failed"])
        head = lambda s: f"<div.awakehead><b>Keep computer awake|<span>{s}"
        self.assertEqual(out.pop(), [
            ["limawake muted", "<span>Awake: Off", "false", False, 3], ["limawake muted", "<span>Awake: Off", "true", False, 4], head("Off · Inactive"),
            [["awake on", "false"], ["awake agent", "false"], ["awake off", "true"]], [["/api/config", {"awake": "agent"}, None], "overview"],
            ["limawake active", "<span>Awake: Agent", "true", False, 4], head("Agent · Active"),
            ["limawake muted", "<span>Awake: On", "false", True, 3], "Keeping the computer awake isn't available on this system"])
        qa = ["#/teams/coteam-dev/chat/qa", "working coteam-dev/qa", "<a><span.st.working>|<b>QA|<span>· coteam dev|<span.step>Bash: ls"]
        lead = ["#/teams/web-team/chat/lead", "working web-team/lead", "<a><span.st.working>|<b>lead|<span>· web team"]
        self.assertEqual(out.pop(), [True, ["button", "limwork muted", "false", "<span>0 working", 0], None,
                                     ["button", "limwork muted", "true", "<span>0 working", 0], ["limnote limpanel", [None, None, "<span>Nobody is working."]],
                                     ["button", "limwork", "true", "<span>2 working", 0], ["limnote limpanel", qa, lead],
                                     True, True, True, "focused", "on the count", True, None, "false",
                                     [3, "limnote limpanel limplan", "false"], [3, "limnote limpanel", "false"], None,
                                     [x for k in ("working", "limits Claude") for x in (k, "focus " + k, None, 2, None, None, 2, None, 2)],
                                     True, None, ["limpanel", "limpanel", "region", "Who is working"], "status"])
        self.assertEqual(out[0], ["low", "mid", "mid", "ok", "ok"])
        self.assertEqual(out[1:3], [[], []])  # no data: nothing to show, the strip hides
        self.assertEqual(out[3], [["Claude", "week", 17, False, True, "low"], ["Claude", "overage", None, True, False, "stale"],
                                  ["Claude", "5h", None, False, True, "stale"],
                                  ["Claude", "a", 20, False, True, "low"], ["Claude", "b", 40, False, True, "mid"],  # 19.9 / 39.9 left: colour before rounding
                                  ["Codex", "5h", 35, False, True, "mid"], ["Codex", "week", 0, False, True, "low"],
                                  ["Codex", "c", 50, False, False, "ok"]])  # no reset time: not "reset", just no "resets in"
        self.assertEqual(out[4][:3] + out[4][-1:], ["Claude week: 17% left, resets T (as of T)", "Claude overage: reset at T, no new figure yet (as of T)",
                                                    "Claude 5h: no figure yet, resets T", "Codex c: 50% left"])
        # one item per CLI, its tightest window: calm = number only; amber/red = "left" + window + reset; nothing left = "used up"
        self.assertEqual(out[5], "<button.lim.low><span>Claude|<i.bar><i>|<b>17% left|<span.muted>week, resets in 1 d|<span.muted>5h no figure, resets in 1 min")
        self.assertEqual(out[6], "<button.lim.low><span>Codex|<i.bar><i>|<b>used up|<span.muted>week, back in 1 min")
        self.assertEqual(out[7], "<button.lim.stale><span>agy|<span.muted>no figure yet")
        self.assertEqual(out[8], "<button.lim.stale><span>Claude|<span.muted>5h no figure, resets in 1 min")
        self.assertEqual(out[9], "Claude week: 17% left, resets T (as of T)")
        self.assertEqual(out[10], "<button.lim.mid><span>Codex|<i.bar><i>|<b>35% left|<span.muted>5h, resets in 1 min")
        note = "limnote limpanel limplan"
        self.assertEqual(out[11], [None, note, "true", note, True, True, True, None, "false"])
        self.assertEqual(out[12], 120)
        # the panel: heading per CLI, a row per window, a model's window last and set in; it counts toward the item's tightest
        self.assertEqual(out[13][1], ["planwin", "planwin", "planwin model"])
        self.assertIn("Fable only  10% left in 1 min", out[13][0])
        self.assertTrue(out[13][0].startswith("Claude Week  90% left"))
        self.assertEqual(out[13][2], "<button.lim.low><span>Claude|<i.bar><i>|<b>10% left|<span.muted>Fable week, resets in 1 min")
        self.assertEqual(out[14], [True, True])
        self.assertEqual(out[16], {"preventScroll": True})
        self.assertIn([["<button.lim.ok><span>Claude|<i.bar><i>|<b>80%|<span.muted>5h no figure, resets in 2 h",
                        "<button.lim.stale><span>Codex|<span.muted>reset, no new figure"], 4], out)
        # the opened line floats over the page: a taller strip would change --limh and lay out a long chat again on every click (~70 ms)
        css = (ROOT / "app.css").read_text()
        self.assertRegex(css, r"#lims \{[^}]*position: fixed")
        self.assertRegex(css, r"\.limnote \{[^}]*position: absolute")
        # the working count has a column of its own (never over a limit button); Tab brings a half-hidden button into the row
        self.assertRegex(css, r"#lims:not\(\[hidden\]\) \{[^}]*grid-template-columns: minmax\(0, 1fr\) auto")
        self.assertNotRegex(css, r"\.limwork \{[^}]*(sticky|absolute)")
        self.assertIn('if (e.key === "Tab") e.target.scrollIntoView', src)
        for hook in ('document.addEventListener("keydown", limEscape)', '$("lims").addEventListener("focusout", limLeave)',
                     'window.addEventListener("hashchange", limClose)'):
            self.assertIn(hook, src)
        self.assertIn('window.addEventListener("click", limOutside, true)', src)

    def test_page_limit_panels_open_above_their_item(self):
        # limPlace(): the note or panel starts where its button does, kept 8px inside the window, in CSS px under a text zoom;
        # hidden while the narrow row doesn't show its button, and no taller than the room above the bar
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not installed")
        src = page_text()
        js = """let zoom = 1, limOpen = "codex 5h", x = 0, w = 0, open = true; const uiZoom = () => zoom, note = {style: {}, getBoundingClientRect: () => ({width: w * zoom})};
let row = null;  // the plan items' scrollable row; the count and Awake are outside it
const btn = (lim, left) => ({dataset: {lim}, getBoundingClientRect: () => ({left: left(), right: left() + 100 * zoom}), closest: () => row});
const lims = {querySelector: () => open ? note : null, querySelectorAll: () => [btn("claude 5h", () => 0), btn("codex 5h", () => x * zoom)],
  getBoundingClientRect: () => ({left: 0, top: 160 * zoom, width: 1680 * zoom})}, $ = () => lims;
""" + src[src.index("function limPlace"):src.index("function limFocus")] + """
const out = [[900, 360], [1600, 360], [-40, 360], [900, 1664]].map(([a, b]) => { x = a; w = b; limPlace(); return note.style.left; });
zoom = 2; x = 1600; w = 360; limPlace(); out.push(note.style.left);
open = false; note.style.left = "kept"; limPlace(); out.push(note.style.left);
open = true; out.push(note.style.maxHeight);
row = {getBoundingClientRect: () => ({left: 20 * zoom, right: 800 * zoom})};
out.push([900, 800, 799, -80, -79, -100].map(a => { x = a; limPlace(); return note.hidden; }));
row = null; x = 900; limPlace(); out.push(note.hidden);
console.log(JSON.stringify(out));
"""
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, ["900px", "1312px", "8px", "8px", "1312px", "kept", "min(calc(60 * var(--vh)), 152px)",
                               [True, True, False, True, False, True], False])
        self.assertNotRegex((ROOT / "app.css").read_text(), r"\.lim(note|panel) \{[^}]*right:")  # a fixed side would beat limPlace's left


if __name__ == "__main__":
    unittest.main()
