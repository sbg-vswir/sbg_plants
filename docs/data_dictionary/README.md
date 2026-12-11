# Documentation site sources

Two kinds of page:

**Written by hand** (edit the markdown directly), in `docs/source/pages/`:

```
overview.md                 vision, features, team, current and planned datasets
contribute/index.md         how to contribute
contribute/request.md       contribution request
access/*.md                 web app, Python, R
```

**Generated from YAML** in this folder (edit the YAML, never the generated pages):

```
index.yaml                  dictionary sections and the tables in each
tables/<table>.yaml         one Frictionless Table Schema per database table
enums.yaml                  every controlled vocabulary and what each value means
bundle.yaml                 the submission files, and columns that exist only in them
campaigns/<campaign>.yaml   caveats and processing scripts per campaign (copy _template.yaml)
schema_figure.svg           table diagram (a copy; replace when the figure changes)
ingestion_figure.svg        submission files diagram (same)
generate_pages.py           builds the pages; Sphinx runs it automatically
static/dictionary.css       styling
dictionary_tools.py         check the YAML against the SQL | export Frictionless JSON
OPEN_QUESTIONS.md           problems found while drafting
```

## See how it looks

Needs the packages in `docs/requirements.txt`. On Windows keep the virtualenv at a short path.

```bash
python generate_pages.py preview --work "$TEMP/dd_preview"
```

Then open `$TEMP/dd_preview/html/index.html`.

## Fields on each column

Standard Frictionless: `name`, `type`, `title`, `description`, `constraints.required`. Example values are
not kept here; the schema diagram's popups use real rows from `table_examples.json` (`make_table_examples.py`).
Added by us:

| key | meaning |
|---|---|
| `enum` | name of the vocabulary in `enums.yaml` (expanded to `constraints.enum` on export) |
| `units` | unit of measure, if any |
| `provided_by` | `provider` (you submit it), `system` (database generates it) or `pipeline` (SBG processing produces it) |
| `bundle_column` | where a provider supplies it when that differs from the column name |
| `review` | `todo` needs the author, `draft` was written by Claude and needs a read, `reviewed` is done |

## Everyday use

Run from this folder (needs `pip install pyyaml frictionless`):

```bash
python dictionary_tools.py check          # YAML vs SQL drift, and how much is still todo
python dictionary_tools.py check --todo   # list every column / enum value still todo
python dictionary_tools.py export         # valid Frictionless JSON into build/
```

`check` fails (exit 1) when a column, type, required flag, key or enum value in the SQL
differs from the YAML. Run it after any change to `schema/plants_v5_*.sql` and when adding
enum values with `schema/add_enum_values.py`.

To check against SQL kept somewhere else (for example `main`'s copy while this branch is behind),
set `DD_SCHEMA_DIR` to the folder holding `plants_v5_tables.sql` and `plants_v5_types.sql`.

`bootstrap` was the one-time first draft from the SQL. It refuses to overwrite existing
files, because that would erase your descriptions.

## Adding a column or table

1. Change the SQL. 2. Add the column to `tables/<t>.yaml` (same order as the SQL) with a
description. 3. If it is a new enum, add it to `enums.yaml`. 4. `python dictionary_tools.py check`.
