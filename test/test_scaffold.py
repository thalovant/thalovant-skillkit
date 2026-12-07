"""A new project must pass the same tests its author is told to run."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

from thalovant_skillkit import cli
from thalovant_skillkit.checks import check_all


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Generated projects require Python 3.11+")
@pytest.mark.parametrize("name", ["garden-watering", "quelle-heure", "window", "travaux"])
def test_new_skill_passes_its_own_tests(tmp_path, name):
    # Include a name with a question word, and keywords present in the sample
    # chatter. Generated examples must work with both kinds of names.
    project = tmp_path / f"thalovant-skill-{name}"
    assert cli.main(["new", name, "--directory", str(project)]) == 0
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "test"],
        cwd=project,
        env={**os.environ, "PYTHONPATH": str(project)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_new_skills_screen_layout_is_packaged(tmp_path):
    """The template named only the locale tree, so an installed skill had no layout
    and `check` said nothing (0.42.1)."""
    project = tmp_path / "thalovant-skill-scoreboard"
    assert cli.main(["new", "scoreboard", "--directory", str(project)]) == 0
    folder = project / "thalovant_skill_scoreboard" / "gui" / "thalovant"
    folder.mkdir(parents=True)
    (folder / "score.rfwtxt").write_text(
        "import thalovant.widgets;\nwidget root = Title(text: data.score);\n", encoding="utf-8")
    assert check_all(project) == []
    assert '"gui/thalovant/*.rfwtxt"' in (project / "pyproject.toml").read_text(encoding="utf-8")
