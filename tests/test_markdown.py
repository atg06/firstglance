import pytest

from firstglance.markdown import github_slug, parse

pytestmark = pytest.mark.oz("OZ-001")


def test_atx_setext_and_html_headings():
    doc = parse("# Title\n\nSub\n---\n\n<h2 align=\"center\">Centered <b>one</b></h2>\n\n### Third ###\n")
    assert [(h.level, h.text) for h in doc.headings] == [(1, "Title"), (2, "Sub"), (2, "Centered one"), (3, "Third")]


def test_headings_inside_code_are_ignored():
    doc = parse("# Real\n\n```md\n# Not a heading\n```\n\n    # indented code\n")
    assert [h.text for h in doc.headings] == ["Real"]


def test_heading_with_inline_code_keeps_text_for_slug():
    doc = parse("#### `--height` mode\n\n## Respecting `.gitignore`\n")
    assert [h.slug for h in doc.headings] == ["--height-mode", "respecting-gitignore"]


def test_thematic_break_is_not_setext_heading():
    doc = parse("Para\n\n---\n\nMore\n")
    assert doc.headings == []


def test_list_item_followed_by_dashes_is_not_heading():
    doc = parse("- item\n---\n")
    assert doc.headings == []


def test_github_slug_rules():
    assert github_slug("Hello, World!") == "hello-world"
    assert github_slug("C++ & Rust: a tale") == "c--rust-a-tale"
    assert github_slug("Ünïcödé Straße") == "ünïcödé-straße"
    assert github_slug("🚀 Quick start") == "-quick-start"
    assert github_slug("snake_case_name") == "snake_case_name"
    assert github_slug("[Link](http://x) and **bold**") == "link-and-bold"


def test_duplicate_heading_slugs_get_suffixes():
    doc = parse("## Usage\n\n## Usage\n\n## Usage\n")
    assert [h.slug for h in doc.headings] == ["usage", "usage-1", "usage-2"]


def test_links_images_refs_and_html():
    md = """[a](docs/a.md) ![img](i.png "title")
[ref link][r] and [collapsed][]
[![badge](https://img.shields.io/x)](https://ci.example)
<img src="shot.png"
     alt="multi line">
<a href="LICENSE">License</a>
Visit https://example.com/page.
<https://auto.example>

[r]: docs/r.md
[collapsed]: docs/c.md "t"
"""
    doc = parse(md)
    targets = {(l.target, l.is_image) for l in doc.links}
    assert ("docs/a.md", False) in targets
    assert ("i.png", True) in targets
    assert ("docs/r.md", False) in targets
    assert ("docs/c.md", False) in targets
    assert ("https://img.shields.io/x", True) in targets
    assert ("https://ci.example", False) in targets
    assert ("shot.png", True) in targets
    assert ("LICENSE", False) in targets
    assert ("https://example.com/page", False) in targets
    assert ("https://auto.example", False) in targets
    img = next(l for l in doc.links if l.target == "shot.png")
    assert img.text == "multi line" and img.line == 4


def test_links_in_code_and_comments_are_ignored():
    doc = parse("`[x](nope.md)`\n\n```\n[y](nope2.md)\n```\n<!-- [z](nope3.md) -->\n")
    assert doc.links == []
    assert doc.comments[0][0] == "[z](nope3.md)"


def test_fence_with_more_backticks_and_tildes():
    doc = parse("````md\n```\ninner\n```\n````\n~~~python\nx = 1\n~~~\n")
    assert [b.lang for b in doc.code_blocks] == ["md", "python"]
    assert "inner" in doc.code_blocks[0].body


def test_unclosed_fence_runs_to_end():
    doc = parse("# T\n\n```bash\necho hi\n")
    assert doc.code_blocks[0].body == "echo hi\n" or doc.code_blocks[0].body.startswith("echo hi")


def test_html_id_anchors():
    doc = parse('<a name="custom-anchor"></a>\n<div id="Other"></div>\n')
    assert "custom-anchor" in doc.anchors and "other" in doc.anchors


def test_crlf_and_bom():
    doc = parse("\ufeff# Title\r\n\r\ntext\r\n")
    assert doc.headings[0].text == "Title"


def test_inline_code_recorded():
    doc = parse("Run `pip install foo` now.\n")
    assert doc.inline_code == [("pip install foo", 1)]


def test_list_indented_content_is_not_code_block():
    doc = parse("1. Step\n\n    ```bash\n    make\n    ```\n")
    assert all(b.lang != "" or b.fenced for b in doc.code_blocks)


