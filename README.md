# research-core

[Español](README.es.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-stdlib%20only-informational)

```mermaid
flowchart TD
    P([Paper PDF]) --> M["Convert to Markdown<br/>and check for gaps"]
    M --> D["Select quotes and draft<br/>Slidev slides with footnotes"]
    D --> V["verify_citations.py<br/>Check quotes and sources"]
    M -->|Source text| V
    V -->|Errors| F["Fix the slides or citations"]
    F --> V
    V -->|Checks pass| H["Review claims and<br/>equations against the PDF"]
    H --> S(["slides.md"])
    S -.-> E(["Export to PDF"])

    classDef source fill:#e0e7ff,stroke:#6366f1,color:#1e1b4b
    classDef core fill:#115e59,stroke:#0f766e,color:#ffffff
    classDef output fill:#ccfbf1,stroke:#0d9488,color:#134e4a
    classDef optional fill:#fef3c7,stroke:#b45309,color:#78350f,stroke-dasharray:5 4
    class P source
    class V core
    class S output
    class E optional
```

A kit of rules and automatic checks for working with AI assistants
(Claude, Cursor, Copilot, etc.) on a research project, such as a thesis or
a paper, without made-up information.

## The problem it solves

AI assistants are very good at putting together summaries and presentations of
scientific papers. They also make up citations, figures and results with complete
confidence, and at a glance a fake citation looks just like a real one.

research-core adds an automatic verification step: before you trust something
the assistant wrote, a script compares each quote, word for word, against the
original paper.

## Example

Four errors typical of an assistant that hallucinates evidence were
deliberately inserted into a real presentation. The checker caught all four:

| Injected error | Caught |
|---|---|
| A made-up figure, with nothing similar in the source | ✅ |
| A real quote with one word changed | ✅ (and it shows the correct text next to it) |
| A footnote without its reference | ✅ |
| A citation to an undeclared source | ✅ |

The goal is not to trust the assistant: it is to be able to check it.

## How it works

- It installs with a single command inside any research project, with no need
  for the internet or external packages.
- It sets simple rules (when to ask, when not to make things up, when to
  verify) that work with any AI assistant.
- It protects results already used in the thesis: once a number makes it into
  the final document, the file that produced it is "frozen" and can't be
  changed by mistake.
- It automatically verifies that the quotes, figures and claims in each
  presentation really exist in the original paper.
- It reads scanned papers with its own OCR step: every page is read twice in
  different ways, and words where the readings disagree are flagged. Quotes from
  OCR text are listed separately so you can compare them with the PDF.
- It handles whole books by page range, and checks that a quote is on the page
  it cites.

## Install

```bash
python install.py /path/to/project --tools claude
```

To update, add `--update`. It keeps files you added or changed in `.agent/`. If a
file changed on both sides, it stops without touching anything and lets you
choose: `--conflicts keep` (keep yours) or `--conflicts replace`.

Converting PDFs needs `pdftotext`, `pdfinfo` and `pdfimages` (Poppler or MiKTeX).
Scanned pages also need `pdftoppm` and
[Tesseract](https://github.com/tesseract-ocr/tesseract). On Windows:

```powershell
winget install --id UB-Mannheim.TesseractOCR
```

Run the tests with `python -m unittest discover -s tests`.

## Origin

The core ideas come from
[ai-workspace-framework-core](https://github.com/matiaszaldarriaga/ai-workspace-framework-core),
by Matías Zaldarriaga (IAS Princeton), adapted here for individual work and
with the automatic checkers added.

## License

[MIT](LICENSE).
