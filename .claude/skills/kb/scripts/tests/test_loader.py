from __future__ import annotations

from kb.config import scope_for
from kb.loader import chunk_markdown, parse_markdown

SAMPLE = """---
type: plan
status: active
---

# Title

Intro paragraph.

## Section A

Body A with `code` and a list:

- one
- two

```python
# not a heading
print("hello")
```

## Section B

Body B.

### Nested

Nested body.
"""


def test_frontmatter_is_parsed_and_excluded() -> None:
    metadata, sections = parse_markdown(SAMPLE)
    assert metadata == {"type": "plan", "status": "active"}
    assert sections[0].heading_path == "Title"
    assert sections[0].text.startswith("# Title")


def test_heading_hierarchy_and_fenced_code() -> None:
    _, sections = parse_markdown(SAMPLE)
    paths = [section.heading_path for section in sections]
    assert paths == [
        "Title",
        "Title / Section A",
        "Title / Section B",
        "Title / Section B / Nested",
    ]


def test_section_line_ranges_cover_real_content() -> None:
    _, sections = parse_markdown(SAMPLE)
    lines = SAMPLE.split("\n")
    for section in sections:
        assert section.text.strip()
        assert section.text == "\n".join(lines[section.start_line - 1 : section.end_line])
        assert lines[section.start_line - 1].strip()


def test_chunk_line_ranges_are_within_document_bounds() -> None:
    body = "# Doc\n\n" + "\n\n".join(
        f"Paragraph {index} " + ("lorem ipsum " * 120) for index in range(6)
    )
    chunks = chunk_markdown(body, chunk_size=120, chunk_overlap=20)
    lines = body.split("\n")
    assert len(chunks) > 1
    previous_start = 0
    for chunk in chunks:
        assert chunk.text in body
        assert chunk.heading_path == "Doc"
        assert 1 <= chunk.line_start <= chunk.line_end <= len(lines)
        assert chunk.line_start >= previous_start
        previous_start = chunk.line_start


def test_chunk_overlap_is_non_zero() -> None:
    body = "# Doc\n\n" + "\n\n".join("word " * 400 for _ in range(4))
    chunks = chunk_markdown(body, chunk_size=120, chunk_overlap=20)
    assert len(chunks) > 1
    assert chunks[0].line_end >= chunks[1].line_start


def test_scope_mapping() -> None:
    assert scope_for("AGENTS.md") == "root"
    assert scope_for("docs/README.md") == "docs"
    assert scope_for("docs/product/flows/dpop.md") == "product"
    assert scope_for("docs/internals/guides/audit-logging.md") == "internals"
    assert scope_for("docs/project/plans/active/x.md") == "project-active"
    assert scope_for("docs/project/plans/archive/x.md") == "project-archive"
    assert scope_for("docs/project/vapt/x.md") == "project-vapt"
    assert scope_for("docs/project/analysis/saml/x.md") == "project-analysis"
    assert scope_for("docs/project/other.md") == "project"