def test_oz001_line_numbers_after_code_block_and_comments():
    code = "\n".join(f"line {i}" for i in range(40))
    text = f"# Title\n\n```\n{code}\n```\n\n<h2>Sec</h2>\n\n<img src=\"a.png\" alt=\"x\">\n[l](x.md) <a href=\"y.md\">y</a>\n"
    doc = parse(text)
    lines = text.split("\n")
    img = next(link for link in doc.links if link.target == "a.png")
    assert lines[img.line - 1].startswith("<img")
    anchor = next(link for link in doc.links if link.target == "y.md")
    assert "<a href" in lines[anchor.line - 1]
    h2 = next(h for h in doc.headings if h.level == 2)
    assert lines[h2.line - 1].startswith("<h2>")
    assert [h.text for h in doc.headings] == ["Title", "Sec"]


def test_oz001_heading_order_with_atx_after_html_heading_and_ref_defs():
    text = "[r]: http://example.com\n\n```\ncode\ncode\n```\n\n<h2>A</h2>\n\n## B\n\n<h3>C</h3>\n"
    doc = parse(text)
    assert [h.text for h in doc.headings] == ["A", "B", "C"]
    assert [h.line for h in doc.headings] == [8, 10, 12]


def test_oz005_midline_unclosed_comment_is_plain_text():
    doc = parse("# T\n\nuse `<!--` to open a comment\n\nplain <!-- text\n\n## After\n\n[x](a.md)\n")
    assert [h.text for h in doc.headings] == ["T", "After"]
    assert any(link.target == "a.md" for link in doc.links)
    assert doc.comments == []


def test_oz005_line_start_unclosed_comment_runs_to_end():
    doc = parse("# T\n\n  <!-- never closed\n\n## Hidden\n")
    assert [h.text for h in doc.headings] == ["T"]
    assert len(doc.comments) == 1


def test_oz005_midline_closed_comment_and_fenced_comment():
    doc = parse("a <!-- c --> b\n\n```html\n<!-- firstglance-disable FG103\n```\n\n## Visible\n")
    assert [c[0] for c in doc.comments] == ["c"]
    assert [h.text for h in doc.headings] == ["Visible"]


def test_fence_inside_blockquote_is_code():
    doc = parse("> quote\n> ```\n> [q](nope5.md) <a href=\"nope.md\">x</a>\n> ```\n\n[real](real.md)\n")
    assert [link.target for link in doc.links] == ["real.md"]
    assert [(b.fenced, b.line) for b in doc.code_blocks] == [(True, 2)]
    assert doc.code_blocks[0].body == '[q](nope5.md) <a href="nope.md">x</a>'


def test_blockquote_fence_ends_with_the_quote():
    doc = parse("> ```\n> code [a](a.md)\n\n[after](after.md)\n")
    assert [link.target for link in doc.links] == ["after.md"]


def test_fence_four_spaces_under_list_item_is_code():
    text = ("*   item\n\n    ```ruby\n    x = \"<a href=\\\"http://e.com\\\">c</a>\"\n    y = '<img src=\"n1.png\"> [m](n2.md)'\n"
            "    ```\n\n*   next [ok](ok.md)\n")
    doc = parse(text)
    assert [link.target for link in doc.links] == ["ok.md"]
    block = doc.code_blocks[0]
    assert block.fenced and block.lang == "ruby" and block.body.startswith("x = ")  # dedented by the fence indent


def test_four_space_fence_outside_list_is_indented_code_not_fence():
    doc = parse("para\n\n    ```\n    [c](nope.md)\n    ```\n")
    assert [b.fenced for b in doc.code_blocks] == [False]
    assert doc.links == []


def test_comment_in_blockquote_and_list_fences_is_not_stripped():
    doc = parse("> ```\n> <!-- keep -->\n> ```\n\n- a\n\n    ```\n    <!-- keep2 -->\n    ```\n\n<!-- gone -->\n")
    assert [c[0] for c in doc.comments] == ["gone"]


def test_custom_heading_ids_are_collected_separately():
    doc = parse("## Title {#my-id}\n\nText { #other .cls }\n\n```\n{#in-code}\n```\n")
    assert doc.custom_anchors == {"my-id", "other"}
    assert "my-id" not in doc.anchors  # README behaviour unchanged


def test_hostile_quote_and_fence_input_is_linear():
    import time
    for text in ("> " * 50000 + "```\n", ">" * 100000 + "\n", "<img " * 40000, "{#" * 50000, "- x\n" + "    ```\n" * 20000):
        t = time.perf_counter()
        parse(text)
        assert time.perf_counter() - t < 1.0
