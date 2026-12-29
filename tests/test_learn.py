"""The lessons in learn/ stand alone, show a real run, and point to code that exists.

They use real models, so running them needs a key and costs a little:

    LEARN=run uv run pytest tests/test_learn.py -n 4
"""
import json
import os
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).parents[1]
BRANCH = max(int(p.name[:2]) for p in (ROOT / "docs" / "steps").glob("*.md"))
NOTEBOOKS = sorted((ROOT / "learn").glob("*.ipynb"))


def cells(lesson, kind):
    return [c for c in json.loads(lesson.read_text())["cells"] if c["cell_type"] == kind]


@pytest.mark.parametrize("lesson", NOTEBOOKS, ids=lambda p: p.stem)
def test_a_lesson_stands_alone_and_shows_a_real_run(lesson):
    code = cells(lesson, "code")
    assert "support_platform" not in "".join("".join(c["source"]) for c in code), "a lesson never uses the project's code"
    outputs = [o for c in code for o in c["outputs"]]
    assert all(c["execution_count"] for c in code), "run it from top to bottom before you save it"
    assert outputs and not [o for o in outputs if o["output_type"] == "error"]


@pytest.mark.parametrize("lesson", [*NOTEBOOKS, *sorted((ROOT / "learn").glob("*.md"))], ids=lambda p: p.stem)
def test_every_pointer_leads_to_the_code(lesson):
    text = lesson.read_text() if lesson.suffix == ".md" else "\n".join("".join(c["source"]) for c in cells(lesson, "markdown"))
    links = re.findall(r"\[`([^\]]+)`\]\(https://github\.com/[^)]+?/blob/(\d\d)-[\w-]+/([^)]+)\)", text)
    assert links
    for label, branch, path in links:
        assert branch == lesson.name[:2]
        if int(branch) == BRANCH:                         # later branches may have moved the code
            name = label.partition("→")[2].strip(" `()").split(".")[-1]
            assert (ROOT / path).exists() and name in (ROOT / path).read_text(), f"{label} is not in {path}"


@pytest.mark.skipif(os.getenv("LEARN") != "run", reason="calls real models: LEARN=run")
@pytest.mark.parametrize("lesson", NOTEBOOKS, ids=lambda p: p.stem)
def test_the_notebook_runs(lesson):
    if lesson.stem == "03_scores":
        pytest.importorskip("deepeval", reason="needs: uv sync --group evals")
    nbformat, nbclient = pytest.importorskip("nbformat"), pytest.importorskip("nbclient")
    nbclient.NotebookClient(nbformat.read(lesson, 4), timeout=180, resources={"metadata": {"path": str(lesson.parent)}}).execute()
