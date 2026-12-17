import pytest

from firstglance.commands import classify_install, iter_commands, names_match
from firstglance.markdown import parse

pytestmark = pytest.mark.oz("OZ-005")


def installs(md):
    return [classify_install(c) for c in iter_commands(parse(md)) if classify_install(c)]


@pytest.mark.parametrize(
    "cmd, eco, pkgs, local",
    [
        ("pip install foo", "python", ("foo",), False),
        ("pip install 'foo[cli]>=1.2'", "python", ("foo",), False),
        ("python -m pip install -U foo-bar==2", "python", ("foo-bar",), False),
        ("pip install -e .", "python", (), True),
        ("pip install -r requirements.txt", "python", (), True),
        ("python setup.py install", "python", (), True),
        ("uv sync", "python", (), True),
        ("poetry install", "python", (), True),
        ("npm ci", "node", (), True),
        ("pip install git+https://github.com/a/b", "python", (), True),
        ("pipx install foo", "python", ("foo",), False),
        ("uv tool install foo", "python", ("foo",), False),
        ("uvx --from foo-cli foo", "python", ("foo-cli",), False),
        ("uv add foo", "python", ("foo",), False),
        ("npm install -g @scope/pkg@1.2.3", "node", ("@scope/pkg",), False),
        ("npm i", "node", (), True),
        ("npx create-thing@latest my-app", "node", ("create-thing",), False),
        ("yarn add left-pad", "node", ("left-pad",), False),
        ("pnpm add -D vitest", "node", ("vitest",), False),
        ("bun add hono", "node", ("hono",), False),
        ("cargo install ripgrep --locked", "rust", ("ripgrep",), False),
        ("cargo install --git https://github.com/a/b", "rust", (), True),
        ("cargo install --path .", "rust", (), True),
        ("go install github.com/a/b/cmd/b@latest", "go", ("github.com/a/b/cmd/b",), False),
        ("composer require vendor/pkg:^2.0", "php", ("vendor/pkg",), False),
        ("gem install rails -v 7", "ruby", ("rails",), False),
        ("dart pub add http", "dart", ("http",), False),
    ],
)
def test_classify(cmd, eco, pkgs, local):
    ic = installs(f"```bash\n{cmd}\n```\n")
    assert ic, cmd
    assert ic[0].ecosystem == eco
    assert ic[0].packages == pkgs
    assert ic[0].local == local


def test_prompts_and_output_lines():
    md = "```console\n$ pip install foo\nCollecting foo\nSuccessfully installed foo\n```\n"
    ic = installs(md)
    assert len(ic) == 1 and ic[0].packages == ("foo",)


def test_line_continuations_and_chains():
    md = "```sh\nsudo apt update && \\\n  pip install \\\n  foo\n```\n"
    ic = installs(md)
    assert ic[0].packages == ("foo",)


def test_cd_is_tracked():
    cmds = iter_commands(parse("```bash\ngit clone x\ncd x\nnpm run dev\n```\n"))
    assert [c.after_cd for c in cmds] == [False, False, True]


def test_non_shell_blocks_ignored():
    assert installs("```python\n# pip install foo\nimport foo\n```\n") == []


def test_inline_code_install():
    assert installs("Install with `pip install foo`.")[0].packages == ("foo",)


def test_names_match_normalisation():
    assert names_match("python", "Foo_Bar", {"foo-bar"})
    assert names_match("python", "foo.bar", {"Foo-Bar"})
    assert names_match("rust", "my_crate", {"my-crate"})
    assert names_match("go", "github.com/a/b/cmd/b", {"github.com/a/b"})
    assert not names_match("node", "@other/pkg", {"@scope/pkg"})
    assert not names_match("python", "foo", {"foo-tool"})


def test_oz005_names_match_node_scope_order_independent():
    for _ in range(20):
        assert names_match("node", "@b/x", {"@a/x", "@b/x"})
        assert names_match("node", "@b/x", {"@b/x", "@a/x"})
    assert not names_match("node", "@c/x", {"@a/x", "@b/x"})


@pytest.mark.parametrize("prog", ["python3.10", "python3.14", "python3", "python", "py"])
def test_oz005_python_launchers(prog):
    assert [i.ecosystem for i in installs(f"```\n{prog} -m pip install requests\n```")] == ["python"]
    got = installs(f"```\n{prog} setup.py install\n```")
    assert got and got[0].local


def test_oz005_not_python_launcher():
    assert not installs("```\npythonx -m pip install requests\n```")
