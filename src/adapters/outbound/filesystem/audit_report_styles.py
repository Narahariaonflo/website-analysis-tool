"""Embedded CSS for printable audit HTML reports."""

AUDIT_REPORT_CSS = """
:root {
  --paper: #f7f4ee;
  --ink: #1c2a3a;
  --muted: #5a6570;
  --rule: #d9d2c4;
  --seal: #8b3a2a;
  --focus: #3d5a80;
  --font-display: "Besley", "Palatino Linotype", Palatino, serif;
  --font-body: "Public Sans", "Segoe UI", sans-serif;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 2rem 1.5rem 3rem;
  background: var(--paper);
  color: var(--ink);
  font-family: var(--font-body);
  font-size: 15px;
  line-height: 1.55;
}
.sheet { max-width: 48rem; margin: 0 auto; }
.cover {
  border-bottom: 2px solid var(--ink);
  padding-bottom: 1.5rem;
  margin-bottom: 2rem;
}
.cover h1 {
  font-family: var(--font-display);
  font-size: 2rem;
  font-weight: 700;
  margin: 0 0 0.5rem;
}
.cover .meta { color: var(--muted); font-size: 0.9rem; }
h2 {
  font-family: var(--font-display);
  font-size: 1.35rem;
  margin: 2rem 0 0.75rem;
  border-bottom: 1px solid var(--rule);
  padding-bottom: 0.25rem;
}
h3 { font-size: 1.05rem; margin: 1.25rem 0 0.5rem; }
p { margin: 0.5rem 0; }
ul { margin: 0.4rem 0 0.8rem 1.2rem; }
table.scores {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.92rem;
  margin: 0.75rem 0;
}
table.scores th, table.scores td {
  border-bottom: 1px solid var(--rule);
  padding: 0.45rem 0.35rem;
  text-align: left;
  vertical-align: top;
}
.verdict {
  border-left: 3px solid var(--seal);
  padding-left: 0.75rem;
  margin: 0.75rem 0;
}
.finding {
  border: 1px solid var(--rule);
  padding: 0.75rem 1rem;
  margin: 0.75rem 0;
  background: #fffefb;
}
.finding .sev { font-weight: 600; text-transform: capitalize; }
.tag {
  display: inline-block;
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  color: var(--muted);
  margin-right: 0.5rem;
}
.finding img {
  max-width: 100%;
  height: auto;
  border: 1px solid var(--rule);
  margin-top: 0.5rem;
}
details { margin-top: 0.35rem; }
details summary { cursor: pointer; color: var(--focus); }
.rec { margin: 0.5rem 0; padding-left: 0.5rem; border-left: 2px solid var(--rule); }
@page { margin: 18mm; }
@media print {
  body { padding: 0; }
  .finding { break-inside: avoid; }
}
"""

GOOGLE_FONTS_LINK = (
    "https://fonts.googleapis.com/css2?"
    "family=Besley:wght@500;700&family=Public+Sans:wght@400;500;600&display=swap"
)