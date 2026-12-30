"""描き直す範囲の承認ページ。"""

import re

import pytest
from PIL import Image

from artgen import inpaint_review
from test_forge import repo, write  # noqa: F401  (fixtures)


def put_face(repo, char, size=(1024, 1024)):
    path = repo / "characters" / char / "source" / "face.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, (255, 255, 255)).save(path)


def test_review_shows_box_and_expressions(repo, tmp_path):
    put_face(repo, "c1")
    put_face(repo, "c2")
    out = inpaint_review.build_review(repo, ["c1", "c2"], tmp_path / "p.html")
    html = out.read_text(encoding="utf-8")
    assert len(re.findall(r"data:image/jpeg;base64,", html)) == 2
    assert html.count("[100, 100, 400, 300]") == 2
    assert "hurt" in html and "C（c1）" in html and "<title>" in html


@pytest.mark.parametrize("args, default", [
    (["c1"], "local/check/c1/inpaint.html"), (["c1", "c2"], "local/check/inpaint.html"),
])
def test_review_default_output(repo, args, default, capsys):
    put_face(repo, "c1")
    put_face(repo, "c2")
    assert inpaint_review.main([*args, "--root", str(repo)]) == 0
    assert (repo / default).is_file()


@pytest.mark.parametrize("bad, message", [
    ("nobox", "inpaint_box"),  # 範囲が無い
    ("c2", "face.png"),  # 顔が無い
])
def test_review_stops_without_box_or_face(repo, tmp_path, capsys, bad, message):
    put_face(repo, "c1")
    put_face(repo, "nobox")
    out = tmp_path / "p.html"
    assert inpaint_review.main(["c1", bad, "--root", str(repo), "--out", str(out)]) == 1
    text = capsys.readouterr().out
    assert text.startswith("止まった:") and message in text
    assert not out.exists()


def test_review_stops_on_box_outside_face(repo, tmp_path, capsys):
    put_face(repo, "c1")
    config = repo / "characters/c1/character.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("400, 300]", "2000, 300]"), encoding="utf-8")
    assert inpaint_review.main(["c1", "--root", str(repo), "--out", str(tmp_path / "p.html")]) == 1
    assert "characters/c1/character.yaml" in capsys.readouterr().out


def test_review_removes_old_page_when_it_cannot_rebuild(repo, tmp_path):
    out = tmp_path / "p.html"
    out.write_text("old", encoding="utf-8")
    assert inpaint_review.main(["c1", "--root", str(repo), "--out", str(out)]) == 1  # 顔が無い
    assert not out.exists()


def test_review_stops_on_face_of_wrong_size(repo, tmp_path, capsys):
    put_face(repo, "c1", size=(800, 800))
    assert inpaint_review.main(["c1", "--root", str(repo), "--out", str(tmp_path / "p.html")]) == 1
    assert "大きさ" in capsys.readouterr().out


def test_review_stops_when_new_face_is_not_installed(repo, tmp_path, capsys):
    put_face(repo, "c1")
    selected = repo / "local/selected/c1/face.png"
    selected.parent.mkdir(parents=True)
    Image.new("RGB", (1024, 1024), (0, 0, 0)).save(selected)
    assert inpaint_review.main(["c1", "--root", str(repo), "--out", str(tmp_path / "p.html")]) == 1
    assert "cloud install c1" in capsys.readouterr().out
