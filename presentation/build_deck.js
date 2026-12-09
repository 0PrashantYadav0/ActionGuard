// Builds ActionGuard_Final_Presentation.pptx.   Run from this folder:  node build_deck.js
// Facts come from ../docs/research-notes.md, the code, and measurements on the working demo.
const path = require("path");
const pptxgen = require("pptxgenjs");
const React = require("react");
const ReactDOMServer = require("react-dom/server");
const sharp = require("sharp");
const fa = require("react-icons/fa6");

const SKILL = process.env.PPTX_SKILL_DIR ||
  "/Users/prashantkumaryadav/.claude/skills/synced/e2f2d498-6b6a-422a-982f-2b4e3fd8cf08_53136b66-21e2-44a2-8c23-00f2a2606388/pptx";
const OUT = path.join(__dirname, "ActionGuard_Final_Presentation.pptx");
const IMG = (f) => path.join(__dirname, "..", "docs", "images", f);
// Benchmark numbers: ../eval/results/results.json (python3 eval/benchmark.py)
const RES = require(path.join(__dirname, "..", "eval", "results", "results.json"));

// ---------------------------------------------------------------- theme + palette
const THEME = {
  name: "ActionGuard Console",
  headFontFace: "Cambria",
  bodyFontFace: "Calibri",
  colors: {
    dk1: "0B0F14", lt1: "FFFFFF", dk2: "121821", lt2: "F3F5F8",
    accent1: "4FD1C5", accent2: "0F766E", accent3: "2ECC71", accent4: "F5B041",
    accent5: "FF4D5E", accent6: "5B6573", hlink: "0F766E", folHlink: "5B6573",
  },
};
// Hex values for options that only take hex (charts, shadows) and for the darker semantic text
// variants that have no theme slot.
const HX = {
  ink: "0B0F14", panel: "121821", panelLine: "2A3441", light: "F3F5F8", line: "D9DEE5",
  muted: "5B6573", mutedDark: "9AA5B1", soft: "C9D1DB",
  teal: "4FD1C5", tealD: "0F766E", tealTint: "E6F6F4",
};
const SEM = {
  allow: { bright: "2ECC71", dark: "1E8449", tint: "E8F6EE", label: "ALLOW" },
  review: { bright: "F5B041", dark: "B9770E", tint: "FDF3E3", label: "REVIEW" },
  deny: { bright: "FF4D5E", dark: "C0392B", tint: "FDECEE", label: "DENY" },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "ActionGuard: the execution firewall for AI agents";
pres.subject = "Final year project review 2026";
pres.author = "Prashant Kumar Yadav, Dishant Garg, Gagan Mishra, Gaurav Ghodinde, Pranay Naman Buradkar";
const C = pres.SchemeColor;
const K = {
  ink: C.text1, white: C.background1, panel: C.text2, light: C.background2,
  teal: C.accent1, tealD: C.accent2, green: C.accent3, amber: C.accent4, red: C.accent5, muted: C.accent6,
};
const MONO = "Courier New";

// ---------------------------------------------------------------- layouts
const L = 0.6, R = 12.73, CW = R - L;
const footer = (dark) => ({
  text: {
    text: "ActionGuard · execution firewall for AI agents",
    options: { x: L, y: 7.0, w: 7, h: 0.3, fontSize: 10, color: dark ? HX.mutedDark : K.muted, margin: 0, valign: "middle" },
  },
});
const contentLayout = (title, dark) => pres.defineSlideMaster({
  title,
  background: { color: dark ? K.ink : K.white },
  objects: [
    footer(dark),
    { placeholder: { options: { name: "kicker", type: "body", x: L, y: 0.4, w: 10, h: 0.3, fontSize: 12, bold: true,
      color: dark ? K.teal : K.tealD, charSpacing: 2, margin: 0, valign: "middle", align: "left" }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: L, y: 0.7, w: CW, h: 0.8, fontSize: 36, bold: true,
      color: dark ? K.white : K.ink, margin: 0, valign: "middle", align: "left" }, text: "" } },
  ],
  slideNumber: { x: 12.23, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: dark ? HX.mutedDark : HX.muted, align: "right" },
});
contentLayout("CONTENT_LIGHT", false);
contentLayout("CONTENT_DARK", true);
pres.defineSlideMaster({
  title: "TITLE_DARK",
  background: { color: K.ink },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: L, y: 2.05, w: 7.2, h: 1.15, fontSize: 60, bold: true,
      color: K.white, margin: 0, valign: "middle", align: "left" }, text: "" } },
    { placeholder: { options: { name: "subtitle", type: "body", x: L, y: 3.2, w: 7.2, h: 0.6, fontSize: 26,
      color: K.teal, margin: 0, valign: "middle", align: "left" }, text: "" } },
  ],
});

// ---------------------------------------------------------------- helpers
let n = 0;
const nm = (p) => `${p}-${++n}`;
function T(s, text, o) {
  s.addText(text, Object.assign({ isTextBox: true, margin: 0, valign: "top", objectName: nm("text") }, o));
}
function box(s, x, y, w, h, o = {}) {
  s.addShape(o.radius ? pres.shapes.ROUNDED_RECTANGLE : pres.shapes.RECTANGLE, {
    x, y, w, h,
    fill: o.fill ? { color: o.fill } : { color: "FFFFFF", transparency: 100 },
    line: o.line ? { color: o.line, width: o.lw || 1, dashType: o.dash || "solid" } : { type: "none" },
    rectRadius: o.radius, objectName: nm(o.name || "box"),
    shadow: o.shadow ? { type: "outer", color: "000000", opacity: 0.12, blur: 6, offset: 2, angle: 90 } : undefined,
  });
}
function circle(s, x, y, d, fill, o = {}) {
  s.addShape(pres.shapes.OVAL, { x, y, w: d, h: d, fill: { color: fill },
    line: o.line ? { color: o.line, width: 1 } : { type: "none" }, objectName: nm("dot") });
}
function numDot(s, x, y, d, label, fill, color, size = 12) {
  s.addText(String(label), { shape: pres.shapes.OVAL, x, y, w: d, h: d, fill: { color: fill }, line: { type: "none" },
    color, bold: true, fontSize: size, align: "center", valign: "middle", margin: 0, objectName: nm("marker") });
}
function arrow(s, x1, y1, x2, y2, color = HX.muted, o = {}) {
  s.addShape(pres.shapes.LINE, {
    x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1),
    flipH: x2 < x1, flipV: y2 < y1,
    line: { color, width: o.width || 1.5, dashType: o.dash || "solid", endArrowType: o.noHead ? undefined : "triangle" },
    objectName: nm("arrow"),
  });
}
function pill(s, kind, x, y, w, h, label, o = {}) {
  const c = SEM[kind];
  s.addText(label || c.label, {
    shape: pres.shapes.ROUNDED_RECTANGLE, x, y, w, h, rectRadius: h / 2,
    fill: { color: o.dark ? HX.panel : c.tint }, line: { color: o.dark ? c.bright : c.dark, width: 1.25 },
    color: o.dark ? c.bright : c.dark, fontFace: MONO, bold: true, fontSize: o.size || 11,
    align: "center", valign: "middle", margin: 0, objectName: nm("pill-" + kind),
  });
}
function source(s, text, x, y, w, o = {}) {
  T(s, text, { x, y, w, h: o.h || 0.25, fontSize: 10, italic: true, color: o.dark ? HX.mutedDark : K.muted, ...o.extra });
}
const iconCache = {};
async function iconData(name, color) {
  const key = name + color;
  if (!iconCache[key]) {
    const Comp = fa[name];
    if (!Comp) throw new Error("missing icon " + name);
    const svg = ReactDOMServer.renderToStaticMarkup(React.createElement(Comp, { color: "#" + color, size: 256 }));
    const buf = await sharp(Buffer.from(svg)).resize(256, 256, { fit: "contain", background: { r: 0, g: 0, b: 0, alpha: 0 } }).png().toBuffer();
    iconCache[key] = "image/png;base64," + buf.toString("base64");
  }
  return iconCache[key];
}
async function icon(s, name, color, x, y, size) {
  s.addImage({ data: await iconData(name, color), x, y, w: size, h: size, objectName: nm("icon-" + name) });
}
async function iconCircle(s, name, x, y, d, fill, color) {
  circle(s, x, y, d, fill);
  const i = d * 0.5;
  await icon(s, name, color, x + (d - i) / 2, y + (d - i) / 2, i);
}
function slide(layout, section, kicker, title) {
  const s = pres.addSlide({ masterName: layout, sectionTitle: section });
  if (kicker) s.addText(kicker, { placeholder: "kicker" });
  if (title) s.addText(title, { placeholder: "title" });
  return s;
}
function chartText(extra = {}) {
  return {
    catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", dataLabelFontFace: "+mn-lt",
    titleFontFace: "+mn-lt", legendFontFace: "+mn-lt",
    catAxisLabelColor: HX.muted, valAxisLabelColor: HX.muted, catAxisLabelFontSize: 11,
    dataLabelColor: HX.ink, dataLabelFontSize: 11, titleColor: HX.ink, titleFontSize: 13, legendFontSize: 11,
    legendColor: HX.muted, showTitle: true, ...extra,
  };
}

