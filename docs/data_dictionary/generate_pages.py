#!/usr/bin/env python3
"""Turn the YAML files in this folder into pages of the documentation site.

Sphinx runs this automatically (see docs/source/conf.py), so a normal docs build is enough.

    preview --work DIR     build the whole site into DIR/html, to look at it locally

Requires pyyaml; `preview` also needs the packages in docs/requirements.txt.
"""
from __future__ import annotations

import argparse
import collections
import csv
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DOCS_SOURCE = REPO / "docs" / "source"
# example popups on the schema diagram: cols (one line per field) or rows (like the table itself)
POPUP_LAYOUT = os.environ.get('DD_POPUP_LAYOUT', 'rows')
SHORT_ENUM_MAX = 8  # list the values next to the column when an enum has at most this many

# ─────────────────────────────────────────────────────────────────────────────
# loading
# ─────────────────────────────────────────────────────────────────────────────


def _load(p: Path):
    return yaml.safe_load(p.read_text(encoding="utf-8"))


class Dict:
    def __init__(self):
        self.index = _load(HERE / "index.yaml")
        self.enums = _load(HERE / "enums.yaml")
        self.bundle = _load(HERE / "bundle.yaml")["files"]
        self.tables = {p.stem: _load(p) for p in (HERE / "tables").glob("*.yaml")}
        self.table_section = {t: s for s in self.index["sections"] for t in s["tables"]}

    def evals(self, ename):
        return [v if isinstance(v, str) else v["value"] for v in self.enums[ename]["values"]]


# ─────────────────────────────────────────────────────────────────────────────
# small helpers
# ─────────────────────────────────────────────────────────────────────────────


def esc(s) -> str:
    """Make text safe inside a table cell."""
    return str(s).replace("\n", " ").replace("|", "\\|").strip()


def code(s) -> str:
    return "`" + str(s).replace("`", "'") + "`"


# link text must stay plain: nested backticks break {ref}
def table_ref(t: str, text: str | None = None) -> str:
    return "{ref}`" + (text or t) + f" <table-{t}>`"


def enum_ref(e: str) -> str:
    return "{ref}`" + e + f" <enum-{e}>`"


def list_table(header: list[str], rows: list[list[str]], cls: str, widths: str, title: str = "") -> str:
    # the title becomes the table's caption, shown across its top
    out = [("```{list-table} " + title).rstrip(), f":class: {cls}", f":widths: {widths}", ":header-rows: 1", ""]
    for row in [header] + rows:
        for i, cell in enumerate(row):
            out.append(("* - " if i == 0 else "  - ") + cell)
    out.append("```")
    return "\n".join(out)


def md_text(s) -> str:
    """Escape a value so it shows literally inside inline HTML."""
    s = html.escape(str(s), quote=False)
    for ch in "\\`*_[]|$":
        s = s.replace(ch, "\\" + ch)
    return s


def anchor(name: str) -> str:
    return f'<span class="dd-anchor" id="{name}"></span>'


def enum_cell(D: Dict, ename: str) -> str:
    vals = D.evals(ename)
    if len(vals) <= SHORT_ENUM_MAX:
        return f"{enum_ref(ename)}: " + ", ".join(code(v) for v in vals)
    return f"{enum_ref(ename)} ({len(vals)} values)"


# ─────────────────────────────────────────────────────────────────────────────
# pages
# ─────────────────────────────────────────────────────────────────────────────

PK_CHIP = '<span class="dd-key dd-pk" title="Primary key">PK</span>'
FK_LEGEND = '<span class="dd-key dd-fk">FK</span>'


def key_chips(D: Dict, t: str, name: str) -> str:
    tab = D.tables[t]
    chips = [PK_CHIP] if name in tab.get("primaryKey", []) else []
    for fk in tab.get("foreignKeys", []):
        if name in fk["fields"]:
            ref = fk["reference"]
            target = ref["resource"]
            rc = ref["fields"][fk["fields"].index(name)]
            # section pages all sit in one folder; Sphinx turns "_" into "-" in anchor ids
            href = f"{D.table_section[target]['id']}.html#table-{target.replace('_', '-')}"
            chips.append(f'<a class="dd-key dd-fk" href="{href}" title="Foreign key to {target}.{rc}">FK</a>')
    return " ".join(chips)


def type_cell(f: dict) -> str:
    typ = f["type"]
    if f.get("units"):
        typ += f'<br><span class="dd-units">{html.escape(str(f["units"]))}</span>'
    return typ


