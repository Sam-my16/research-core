# Paper decks with Slidev

[Español](README.es.md)

A system for turning a paper into explanatory slides where **every claim is
backed by a verifiable verbatim quote**.

The full contract is in `workflows/paper-slides.md`. This is the operational
reference.

## Flow

```
paper.pdf  ──(markitdown)──>  paper.md  ──(agent)──>  slides.md
                                  │                        │
                                  └──────── checker ───────┘
```

Conversion is optional: if you already have the `.md` files, they are the real input.

## Commands

Audit existing conversions (detects empty or truncated files):

```bash
python .agent/scripts/ingest_paper.py --check Papers/Papers_Markdown
```

Convert a new PDF:

```bash
python .agent/scripts/ingest_paper.py Papers/new.pdf -o Papers/Papers_Markdown
```

`markitdown` is optional (`pip install markitdown[pdf]`). Scanned pages need
Tesseract; use `--languages spa+eng` for other languages. Keep the `.ocr.json`
file next to its `.md`: the checker rejects OCR text without it.

Verify a deck (required before considering it finished):

```bash
python .agent/scripts/verify_citations.py Papers/decks/<id>/slides.md
```

Preview and export:

```bash
npx @slidev/cli Papers/decks/<id>/slides.md
python .agent/scripts/export_deck.py Papers/decks/<id>/slides.md
```

`npx` saves you from installing Slidev for each deck. PDF export needs
Playwright, which you can install from the same script if it fails:

```bash
python .agent/scripts/export_deck.py Papers/decks/<id>/slides.md --install-deps
```

## Syntax aids (optional, installed once)

They cover **how a slide is written**. They don't replace the checker: the
contract on what the deck may say is still in `workflows/paper-slides.md`.

**Slidev skill** — makes the syntax reference (layouts, animations, columns,
code highlighting, export) available to the agent:

```bash
npx skills add slidevjs/slidev -g --copy -y -a claude-code -a codex
```

This is a **per-user** installation, not per project: that's the `-g`. Without it,
copies are installed in every repo and clutter the working tree. A skill runs with
the agent's permissions, so read it before using it.

**VS Code extension** — preview of the deck next to the editor:

```bash
code --install-extension antfu.slidev
```

**MCP server** — lets the agent inspect the deck that is being rendered:

```bash
claude mcp add --transport http --scope user slidev http://localhost:3030/__mcp
```

It only connects while the development server is running
(`npx @slidev/cli <deck>/slides.md`). With the deck off, `claude mcp list`
shows `ConnectionRefused`: that is expected, not a broken installation.

## Directory convention

```
Papers/
├── *.pdf                  # originals
├── Papers_Markdown/       # conversions (source of truth for quotes)
└── decks/
    └── <id>/
        └── slides.md
```

The `<id>` is short and stable: `lee1994`, `zhang2017`, `barrachina2023-impact`.

## Reading the checker's report

The report is in Spanish:

```
citas verificadas literalmente : 25    <- respaldadas, exactas
ecuaciones transcritas         : 1     <- requieren TU chequeo contra el PDF
marcado como no reportado      : 1     <- el paper no lo dice; es válido
errores                        : 0
avisos                         : 2
```

In order: quotes verified verbatim (backed, exact); transcribed equations, which
need YOU to check them against the PDF; marked as not reported (the paper doesn't
say it, which is valid); errors; and warnings.

**Errors** (`errores`) block. **Warnings** (`avisos`) are reviewed one by one: a bullet
with your own interpretation and no quote triggers a warning, and that's fine; a claim
about the paper with no quote is a real problem.

When a quote fails, the report shows the most similar fragment of the source
next to it. If the true text appears there with a different word, someone
altered the quote:

```
[3] cita NO encontrada literalmente en 'lee1994':
     buscado: "four-look SA R data is slightly better in classification..."
     lo mas parecido en la fuente: "...ok sa r data is much better in classification..."
```

If it says `no hay nada parecido en la fuente` (nothing similar in the source), the
claim was made up.

## Testing that the checker works

Once per project: change one word in a quote that passes, run the checker and
confirm that it fails. Then undo the change.

A checker you have never seen fail isn't protecting you from anything.