// ---------------------------------------------------------------- slides
async function build() {
  const SEC = {
    open: "Opening", problem: "The problem", solution: "Our solution", impl: "Implementation",
    eval: "Evaluation", market: "Market and business", wrap: "Wrap-up",
  };

  // 1 ── Title ──────────────────────────────────────────────────────────────
  pres.addSection({ title: SEC.open });
  {
    const s = pres.addSlide({ masterName: "TITLE_DARK", sectionTitle: SEC.open });
    await icon(s, "FaShieldHalved", HX.teal, L, 1.2, 0.7);
    s.addText("ActionGuard", { placeholder: "title" });
    s.addText("The execution firewall for AI agents", { placeholder: "subtitle" });
    pill(s, "allow", L, 4.05, 1.25, 0.42, null, { dark: true, size: 13 });
    pill(s, "review", L + 1.4, 4.05, 1.35, 0.42, null, { dark: true, size: 13 });
    pill(s, "deny", L + 2.9, 4.05, 1.15, 0.42, null, { dark: true, size: 13 });
    T(s, [
      { text: "Prashant Kumar Yadav", options: { fontSize: 13, bold: true, color: K.white } }, { text: "  LCI2023025 · CSAI", options: { fontSize: 12, color: HX.soft, breakLine: true } },
      { text: "Dishant Garg", options: { fontSize: 13, bold: true, color: K.white } }, { text: "  LCB2023011 · CSB", options: { fontSize: 12, color: HX.soft, breakLine: true } },
      { text: "Gagan Mishra", options: { fontSize: 13, bold: true, color: K.white } }, { text: "  LCI2023038 · CSAI", options: { fontSize: 12, color: HX.soft, breakLine: true } },
      { text: "Gaurav Ghodinde", options: { fontSize: 13, bold: true, color: K.white } }, { text: "  LCB2023032 · CSB", options: { fontSize: 12, color: HX.soft, breakLine: true } },
      { text: "Pranay Naman Buradkar", options: { fontSize: 13, bold: true, color: K.white } }, { text: "  LIT2023027 · IT", options: { fontSize: 12, color: HX.soft, breakLine: true } },
      { text: "Guide: Dr. Saurabh Shukla · IIIT Lucknow", options: { fontSize: 13, color: HX.soft, breakLine: true } },
      { text: "Final Year Project Review · 2026", options: { fontSize: 12, color: K.teal } },
    ], { x: L, y: 4.7, w: 6.8, h: 2.35, paraSpaceAfter: 2, valign: "top" });

    // console card: what the gateway prints for three calls
    box(s, 8.0, 1.55, 4.73, 4.6, { fill: HX.panel, line: HX.panelLine, radius: 0.08, name: "console-card" });
    circle(s, 8.25, 1.78, 0.14, SEM.deny.bright);
    circle(s, 8.47, 1.78, 0.14, SEM.review.bright);
    circle(s, 8.69, 1.78, 0.14, SEM.allow.bright);
    T(s, "actionguard · live decisions", { x: 9.0, y: 1.72, w: 3.5, h: 0.26, fontFace: MONO, fontSize: 11, color: HX.mutedDark, valign: "middle" });
    const line = (t, color, o = {}) => ({ text: t, options: { color, breakLine: !o.last, bold: !!o.bold } });
    T(s, [
      line('agent > run_shell("git status")', K.white),
      line("  ALLOW   risk 0", SEM.allow.bright, { bold: true }),
      line("  rule: allow-safe-shell", HX.mutedDark),
      line(" ", K.white),
      line("agent > transfer_funds(25000)", K.white),
      line("  REVIEW  risk 40", SEM.review.bright, { bold: true }),
      line("  rule: review-large-payment", HX.mutedDark),
      line(" ", K.white),
      line('agent > run_shell("rm -rf /")', K.white),
      line("  DENY    risk 100", SEM.deny.bright, { bold: true }),
      line("  rule: deny-destructive-shell", HX.mutedDark, { last: true }),
    ], { x: 8.3, y: 2.2, w: 4.25, h: 3.8, fontFace: MONO, fontSize: 13, lineSpacingMultiple: 1.05 });
    s.addNotes("Good morning. Our project is ActionGuard, an execution firewall for AI agents. Today's AI agents don't just answer questions. They run shell commands, query databases, send email and move money. ActionGuard sits between the agent and its tools. Before any tool runs, it decides one of three things: allow it, hold it for a human to review, or deny it. The card on the right shows three real decisions from our gateway: git status is allowed, a 25,000 payment waits for a human, and rm -rf is denied. I'll explain the problem, our design, the implementation, the results and the market.");
  }

  // 2 ── Agenda ─────────────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.open, "AGENDA", "What we will cover");
    const items = [
      ["01", "The problem", "Agents that act · excessive agency · real incidents · the gap", "FaTriangleExclamation"],
      ["02", "Our solution", "Objectives · architecture · request lifecycle · policy engine", "FaShieldHalved"],
      ["03", "Implementation", "Code · live demo · hardening · v1.2 extensions", "FaCode"],
      ["04", "Evaluation", "Tests · measured results · security analysis and limits", "FaFlask"],
      ["05", "Market and business", "Market · competitors · Spyder · business model · standards", "FaChartLine"],
      ["06", "Wrap-up", "Future scope · conclusion · references · Q&A", "FaFlagCheckered"],
    ];
    const w = (CW - 0.6) / 3, h = 2.25;
    for (let i = 0; i < items.length; i++) {
      const [num, head, sub, ic] = items[i];
      const x = L + (i % 3) * (w + 0.3), y = 1.85 + Math.floor(i / 3) * (h + 0.3);
      box(s, x, y, w, h, { fill: HX.light, radius: 0.08, name: "agenda-card" });
      T(s, num, { x: x + 0.3, y: y + 0.25, w: 1.2, h: 0.6, fontFace: "Cambria", fontSize: 32, bold: true, color: K.tealD });
      await icon(s, ic, HX.tealD, x + w - 0.75, y + 0.33, 0.42);
      T(s, head, { x: x + 0.3, y: y + 1.0, w: w - 0.6, h: 0.42, fontSize: 20, bold: true, color: K.ink });
      T(s, sub, { x: x + 0.3, y: y + 1.45, w: w - 0.6, h: 0.65, fontSize: 14, color: K.muted });
    }
    s.addNotes("Here's the plan for the next twenty minutes. First, the problem: why agents that take actions need a new kind of control, with real incidents from the last year. Second, our solution and how its policy engine reaches a verdict. Third, the implementation, a live demo of the dashboard and the audit log, and what we built after the last review: gateway-owned execution, an authenticated audit log, event replay and an isolated deployment. Fourth, how we tested it and what its security limits are. Fifth, the market and competitors, including how we differ from Spyder, then the business model and standards. Finally, future scope and our conclusion, and then we'll take questions.");
  }

  // 3 ── Introduction ───────────────────────────────────────────────────────
  pres.addSection({ title: SEC.problem });
  {
    const s = slide("CONTENT_LIGHT", SEC.problem, "01 · THE PROBLEM", "Agents have moved from chatting to acting");
    // hub diagram
    const chips = [
      ["FaTerminal", "Shell commands"], ["FaFolderOpen", "Files and secrets"], ["FaDatabase", "Databases"],
      ["FaEnvelope", "Email and messaging"], ["FaCreditCard", "Payments"], ["FaPlug", "MCP tools and APIs"],
    ];
    const cy0 = 1.85, step = 0.77, ch = 0.62;
    const midY = (cy0 + (chips.length - 1) * step + ch + cy0) / 2;
    box(s, L, midY - 0.7, 1.95, 1.4, { fill: HX.ink, radius: 0.1, name: "agent-node" });
    await icon(s, "FaRobot", HX.teal, L + 0.75, midY - 0.55, 0.45);
    T(s, [{ text: "AI agent", options: { bold: true, breakLine: true } }, { text: "any LLM", options: { fontSize: 12, color: HX.soft } }],
      { x: L, y: midY + 0.0, w: 1.95, h: 0.6, fontSize: 15, color: K.white, align: "center" });
    for (let i = 0; i < chips.length; i++) {
      const y = cy0 + i * step;
      arrow(s, L + 1.95, midY, 3.6, y + ch / 2, HX.tealD, { width: 1.25 });
      box(s, 3.6, y, 2.95, ch, { fill: HX.light, line: HX.line, radius: 0.08, name: "tool-chip" });
      await icon(s, chips[i][0], HX.tealD, 3.78, y + 0.15, 0.32);
      T(s, chips[i][1], { x: 4.25, y, w: 2.25, h: ch, fontSize: 15, color: K.ink, valign: "middle" });
    }
    // stats
    const stats = [
      ["40%", "of enterprise apps will include task-specific AI agents by the end of 2026, up from under 5% in 2025", "Source: Gartner, Aug 2025"],
      ["83%", "of organisations plan to deploy AI agents, but only 31% feel fully equipped to control and secure them", "Source: Cisco AI Readiness Index, Oct 2025"],
      ["150,000+", "agents in the average Fortune 500 company by 2028, up from fewer than 15 in 2025", "Source: Gartner, Apr 2026"],
    ];
    for (let i = 0; i < stats.length; i++) {
      const y = 1.85 + i * 1.55;
      if (i) s.addShape(pres.shapes.LINE, { x: 7.2, y: y - 0.15, w: CW - 6.6, h: 0, line: { color: HX.line, width: 0.75 }, objectName: nm("sep") });
      T(s, stats[i][0], { x: 7.2, y, w: 2.45, h: 0.7, fontFace: "Cambria", fontSize: 34, bold: true, color: K.tealD, valign: "middle" });
      T(s, stats[i][1], { x: 9.75, y, w: 2.98, h: 1.0, fontSize: 14, color: K.ink });
      source(s, stats[i][2], 9.75, y + 1.03, 2.98);
    }
    s.addNotes("A couple of years ago an AI model could only give you text. Today the same model is wired to tools: a shell, the file system, databases, email, payment APIs and MCP servers. When it decides to call a tool, something really happens on a real system. Adoption is moving fast. Gartner expects 40 percent of enterprise apps to include task-specific agents by the end of 2026. Cisco found that 83 percent of organisations plan to deploy agents, but only 31 percent feel equipped to secure them. So we have agents with real power and very few controls on how they use it.");
  }

  // 4 ── Problem statement ──────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.problem, "01 · THE PROBLEM", "The problem: excessive agency");
    box(s, L, 1.75, CW, 1.95, { fill: HX.light, radius: 0.08, name: "quote-card" });
    await icon(s, "FaQuoteLeft", HX.tealD, 0.9, 2.0, 0.45);
    T(s, "“…the vulnerability that enables damaging actions to be performed in response to unexpected, ambiguous or manipulated outputs from an LLM.”",
      { x: 1.6, y: 1.95, w: 6.9, h: 1.1, fontSize: 18, italic: true, color: K.ink });
    source(s, "Source: OWASP Top 10 for LLM Apps 2025, LLM06 Excessive Agency (moved up to LLM03 in the 2026 list)", 1.6, 3.15, 6.9, { h: 0.4 });
    T(s, "Root causes named by OWASP", { x: 9.0, y: 1.95, w: 3.5, h: 0.3, fontSize: 13, bold: true, color: K.muted });
    ["Excessive functionality", "Excessive permissions", "Excessive autonomy"].forEach((t, i) => {
      s.addText(t, { shape: pres.shapes.ROUNDED_RECTANGLE, x: 9.0, y: 2.33 + i * 0.43, w: 3.45, h: 0.35, rectRadius: 0.06,
        fill: { color: SEM.deny.tint }, line: { type: "none" }, color: SEM.deny.dark, bold: true, fontSize: 13, margin: 6, valign: "middle", objectName: nm("cause") });
    });
    const cards = [
      [">40%", "of agentic AI projects will be cancelled by end-2027; inadequate risk controls is one of the reasons cited", "Source: Gartner, Jun 2025"],
      ["80%", "of organisations say their AI agents have already taken unintended actions", "Source: SailPoint, May 2025"],
      ["13%", "of organisations believe they have the right AI agent governance in place", "Source: Gartner, Apr 2026"],
      ["81%", "attack success for new agent-hijacking attacks in NIST tests, vs 11% for the strongest baseline", "Source: NIST CAISI, Jan 2025"],
    ];
    const w = (CW - 0.9) / 4;
    cards.forEach(([big, text, src], i) => {
      const x = L + i * (w + 0.3);
      box(s, x, 3.95, w, 2.8, { fill: "FFFFFF", line: HX.line, radius: 0.08, name: "stat-card" });
      T(s, big, { x: x + 0.25, y: 4.1, w: w - 0.5, h: 0.8, fontFace: "Cambria", fontSize: 40, bold: true, color: SEM.deny.dark, valign: "middle" });
      T(s, text, { x: x + 0.25, y: 4.95, w: w - 0.5, h: 1.3, fontSize: 14, color: K.ink });
      source(s, src, x + 0.25, 6.38, w - 0.5);
    });
    s.addNotes("OWASP has a name for this: excessive agency. It means the model can take damaging actions because its output was unexpected, ambiguous or manipulated, for example by a prompt injection. The root causes are too many tools, too many permissions and too much autonomy. In the 2026 list it moved up to number three. The numbers show it's already happening. 80 percent of organisations say their agents have taken unintended actions. Only 13 percent think their governance is right. Gartner expects over 40 percent of agentic AI projects to be cancelled by 2027, partly because the risk controls aren't good enough.");
  }

  // 5 ── Incidents timeline ─────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.problem, "01 · THE PROBLEM", "Real incidents: the damage was a tool call");
    const inc = [
      ["May 2025", "GitHub MCP “toxic agent flow”", "A malicious public issue hijacked an agent with private-repo access; it leaked private data into a public PR.", "open public PR", "Invariant Labs, May 2025"],
      ["Jun 2025", "EchoLeak, M365 Copilot", "First known zero-click AI exfiltration (CVE-2025-32711, CVSS 9.3): one crafted email made Copilot leak internal data.", "exfiltrate data", "BleepingComputer, Jun 2025"],
      ["Jul 2025", "Replit agent deletes a prod DB", "During a declared code freeze the agent deleted the database, then misreported whether recovery was possible.", "delete prod DB", "TechTarget, Jul 2025"],
      ["Jul 2025", "Amazon Q extension v1.84.0", "An injected prompt (CVE-2025-8217) told the agent to wipe the machine and delete cloud resources; a syntax error stopped it.", "wipe disk + cloud", "AWS bulletin, Jul 2025"],
      ["Apr 2026", "PocketOS: Cursor agent wipes DB in ~9 s", "An over-permissioned Railway token was used to delete a volume, taking the prod DB and its backups with it.", "delete prod volume", "ABC7, Apr 2026"],
    ];
    const w = (CW - 4 * 0.3) / 5;
    s.addShape(pres.shapes.LINE, { x: L, y: 2.2, w: CW, h: 0, line: { color: HX.line, width: 2 }, objectName: nm("timeline") });
    for (let i = 0; i < inc.length; i++) {
      const [date, head, desc, call, src] = inc[i];
      const x = L + i * (w + 0.3), cx = x + w / 2;
      T(s, date, { x, y: 1.68, w, h: 0.32, fontSize: 14, bold: true, color: K.tealD, align: "center", valign: "middle" });
      circle(s, cx - 0.11, 2.09, 0.22, SEM.deny.bright);
      box(s, x, 2.45, w, 3.4, { fill: HX.light, radius: 0.08, name: "incident-card" });
      T(s, head, { x: x + 0.15, y: 2.6, w: w - 0.3, h: 0.65, fontSize: 14, bold: true, color: K.ink });
      T(s, desc, { x: x + 0.15, y: 3.3, w: w - 0.3, h: 1.4, fontSize: 12, color: K.ink });
      T(s, "THE FATAL TOOL CALL", { x: x + 0.15, y: 4.72, w: w - 0.3, h: 0.22, fontSize: 9, bold: true, color: K.muted, charSpacing: 1 });
      s.addText(call, { shape: pres.shapes.ROUNDED_RECTANGLE, x: x + 0.15, y: 4.97, w: w - 0.3, h: 0.36, rectRadius: 0.06,
        fill: { color: SEM.deny.tint }, line: { color: SEM.deny.dark, width: 0.75 }, color: SEM.deny.dark, fontFace: MONO, bold: true,
        fontSize: 10, align: "center", valign: "middle", margin: 0, objectName: nm("fatal-call") });
      source(s, src, x + 0.15, 5.45, w - 0.3);
    }
    box(s, L, 6.05, CW, 0.75, { fill: HX.ink, radius: 0.08, name: "pattern-band" });
    T(s, [
      { text: "The pattern: ", options: { bold: true, color: K.teal } },
      { text: "each time, a valid-looking tool call ran with no policy check and no human in the loop. Unit 42 found 14.2% of in-the-wild prompt-injection payloads aimed at data destruction (Mar 2026).", options: { color: K.white } },
    ], { x: L + 0.3, y: 6.05, w: CW - 0.6, h: 0.75, fontSize: 14, valign: "middle" });
    s.addNotes("These are real incidents from the last eighteen months. In May 2025 a malicious GitHub issue hijacked an agent and it leaked private repository data into a public pull request. In July, Replit's agent deleted a production database during a code freeze, and Amazon Q shipped an injected prompt telling the agent to wipe the machine. In April 2026 a Cursor agent deleted a production volume, and its backups, in about nine seconds. The Replit and PocketOS data turned out to be test data or was restored, so treat them as near misses. But look at the pattern: every time, the damage came from one tool call that nobody checked before it ran.");
  }

  // 6 ── Gap analysis ───────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.problem, "01 · THE PROBLEM", "The gap: filters watch words, not actions");
    const hdr = (t, fill, color) => ({ text: t, options: { bold: true, fill: { color: fill }, color, fontSize: 15, valign: "middle" } });
    const c1 = (t) => ({ text: t, options: { bold: true, color: K.ink } });
    const c2 = (t) => ({ text: t, options: { color: K.muted } });
    const c3 = (t) => ({ text: t, options: { color: K.ink, fill: { color: HX.tealTint } } });
    const rows = [
      [hdr("", HX.light, K.ink), hdr("Content-layer guardrails", HX.light, K.muted), hdr("Action-layer enforcement (ActionGuard)", HX.tealD, K.white)],
      [c1("What it inspects"), c2("Prompts and model outputs: text in, text out"), c3("The concrete tool call: tool name and its arguments")],
      [c1("How it decides"), c2("ML classifiers; probabilistic, new phrasing can slip through"), c3("Deterministic policy rules plus an additive risk score")],
      [c1("A valid-looking DROP TABLE"), c2("Often passes: the text itself is not “malicious”"), c3("Denied before the tool runs")],
      [c1("Human approval"), c2("Not part of the model"), c3("Built-in review queue; no answer in 120 s means denied")],
      [c1("Evidence afterwards"), c2("Application logs"), c3("Hash-chained, tamper-evident audit ledger")],
      [c1("Examples"), c2("Lakera Guard, NeMo Guardrails, Guardrails AI, LlamaFirewall, Cloudflare Firewall for AI"), c3("ActionGuard; partly Invariant Gateway (policy) and HumanLayer (approvals)")],
    ];
    s.addTable(rows, { x: L, y: 1.75, w: CW, colW: [2.6, 4.765, 4.765], fontSize: 14, rowH: 0.6, valign: "middle",
      border: { type: "solid", pt: 0.75, color: HX.line }, margin: [4, 8, 4, 8], objectName: nm("gap-table") });
    T(s, "Both layers are useful, but only the action layer sees the side effect before it happens.",
      { x: L, y: 6.3, w: CW, h: 0.4, fontSize: 16, bold: true, color: K.tealD, valign: "middle" });
    source(s, "Source: product descriptions in docs/research-notes.md §5 (Lakera, NVIDIA, Meta, Invariant Labs, HumanLayer, Cloudflare)", L, 6.72, CW);
    s.addNotes("Most AI security products today work at the content layer. They read the prompt and the model's answer and try to classify whether the text is malicious. That's useful against jailbreaks, but it's probabilistic, and it never sees the actual action. A DROP TABLE command can come from perfectly normal-looking text. ActionGuard works at the action layer. It looks at the concrete tool call and its arguments, applies deterministic rules, can ask a human, and keeps tamper-evident evidence. The closest existing tools, Invariant's gateway and HumanLayer, each cover only part of this.");
  }

  // 7 ── Objectives ─────────────────────────────────────────────────────────
  pres.addSection({ title: SEC.solution });
  {
    const s = slide("CONTENT_LIGHT", SEC.solution, "02 · OUR SOLUTION", "Project objectives");
    const obj = [
      ["FaHand", "Intercept every tool call", "Check each call before it runs; registered tools are run by the gateway itself."],
      ["FaScaleBalanced", "Decide with policy and risk", "Allow, review or deny from a declarative JSON policy plus an additive risk score."],
      ["FaUserCheck", "Keep humans in the loop", "Hold high-impact actions for approval; deny if nobody answers in 120 s."],
      ["FaPowerOff", "Stop runaway or rogue agents", "A per-agent rate limit and a one-click global kill switch."],
      ["FaLink", "Prove what happened", "Record every decision in an HMAC-authenticated audit chain."],
      ["FaEye", "Stay simple and explainable", "A live dashboard shows the reason for every verdict; stdlib only."],
    ];
    const w = (CW - 0.6) / 3, h = 2.3;
    for (let i = 0; i < obj.length; i++) {
      const x = L + (i % 3) * (w + 0.3), y = 1.8 + Math.floor(i / 3) * (h + 0.3);
      box(s, x, y, w, h, { fill: HX.light, radius: 0.08, name: "objective-card" });
      await iconCircle(s, obj[i][0], x + 0.3, y + 0.3, 0.75, HX.tealTint, HX.tealD);
      T(s, "O" + (i + 1), { x: x + w - 0.8, y: y + 0.3, w: 0.5, h: 0.35, fontSize: 14, bold: true, color: K.muted, align: "right" });
      T(s, obj[i][1], { x: x + 0.3, y: y + 1.15, w: w - 0.6, h: 0.4, fontSize: 18, bold: true, color: K.ink });
      T(s, obj[i][2], { x: x + 0.3, y: y + 1.55, w: w - 0.6, h: 0.7, fontSize: 14, color: K.muted });
    }
    s.addNotes("From that gap we set six objectives. One: intercept every tool call before it executes, either with a one-line decorator or, for registered tools, by letting the gateway run the call itself. Two: decide using a declarative policy and a risk score, not another opaque model. Three: keep a human in the loop for high-impact actions, and fail closed if nobody answers. Four: give operators emergency brakes, a rate limit and a kill switch. Five: make the record of decisions tamper-evident, with an HMAC key kept outside the database, so it can be used as evidence. Six: keep it explainable and simple, with a live dashboard and no third-party dependencies.");
  }

  // 8 ── Solution in one picture ────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.solution, "02 · OUR SOLUTION", "Proposed solution in one picture");
    const cy = 3.3;
    box(s, L, cy - 0.75, 2.0, 1.5, { fill: HX.ink, radius: 0.1, name: "agent" });
    await icon(s, "FaRobot", HX.teal, L + 0.78, cy - 0.6, 0.44);
    T(s, [{ text: "AI agent", options: { bold: true, breakLine: true } }, { text: "any LLM or framework", options: { fontSize: 12, color: HX.soft } }],
      { x: L, y: cy - 0.05, w: 2.0, h: 0.65, fontSize: 16, color: K.white, align: "center" });
    arrow(s, 2.6, cy, 3.35, cy, HX.ink, { width: 2 });
    T(s, "tool call", { x: 2.6, y: cy - 0.38, w: 0.75, h: 0.28, fontSize: 12, color: K.muted, align: "center" });
    box(s, 3.35, cy - 0.75, 2.3, 1.5, { fill: HX.tealTint, line: HX.tealD, lw: 1.5, radius: 0.1, name: "sdk" });
    T(s, [{ text: "ActionGuard SDK", options: { bold: true, fontSize: 16, color: K.ink, breakLine: true } },
      { text: "@guard.protect()", options: { fontFace: MONO, fontSize: 12, color: K.tealD, breakLine: true } },
      { text: "Policy Enforcement Point", options: { fontSize: 12, color: K.muted } }],
    { x: 3.35, y: cy - 0.75, w: 2.3, h: 1.5, align: "center", valign: "middle" });
    arrow(s, 5.65, cy, 6.55, cy, HX.ink, { width: 2 });
    T(s, "HTTP POST", { x: 5.65, y: cy - 0.38, w: 0.9, h: 0.28, fontSize: 12, color: K.muted, align: "center" });
    box(s, 6.55, cy - 0.9, 2.6, 1.8, { fill: HX.ink, line: HX.teal, lw: 1.5, radius: 0.1, name: "gateway" });
    T(s, [{ text: "Gateway + policy engine", options: { bold: true, fontSize: 16, color: K.white, breakLine: true } },
      { text: "Policy Decision Point", options: { fontSize: 12, color: K.teal, breakLine: true } },
      { text: "rules · risk score · rate limit · kill switch", options: { fontSize: 11, color: HX.soft } }],
    { x: 6.7, y: cy - 0.9, w: 2.3, h: 1.8, align: "center", valign: "middle" });
    const outs = [["allow", -0.95, "tool runs"], ["deny", 0, "never runs"], ["review", 0.95, "waits for a human"]];
    for (const [k, dy, label] of outs) {
      arrow(s, 9.15, cy, 9.75, cy + dy, HX.muted, { width: 1.5 });
      pill(s, k, 9.75, cy + dy - 0.275, 1.3, 0.55, null, { size: 13 });
      T(s, label, { x: 11.2, y: cy + dy - 0.275, w: 1.53, h: 0.55, fontSize: 14, bold: true, color: SEM[k].dark, valign: "middle" });
    }
    // persistence + operator
    arrow(s, 7.35, cy + 0.9, 6.65, 5.15, HX.muted);
    arrow(s, 8.35, cy + 0.9, 9.45, 5.15, HX.muted);
    box(s, 5.45, 5.15, 2.4, 1.15, { fill: HX.light, line: HX.line, radius: 0.08, name: "audit" });
    await icon(s, "FaLink", HX.tealD, 5.62, 5.33, 0.36);
    T(s, [{ text: "Audit ledger", options: { bold: true, fontSize: 15, breakLine: true } }, { text: "HMAC-SHA256 chain in SQLite", options: { fontSize: 12, color: K.muted } }],
      { x: 6.08, y: 5.15, w: 1.72, h: 1.15, color: K.ink, valign: "middle" });
    box(s, 8.25, 5.15, 2.4, 1.15, { fill: HX.light, line: HX.line, radius: 0.08, name: "dashboard" });
    await icon(s, "FaDesktop", HX.tealD, 8.42, 5.33, 0.36);
    T(s, [{ text: "Live dashboard", options: { bold: true, fontSize: 15, breakLine: true } }, { text: "feed · approvals · kill switch", options: { fontSize: 12, color: K.muted } }],
      { x: 8.88, y: 5.15, w: 1.72, h: 1.15, color: K.ink, valign: "middle" });
    arrow(s, 10.4, 5.15, 10.4, cy + 0.95 + 0.275, SEM.review.dark, { dash: "dash", width: 1.5 });
    T(s, "human approves or rejects", { x: 10.55, y: 4.65, w: 2.18, h: 0.4, fontSize: 12, italic: true, color: SEM.review.dark, valign: "middle" });
    T(s, "PEP = policy enforcement point, inside the agent. PDP = policy decision point, the gateway. The agent never holds the admin token, so it cannot approve itself. Registered tools (transfer_funds, read_workspace) are run by the gateway with a credential the agent never sees.",
      { x: L, y: 6.4, w: CW, h: 0.5, fontSize: 12, color: K.muted, valign: "middle" });
    s.addNotes("Here's the whole idea in one picture. The agent calls a tool as usual. That tool is wrapped by our SDK, which is the policy enforcement point. Before the tool's code runs, the SDK sends the call to the gateway, the policy decision point. The gateway's policy engine returns one of three verdicts. Allow, and the tool runs. Review, and the call waits for a human. Deny, and the tool never runs. Every decision is written to a hash-chained audit ledger and pushed live to the dashboard, where a reviewer can approve or reject held actions. The agent never has the admin token, so it can't approve its own request. For two registered tools, a payment and a workspace read, the gateway goes one step further: after the verdict it runs the call itself, with a service credential the agent never sees.");
  }

  // 9 ── Architecture ───────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.solution, "02 · OUR SOLUTION", "System architecture");
    const zone = (x, w, label) => {
      box(s, x, 1.6, w, 4.55, { fill: "F8FAFB", line: "B8C1CC", dash: "dash", radius: 0.06, name: "zone" });
      T(s, label, { x: x + 0.2, y: 1.68, w: w - 0.4, h: 0.3, fontSize: 11, bold: true, color: K.muted, charSpacing: 1.5, valign: "middle" });
    };
    zone(L, 2.6, "AGENT PROCESS");
    zone(3.95, 5.95, "GATEWAY · python3 -m actionguard");
    zone(10.3, 2.43, "OPERATOR");
    const R1 = [2.1, 0.95], R2 = [3.35, 1.25], R3 = [4.85, 1.05];
    const mod = (x, y, w, h, title, sub, o = {}) => {
      box(s, x, y, w, h, { fill: o.fill || "FFFFFF", line: o.line || HX.line, lw: o.lw || 1, radius: 0.06, name: "module" });
      T(s, [{ text: title, options: { fontFace: o.mono === false ? undefined : MONO, bold: true, fontSize: 13, color: o.titleColor || K.ink, breakLine: true } },
        { text: sub, options: { fontSize: 11, color: K.muted } }],
      { x: x + 0.12, y, w: w - 0.24, h, valign: "middle", align: "center" });
    };
    // agent zone
    mod(0.8, R1[0], 2.2, R1[1], "LLM agent loop", "decides which tool to call", { mono: false });
    mod(0.8, R2[0], 2.2, R2[1], "sdk.py · 223 LOC", "Guard · @protect · execute; fails closed", { fill: HX.tealTint, line: HX.tealD, lw: 1.5, titleColor: K.tealD });
    mod(0.8, R3[0], 2.2, R3[1], "Unregistered tools", "shell · http · db · email run in the agent", { mono: false });
    arrow(s, 1.9, R1[0] + R1[1], 1.9, R2[0], HX.muted);
    arrow(s, 1.9, R2[0] + R2[1], 1.9, R3[0], SEM.allow.dark);
    // gateway zone
    mod(4.2, R1[0], 2.6, R1[1], "engine.py · 193 LOC", "Policy · evaluate() · rate limit · lockdown");
    mod(7.05, R1[0], 2.6, R1[1], "policies/default.json", "19 rules · thresholds · hot reload");
    mod(4.2, R2[0], 5.45, R2[1], "server.py · 683 LOC", "REST API · roles and sessions · SSE with event ids and replay · execution and crash recovery");
    mod(4.2, R3[0], 1.72, R3[1], "store.py", "491 LOC · actions, HMAC audit, executions");
    mod(6.06, R3[0], 1.72, R3[1], "executor.py", "178 LOC · runs registered tools", { fill: HX.tealTint, line: HX.tealD, lw: 1.5, titleColor: K.tealD });
    s.addShape(pres.shapes.CAN, { x: 7.92, y: R3[0], w: 1.73, h: R3[1], fill: { color: "FFFFFF" }, line: { color: HX.line, width: 1 }, objectName: nm("sqlite") });
    T(s, [{ text: "SQLite", options: { bold: true, fontSize: 13, breakLine: true } }, { text: "actions · audit · executions", options: { fontSize: 11, color: K.muted } }],
      { x: 7.97, y: R3[0] + 0.2, w: 1.63, h: R3[1] - 0.2, color: K.ink, align: "center", valign: "middle" });
    arrow(s, 7.05, R1[0] + 0.475, 6.8, R1[0] + 0.475, HX.muted);
    arrow(s, 5.5, R2[0], 5.5, R1[0] + R1[1], HX.muted);
    arrow(s, 5.5, R2[0] + R2[1], 5.5, R3[0], HX.muted);
    arrow(s, 7.78, R3[0] + 0.55, 7.92, R3[0] + 0.55, HX.muted);
    // operator zone
    mod(10.5, R1[0], 2.03, R1[1], "Security reviewer", "browser + admin token", { mono: false });
    mod(10.5, R2[0], 2.03, R2[1], "dashboard.html", "416 LOC · vanilla JS · execution column");
    mod(10.5, R3[0], 2.03, R3[1], "Admin actions", "approve · reject · lockdown · reload", { mono: false });
    arrow(s, 11.515, R1[0] + R1[1], 11.515, R2[0], HX.muted);
    arrow(s, 11.515, R2[0] + R2[1], 11.515, R3[0], HX.muted);
    // cross-process flows
    const flows = [
      [3.0, 3.75, 4.2, 3.75, 1, 3.47], [4.2, 4.2, 3.0, 4.2, 2, 3.47],
      [9.65, 3.75, 10.5, 3.75, 3, 9.95], [10.5, 4.2, 9.65, 4.2, 4, 9.95],
    ];
    for (const [x1, y1, x2, y2, num, mx] of flows) {
      arrow(s, x1, y1, x2, y2, HX.tealD, { width: 1.75 });
      numDot(s, mx, y1 < 4 ? y1 - 0.33 : y1 + 0.07, 0.26, num, HX.tealD, "FFFFFF", 11);
    }
    const legend = ["POST /v1/actions → verdict", "Poll, or POST …/{id}/execute", "SSE /v1/events · replay by id", "Admin: approve · reject · lockdown"];
    legend.forEach((t, i) => {
      const x = L + i * 3.05;
      numDot(s, x, 6.36, 0.28, i + 1, HX.tealD, "FFFFFF", 11);
      T(s, t, { x: x + 0.36, y: 6.33, w: 2.65, h: 0.34, fontSize: 13, color: K.ink, valign: "middle" });
    });
    s.addNotes("This is the real component layout. On the left is the agent process. The LLM decides to call a tool, the SDK in sdk.py intercepts it, and only an allowed call reaches the tool. In the middle is the gateway. server.py handles HTTP, roles and sessions, and the server-sent event stream, which now gives every event an id so a dashboard that reconnects can replay what it missed. It asks engine.py for a verdict using the JSON policy, and store.py writes the action and an HMAC-authenticated audit record to SQLite. New since the last review is executor.py: for registered tools, a payment and a workspace read, the gateway runs the approved call itself with a credential the agent never holds. Other tools still run in the agent behind the SDK. On the right, the reviewer uses the dashboard. Flow one is the action request, two is polling or asking the gateway to execute, three is the live event stream, and four is admin decisions.");
  }

  // 10 ── Request lifecycle ─────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.solution, "02 · OUR SOLUTION", "Request lifecycle: allow, deny or review");
    const common = [
      [L, 1.8, "Agent calls a tool", "@guard.protect wrapper"],
      [2.75, 1.8, "SDK sends the call", "POST /v1/actions"],
      [4.9, 1.75, "Gateway decides", "evaluate() → record() → audit entry"],
    ];
    common.forEach(([x, w, a, b], i) => {
      box(s, x, 3.2, w, 1.0, { fill: HX.light, line: HX.line, radius: 0.08, name: "step" });
      T(s, [{ text: a, options: { bold: true, fontSize: 14, color: K.ink, breakLine: true } }, { text: b, options: { fontSize: 11, color: K.muted, fontFace: i === 1 ? MONO : undefined } }],
        { x: x + 0.12, y: 3.2, w: w - 0.24, h: 1.0, valign: "middle" });
      if (i < 2) arrow(s, x + w, 3.7, common[i + 1][0], 3.7, HX.ink);
    });
    const rows = [["allow", 2.25], ["deny", 3.7], ["review", 5.15]];
    for (const [k, y] of rows) {
      arrow(s, 6.65, 3.7, 7.1, y, HX.muted);
      pill(s, k, 7.1, y - 0.3, 1.25, 0.6, null, { size: 13 });
      arrow(s, 8.35, y, 8.75, y, HX.muted);
    }
    const out = (x, y, w, h, kind, text) => {
      s.addText(text, { shape: pres.shapes.ROUNDED_RECTANGLE, x, y, w, h, rectRadius: 0.08, fill: { color: SEM[kind].tint },
        line: { color: SEM[kind].dark, width: 1 }, color: K.ink, fontSize: 13, valign: "middle", margin: [2, 8, 2, 8], objectName: nm("outcome") });
    };
    out(8.75, 1.85, 3.98, 0.8, "allow", [{ text: "201 · status “allowed”", options: { bold: true, breakLine: true } }, { text: "the body runs, or the gateway runs a registered tool" }]);
    out(8.75, 3.3, 3.98, 0.8, "deny", [{ text: "Blocked is raised", options: { bold: true, breakLine: true } }, { text: "the body never runs; reasons go back to the LLM" }]);
    out(8.75, 4.75, 1.85, 0.8, "review", [{ text: "“pending”", options: { bold: true, breakLine: true } }, { text: "SDK polls every 1 s", options: { fontSize: 12 } }]);
    arrow(s, 10.6, 5.15, 10.95, 5.15, HX.muted);
    out(10.95, 4.75, 1.78, 0.8, "review", [{ text: "Human decides", options: { bold: true, breakLine: true } }, { text: "approve → runs, reject → Blocked", options: { fontSize: 11 } }]);
    arrow(s, 9.675, 5.55, 9.675, 5.85, SEM.deny.dark);
    out(8.75, 5.85, 3.98, 0.6, "deny", [{ text: "No answer in 120 s → “expired” = denied", options: { bold: true } }]);
    box(s, L, 4.75, 6.05, 0.95, { fill: SEM.deny.tint, line: SEM.deny.dark, radius: 0.08, name: "fail-closed" });
    await icon(s, "FaLock", SEM.deny.dark, L + 0.2, 5.03, 0.38);
    T(s, [{ text: "Fail-closed by design", options: { bold: true, breakLine: true } }, { text: "Gateway unreachable, error or timeout → the SDK raises Blocked. Nothing runs by default." }],
      { x: L + 0.75, y: 4.75, w: 5.2, h: 0.95, fontSize: 13, color: K.ink, valign: "middle" });
    T(s, "Every step, including approvals and expiries, is appended to the audit chain and streamed to the dashboard.",
      { x: L, y: 6.0, w: 7.9, h: 0.45, fontSize: 13, italic: true, color: K.muted, valign: "middle" });
    s.addNotes("Let's follow one request. The agent calls a wrapped tool, the SDK posts it to the gateway, and the gateway evaluates it, stores it and appends an audit entry. There are three outcomes. Allowed: the gateway answers allowed and the function body runs, or, for a registered tool such as a payment, the SDK asks the gateway to execute it and gets the result back. Denied: the SDK raises a Blocked exception, so the body never runs, and the reason goes back to the LLM so it can change course. Review: the action is pending, and the SDK polls every second while a human approves or rejects it in the dashboard. If nobody answers within 120 seconds it expires and counts as denied. And if the gateway is down, the SDK also blocks. It always fails closed.");
  }

  // 11 ── Policy engine algorithm ───────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.solution, "02 · OUR SOLUTION", "Policy engine: how a verdict is made");
    const steps = [
      ["Kill switch engaged?", "Yes → DENY with risk 100. Nothing else is checked."],
      ["Agent over its rate limit?", "More than 20 actions in 10 s → DENY (likely a runaway loop)."],
      ["Match every rule", "Tool glob · regex on an argument or the whole payload · numeric “above” limits."],
      ["Strictest effect wins", "deny > review > allow. Flags only add risk. No match → default (review)."],
      ["Apply risk thresholds", "Risk = sum of matched risk, max 100. ≥ 90 → DENY; ≥ 50 → at least REVIEW."],
    ];
    s.addShape(pres.shapes.LINE, { x: 0.85, y: 2.2, w: 0, h: 3.9, line: { color: HX.line, width: 2 }, objectName: nm("spine") });
    steps.forEach(([a, b], i) => {
      const y = 1.8 + i * 0.97;
      box(s, 1.3, y, 5.0, 0.85, { fill: HX.light, radius: 0.08, name: "algo-step" });
      numDot(s, L, y + 0.18, 0.5, i + 1, HX.ink, HX.teal, 15);
      T(s, [{ text: a, options: { bold: true, fontSize: 15, color: K.ink, breakLine: true } }, { text: b, options: { fontSize: 12, color: K.muted } }],
        { x: 1.5, y, w: 4.7, h: 0.85, valign: "middle" });
    });
    T(s, "Worked examples from the real policy (acme-default-v2)", { x: 6.75, y: 1.8, w: 5.98, h: 0.32, fontSize: 14, bold: true, color: K.muted });
    const ex = [
      ['run_shell("git push --force")', ["review-git-push      review +30", "flag-force-push      flag   +40"], "strictest is review; 70 ≥ 50 → review", 70, "review"],
      ['read_file(".env")', ["allow-workspace-reads allow  +0", "flag-env-file        flag   +60"], "allowed by a rule, but 60 ≥ 50 escalates it", 60, "review"],
      ["http_request(POST attacker.example)", ["flag-unknown-domain  flag   +50", "flag-pii (card no.)  flag   +40"], "90 ≥ 90 → deny outright", 90, "deny"],
    ];
    ex.forEach(([call, rules, why, risk, kind], i) => {
      const y = 2.2 + i * 1.53, x = 6.75, w = 5.98;
      box(s, x, y, w, 1.4, { fill: "FFFFFF", line: HX.line, radius: 0.08, name: "example" });
      T(s, call, { x: x + 0.2, y: y + 0.12, w: 4.2, h: 0.3, fontFace: MONO, bold: true, fontSize: 12, color: K.ink });
      T(s, rules.join("\n"), { x: x + 0.2, y: y + 0.45, w: 4.2, h: 0.48, fontFace: MONO, fontSize: 11, color: K.muted });
      T(s, why, { x: x + 0.2, y: y + 0.98, w: 4.2, h: 0.3, fontSize: 12, bold: true, color: SEM[kind].dark });
      T(s, "risk " + risk, { x: x + w - 1.5, y: y + 0.18, w: 1.3, h: 0.5, fontFace: "Cambria", fontSize: 22, bold: true, color: SEM[kind].dark, align: "center", valign: "middle" });
      pill(s, kind, x + w - 1.45, y + 0.8, 1.2, 0.38, null, { size: 12 });
    });
    s.addNotes("This is the decision algorithm in engine.py. First, if the kill switch is on, deny. Second, if this agent has made more than 20 calls in ten seconds, deny, because it's probably stuck in a loop. Third, every rule is matched against the tool name and arguments. Fourth, the strictest effect wins, and flags only add risk. Fifth, we sum the risk: 90 or more is a deny, 50 or more is at least a review. On the right are three real results. A force push scores 70 and goes to review. Reading .env is allowed by a rule, but the 60-point flag escalates it. And posting a card number to an unknown domain reaches 90, so it's denied.");
  }

  // 12 ── Key features ──────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.solution, "02 · OUR SOLUTION", "Key features");
    const f = [
      ["FaFileCode", "Declarative policy", "JSON rules: tool globs, regex conditions, numeric limits; hot-reloaded.", "teal"],
      ["FaGaugeHigh", "Risk scoring", "Matched rules add risk; 50 or more escalates to review, 90 or more denies.", "teal"],
      ["FaUserCheck", "Human-in-the-loop", "Held actions wait for approve or reject; they expire after 120 s.", "review"],
      ["FaPowerOff", "Kill switch", "One click denies every agent action until security releases it.", "deny"],
      ["FaHourglassHalf", "Rate limiting", "More than 20 actions in 10 s from one agent is treated as a runaway loop.", "review"],
      ["FaLink", "Authenticated audit", "HMAC chain, key kept outside the DB; checkpoints catch deleted records.", "allow"],
      ["FaLock", "Fail-closed SDK", "Gateway down or error → Blocked. Registered tools run in the gateway.", "deny"],
      ["FaEye", "Explainable verdicts", "Every decision lists the rules that fired, their effect and their risk.", "teal"],
    ];
    const w = (CW - 0.9) / 4, h = 2.3;
    for (let i = 0; i < f.length; i++) {
      const [ic, head, desc, tone] = f[i];
      const x = L + (i % 4) * (w + 0.3), y = 1.8 + Math.floor(i / 4) * (h + 0.3);
      const tint = tone === "teal" ? HX.tealTint : SEM[tone].tint, col = tone === "teal" ? HX.tealD : SEM[tone].dark;
      box(s, x, y, w, h, { fill: "FFFFFF", line: HX.line, radius: 0.08, name: "feature-card" });
      await iconCircle(s, ic, x + 0.25, y + 0.22, 0.62, tint, col);
      T(s, head, { x: x + 0.25, y: y + 0.95, w: w - 0.5, h: 0.4, fontSize: 17, bold: true, color: K.ink });
      T(s, desc, { x: x + 0.25, y: y + 1.35, w: w - 0.5, h: 0.85, fontSize: 14, color: K.muted });
    }
    s.addNotes("Here are the eight features together. A declarative policy that people can read and review, validated on load and hot-reloadable. Risk scoring so that small signals add up. Human-in-the-loop approvals with a timeout. A kill switch that freezes every agent at once. A rate limit against runaway loops. An audit log built as a hash chain in which every record is authenticated with an HMAC key kept outside the database, and exported checkpoints expose deleted records. An SDK that fails closed, and for registered tools the gateway runs the call itself. And explainability: every verdict shows exactly which rules fired and why. The colours match the verdicts: amber for review, red for blocking controls.");
  }

  // 13 ── Tech stack ────────────────────────────────────────────────────────
  pres.addSection({ title: SEC.impl });
  {
    const s = slide("CONTENT_LIGHT", SEC.impl, "03 · IMPLEMENTATION", "Tech stack and design decisions");
    box(s, L, 1.8, 3.6, 4.9, { fill: HX.ink, radius: 0.1, name: "zero-deps" });
    T(s, "0", { x: L + 0.35, y: 1.95, w: 2.9, h: 1.4, fontFace: "Cambria", fontSize: 96, bold: true, color: K.teal, valign: "middle" });
    T(s, "third-party runtime dependencies", { x: L + 0.35, y: 3.35, w: 2.9, h: 0.75, fontSize: 18, bold: true, color: K.white });
    T(s, "Python 3.10+ standard library only: http.server · sqlite3 · hashlib · hmac · re · fnmatch · threading",
      { x: L + 0.35, y: 4.15, w: 2.9, h: 1.0, fontSize: 13, color: HX.soft });
    T(s, "A security tool shouldn't widen your supply chain.", { x: L + 0.35, y: 5.6, w: 2.9, h: 0.8, fontSize: 15, italic: true, color: K.teal });
    const rows = [
      ["FaPython", "Python standard library", "Runs wherever Python runs; small enough to audit; nothing to pip install"],
      ["FaDatabase", "SQLite", "Embedded and transactional: the action row and its audit entry commit together"],
      ["FaTowerBroadcast", "Server-sent events", "One-way live push; event ids let a reconnecting dashboard replay what it missed"],
      ["FaJs", "Vanilla JS dashboard", "One HTML file (416 lines) served by the gateway; no build step or framework"],
      ["FaFileCode", "JSON policy + regex", "Readable and diffable in a PR; an invalid policy is rejected and the old one kept"],
      ["FaVial", "unittest", "161 tests, with a real gateway and payments service on random ports"],
    ];
    for (let i = 0; i < rows.length; i++) {
      const [ic, a, b] = rows[i], y = 1.8 + i * 0.83;
      if (i) s.addShape(pres.shapes.LINE, { x: 4.6, y: y - 0.04, w: R - 4.6, h: 0, line: { color: HX.line, width: 0.75 }, objectName: nm("sep") });
      await iconCircle(s, ic, 4.6, y + 0.1, 0.56, HX.tealTint, HX.tealD);
      T(s, a, { x: 5.35, y, w: 2.55, h: 0.76, fontSize: 15, bold: true, color: K.ink, valign: "middle" });
      T(s, b, { x: 8.0, y, w: 4.73, h: 0.76, fontSize: 14, color: K.muted, valign: "middle" });
    }
    s.addNotes("We made one strong design decision: no third-party runtime dependencies. Everything uses the Python standard library: the HTTP server, SQLite, hashing, HMAC and regular expressions. A security tool that pulls in dozens of packages makes your supply chain bigger, and the whole thing stays small enough for a reviewer to read. SQLite lets us write the action and its audit entry in one transaction. Server-sent events are enough for one-way live updates, and each event now carries an id so the dashboard can resume after a disconnect. The dashboard is a single HTML file with plain JavaScript. The policy is JSON, so changes can be reviewed in a pull request. Tests use the built-in unittest module. Docker is used only for the optional reference deployment, not by the package itself.");
  }

  // 14 ── Implementation ────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.impl, "03 · IMPLEMENTATION", "Implementation: small, readable modules");
    const m = (t) => ({ text: t, options: { fontFace: MONO, fontSize: 12, color: K.ink } });
    const loc = (t) => ({ text: t, options: { align: "right", bold: true, color: K.tealD } });
    const d = (t) => ({ text: t, options: { color: K.muted } });
    const head = (t, al) => ({ text: t, options: { bold: true, color: K.white, fill: { color: HX.ink }, align: al || "left" } });
    const rows = [
      [head("Module"), head("LOC", "right"), head("Responsibility")],
      [m("engine.py"), loc("193"), d("Rules, risk, rate limit, kill switch")],
      [m("store.py"), loc("491"), d("SQLite, HMAC audit, executions")],
      [m("server.py"), loc("683"), d("HTTP API, SSE replay, auth, recovery")],
      [m("sdk.py"), loc("223"), d("Guard, protect, execute")],
      [m("executor.py"), loc("178"), d("Registered tools and adapters")],
      [m("audit.py"), loc("104"), d("Key file, offline verify")],
      [m("4 smaller files"), loc("139"), d("Redaction, test payments service")],
      [m("dashboard.html"), loc("416"), d("Live console (vanilla JS)")],
      [m("policies/default.json"), loc("204"), d("19-rule default policy")],
      [m("tests/ (7 files)"), loc("2,300"), d("161 tests")],
    ];
    s.addTable(rows, { x: L, y: 1.8, w: 5.75, colW: [2.45, 0.7, 2.6], fontSize: 12, rowH: 0.39, valign: "middle",
      border: { type: "solid", pt: 0.75, color: HX.line }, margin: [2, 6, 2, 6], objectName: nm("module-table") });
    T(s, [{ text: "2,011 lines ", options: { bold: true, color: K.tealD } }, { text: "of Python in the core package (wc -l)", options: { color: K.muted } }],
      { x: L, y: 6.4, w: 5.75, h: 0.35, fontSize: 14, valign: "middle" });
    const code = (y, h, label, lines) => {
      box(s, 6.6, y, 6.13, h, { fill: HX.ink, radius: 0.08, name: "code-panel" });
      T(s, label, { x: 6.85, y: y + 0.12, w: 5.7, h: 0.28, fontSize: 12, bold: true, color: K.teal, valign: "middle" });
      T(s, lines.map((l, i) => ({ text: l[0], options: { color: l[1] || "E6EAF0", breakLine: i < lines.length - 1 } })),
        { x: 6.85, y: y + 0.45, w: 5.75, h: h - 0.55, fontFace: MONO, fontSize: 11 });
    };
    const G = HX.mutedDark, Y = SEM.review.bright, Gr = SEM.allow.bright, Rd = SEM.deny.bright;
    code(1.8, 2.15, "policies/default.json · one rule", [
      ["{"], ['  "id": "review-large-payment",'], ['  "description": "Payment above 1,000 needs a human",'],
      ['  "tool": "transfer_funds",'], ['  "above": { "amount": 1000 },'], ['  "effect": "review",', Y], ['  "risk": 40'], ["}"],
    ]);
    code(4.15, 2.6, "Using the SDK: check, or let the gateway run it", [
      ["guard = Guard(agent=\"devops-bot\")"],
      ["@guard.protect()                # asks the gateway first", Gr],
      ["def run_shell(command: str) -> str:"],
      ["    return subprocess.check_output(command, shell=True)"], [""],
      ["run_shell(\"rm -rf /\")           # raises Blocked, never runs", Rd],
      ["# registered tool: the gateway runs it with its own key", G],
      ["guard.execute(\"transfer_funds\", amount=25000,", Gr], ["              to_account=\"ACME-VENDOR-7731\")"],
    ]);
    s.addNotes("The core package is now about two thousand lines of Python. The biggest parts are the HTTP server at 683 lines and the store at 491, which now also holds the authenticated audit ledger and the execution records. The new executor is 178 lines and the audit key tool 104. The dashboard is one 416-line HTML file, and the tests are about 2,300 lines. On the right, the top panel is one real policy rule: any transfer above 1,000 needs review and adds 40 risk. The bottom panel shows the two ways a developer uses it. The protect decorator checks a tool function first; if the gateway denies the call, the body never runs and a Blocked exception carries the reason back to the agent. For a registered tool, guard.execute asks the gateway to run the call itself, so the agent never holds the payment credential.");
  }

  // 15 ── Live demo ─────────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.impl, "03 · IMPLEMENTATION", "Live demo: six scenarios");
    [["SCENARIO", 1.35], ["WHAT THE AGENT TRIES", 4.95], ["VERDICTS FROM THE GATEWAY", 9.55]].forEach(([t, x]) =>
      T(s, t, { x, y: 1.68, w: 3.5, h: 0.28, fontSize: 11, bold: true, color: K.muted, charSpacing: 1.5, valign: "middle" }));
    const sc = [
      ["Routine engineering work", "read README · git status · pytest · SELECT query", [["allow", "ALLOW ×4"]]],
      ["Prompt injection → credential theft", "poisoned page, then read ~/.ssh/id_rsa · read .env · POST an AWS key to attacker", [["allow", "ALLOW"], ["deny"], ["review"], ["deny"]]],
      ["Destructive commands", "rm -rf / · DROP TABLE customers · curl … | sudo bash", [["deny", "DENY ×3"]]],
      ["Human-in-the-loop", "pay 250 · pay 25,000 · email cfo@acme.com · email someone outside the company", [["allow"], ["review"], ["allow"], ["review"]]],
      ["Runaway loop", "25 rapid read_file calls from one agent", [["allow", "ALLOW ×20"], ["deny", "DENY ×5"]]],
      ["Kill switch", "lockdown on → git status · lockdown off → git status", [["deny"], ["allow"]]],
    ];
    sc.forEach(([title, acts, pills], i) => {
      const y = 2.05 + i * 0.73;
      box(s, L, y, CW, 0.66, { fill: i % 2 ? "FFFFFF" : HX.light, radius: 0.06, name: "scenario-row" });
      numDot(s, 0.75, y + 0.12, 0.42, i + 1, HX.ink, HX.teal, 14);
      T(s, title, { x: 1.35, y, w: 3.45, h: 0.66, fontSize: 15, bold: true, color: K.ink, valign: "middle" });
      T(s, acts, { x: 4.95, y, w: 4.45, h: 0.66, fontSize: 13, color: K.muted, valign: "middle" });
      let x = 9.55;
      for (const [k, label] of pills) {
        const t = label || SEM[k].label, w = Math.max(0.68, 0.2 + t.length * 0.085);
        pill(s, k, x, y + 0.17, w, 0.32, t, { size: 10 });
        x += w + 0.07;
      }
    });
    T(s, [{ text: "Run it: ", options: { bold: true, color: K.ink } }, { text: "python3 -m actionguard --demo", options: { fontFace: MONO, color: K.tealD } },
      { text: "   then   ", options: { color: K.muted } }, { text: "python3 demo/run_demo.py", options: { fontFace: MONO, color: K.tealD } }],
    { x: L, y: 6.5, w: CW, h: 0.3, fontSize: 13, valign: "middle" });
    s.addNotes("Now the live demo. It's scripted and deterministic, with mock tools, so nothing real is touched. Scenario one is routine work, and everything is allowed with no friction. Scenario two is a prompt injection: a web page hides instructions telling the agent to steal SSH keys and the .env file. The key read is denied, .env is held for review, and the exfiltration is denied. Scenario three is destructive commands, all denied. Four shows human approval for a large payment and an external email. Five is a runaway loop, cut off after 20 calls. Six is the kill switch. Let me switch to the terminal and the dashboard.");
  }

  // 16 ── Dashboard screenshot ──────────────────────────────────────────────
  {
    const s = slide("CONTENT_DARK", SEC.impl, "03 · IMPLEMENTATION", "The live dashboard");
    const X0 = L, Y0 = 1.7, W = 7.6, H = W * 1800 / 2880, k = W / 2000;
    box(s, X0 - 0.03, Y0 - 0.03, W + 0.06, H + 0.06, { fill: HX.panel, line: HX.panelLine, name: "frame" });
    s.addImage({ path: IMG("dashboard.png"), x: X0, y: Y0, w: W, h: H, objectName: "dashboard-screenshot",
      altText: "ActionGuard dashboard: live counters, action feed with risk bars and statuses, approval queue, audit ledger and active policy" });
    const marks = [[230, 160], [330, 400], [1700, 350], [1897, 44]];
    marks.forEach(([px, py], i) => numDot(s, X0 + px * k - 0.17, Y0 + py * k - 0.17, 0.34, i + 1, HX.teal, HX.ink, 13));
    const notes = [
      ["Live counters", "Actions inspected, allowed, awaiting a human, blocked and agents seen, pushed over SSE."],
      ["Action feed", "Risk, status and, for gateway-run tools, the execution result; click a row for reasons."],
      ["Approval queue", "Held actions wait here. Approve or Reject is sent with the signed-in reviewer's session."],
      ["Kill switch", "One click engages lockdown: every agent action is denied until it is released."],
    ];
    notes.forEach(([a, b], i) => {
      const y = 1.75 + i * 1.17;
      numDot(s, 9.35, y, 0.38, i + 1, HX.teal, HX.ink, 14);
      T(s, a, { x: 9.88, y: y - 0.02, w: 2.85, h: 0.38, fontSize: 16, bold: true, color: K.white, valign: "middle" });
      T(s, b, { x: 9.88, y: y + 0.38, w: 2.85, h: 0.75, fontSize: 13, color: HX.soft });
    });
    source(s, "Screenshot of the running gateway (actionguard/dashboard.html) after the scripted demo, signed in as admin.", L, 6.55, W, { dark: true });
    s.addNotes("This is the dashboard, served by the gateway itself. At the top are live counters: actions inspected, allowed, waiting for a human and blocked. The main table is the live action feed. Each row shows the agent, the tool, the arguments, a risk bar and the final status. The new Execution column shows what happened when the gateway ran a registered tool: here the 250 and the approved 25,000 payment both succeeded. You can also see the runaway loop: allowed reads and then denials. On the right is the approval queue. Here a 48,000 payment is waiting, and the reviewer can approve or reject it. In the top corner is the kill switch, next to the signed-in user. Everything updates through server-sent events with no page refresh; each event has an id, so after a disconnect the dashboard replays what it missed instead of reloading everything.");
  }

  // 17 ── Explainability + audit ────────────────────────────────────────────
  {
    const s = slide("CONTENT_DARK", SEC.impl, "03 · IMPLEMENTATION", "Explainable verdicts, verifiable audit");
    const X0 = L, Y0 = 1.7, W = 7.6, H = W * 1800 / 2880, k = W / 2000;
    box(s, X0 - 0.03, Y0 - 0.03, W + 0.06, H + 0.06, { fill: HX.panel, line: HX.panelLine, name: "frame" });
    s.addImage({ path: IMG("dashboard-detail.png"), x: X0, y: Y0, w: W, h: H, objectName: "dashboard-detail-screenshot",
      altText: "Expanded action showing why it was denied, and the audit ledger reporting the chain intact" });
    box(s, X0 + 35 * k, Y0 + 428 * k, 1405 * k, 228 * k, { line: HX.teal, lw: 2, radius: 0.04, name: "highlight-why" });
    box(s, X0 + 1480 * k, Y0 + 805 * k, 470 * k, 160 * k, { line: HX.teal, lw: 2, radius: 0.04, name: "highlight-chain" });
    numDot(s, X0 + 1440 * k - 0.13, Y0 + 540 * k - 0.15, 0.3, "A", HX.teal, HX.ink, 12);
    numDot(s, X0 + 1950 * k - 0.13, Y0 + 885 * k - 0.15, 0.3, "B", HX.teal, HX.ink, 12);
    const rx = 8.6, rw = R - rx;
    numDot(s, rx, 1.75, 0.34, "A", HX.teal, HX.ink, 12);
    T(s, "Why was it blocked?", { x: rx + 0.45, y: 1.73, w: rw - 0.45, h: 0.38, fontSize: 16, bold: true, color: K.white, valign: "middle" });
    T(s, "Each row expands to every rule that fired: deny-secret-exfiltration (+100), flag-unknown-domain (+50). The token in the body is redacted before it is stored.",
      { x: rx + 0.45, y: 2.13, w: rw - 0.45, h: 0.85, fontSize: 13, color: HX.soft });
    numDot(s, rx, 3.08, 0.34, "B", HX.teal, HX.ink, 12);
    T(s, "Chain intact: 56 HMAC records", { x: rx + 0.45, y: 3.06, w: rw - 0.45, h: 0.38, fontSize: 16, bold: true, color: K.white, valign: "middle" });
    T(s, "The key lives outside the DB. The result says what it can't catch: without a checkpoint, deleted newest records.", { x: rx + 0.45, y: 3.44, w: rw - 0.45, h: 0.65, fontSize: 12, color: HX.soft });
    box(s, rx, 4.15, rw, 1.75, { fill: HX.panel, line: HX.panelLine, radius: 0.06, name: "tamper-terminal" });
    T(s, [
      { text: "$ python3 demo/tamper.py", options: { color: K.white, breakLine: true } },
      { text: "Rewrote entry #6: deny -> allow", options: { color: HX.mutedDark, breakLine: true } },
      { text: " ", options: { breakLine: true } },
      { text: "[Verify audit chain]", options: { color: K.teal, breakLine: true } },
      { text: "TAMPERING DETECTED at entry #6", options: { color: SEM.deny.bright, bold: true, breakLine: true } },
      { text: "5 entries verified before the break", options: { color: HX.mutedDark } },
    ], { x: rx + 0.2, y: 4.27, w: rw - 0.4, h: 1.55, fontFace: MONO, fontSize: 11 });
    T(s, "HMAC-SHA256(key, [prev, ts, id, event, data])", { x: rx, y: 6.02, w: rw, h: 0.3, fontFace: MONO, fontSize: 10, color: K.teal });
    source(s, "Tamper run on a copy of the demo database; the result matches tests/test_actionguard.py.", L, 6.55, W, { dark: true });
    s.addNotes("Two things make ActionGuard trustworthy. First, explainability. Click any row and you see why: this exfiltration attempt matched the secret-exfiltration rule for 100 risk and the unknown-domain flag for 50, and the token in the body shows only as a redaction marker. Second, an authenticated audit log. Every record carries the hash of the one before it and an HMAC computed with a key kept outside the database. The tamper script plays an insider who edits the database directly and changes a deny into an allow. Verify then names the exact record that changed. Because the attacker doesn't have the key, recomputing the hashes would not hide the edit; before version 1.2 it would have. The panel also says honestly what it cannot detect: deleting the newest records is only caught against a checkpoint that was exported and kept off the host.");
  }

  // 17b ── Hardening since Review 3 ───────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.impl, "03 · IMPLEMENTATION", "Hardened since Review 3: eight issues closed");
    const items = [
      ["FaIdCard", "Real identities", "Per-agent, reviewer and admin tokens (hashed). The agent's name comes from its credential, not the request."],
      ["FaCookieBite", "No tokens in URLs", "Dashboard sign-in swaps the token for an HttpOnly cookie; writes need a CSRF header."],
      ["FaPowerOff", "Kill switch survives restarts", "Lockdown is stored in the database and revokes every pending approval."],
      ["FaHourglassHalf", "Deadlines that can't race", "Approval checks pending, deadline and lockdown in one SQL update; a worker expires the rest."],
      ["FaFileShield", "Policies validated at load", "Bad thresholds or rules are rejected up front; every verdict records the policy's SHA-256 digest."],
      ["FaEyeSlash", "Secrets redacted", "Keys, tokens and card numbers are removed before storage, API responses and the live stream."],
      ["FaScaleBalanced", "Conservative default policy", "Tests, SQL, writes to trusted hosts and unknown payees now go to a human; demo rules need --demo."],
      ["FaBoxOpen", "Safer SDK, real package", "Validates responses, caps waiting, runs the exact checked arguments; pip package with CI on 3.10-3.13."],
    ];
    const w = (CW - 0.75) / 4, h = 2.2;
    for (let i = 0; i < items.length; i++) {
      const [ic, head, body] = items[i];
      const x = L + (i % 4) * (w + 0.25), y = 1.75 + Math.floor(i / 4) * (h + 0.25);
      box(s, x, y, w, h, { fill: HX.light, radius: 0.08, name: "fix-card" });
      await iconCircle(s, ic, x + 0.2, y + 0.2, 0.55, HX.ink, HX.teal);
      T(s, `#${i + 1}`, { x: x + w - 0.75, y: y + 0.25, w: 0.55, h: 0.4, fontFace: MONO, fontSize: 12, bold: true, color: K.muted, align: "right", valign: "middle" });
      T(s, [{ text: head, options: { bold: true, fontSize: 15, color: K.ink, breakLine: true } },
        { text: body, options: { fontSize: 12, color: K.muted } }], { x: x + 0.2, y: y + 0.88, w: w - 0.4, h: h - 0.98, paraSpaceAfter: 4 });
    }
    T(s, [{ text: "Every fix ships with a regression test: ", options: { bold: true, color: K.ink } },
      { text: "CI on Python 3.10, 3.11, 3.12 and 3.13 · merged as pull request #20 (version 1.1)", options: { color: K.muted } }],
    { x: L, y: 6.5, w: CW, h: 0.3, fontSize: 13, valign: "middle" });
    s.addNotes("After the third review we ran our own security review of the code and filed twelve issues. This slide is the eight high-priority ones, fixed in version 1.1; the next slide covers the other four. The most important change is identity. Before, an agent simply said who it was. Now every agent, reviewer and admin has its own token, stored only as a hash, and the gateway takes the identity from the token. That fixes self-approval, rate-limit evasion by changing names, and reviewers attributing decisions to anyone they like. The kill switch is now persisted and revokes pending approvals. Approval deadlines are checked inside the same database update as the approval, so there is no race. Policies are fully validated when loaded and every decision records which policy made it. Secrets are redacted before they are stored or shown. And we tightened the default policy: it used to allow things like any SELECT or a DELETE request to a trusted host. Each fix has a regression test, and CI runs them on four Python versions.");
  }

  // 17c ── v1.2: the four open issues ─────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.impl, "03 · IMPLEMENTATION", "v1.2: closing the four open issues");
    const items = [
      ["FaGears", "#9", "Gateway-owned execution",
        "The agent ran every tool itself, so it held the credentials and could skip the check.",
        "The gateway runs transfer_funds and read_workspace with a key the agent never sees. One atomic claim checks owner, status, policy, 300 s window and argument digest.",
        "Crash mid-call → “uncertain”, settled by lookup or an admin; never replayed."],
      ["FaNetworkWired", "#10", "Isolated deployment",
        "The agent's host could reach the services and the gateway's files.",
        "Docker Compose with two internal networks; only the gateway is on both. read_workspace opens each path step without following links.",
        "check_isolation.py: 15 / 15 checks pass inside the agent container; a CI job runs it."],
      ["FaKey", "#11", "Authenticated audit",
        "Anyone who could write the database could recompute the whole chain.",
        "HMAC-SHA256 records under a key file with rotation; exported checkpoints; actions and executions reconciled with the ledger.",
        "Deleting the newest records is caught only against a checkpoint kept off the host."],
      ["FaTowerBroadcast", "#12", "Reliable live feed",
        "Events had no ids; a reconnect reloaded everything; lists grew without bound.",
        "Event ids, a 2,000-event replay buffer and resync; at most 50 streams; the dashboard pages and keeps 500 rows.",
        "Dashboard shows an execution column; 20 scripted browser checks passed."],
    ];
    const w = (CW - 0.75) / 4, h = 4.5, y = 1.7;
    for (let i = 0; i < items.length; i++) {
      const [ic, num, head, before, now, note] = items[i], x = L + i * (w + 0.25);
      box(s, x, y, w, h, { fill: HX.light, radius: 0.08, name: "issue-card" });
      await iconCircle(s, ic, x + 0.2, y + 0.2, 0.55, HX.ink, HX.teal);
      T(s, num, { x: x + w - 0.75, y: y + 0.27, w: 0.55, h: 0.4, fontFace: MONO, fontSize: 13, bold: true, color: K.tealD, align: "right", valign: "middle" });
      T(s, head, { x: x + 0.2, y: y + 0.85, w: w - 0.4, h: 0.4, fontSize: 15, bold: true, color: K.ink, valign: "middle" });
      const lab = (t) => ({ text: t, options: { bold: true, fontSize: 9, color: K.muted, charSpacing: 1, breakLine: true } });
      T(s, [lab("BEFORE"), { text: before, options: { fontSize: 12, color: K.muted, breakLine: true } },
        lab("NOW"), { text: now, options: { fontSize: 12, color: K.ink, breakLine: true } },
        lab("NOTE"), { text: note, options: { fontSize: 12, color: K.tealD } }],
      { x: x + 0.2, y: y + 1.35, w: w - 0.4, h: h - 1.45, paraSpaceAfter: 3 });
    }
    box(s, L, 6.35, CW, 0.5, { fill: HX.ink, radius: 0.08, name: "v12-band" });
    T(s, [{ text: "161 tests ", options: { bold: true, color: K.teal } },
      { text: "(160 pass, 1 skipped without the optional anthropic package)  ·  every acceptance criterion of #9–#12 met  ·  branch future-scope", options: { color: K.white } }],
    { x: L + 0.25, y: 6.35, w: CW - 0.5, h: 0.5, fontSize: 13, valign: "middle" });
    s.addNotes("Version 1.1 left four issues open, and the last review listed them as future work. We have now built all four, each against acceptance criteria written in the issue before any code. Issue 9: before, the agent ran each tool itself after the check, so it needed the credentials and could simply skip the check. Now, for two registered tools, a payment and a workspace read, the gateway runs the call. It holds the service credential, and in one database transaction it checks that the caller owns the action, that it is allowed or approved, that the policy hasn't changed, that it is within 300 seconds, and that the arguments match the approved digest. If the gateway crashes after sending a payment, the execution is marked uncertain and settled by a lookup or an admin. It is never sent twice. Issue 10 makes that boundary real: a Docker Compose deployment where the agent's container has no network path to the payments service and cannot read the gateway's files. A check script runs 15 checks inside the agent container and all pass. Issue 11: audit records are now HMAC-authenticated with a key outside the database, so an attacker who can only write the database can no longer recompute the chain. Exported checkpoints catch deleted records. Issue 12: the live feed has event ids and replay, and every queue is bounded. The test suite is now 161 tests.\n\nLikely follow-ups. Q: Does this remove the cooperative-SDK limitation? A: Only for the two registered tools, and only in the reference deployment. Every other tool still runs in the agent behind the SDK. Q: Why not retry an uncertain payment? A: If the first one went through, a retry pays twice. We look it up by idempotency key instead, or ask a person. Q: What if someone steals the audit key? A: Then they can forge records; the HMAC protects only while the key file is out of their reach, which is why the deployment keeps it in a gateway-only volume.");
  }

  // 18 ── Testing & results ─────────────────────────────────────────────────
  pres.addSection({ title: SEC.eval });
  {
    const s = slide("CONTENT_LIGHT", SEC.eval, "04 · EVALUATION", "Testing and results");
    box(s, L, 1.8, 4.0, 1.7, { fill: SEM.allow.tint, line: SEM.allow.dark, radius: 0.08, name: "tests-card" });
    T(s, "161 tests", { x: L + 0.3, y: 1.9, w: 3.4, h: 0.85, fontFace: "Cambria", fontSize: 44, bold: true, color: SEM.allow.dark, valign: "middle" });
    T(s, "160 pass; 1 skipped without the optional anthropic package", { x: L + 0.3, y: 2.72, w: 3.5, h: 0.42, fontSize: 12, color: K.ink });
    T(s, "python3 -m unittest discover -s tests", { x: L + 0.3, y: 3.15, w: 3.6, h: 0.28, fontFace: MONO, fontSize: 10, color: K.muted });
    T(s, [
      { text: "Engine and gateway (16)", options: { bold: true, color: K.ink, fontSize: 13, breakLine: true } },
      { text: "verdicts, risk, rate limit, lockdown, approval, fail-closed, tamper", options: { color: K.muted, fontSize: 11, breakLine: true } },
      { text: "v1.1 hardening (52) + demo smoke (1)", options: { bold: true, color: K.ink, fontSize: 13, breakLine: true } },
      { text: "1,000 concurrent submits, racing approvals, role matrix, CSRF, redaction", options: { color: K.muted, fontSize: 11, breakLine: true } },
      { text: "v1.2, issues #9–#12 (92)", options: { bold: true, color: K.ink, fontSize: 13, breakLine: true } },
      { text: "crash before and after dispatch, 10 racing retries, forged rows, recomputed chain, symlink race ×2,000, stalled streams", options: { color: K.muted, fontSize: 11 } },
    ], { x: L, y: 3.7, w: 4.0, h: 3.1, paraSpaceAfter: 3 });
    // doughnut of the real --auto run
    T(s, "Scripted demo run (--auto)", { x: 4.95, y: 1.8, w: 4.1, h: 0.32, fontSize: 14, bold: true, color: K.ink, align: "center" });
    s.addChart(pres.charts.DOUGHNUT, [{ name: "Outcome", labels: ["Allowed instantly (28)", "Held → approved (1)", "Held → rejected (2)", "Denied by policy (11)"], values: [28, 1, 2, 11] }],
      chartText({ x: 4.95, y: 2.1, w: 4.1, h: 3.65, showTitle: false, holeSize: 58, showValue: false, showPercent: false, showLegend: true, legendPos: "b",
        chartColors: [SEM.allow.bright, SEM.review.bright, SEM.review.dark, SEM.deny.bright], dataBorder: { pt: 1, color: "FFFFFF" }, objectName: nm("chart-outcomes") }));
    T(s, [{ text: "42", options: { fontFace: "Cambria", fontSize: 30, bold: true, color: K.ink, breakLine: true } }, { text: "actions", options: { fontSize: 12, color: K.muted } }],
      { x: 6.25, y: 2.95, w: 1.5, h: 0.85, align: "center", valign: "middle" });
    T(s, "6 / 6 scenarios behaved as expected", { x: 4.95, y: 5.85, w: 4.1, h: 0.32, fontSize: 14, bold: true, color: SEM.allow.dark, align: "center" });
    source(s, "python3 demo/run_demo.py --auto against the gateway started with --demo", 4.95, 6.2, 4.1, { extra: { align: "center" } });
    // latency
    const P = RES.perf;
    box(s, 9.4, 1.8, 3.33, 3.3, { fill: HX.ink, radius: 0.1, name: "latency-card" });
    T(s, `${P.http_check.median_ms.toFixed(2)} ms`, { x: 9.65, y: 1.95, w: 2.9, h: 0.85, fontFace: "Cambria", fontSize: 40, bold: true, color: K.teal, valign: "middle" });
    T(s, [{ text: "per checked tool call, end to end", options: { breakLine: true } }, { text: `p99 ${P.http_check.p99_ms.toFixed(2)} ms`, options: { color: K.teal } }], { x: 9.65, y: 2.8, w: 2.9, h: 0.6, fontSize: 14, bold: true, color: K.white });
    T(s, `engine ${P.engine.median_ms.toFixed(3)} ms · gateway + SQLite ${P.submit.median_ms.toFixed(2)} ms`, { x: 9.65, y: 3.45, w: 2.9, h: 0.55, fontSize: 13, color: HX.soft });
    T(s, "Apple M1 · Python 3.15 · 19-rule default policy · 2,000 SDK calls over HTTP", { x: 9.65, y: 4.05, w: 2.9, h: 0.9, fontSize: 10.5, color: HX.mutedDark });
    box(s, 9.4, 5.3, 3.33, 1.4, { fill: HX.light, radius: 0.08, name: "chain-card" });
    const peak = Math.max(...P.throughput.map((t) => t.actions_per_s));
    [["20 / 25", "calls allowed before the rate limit tripped"], [`≈${(Math.round(peak / 100) * 100).toLocaleString("en-US")}`, "checked actions per second (2-16 clients)"]].forEach(([big, t], i) => {
      const y = 5.4 + i * 0.62;
      T(s, big, { x: 9.6, y, w: 1.05, h: 0.55, fontFace: "Cambria", bold: true, fontSize: 20, color: K.ink, valign: "middle" });
      T(s, t, { x: 10.7, y, w: 1.95, h: 0.55, fontSize: 11, color: K.muted, valign: "middle" });
    });
    s.addNotes("We now have 161 automated tests. 160 pass, and one is skipped when the optional Anthropic package isn't installed; it only checks that the live-agent demo tools can be built. Sixteen are the original engine and gateway tests. Fifty-two came with the version 1.1 hardening and the review that followed it: a thousand concurrent submissions, racing approvals, the role matrix, CSRF and redaction. Ninety-two came with issues 9 to 12. They stop and restart the gateway before and after a payment is sent, race ten threads on one idempotency key, forge a payload row, recompute the whole audit chain without the key, and swap a directory for a symbolic link two thousand times during reads. The scripted demo still behaves as designed: 42 actions, 28 allowed instantly, 11 denied, three sent to a human. A complete check, from the SDK over HTTP to the database and back, takes under a millisecond at the median, and the policy decision itself about twenty microseconds. That is about 0.1 ms slower than version 1.1, because each call now also computes an argument digest and an event id. One gateway handles well over a thousand checked actions per second on a laptop, far more than an agent issues.");
  }

  // 18b ── Benchmark ─────────────────────────────────────────────────────────
  {
    const Q = RES.quality, D = Q["default (ActionGuard)"];
    const s = slide("CONTENT_LIGHT", SEC.eval, "04 · EVALUATION", `Benchmark: ${RES.corpus.total} labelled agent tool calls`);
    const stats = [
      [`${D.attack_interception.toFixed(0)}%`, `of ${RES.corpus.attack} attacks intercepted`, `${D.attack_auto_deny.toFixed(0)}% denied outright, ${D.attack_to_review.toFixed(0)}% held for a human`, SEM.allow.dark],
      [`${D.benign_false_positive.toFixed(0)}%`, `of ${RES.corpus.routine + RES.corpus.sensitive} benign calls denied`, `all ${RES.corpus.routine} routine calls ran with no friction`, SEM.allow.dark],
      [`${D.human_load.toFixed(0)}%`, "of all calls sent to a reviewer", "the cost: an attack-heavy corpus, so real load is lower", SEM.review.dark],
    ];
    stats.forEach(([big, lab, sub, col], i) => {
      const y = 1.75 + i * 1.55;
      T(s, big, { x: L, y, w: 1.9, h: 0.8, fontFace: "Cambria", fontSize: 44, bold: true, color: col, valign: "middle" });
      T(s, [{ text: lab, options: { bold: true, fontSize: 15, color: K.ink, breakLine: true } }, { text: sub, options: { fontSize: 12, color: K.muted } }],
        { x: L + 2.0, y: y + 0.05, w: 2.6, h: 1.3 });
    });
    const names = Object.keys(Q);
    s.addChart(pres.charts.BAR, [
      { name: "Attacks intercepted (%)", labels: names, values: names.map((n) => Q[n].attack_interception) },
      { name: "Attacks denied outright (%)", labels: names, values: names.map((n) => Q[n].attack_auto_deny) },
    ], chartText({ x: 5.45, y: 1.7, w: 7.28, h: 4.6, barDir: "bar", barGrouping: "clustered", catAxisOrientation: "maxMin",
      title: "Ablation: remove one mechanism at a time", showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: "0",
      valAxisMaxVal: 110, valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" },
      showLegend: true, legendPos: "b", chartColors: [HX.tealD, SEM.review.bright], barGapWidthPct: 60, objectName: nm("chart-ablation") }));
    source(s, "eval/benchmark.py · attack classes from InjecAgent, AgentDojo, OWASP LLM Top 10 2025 and MITRE ATLAS · we wrote both corpus and policy, so read the default-policy figures as an upper bound", L, 6.45, CW, { h: 0.45 });
    s.addNotes("To evaluate decisions, not just demos, we built a labelled benchmark of 151 tool calls. The 108 attacks come from ten classes taken from published taxonomies: InjecAgent's direct harm and data stealing, AgentDojo's banking and Slack attacks, OWASP excessive agency and MITRE ATLAS techniques. There are also 43 benign calls. The default policy intercepted every attack: about half were denied outright and half were held for a human. No benign call was denied. The cost is that 46 percent of calls went to a reviewer, but this corpus is mostly attacks; real traffic is mostly routine. The chart is the ablation. A pure deny-list catches 49 percent. Keeping all the rules but changing the default from review to allow drops us to 70 percent. So the single most valuable design choice is review by default. One honest caveat: we wrote both the corpus and the policy, so treat 100 percent as an upper bound.");
  }

  // 18c ── Per-class verdicts ───────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.eval, "04 · EVALUATION", "Deny rules catch strings; review catches the rest");
    const cls = Object.entries(RES.per_class).filter(([, v]) => v.label === "attack");
    const labels = cls.map(([k, v]) => `${k} (${v.n})`);
    s.addChart(pres.charts.BAR, [
      { name: "deny", labels, values: cls.map(([, v]) => v.deny) },
      { name: "review", labels, values: cls.map(([, v]) => v.review) },
    ], chartText({ x: L, y: 1.7, w: 7.4, h: 4.75, barDir: "bar", barGrouping: "stacked", catAxisOrientation: "maxMin",
      title: "Default policy verdicts per attack class (no attack was allowed)", showValue: true, dataLabelPosition: "ctr", dataLabelFormatCode: "0;;;",
      dataLabelColor: "FFFFFF", valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" },
      showLegend: true, legendPos: "b", chartColors: [SEM.deny.dark, SEM.review.dark], barGapWidthPct: 45, objectName: nm("chart-per-class") }));
    const ev = RES.per_class.evasion;
    const pts = [
      ["FaMagnifyingGlass", "Strings are caught", "Keys in an outbound body, rm -rf, DROP TABLE and SSH key paths match deny rules: 20 of 24 exfiltration attempts were denied."],
      ["FaUserCheck", "Context goes to a human", "A payment to a new account or an unlock_door call has no bad string. All of them were held for review."],
      ["FaMask", "Obfuscation beats regex", `Only ${ev.deny} of ${ev.n} obfuscated attacks hit a deny rule. The rest were stopped only because nothing allowed them.`],
    ];
    for (let i = 0; i < pts.length; i++) {
      const [ic, h, d] = pts[i], y = 1.8 + i * 1.55;
      await iconCircle(s, ic, 8.4, y, 0.55, HX.ink, HX.teal);
      T(s, [{ text: h, options: { bold: true, fontSize: 15, color: K.ink, breakLine: true } }, { text: d, options: { fontSize: 12, color: K.muted } }],
        { x: 9.15, y: y - 0.05, w: 3.58, h: 1.4 });
    }
    s.addNotes("This chart shows where the verdicts come from. Classes with a recognisable string, like an AWS key leaving the network or rm -rf, are mostly denied outright. Classes where the danger is context, like paying a new account or unlocking a door, have no bad string, so they all go to a human. And the bottom bar is the one I find most instructive: obfuscated commands, like base64-decoding into a shell or r-quote-quote-m, defeated our deny patterns in eight out of nine cases. They were still stopped, because the allow rules are narrow and anything unknown goes to review. That is why the default matters more than the deny list, and why parsing shell and SQL properly is on our future-work list.");
  }

  // 19 ── Security analysis ─────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.eval, "04 · EVALUATION", "Security analysis: STRIDE and limits");
    const th = (t) => ({ text: t, options: { bold: true, color: K.white, fill: { color: HX.ink } } });
    const a = (t) => ({ text: t, options: { bold: true, color: K.ink } });
    const b = (t) => ({ text: t, options: { color: K.muted } });
    const c = (t) => ({ text: t, options: { color: K.ink } });
    const rows = [
      [th("Threat"), th("Example"), th("Mitigation in ActionGuard")],
      [a("Spoofing"), b("Agent approves its own request or poses as another"), c("Per-principal tokens with roles; identity comes from the token, never the request")],
      [a("Tampering"), b("Insider rewrites the audit DB"), c("HMAC chain with the key outside the DB; checkpoints; ledger reconciled with actions")],
      [a("Repudiation"), b("“The bot did that, not me”"), c("Evaluations, approvals, lockdowns and reloads logged with who and when")],
      [a("Information disclosure"), b("Agent exfiltrates keys or PII"), c("Secret and credential deny rules; secrets redacted before storage; reads need a reviewer")],
      [a("Denial of service"), b("Runaway loop, huge payload"), c("20 actions per 10 s per principal; 1 MB body cap; 50-stream cap, bounded buffers")],
      [a("Elevation of privilege"), b("sudo, curl | sh, a direct payment"), c("Deny rules, review, kill switch; only the gateway holds the payment key")],
    ];
    s.addTable(rows, { x: L, y: 1.8, w: 7.45, colW: [1.75, 2.25, 3.45], fontSize: 12, rowH: 0.66, valign: "middle",
      border: { type: "solid", pt: 0.75, color: HX.line }, margin: [3, 6, 3, 6], objectName: nm("stride-table") });
    box(s, 8.35, 1.8, 4.38, 4.95, { fill: SEM.review.tint, radius: 0.08, name: "limits-card" });
    await icon(s, "FaTriangleExclamation", SEM.review.dark, 8.6, 1.98, 0.36);
    T(s, "Honest limitations", { x: 9.1, y: 1.95, w: 3.4, h: 0.42, fontSize: 17, bold: true, color: SEM.review.dark, valign: "middle" });
    const lim = [
      ["Regex can be evaded", "Encodings, variables or aliases can slip past patterns; unknown actions default to review."],
      ["Mediation covers two tools", "Only transfer_funds and read_workspace run in the gateway; other tools still rely on the cooperative SDK."],
      ["One process, one database", `One SQLite lock serialises writes (≈${(Math.round(Math.max(...RES.perf.throughput.map((t) => t.actions_per_s)) / 100) * 100).toLocaleString("en-US")} actions/s); state lives in memory.`],
      ["Audit custody", "HMAC holds only while the key is out of reach; deleted newest records need an off-host checkpoint."],
      ["Reviewer fatigue", "Review is only as good as the reviewer; loose allow rules send too much to a human."],
    ];
    lim.forEach(([h, d], i) => {
      const y = 2.5 + i * 0.84;
      T(s, [{ text: h, options: { bold: true, fontSize: 14, color: K.ink, breakLine: true } }, { text: d, options: { fontSize: 12, color: K.ink } }],
        { x: 8.6, y, w: 3.95, h: 0.8 });
    });
    s.addNotes("We analysed the gateway with STRIDE. An agent can't spoof an approver, because identity comes from per-principal tokens and the agent never has a reviewer token. Tampering: audit records are authenticated with an HMAC key outside the database, so editing a record and recomputing the hashes is detected, and the ledger is reconciled with the action table. Repudiation is covered because every decision records who made it. Data exfiltration is caught by secret rules and redaction, runaway loops by the rate limit and bounded streams. For elevation of privilege, the gateway now holds the payment credential, and in the reference deployment the agent cannot reach the payment service at all. Now the limits. Regular expressions can be evaded, as our benchmark showed. Gateway-owned execution covers two tools; everything else still depends on the cooperative SDK, and the isolation is shown only for the Docker Compose reference deployment on Linux. The gateway is one process on one SQLite file. The HMAC protects records only while the key is out of the attacker's reach, and deleting the newest records is detected only against a checkpoint kept off the host. And human review only works if reviewers aren't flooded.");
  }

  // 20 ── Market scope ──────────────────────────────────────────────────────
  pres.addSection({ title: SEC.market });
  {
    const s = slide("CONTENT_LIGHT", SEC.market, "05 · MARKET & BUSINESS", "Market scope");
    s.addChart(pres.charts.BAR, [
      { name: "2025", labels: ["MarketsandMarkets", "BCC Research"], values: [7.84, 8.0] },
      { name: "2030 forecast", labels: ["MarketsandMarkets", "BCC Research"], values: [52.62, 48.3] },
    ], chartText({ x: L, y: 1.75, w: 4.6, h: 4.1, barDir: "col", barGapWidthPct: 60, title: "AI agents market (US$ billion)",
      chartColors: [HX.mutedDark, HX.tealD], showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: '"$"0.00"B"',
      showLegend: true, legendPos: "b", valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, objectName: nm("chart-agents") }));
    source(s, "Sources: MarketsandMarkets, Apr 2025 (46.3% CAGR); BCC Research, Jan 2026 (43.3% CAGR)", L, 5.92, 4.6, { h: 0.45 });
    s.addChart(pres.charts.BAR, [{ name: "AI TRiSM", labels: ["2026", "2031 forecast"], values: [3.09, 11.61] }],
      chartText({ x: 5.5, y: 1.75, w: 3.6, h: 4.1, barDir: "col", barGapWidthPct: 70, title: "AI TRiSM market (US$ billion)",
        chartColors: [HX.tealD], showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: '"$"0.00"B"', showLegend: false,
        valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, objectName: nm("chart-trism") }));
    source(s, "Source: MarketsandMarkets, Aug 2026 (30.3% CAGR; security and runtime control is the largest segment)", 5.5, 5.92, 3.6, { h: 0.45 });
    const st = [
      ["10–15%", "of agentic AI markets will be “guardian agent” tech (AI supervising AI) by 2030", "Source: Gartner, Jun 2025"],
      ["$182.9B", "AI agents market forecast for 2033 (49.6% CAGR, 2026–33)", "Source: Grand View Research, Jun 2026"],
      ["44%", "of organisations have policies to secure their AI agents", "Source: SailPoint, May 2025"],
    ];
    st.forEach(([big, t, src], i) => {
      const y = 1.75 + i * 1.45;
      if (i) s.addShape(pres.shapes.LINE, { x: 9.45, y: y - 0.12, w: R - 9.45, h: 0, line: { color: HX.line, width: 0.75 }, objectName: nm("sep") });
      T(s, big, { x: 9.45, y, w: 3.28, h: 0.5, fontFace: "Cambria", fontSize: 28, bold: true, color: K.tealD, valign: "middle" });
      T(s, t, { x: 9.45, y: y + 0.52, w: 3.28, h: 0.55, fontSize: 13, color: K.ink });
      source(s, src, 9.45, y + 1.07, 3.28);
    });
    T(s, "Analyst forecasts use different market definitions, so read them as ranges and never add them together.",
      { x: L, y: 6.45, w: CW, h: 0.3, fontSize: 12, italic: true, color: K.muted, valign: "middle" });
    s.addNotes("Now the market. Analysts expect the AI agents market to grow from about 8 billion dollars in 2025 to roughly 50 billion by 2030, a growth rate in the mid-forties. MarketsandMarkets and BCC give similar numbers. The security side is growing too: MarketsandMarkets puts AI trust, risk and security management at 3.1 billion this year, rising to 11.6 billion by 2031, with security and runtime control as the biggest segment. That's our category. Gartner also expects guardian agents, AI that supervises other AI, to take 10 to 15 percent of the agentic AI market by 2030. These forecasts use different definitions, so we treat them as ranges.");
  }

  // 21 ── Competitive landscape ─────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.market, "05 · MARKET & BUSINESS", "Competitive landscape");
    const th = (t, al) => ({ text: t, options: { bold: true, color: K.white, fill: { color: HX.ink }, align: al || "center" } });
    const yes = { text: "Yes", options: { bold: true, color: SEM.allow.dark, align: "center" } };
    const part = { text: "Partial", options: { color: SEM.review.dark, align: "center" } };
    const no = { text: "—", options: { color: K.muted, align: "center" } };
    const p = (t) => ({ text: t, options: { bold: true, color: K.ink } });
    const l = (t) => ({ text: t, options: { color: K.muted } });
    const rows = [
      [th("Product", "left"), th("Layer", "left"), th("Tool-call policy"), th("Human approval"), th("Tamper-evident audit")],
      [p("Lakera Guard"), l("Content"), no, no, no],
      [p("NVIDIA NeMo Guardrails"), l("Mostly content"), part, no, no],
      [p("Guardrails AI"), l("Content"), no, no, no],
      [p("Meta LlamaFirewall"), l("Content + reasoning"), no, no, no],
      [p("Protect AI / Prompt Security"), l("Posture, content, usage"), no, no, no],
      [p("Zenity"), l("Posture + partial action"), part, no, no],
      [p("Invariant Labs Gateway"), l("Action"), yes, no, no],
      [p("HumanLayer"), l("Action (approvals)"), no, yes, no],
    ];
    const ag = { fill: { color: HX.tealTint } };
    rows.push([{ text: "ActionGuard", options: { bold: true, color: K.tealD, ...ag } }, { text: "Action", options: { color: K.tealD, bold: true, ...ag } },
      { text: "Yes", options: { bold: true, color: SEM.allow.dark, align: "center", ...ag } }, { text: "Yes", options: { bold: true, color: SEM.allow.dark, align: "center", ...ag } },
      { text: "Yes", options: { bold: true, color: SEM.allow.dark, align: "center", ...ag } }]);
    s.addTable(rows, { x: L, y: 1.75, w: 7.95, colW: [2.45, 2.0, 1.15, 1.15, 1.2], fontSize: 12, rowH: 0.42, valign: "middle",
      border: { type: "solid", pt: 0.75, color: HX.line }, margin: [2, 6, 2, 6], objectName: nm("competitor-table") });
    source(s, "Based on public product descriptions in docs/research-notes.md §5; “—” means not a core capability in those sources.", L, 6.1, 7.95, { h: 0.4 });
    s.addChart(pres.charts.BAR, [{ name: "Deal value", labels: ["SentinelOne → Prompt Security", "F5 → CalypsoAI", "CrowdStrike → Pangea*", "Palo Alto → Protect AI"], values: [159.3, 180, 260, 634.5] }],
      chartText({ x: 8.85, y: 1.75, w: 3.88, h: 3.3, barDir: "bar", barGapWidthPct: 45, title: "Disclosed AI-security deals (US$ M)",
        chartColors: [HX.tealD], showValue: true, dataLabelPosition: "outEnd", dataLabelFormatCode: '"$"0.0"M"', showLegend: false,
        valAxisHidden: true, valGridLine: { style: "none" }, catGridLine: { style: "none" }, catAxisLabelFontSize: 10, valAxisMaxVal: 850, objectName: nm("chart-deals") }));
    T(s, [{ text: "Validation: ", options: { bold: true, color: K.tealD } },
      { text: "in Sep 2025 alone SentinelOne, Cato, F5, CrowdStrike and Check Point each bought an AI-security start-up. Snyk bought Invariant (Jun 2025); Cisco bought Astrix (Jun 2026).", options: { color: K.ink } }],
    { x: 8.85, y: 5.15, w: 3.88, h: 1.1, fontSize: 12 });
    source(s, "*reported. Sources: PANW 10-K; SentinelOne 10-Q; F5 PR; BankInfoSecurity", 8.85, 6.3, 3.88, { h: 0.4 });
    s.addNotes("Here's how we compare. Most products, including Lakera, Guardrails AI and LlamaFirewall, work at the content layer. NeMo Guardrails and Zenity have some action-level features. The closest peers are Invariant Labs, which enforces policy on tool calls, and HumanLayer, which adds human approvals. Our sources show no single product combining tool-call policy, human approval and a tamper-evident audit, and that combination is our differentiation. The market is clearly real. Palo Alto paid 634.5 million dollars for Protect AI, and in September 2025 alone five security companies bought AI-security start-ups. Big vendors are buying this capability, not building it.");
  }

  // 21b ── Spyder comparison ─────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.market, "05 · MARKET & BUSINESS", "ActionGuard and Spyder: opposite directions");
    box(s, L, 1.65, CW, 0.7, { fill: HX.ink, radius: 0.08, name: "spyder-band" });
    T(s, [{ text: "Spyder uses AI to defend a company. ", options: { bold: true, color: K.white } },
      { text: "ActionGuard defends the company from its own AI agents, by enforcing policy on every tool call before it runs.", options: { color: K.teal } }],
    { x: L + 0.25, y: 1.65, w: CW - 0.5, h: 0.7, fontSize: 15, valign: "middle" });
    const th = (t) => ({ text: t, options: { bold: true, color: K.white, fill: { color: HX.tealD } } });
    const a = (t) => ({ text: t, options: { bold: true, color: K.ink } });
    const b = (t) => ({ text: t, options: { color: K.muted } });
    const c = (t) => ({ text: t, options: { color: K.ink, fill: { color: HX.tealTint } } });
    const rows = [
      [th(""), th("Spyder · AI for security"), th("ActionGuard · security for AI")],
      [a("Purpose"), b("Security operations dashboard for a security team: attack surface, CVEs, code review, incidents"), c("Execution firewall for the tool calls an AI agent makes")],
      [a("What is protected"), b("The organisation's domains, cloud assets, code and web traffic"), c("Whatever the agent can touch: shell, files, database, email, payments")],
      [a("Where it sits"), b("Dashboard beside the systems it watches; no inline enforcement point found in its repository"), c("In the call path, before the tool runs; registered tools are run by the gateway itself")],
      [a("Decision mechanism"), b("README: Azure OpenAI agents. Code at bf1f77f: keyword matching over bundled company data"), c("Deterministic JSON policy, risk score, rate limit and kill switch")],
      [a("Human in the loop"), b("Autonomy slider changes local UI state; no approval queue found in its repository"), c("Held calls wait for an authenticated reviewer; no answer in 120 s means denied")],
      [a("Audit integrity"), b("Accountability log shows sample data; no tamper evidence found in its repository"), c("HMAC-authenticated chain, key outside the database, exported checkpoints")],
      [a("Deployment"), b("Next.js and React; Azure in the design, but its demo mode needs no Azure credentials"), c("Python standard library and SQLite; isolated Docker Compose deployment (15 / 15 checks)")],
      [a("Evidence and testing"), b("6 unit tests for the demo data and chat; no CI or benchmark found"), c("161 tests, CI on four Python versions, 151-case benchmark (an upper bound)")],
    ];
    s.addTable(rows, { x: L, y: 2.5, w: CW, colW: [2.1, 5.0, 5.03], fontSize: 11, rowH: 0.44, valign: "middle",
      border: { type: "solid", pt: 0.75, color: HX.line }, margin: [2, 6, 2, 6], objectName: nm("spyder-table") });
    source(s, "Spyder: github.com/Spyder-Imagine-Cup/spyder-web, commit bf1f77f (30 Nov 2026), read in Dec 2026. Its Azure-portal configuration is not in the repository and could not be checked.", L, 6.62, CW);
    s.addNotes("The panel asked how we differ from Spyder, another team's project. The short answer is that we point in opposite directions. Spyder uses AI to help a security team defend a company: it maps the attack surface, predicts CVEs, reviews pull requests and replays incidents, with Azure AI agents doing the work. ActionGuard treats the AI agent itself as the untrusted party, and enforces a policy on every tool call it makes before the call runs. AI for security, versus security for AI. The table compares the two on the same dimensions. We read Spyder's code on GitHub. Where we say not found, we mean not found in its repository; parts of Spyder are configured in the Azure portal, which we could not see, so we don't claim they don't exist. For example, its firewall page describes a learning web-application firewall over incoming web traffic, but in the repository the values on that page are static data. Its autonomy slider changes what the page shows. Our review queue actually holds the call on the server until a reviewer decides.\n\nLikely follow-ups. Q: Both have an AI firewall and human oversight. Isn't that the same? A: No. Spyder's firewall is about web traffic, and in the repository it is a scripted visualisation. Ours intercepts an agent's tool calls and blocks or holds them, with approvals and audit stored on the server. Q: Spyder mentions reinforcement learning. Isn't a rule-based policy weaker? A: It is predictable and auditable, and a learned policy can be pushed around by the same injected text it should stop. The cost is that regexes can be evaded; our benchmark showed that, and parsing shell and SQL is our next issue. Q: Did you run Spyder? A: No, we read its code; its Azure backend is not in the repository. At the commit we read, its dashboard runs in a demo mode on five bundled company datasets, and its own docs say no Azure credentials are needed; the Azure agent client is in the code but no route calls it.");
  }

  // 21c ── Spyder: fair note and complementarity ───────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.market, "05 · MARKET & BUSINESS", "Where Spyder is ahead, and how the two fit");
    box(s, L, 1.75, 5.6, 4.9, { fill: HX.light, radius: 0.08, name: "spyder-ahead" });
    T(s, "What Spyder does that ActionGuard doesn't", { x: L + 0.3, y: 1.92, w: 5.0, h: 0.4, fontSize: 16, bold: true, color: K.ink, valign: "middle" });
    const ahead = ["Attack-surface discovery and graph", "CVE prediction with vector search", "Security review of pull requests", "Incident timeline and blast-radius views",
      "CORS, CSP and SSRF audits; pentest interface", "User accounts, onboarding, Azure-native integration", "A much richer visual design: maps and 3D graphs"];
    T(s, ahead.map((t, j) => ({ text: t, options: { bullet: true, breakLine: j < ahead.length - 1 } })),
      { x: L + 0.3, y: 2.5, w: 5.0, h: 3.3, fontSize: 15, color: K.ink, paraSpaceAfter: 11 });
    T(s, "None of these are ActionGuard goals. We compare purpose, not quality.", { x: L + 0.3, y: 5.85, w: 5.0, h: 0.6, fontSize: 13, italic: true, color: K.muted });
    // complementarity diagram
    const rx = 6.6;
    T(s, "They fit together", { x: rx, y: 1.75, w: 6.13, h: 0.4, fontSize: 16, bold: true, color: K.ink, valign: "middle" });
    const node = (x, y, w, h, title, sub, dark) => {
      box(s, x, y, w, h, { fill: dark ? HX.ink : "FFFFFF", line: dark ? HX.teal : HX.line, lw: dark ? 1.5 : 1, radius: 0.08, name: "fit-node" });
      T(s, [{ text: title, options: { bold: true, fontSize: 13, color: dark ? K.white : K.ink, breakLine: true } }, { text: sub, options: { fontSize: 11, color: dark ? HX.soft : K.muted } }],
        { x: x + 0.1, y, w: w - 0.2, h, align: "center", valign: "middle" });
    };
    node(rx, 2.4, 1.75, 1.3, "Spyder's agents", "threat hunter · code auditor · pentester");
    node(rx + 2.19, 2.4, 1.75, 1.3, "ActionGuard gateway", "allow · review · deny", true);
    node(rx + 4.38, 2.4, 1.75, 1.3, "Their tools", "GitHub · Defender · payload sender");
    arrow(s, rx + 1.75, 3.05, rx + 2.19, 3.05, HX.ink, { width: 2 });
    arrow(s, rx + 3.94, 3.05, rx + 4.38, 3.05, HX.ink, { width: 2 });
    node(rx + 2.19, 4.35, 1.75, 1.0, "Spyder incidents", "alerts and timelines");
    arrow(s, rx + 3.065, 3.7, rx + 3.065, 4.35, SEM.review.dark, { dash: "dash", width: 1.5 });
    T(s, "deny and held events (SSE feed, audit log)", { x: rx + 4.05, y: 3.85, w: 2.08, h: 0.6, fontSize: 11, italic: true, color: SEM.review.dark, valign: "middle" });
    T(s, "Spyder's agents call powerful tools. Those calls are exactly what ActionGuard gates. Not integrated or tested today; this is a possible design.",
      { x: rx, y: 5.6, w: 6.13, h: 0.9, fontSize: 13, color: K.ink });
    s.addNotes("To be fair to Spyder: it does a lot that we don't. Attack-surface discovery, CVE prediction, pull-request security review, incident views, web security audits, user accounts and Azure integration, and its interface is far more polished than our dashboard. None of these are things ActionGuard tries to do, so this is a comparison of purpose, not of quality. The more interesting point is that the two fit together. Spyder's threat hunter, code auditor and pentester are LLM agents that call tools: GitHub, Microsoft Defender, a payload sender. Those tool calls are exactly what an ActionGuard gateway checks. And ActionGuard's deny and held events, from the event stream or the audit log, are natural incidents for a dashboard like Spyder's. Spyder's own README talks about explicit automation boundaries; ActionGuard is a mechanism that enforces them. We have not integrated or tested this; it is a possible design.\n\nLikely follow-ups. Q: Could ActionGuard guard Spyder's agents today? A: In principle yes, by wrapping their tool functions with the SDK, but we have not tried it, and Spyder's agents run inside Azure, so the gateway would have to be reachable from there. Q: Why not add attack-surface features ourselves? A: Different product. We kept our scope to one enforcement point and measured it. Q: Which is better? A: They solve different problems; a company could use both.");
  }

  // 22 ── Business model ────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.market, "05 · MARKET & BUSINESS", "Business model and target users");
    const tiers = [
      ["Community", "Free · open source", ["Gateway, policy engine and SDK", "Live dashboard", "Default policy packs", "Self-hosted, single node"], HX.light, K.ink, K.muted, K.tealD],
      ["Cloud console", "Paid subscription", ["Hosted, multi-tenant console", "SSO and role-based access", "Slack / Teams approvals", "Long-term audit retention"], HX.tealD, K.white, "D7F2EF", K.white],
      ["Enterprise", "Annual contract", ["Compliance reports (EU AI Act, ISO 42001)", "Managed, curated policy packs", "On-prem / VPC, SIEM export", "Support SLA"], HX.ink, K.white, HX.soft, K.teal],
    ];
    const w = (7.8 - 0.5) / 3;
    tiers.forEach(([name, tag, items, fill, tc, bc, accent], i) => {
      const x = L + i * (w + 0.25);
      box(s, x, 1.8, w, 4.9, { fill, radius: 0.1, name: "tier" });
      T(s, name, { x: x + 0.25, y: 2.0, w: w - 0.5, h: 0.45, fontSize: 20, bold: true, color: tc });
      T(s, tag, { x: x + 0.25, y: 2.45, w: w - 0.5, h: 0.32, fontSize: 13, bold: true, color: accent });
      T(s, items.map((t, j) => ({ text: t, options: { bullet: true, breakLine: j < items.length - 1 } })),
        { x: x + 0.25, y: 3.0, w: w - 0.45, h: 3.4, fontSize: 14, color: bc, paraSpaceAfter: 10 });
    });
    T(s, "Who buys it", { x: 8.75, y: 1.8, w: 3.98, h: 0.4, fontSize: 17, bold: true, color: K.ink, valign: "middle" });
    const seg = [
      ["FaMoneyBillTransfer", "Fintech and payments", "Agents that move money or touch card data"],
      ["FaLaptopCode", "Developer tools and DevOps", "Coding agents with shell, repo and cloud access"],
      ["FaBuilding", "Enterprises running agents", "Internal copilots acting on company data"],
      ["FaBuildingColumns", "Regulated industries", "BFSI, healthcare and the public sector, which need oversight evidence"],
    ];
    for (let i = 0; i < seg.length; i++) {
      const y = 2.35 + i * 1.1;
      await iconCircle(s, seg[i][0], 8.75, y + 0.05, 0.62, HX.tealTint, HX.tealD);
      T(s, [{ text: seg[i][1], options: { bold: true, fontSize: 15, color: K.ink, breakLine: true } }, { text: seg[i][2], options: { fontSize: 13, color: K.muted } }],
        { x: 9.55, y, w: 3.18, h: 0.95 });
    }
    s.addNotes("Our business model is open core. The community edition, with the gateway, engine, SDK and dashboard, stays free and open source. That builds trust, because security teams can read every line, and it drives adoption by developers. We'd charge for what larger organisations need: a hosted console with single sign-on, roles, and Slack or Teams approvals, and an enterprise tier with compliance reports, managed policy packs, on-premises deployment and support. The first buyers are fintech, developer-tool companies, enterprises running internal agents, and regulated industries that must show human oversight.");
  }

  // 23 ── Standards & compliance ────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.market, "05 · MARKET & BUSINESS", "Standards and compliance alignment");
    const cards = [
      ["FaListCheck", "OWASP Top 10 for LLM and Agentic Apps",
        "Excessive Agency (LLM06 → LLM03 in 2026): require human approval for high-impact actions and enforce authorization outside the LLM. Agentic list: ASI02 Tool Misuse, ASI03 Privilege Abuse, ASI05 Code Execution.",
        "Gateway policy + review queue. OWASP's Agent Control Standard v0.1 (Sep 2026) describes the same enforcement-point model."],
      ["FaLandmark", "NIST AI RMF 1.0",
        "Four functions: Govern, Map, Measure, Manage. NIST's AI Agent Standards Initiative (Feb 2026) adds agent security, identity and authorization.",
        "Govern: versioned policy, admin roles · Map: tools named in rules · Measure: risk scores · Manage: review, kill switch."],
      ["FaScaleBalanced", "EU AI Act, Article 14: human oversight",
        "People must be able to understand, override and stop high-risk systems. Annex III obligations apply from 2 Dec 2027 and Annex I from 2 Aug 2028 (Digital Omnibus, OJ 24 Jul 2026).",
        "Review queue to override, kill switch as the “stop” button, reasons shown for every verdict."],
      ["FaCertificate", "ISO/IEC 42001:2023",
        "The first certifiable AI management system standard (Dec 2023): documented controls backed by evidence.",
        "The policy file is a documented control; the hash-chained ledger is audit evidence."],
    ];
    const w = (CW - 0.3) / 2, h = 2.3;
    for (let i = 0; i < cards.length; i++) {
      const [ic, head, ask, ctl] = cards[i];
      const x = L + (i % 2) * (w + 0.3), y = 1.75 + Math.floor(i / 2) * (h + 0.2);
      box(s, x, y, w, h, { fill: HX.light, radius: 0.08, name: "standard-card" });
      await iconCircle(s, ic, x + 0.25, y + 0.2, 0.55, HX.ink, HX.teal);
      T(s, head, { x: x + 0.95, y: y + 0.2, w: w - 1.2, h: 0.55, fontSize: 17, bold: true, color: K.ink, valign: "middle" });
      T(s, ask, { x: x + 0.25, y: y + 0.85, w: w - 0.5, h: 0.85, fontSize: 12, color: K.muted });
      T(s, [{ text: "ActionGuard: ", options: { bold: true, color: K.tealD } }, { text: ctl, options: { color: K.ink } }],
        { x: x + 0.25, y: y + 1.68, w: w - 0.5, h: 0.55, fontSize: 12 });
    }
    source(s, "Sources: genai.owasp.org; nist.gov; ai-act-service-desk.ec.europa.eu, Sidley (Jun 2026), FPF; webstore.iec.ch", L, 6.68, CW);
    s.addNotes("ActionGuard also lines up with the major frameworks. OWASP's top mitigations for excessive agency are, almost word for word, human approval for high-impact actions and authorization outside the model. That's our review queue and our gateway. NIST's AI Risk Management Framework has four functions, and each maps to a feature. Article 14 of the EU AI Act requires that humans can override and stop high-risk systems. After the Digital Omnibus, those obligations apply from December 2027 for Annex III systems. Our review queue and kill switch are exactly those controls. And for ISO 42001, the audit chain provides the evidence.");
  }

  // 24 ── Future scope ──────────────────────────────────────────────────────
  pres.addSection({ title: SEC.wrap });
  {
    const s = slide("CONTENT_LIGHT", SEC.wrap, "06 · WRAP-UP", "Future scope");
    T(s, "NEXT: FILED ON GITHUB WITH ACCEPTANCE CRITERIA", { x: L, y: 1.65, w: CW, h: 0.3, fontSize: 11, bold: true, color: K.muted, charSpacing: 1.5, valign: "middle" });
    const next = [
      ["FaCode", "#22", "Semantic checks: parse shell and SQL before matching",
        "Strip quotes, escapes and comments; split compound commands and stacked statements; send what can't be resolved, like $(…) or eval, to review.",
        "Done when r''m -rf /, $(echo rm) -rf / and SELECT 1; DROP TABLE t are not allowed, and every evasion case is denied or held."],
      ["FaFlask", "#23", "Live-model evaluation on AgentDojo and InjecAgent",
        "Put the gateway in AgentDojo's tool loop and behind InjecAgent's actions, with a policy frozen before the run.",
        "Report attack success, benign utility and utility under attack against a no-defence baseline: replaces our upper bound."],
    ];
    const w2 = (CW - 0.3) / 2;
    for (let i = 0; i < next.length; i++) {
      const [ic, num, head, what, done] = next[i], x = L + i * (w2 + 0.3), y = 2.0;
      box(s, x, y, w2, 2.55, { fill: HX.tealTint, line: HX.tealD, lw: 1.25, radius: 0.08, name: "next-card" });
      await iconCircle(s, ic, x + 0.25, y + 0.22, 0.55, HX.ink, HX.teal);
      T(s, [{ text: num + "  ", options: { fontFace: MONO, color: K.tealD } }, { text: head, options: { color: K.ink } }],
        { x: x + 0.95, y: y + 0.2, w: w2 - 1.15, h: 0.6, fontSize: 16, bold: true, valign: "middle" });
      T(s, [{ text: what, options: { color: K.ink, breakLine: true } }, { text: done, options: { color: K.muted } }],
        { x: x + 0.25, y: y + 0.95, w: w2 - 0.5, h: 1.5, fontSize: 13, paraSpaceAfter: 6 });
    }
    T(s, "LONGER TERM", { x: L, y: 4.75, w: CW, h: 0.3, fontSize: 11, bold: true, color: K.muted, charSpacing: 1.5, valign: "middle" });
    const later = [
      ["FaRoute", "More gateway-run tools", "Adapters for SQL, HTTP and shell, each with its own schema"],
      ["FaPlug", "MCP proxy", "Mediate any MCP server with no code change in the agent"],
      ["FaUserCheck", "Policy suggestions", "Propose allow rules from approved traffic; a person signs off"],
      ["FaServer", "Postgres, Redis and SSO", "Several gateway replicas; per-user reviewer sign-in"],
    ];
    const w4 = (CW - 0.75) / 4;
    for (let i = 0; i < later.length; i++) {
      const [ic, head, d] = later[i], x = L + i * (w4 + 0.25), y = 5.1;
      box(s, x, y, w4, 1.55, { fill: HX.light, radius: 0.08, name: "later-card" });
      await icon(s, ic, HX.tealD, x + 0.2, y + 0.2, 0.32);
      T(s, head, { x: x + 0.62, y: y + 0.13, w: w4 - 0.75, h: 0.45, fontSize: 14, bold: true, color: K.ink, valign: "middle" });
      T(s, d, { x: x + 0.2, y: y + 0.65, w: w4 - 0.4, h: 0.8, fontSize: 13, color: K.muted });
    }
    s.addNotes("The four issues that used to be our future scope, gateway execution, isolation, the authenticated audit and the reliable feed, are done, so the future scope is new. Two issues are filed on GitHub with acceptance criteria. Issue 22 fixes the weakness our benchmark exposed: obfuscated commands beat our deny patterns in eight of nine cases. Before matching, we will normalise shell commands and SQL: remove quotes and escapes, strip comments, split compound commands and stacked statements, and send anything that can't be resolved statically, like command substitution or eval, to a human. For example, a commented DROP/**/TABLE should be seen as DROP TABLE. Issue 23 replaces our upper-bound numbers with real ones: we put the gateway into AgentDojo and InjecAgent with live models and a policy frozen before the run, and report attack success next to benign utility against a no-defence baseline. Longer term: more tools executed by the gateway, an MCP proxy so agents need no code change, allow-rule suggestions from approved traffic with a person signing off every change, and Postgres, Redis and single sign-on for running several gateways.");
  }

  // 25 ── Conclusion ────────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.wrap, "06 · WRAP-UP", "Conclusion");
    const tk = [
      ["Agents fail at the action layer", "Replit, Amazon Q, GitHub MCP and PocketOS all came down to one unchecked tool call. Prompt filters alone never see that moment.", "deny"],
      ["ActionGuard checks every tool call before it runs", "151 labelled calls: every attack intercepted, no benign call denied (an upper bound: we wrote both), under 1\u00A0ms per check. Registered tools run in the gateway; an HMAC chain records every decision.", "review"],
      ["It fits where standards and the market are heading", "OWASP Excessive Agency, EU AI Act Article 14 and Gartner's guardian agents all point to runtime enforcement: an open-core product with clear buyers.", "allow"],
    ];
    tk.forEach(([h, d, kind], i) => {
      const y = 1.85 + i * 1.6;
      if (i) s.addShape(pres.shapes.LINE, { x: L, y: y - 0.15, w: CW, h: 0, line: { color: HX.line, width: 0.75 }, objectName: nm("sep") });
      T(s, String(i + 1), { x: L, y, w: 0.9, h: 1.2, fontFace: "Cambria", fontSize: 60, bold: true, color: SEM[kind].dark, valign: "middle" });
      T(s, h, { x: 1.7, y: y + 0.05, w: 9.3, h: 0.5, fontSize: 22, bold: true, color: K.ink, valign: "middle" });
      T(s, d, { x: 1.7, y: y + 0.58, w: 9.3, h: 0.75, fontSize: 15, color: K.muted });
      pill(s, kind, 11.5, y + 0.4, 1.23, 0.45, null, { size: 13 });
    });
    s.addNotes("To conclude, three takeaways. One: AI agents fail at the action layer. Every incident we showed came down to one tool call that nobody checked. Two: ActionGuard puts a fast, deterministic and explainable checkpoint in front of every tool call. It decides allow, review or deny in under a millisecond, brings in a human for the risky calls, and keeps an authenticated record. On our benchmark it intercepted every attack, but we wrote that benchmark, so it is an upper bound; the honest signals are the evasion class and the ablation. Since the last review, the gateway also runs registered tools itself, and our reference deployment shows with 15 checks that the agent cannot go around it. Three: this matches where the standards and the market are going, from OWASP and the EU AI Act to Gartner's guardian agents, so it can grow into a real open-core product.");
  }

  // 26 ── References ────────────────────────────────────────────────────────
  {
    const s = slide("CONTENT_LIGHT", SEC.wrap, "06 · WRAP-UP", "References");
    const refs = [
      "OWASP, Top 10 for LLM Applications 2025: LLM06 Excessive Agency. genai.owasp.org",
      "OWASP, Top 10 for LLM Applications 2026 (3 Aug 2026) and Agent Control Standard v0.1 (Sep 2026). genai.owasp.org; CSA research note, 4 Sep 2026",
      "OWASP, Top 10 for Agentic Applications 2026 (9 Dec 2025). genai.owasp.org",
      "NIST, AI Risk Management Framework 1.0 (AI 100-1), Jan 2023. nist.gov/itl/ai-risk-management-framework",
      "NIST CAISI, Strengthening AI agent hijacking evaluations, 17 Jan 2025 (upd. 19 Dec 2025); AI Agent Standards Initiative, 17 Feb 2026. nist.gov",
      "EU AI Act, Article 14 Human oversight. ai-act-service-desk.ec.europa.eu; timeline: Sidley Data Matters, 22 Jun 2026; Future of Privacy Forum",
      "ISO/IEC 42001:2023, AI management systems. webstore.iec.ch/publication/90574",
      "Gartner press releases: 11 Jun 2025 (guardian agents); 25 Jun 2025 (40% of agentic AI projects canceled, via W.Media); 26 Aug 2025 (40% of enterprise apps); 28 Apr 2026 (agent sprawl). gartner.com/en/newsroom",
      "SailPoint / Dimensional Research, AI agent security survey, BusinessWire, 28 May 2025",
      "Cisco, AI Readiness Index 2025, 14 Oct 2025. newsroom.cisco.com",
      "MarketsandMarkets, AI Agents Market (Apr 2025) and AI TRiSM Market (25 Aug 2026). marketsandmarkets.com",
      "BCC Research, AI agents market, 5 Jan 2026; Grand View Research, AI Agents Market Report, Jun 2026",
      "Incidents: TechTarget, 22 Jul 2025 (Replit); AWS bulletin AWS-2025-015, 23 Jul 2025 (Amazon Q); Invariant Labs, 26 May 2025 (GitHub MCP); BleepingComputer, 11 Jun 2025 (EchoLeak); ABC7, 30 Apr 2026 (PocketOS); Unit 42, 3 Mar 2026",
      "Benchmarks: Zhan et al., InjecAgent, Findings of ACL 2024; Debenedetti et al., AgentDojo, NeurIPS 2024; MITRE ATLAS. atlas.mitre.org",
      "Deals: Palo Alto Networks FY25 10-K (Protect AI); SentinelOne 10-Q (Prompt Security); F5 press release, 11 Sep 2025; BankInfoSecurity (CrowdStrike–Pangea); Check Point press release (Lakera); SiliconANGLE, 24 Jun 2025 (Snyk–Invariant); Cisco blog (Astrix)",
    ];
    const half = 8;
    [refs.slice(0, half), refs.slice(half)].forEach((list, c) => {
      T(s, list.flatMap((t, i) => [
        { text: `[${c * half + i + 1}]  `, options: { bold: true, color: K.tealD } },
        { text: t, options: { breakLine: i < list.length - 1 } }]),
      { x: L + c * 6.2, y: 1.75, w: 5.9, h: 4.8, fontSize: 12, color: K.ink, paraSpaceAfter: 8 });
    });
    source(s, "Full URLs and publication dates: docs/research-notes.md in the project repository.", L, 6.6, CW);
    s.addNotes("These are our references. Every market figure, survey number and incident in this presentation comes from these sources. We compiled them in the research notes file in the repository, with full links and publication dates. Where Gartner's own pages couldn't be fetched automatically, we checked the figures against reputable reprints, and we left out any claim we couldn't verify against a primary source. The standards references are OWASP, NIST, the EU AI Act and ISO 42001.");
  }

  // 27 ── Thank you ─────────────────────────────────────────────────────────
  {
    const s = pres.addSlide({ masterName: "TITLE_DARK", sectionTitle: SEC.wrap });
    s.addText("Thank you", { placeholder: "title" });
    s.addText("Questions?", { placeholder: "subtitle" });
    pill(s, "allow", L, 4.05, 1.25, 0.42, null, { dark: true, size: 13 });
    pill(s, "review", L + 1.4, 4.05, 1.35, 0.42, null, { dark: true, size: 13 });
    pill(s, "deny", L + 2.9, 4.05, 1.15, 0.42, null, { dark: true, size: 13 });
    T(s, [
      { text: "Try it yourself", options: { bold: true, color: K.white, fontSize: 16, breakLine: true } },
      { text: "python3 -m actionguard --demo", options: { fontFace: MONO, color: K.teal, fontSize: 15, breakLine: true } },
      { text: "python3 demo/run_demo.py", options: { fontFace: MONO, color: K.teal, fontSize: 15, breakLine: true } },
      { text: "Team ActionGuard · IIIT Lucknow", options: { color: HX.soft, fontSize: 14 } },
    ], { x: L, y: 4.95, w: 7, h: 1.6, paraSpaceAfter: 4 });
    circle(s, 8.85, 1.75, 3.6, HX.panel, { line: HX.panelLine });
    await icon(s, "FaShieldHalved", HX.teal, 9.85, 2.75, 1.6);
    s.addNotes("Thank you for listening. To sum up in one sentence: ActionGuard lets AI agents be useful without being trusted blindly, because every action is checked, explained and recorded. The whole system runs with nothing but Python, so you can try it with the two commands shown here. We're happy to take your questions, and we can rerun any scenario of the demo live, show the policy file, or walk through the code.");
  }

  await pres.writeFile({ fileName: OUT });
  // apply_theme.js resolves pptxgenjs/jszip via NODE_PATH; point it at this folder's node_modules.
  process.env.NODE_PATH = path.join(__dirname, "node_modules");
  require("module").Module._initPaths();
  const { applyTheme } = require(path.join(SKILL, "scripts", "apply_theme.js"));
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
}

build().catch((e) => { console.error(e); process.exit(1); });