def table_caption(D: Dict, t: str) -> str:
    """One plain line of facts about a table, shown above its column table.

    Raw HTML rather than a list-table caption: Sphinx confuses captioned tables with the section labels."""
    y = D.tables[t]
    e = html.escape
    items = ["One row " + e(y["grain"].removeprefix("One row ").rstrip("."))]
    if y.get("bundle_file"):
        items.append(f"Submitted in {e(y['bundle_file'])}")
    linked = []
    for fk in y.get("foreignKeys", []):
        r = fk["reference"]["resource"]
        if r not in linked:
            linked.append(r)
    if linked:
        # section pages share one folder; Sphinx turns "_" into "-" in anchor ids
        items.append("Links to " + ", ".join(
            f'<a href="{D.table_section[r]["id"]}.html#table-{r.replace("_", "-")}">{r}</a>'
            if r in D.tables else r for r in linked))
    if y.get("uniqueKeys"):
        items.append("Unique by " + " · ".join(" + ".join(e(c) for c in u) for u in y["uniqueKeys"]))
    return '<p class="dd-tableinfo">' + " · ".join(items) + "</p>"


def table_block(D: Dict, t: str) -> str:
    y = D.tables[t]
    rows = []
    for f in y["fields"]:
        chips = key_chips(D, t, f["name"])
        rows.append([
            anchor(f"col-{t}-{f['name']}") + code(f["name"]) + (" " + chips if chips else ""),
            esc(f.get("description") or "—"),
            type_cell(f),
            "Yes" if f.get("constraints", {}).get("required") else "No",
            enum_cell(D, f["enum"]) if f.get("enum") else "",
        ])
    parts = [f"(table-{t})=", f"## {y['title']} (`{t}`)", "", y["description"], ""]
    if y.get("notes"):
        parts += [y["notes"], ""]
    parts += [table_caption(D, t), "",
              list_table(["Column", "Definition", "Type", "Required", "Allowed values"], rows,
                         "dd-schema", "24 37 10 8 21"), ""]
    for name, width, caption in TABLE_FIGURES.get(t, []):
        parts += [f"```{{figure}} /_static/dictionary/{name}", f":width: {width}", ":align: center", "",
                  caption, "```", ""]
    return "\n".join(parts)


# figures shown at the bottom of a table's section: files in docs/source/_static/dictionary/
TABLE_FIGURES = {
    "plot": [("plot_methods.svg", "60%", f"The four {enum_ref('PLOT_method')} values.")],
    "plot_raster_intersect": [("extraction_methods.svg", "50%",
                               "The same crown outline on a pixel grid. Shaded pixels are the ones kept for the "
                               "plot: with internal centroids, only pixels whose centres fall inside; with full "
                               "intersection, every pixel the outline touches.")],
}


def section_page(D: Dict, sec: dict) -> str:
    lines = [f"(section-{sec['id']})=", f"# {sec['title']}", "", sec["description"], "",
             "On this page: " + ", ".join(table_ref(t) for t in sec["tables"]) + ".", "",
             f"{PK_CHIP} primary key (identifies the row) · {FK_LEGEND} points to another table (click to follow)",
             ""]
    lines += [table_block(D, t) for t in sec["tables"]]
    return "\n".join(lines)


def vocab_page(D: Dict) -> str:
    used_by: dict[str, list[tuple[str, str]]] = {e: [] for e in D.enums}
    for s in D.index["sections"]:
        for t in s["tables"]:
            for f in D.tables[t]["fields"]:
                if f.get("enum"):
                    used_by[f["enum"]].append((t, f["name"]))
    lines = ["---", "tocdepth: 1", "---", "", "(vocabularies)=", "# Controlled vocabularies", "",
             "Many columns only accept values from a fixed list. Below is each list, what its values mean, and "
             "which columns use it. The lists will grow as new campaigns are added. If you would like to "
             "contribute data and a value your dataset needs is missing, please still get in touch: new values "
             "can be added.", "",
             "Jump to: " + ", ".join(enum_ref(e) for e in D.enums) + ".", ""]
    for e, d in D.enums.items():
        vals = d["values"]
        lines += [f"(enum-{e})=", f"## {code(e)}", "", d.get("description") or "", ""]
        if used_by[e]:
            lines += ["**Used by:** " + ", ".join(table_ref(t, f"{t}.{c}") for t, c in used_by[e]), ""]
        if e == "TAXA":
            names = ", ".join(html.escape(v) for v in vals)
            lines += [f"<details class=\"dd-details\"><summary>{len(vals)} accepted names (click to expand)"
                      f"</summary><p>{names}</p></details>", ""]
            continue
        rows = [[code(v["value"]), esc(v.get("description") or "—")] for v in vals]
        lines += [list_table(["Value", "Meaning"], rows, "dd-vocab", "35 65"), ""]
    return "\n".join(lines)


def submit_page(D: Dict) -> str:
    lines = ["(submission-files)=", "# Submission files", "",
             f"Data is submitted as a bundle of up to {len(D.bundle)} files; include only what is new. Each file "
             "feeds one or more tables. This page lists, file by file, the columns you provide. Columns the "
             "database generates for you (such as row ids) are not listed.", "",
             "## How the files link together", "",
             "Click a file name, a column or a list name to jump to its description.", "",
             "```{raw} html", ":file: ../../_generated/ingestion_figure.html", "```", "",
             "## The files", ""]
    rows = [["{ref}`" + b["file"] + " <file-" + b["file"].replace(".", "-") + ">`",
             ", ".join(table_ref(t) for t in b["tables"]),
             ", ".join(code(c) for c in b["primary_key"])] for b in D.bundle]
    lines += [list_table(["File", "Fills tables", "One row is identified by"], rows, "dd-vocab", "25 30 45"), ""]
    for b in D.bundle:
        fname = b["file"]
        lines += [f"(file-{fname.replace('.', '-')})=", f"### {code(fname)}", "", b["description"], ""]
        excluded = set(b.get("exclude_columns", []))
        aon = set(b.get("all_or_none", []))
        seen: dict[str, list] = {}
        for t in b["tables"]:
            for f in D.tables[t]["fields"]:
                if f.get("provided_by") != "provider" or f["name"] in excluded:
                    continue
                seen.setdefault(f["name"], []).append((t, f))
        rows = []
        for name, uses in seen.items():
            f = uses[0][1]
            req = "All or none" if name in aon else ("Yes" if f.get("constraints", {}).get("required") else "No")
            rows.append([
                anchor(f"f-{fname}-{name}") + (esc(f["bundle_column"]) if f.get("bundle_column") else code(name)),
                esc(f.get("description") or "—"),
                req,
                enum_cell(D, f["enum"]) if f.get("enum") else "",
                ", ".join(table_ref(t) for t, _ in uses),
            ])
        for x in b.get("extra_columns", []):
            req = "All or none" if x["name"] in aon else ("Yes" if x.get("required") else "No")
            rows.append([anchor(f"f-{fname}-{x['name']}") + code(x["name"]), esc(x.get("description", "")), req, "",
                         "*(this file only)*"])
        lines += [list_table(["Column", "Definition", "Required", "Allowed values", "Goes into"], rows,
                             "dd-schema", "20 36 9 20 15"), ""]
        if aon:
            lines += [f"*All or none:* {', '.join(code(c) for c in b['all_or_none'])} must either all be "
                      "filled in or all be blank. A sample with no measurement leaves them all blank.", ""]
    return "\n".join(lines)


def schema_page() -> str:
    return "\n".join([
        "(how-tables-fit)=", "# Schema overview", "",
        "## How the tables fit together", "",
        "A schema sets how a database is organised: its tables, their columns, and how the tables connect. "
        "The PLANTS schema links field trait measurements to airborne imaging spectroscopy, with plot geometry "
        "as the bridge between them.", "",
        "Hover over a table name to see example rows from a real plot. Click a table name, a column or a list "
        "name to open its documentation.", "",
        "```{raw} html", ":file: ../../_generated/schema_figure.html", "```", ""])


def index_page(D: Dict) -> str:
    lines = ["# Data dictionary", "",
             "Every table, column and controlled vocabulary of the database (schema `vswir_plants`).", "",
             "```{toctree}", ":maxdepth: 2", ":hidden:", ""]
    lines += ["schema"] + [f"sections/{s['id']}" for s in D.index["sections"]]
    lines += ["vocabularies", "```", "",
              "- **{ref}`Schema overview <how-tables-fit>`**: how the tables connect."]
    for s in D.index["sections"]:
        lines.append(f"- **{{ref}}`{s['title']} <section-{s['id']}>`**: " +
                     ", ".join(table_ref(t) for t in s["tables"]))
    lines += ["- **{ref}`Controlled vocabularies <vocabularies>`**: every list of allowed values and what each means.", ""]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# clickable figures
# ─────────────────────────────────────────────────────────────────────────────

SVG_TEXT = re.compile(r"<text ([^>]*)>([^<]*)</text>")


def link_figure(svg: str, title_size: str, title_url, column_url, type_url) -> str:
    """Wrap box titles, column names and list names in links. Relies on each box being drawn title first."""
    box = None

    def wrap(m):
        nonlocal box
        size = re.search(r'font-size="([\d.]+)"', m.group(1))
        size = size.group(1) if size else ""
        word, url = html.unescape(m.group(2)), None
        if size == title_size:
            box = word
            url = title_url(word)
        elif box and size == "10":
            url = column_url(box, word)
        elif box and size == "8":
            url = type_url(word)
        return f'<a class="dd-svg-link" href="{url}">{m.group(0)}</a>' if url else m.group(0)

    svg = SVG_TEXT.sub(wrap, svg)
    # scale to the page instead of a fixed pixel size
    svg = re.sub(r'(<svg [^>]*?) width="\d+" height="\d+"', r"\1", svg, count=1)
    return '<div class="dd-figure">\n' + "\n".join(line for line in svg.splitlines() if line.strip()) + "\n</div>\n"


def schema_figure(D: Dict) -> str:
    """For pages/dictionary/schema.html."""
    def table_url(t):
        return f"sections/{D.table_section[t]['id']}.html#table-{t.replace('_', '-')}" if t in D.tables else None

    def column_url(t, c):
        if t in D.tables and any(f["name"] == c for f in D.tables[t]["fields"]):
            return f"sections/{D.table_section[t]['id']}.html#col-{t}-{c}"
        return None

    def type_url(w):
        return f"vocabularies.html#enum-{w.lower().replace('_', '-')}" if w in D.enums else None

    fig = link_figure((HERE / "schema_figure.svg").read_text(encoding="utf-8"), "11.5", table_url, column_url, type_url)
    return fig + example_popups(D)


def _show(v) -> str:
    """Short display form of one example value."""
    if isinstance(v, list):
        head = ", ".join(f"{x:.4g}" for x in v[:3])
        return f"[{head}, …] ({len(v)} values)"
    if isinstance(v, bool):
        return str(v).upper()
    s = str(v)
    try:
        if "." in s and len(s) > 9:
            s = f"{float(s):.6g}"
    except ValueError:
        pass
    return s if len(s) <= 34 else s[:20] + "…" + s[-10:]


def example_popups(D: Dict) -> str:
    """Hovering a table title on the schema diagram shows real example rows (table_examples.json)."""
    p = HERE / "table_examples.json"
    if not p.exists():
        return ""
    ex = json.loads(p.read_text(encoding="utf-8"))
    pops = {}
    for t, rows in ex["tables"].items():
        if t not in D.tables or not rows:
            continue
        def cell(r, c):
            return html.escape(_show(r[c])) if r[c] not in ("", None) else "<i>blank</i>"
        if POPUP_LAYOUT == "rows":  # like the table itself: one column per field, one line per row
            head = "<tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in rows[0]) + "</tr>"
            body = "".join("<tr>" + "".join(f"<td>{cell(r, c)}</td>" for c in rows[0]) + "</tr>" for r in rows)
            cls = "dd-pop-rows"
        else:  # one line per field, one column per row
            head = "<tr><th>column</th>" + "".join(f"<th>row {i + 1}</th>" for i in range(len(rows))) + "</tr>"
            body = "".join(f"<tr><td>{html.escape(c)}</td>" + "".join(f"<td>{cell(r, c)}</td>" for r in rows) +
                           "</tr>" for c in rows[0])
            cls = "dd-pop-cols"
        pops[t.replace("_", "-")] = (f"<div class='dd-pop-title'>{t}</div><table class='{cls}'>{head}{body}</table>")
    note = (f"Example from {html.escape(ex['source'])}. Ids such as plot_id are illustrative; "
            "the database assigns them.")
    return f"""<div id="dd-pop" class="dd-pop" hidden></div>
<script>
(function () {{
  const pops = {json.dumps(pops)};
  const note = {json.dumps(note)};
  const box = document.getElementById('dd-pop');
  function place(e) {{
    const pad = 16, w = box.offsetWidth, h = box.offsetHeight;
    let x = e.clientX + pad, y = e.clientY + pad;
    if (x + w > innerWidth - 8) x = Math.max(8, e.clientX - w - pad);
    if (y + h > innerHeight - 8) y = Math.max(8, innerHeight - h - 8);
    box.style.left = x + 'px'; box.style.top = y + 'px';
  }}
  document.querySelectorAll('.dd-figure a.dd-svg-link').forEach(function (a) {{
    const m = (a.getAttribute('href') || '').match(/#table-(.+)$/);
    if (!m || !pops[m[1]]) return;
    a.addEventListener('mouseenter', function (e) {{
      box.innerHTML = pops[m[1]] + '<div class="dd-pop-note">' + note + '</div>';
      box.hidden = false; place(e);
    }});
    a.addEventListener('mousemove', place);
    a.addEventListener('mouseleave', function () {{ box.hidden = true; }});
  }});
}})();
</script>
"""


def ingestion_figure(D: Dict) -> str:
    """For pages/contribute/files.html."""
    files = {b["file"]: b for b in D.bundle}

    def file_url(f):
        return f"#file-{f.replace('.', '-').replace('_', '-')}" if f in files else None

    def column_url(f, c):
        if f not in files:
            return None
        names = {x["name"] for x in files[f].get("extra_columns", [])}
        names |= {x["name"] for t in files[f]["tables"] for x in D.tables[t]["fields"]
                  if x.get("provided_by") == "provider" and x["name"] not in files[f].get("exclude_columns", [])}
        return f"#f-{f}-{c}" if c in names else file_url(f)

    def type_url(w):
        return f"../dictionary/vocabularies.html#enum-{w.lower().replace('_', '-')}" if w in D.enums else None

    return link_figure((HERE / "ingestion_figure.svg").read_text(encoding="utf-8"), "12", file_url, column_url, type_url)


# ─────────────────────────────────────────────────────────────────────────────
# campaign pages
# ─────────────────────────────────────────────────────────────────────────────


def plot_list(spec: dict) -> list[str]:
    """Counts by reason, and a download of the full list; both come from the CSV."""
    with open(HERE / "campaigns" / spec["file"], encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    counts = collections.Counter(r["reason"] for r in rows)
    lines = [f"**{spec['title']}**\\", spec["intro"], ""]
    lines += [f"- {reason}: {n:,} plots" for reason, n in counts.most_common()]
    lines += ["", "{download}`Download the list of " + f"{len(rows):,} plots (CSV) "
              + f"<../../../data_dictionary/campaigns/{spec['file']}>`", ""]
    return lines


def campaign_pages() -> dict[str, str]:
    camps = {p.stem: _load(p) for p in sorted((HERE / "campaigns").glob("*.yaml")) if not p.stem.startswith("_")}
    pages = {}
    index = ["# Campaign notes", "",
             "What to know before using each campaign's data: caveats, data left out, open problems and the "
             "scripts used to prepare it.", "", "```{toctree}", ":maxdepth: 1", ""]
    index += list(camps) + ["```", ""]
    pages["index"] = "\n".join(index)
    for key, c in camps.items():
        # rubrics are small headings that never appear in the sidebar
        lines = [f"# {c['title']}", "", c["summary"], ""]
        for sec in c.get("sections") or []:
            lines += [f"```{{rubric}} {sec['heading']}", "```", ""]
            for n in sec.get("notes") or []:
                tag = f' <span class="dd-tag">{n["status"]}</span>' if n.get("status") else ""
                issue = f" [GitHub issue]({n['issue']})" if n.get("issue") else ""
                lines += [f"**{n['title']}**{tag}\\", n["detail"] + issue, ""]
            if sec.get("plot_list"):
                lines += plot_list(sec["plot_list"])
        if not c.get("sections"):
            lines += ["```{rubric} Notes and caveats", "```", "", "None recorded yet.", ""]
        lines += ["```{rubric} Processing scripts", "```", ""]
        if c.get("scripts"):
            lines += [f"- [{x['label']}]({x['url']})" for x in c["scripts"]]
        else:
            lines += ["Not linked yet."]
        pages[key] = "\n".join(lines) + "\n"
    return pages


def write_pages(source: Path) -> None:
    """Write all generated pages into the Sphinx source folder."""
    D = Dict()
    out = {f"pages/dictionary/sections/{s['id']}.md": section_page(D, s) for s in D.index["sections"]}
    out["pages/dictionary/index.md"] = index_page(D)
    out["pages/dictionary/schema.md"] = schema_page()
    out["pages/dictionary/vocabularies.md"] = vocab_page(D)
    out["pages/contribute/files.md"] = submit_page(D)
    out["_generated/schema_figure.html"] = schema_figure(D)
    out["_generated/ingestion_figure.html"] = ingestion_figure(D)
    for key, text in campaign_pages().items():
        out[f"pages/campaigns/{key}.md"] = text
    for rel, text in out.items():
        p = source / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        # leave unchanged files alone so Sphinx only rebuilds what changed
        if not p.exists() or p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preview")
    p.add_argument("--work", required=True)
    work = Path(ap.parse_args().work).resolve()
    if work.exists():
        shutil.rmtree(work)
    cmd = [sys.executable, "-m", "sphinx", "-b", "html", "-q", "-d", str(work / "doctrees"),
           str(DOCS_SOURCE), str(work / "html")]
    print("Running:", " ".join(cmd))
    rc = subprocess.call(cmd)
    if rc == 0:
        print(f"\nOpen: {work / 'html' / 'index.html'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
