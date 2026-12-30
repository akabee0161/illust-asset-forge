import re
from pathlib import Path

from PIL import Image

from artgen import review_page
from artgen.review_page import build_page
from artgen.rounds import new_round, read_round
from artgen.selection import file_sha256
from cloud_helpers import make_candidates, make_forge
from test_forge import forge, pipe, repo, write  # noqa: F401  (fixtures)


def make_round(repo):
    paths = make_candidates(repo)
    return read_round(new_round(repo / "local" / "rounds", "20261123_120000", paths))


def test_page_lists_every_candidate_in_number_order_without_folding(repo, tmp_path):
    html = build_page(make_round(repo), tmp_path / "p.html").read_text(encoding="utf-8")
    assert "<details" not in html
    assert html.index("1 番") < html.index("2 番") < html.index("3 番")


def test_page_shows_seed_and_tag_changes(repo, tmp_path):
    p = make_forge(repo).generate("c1", "face", seeds=[77], extra="upper body", remove="portrait")[0]
    r = read_round(new_round(repo / "local" / "rounds", "r2", [p]))
    html = build_page(r, tmp_path / "p.html").read_text(encoding="utf-8")
    assert "77" in html and "upper body" in html and "portrait" in html and p.name in html


def test_page_embeds_small_images_and_title(repo, tmp_path):
    out = build_page(make_round(repo), tmp_path / "p.html")
    html = out.read_text(encoding="utf-8")
    assert "<title>候補 c1 20261123_120000</title>" in html
    assert len(re.findall(r"data:image/jpeg;base64,", html)) == 3
    assert out.stat().st_size < 2_000_000
    assert "prefers-color-scheme: dark" in html and 'name="viewport"' in html


def test_page_groups_candidates_by_character_with_name(repo, tmp_path):
    forge = make_forge(repo)
    c1 = forge.generate("c1", "face", seeds=[1, 2])
    c2 = forge.generate("c2", "face", seeds=[3])
    r = read_round(new_round(repo / "local" / "rounds", "r3", [*c1, *c2]))
    html = build_page(r, tmp_path / "p.html", root=repo).read_text(encoding="utf-8")
    assert html.count("<h2") == 2
    assert "C（c1）" in html and "C（c2）" in html
    assert html.index("（c1）") < html.index("1 番") < html.index("2 番") < html.index("（c2）") < html.index("3 番")
    assert "<details" not in html


def test_page_thumbnails_are_jpeg_and_small(repo, tmp_path):
    html = build_page(make_round(repo), tmp_path / "p.html").read_text(encoding="utf-8")
    assert len(re.findall(r"data:image/jpeg;base64,", html)) == 3
    assert "data:image/png" not in html
    for uri in re.findall(r'src="(data:image/jpeg;base64,[^"]+)"', html):
        assert len(uri) < 80_000


def test_page_heading_falls_back_to_id_without_root(repo, tmp_path):
    html = build_page(make_round(repo), tmp_path / "p.html").read_text(encoding="utf-8")
    assert "<h2>c1</h2>" in html


def _with_all_background_masks(repo):
    from PIL import Image

    from artgen.matte import candidate_matte_path

    r = make_round(repo)
    for c in r.candidates:
        Image.new("L", Image.open(c.path).size, 0).save(candidate_matte_path(c.path))  # 全部背景
    return r


def test_page_shows_matted_thumbnail_next_to_each_candidate(repo, tmp_path):
    r = _with_all_background_masks(repo)
    html = build_page(r, tmp_path / "p.html").read_text(encoding="utf-8")
    uris = re.findall(r'src="(data:image/jpeg;base64,[^"]+)"', html)
    assert len(uris) == 6  # 候補そのものと、背景を消した絵
    assert html.count('class="cut"') == 3
    assert "右が背景を消した絵" in html
    for uri in uris:
        assert len(uri) < 50_000  # 2 枚ずつでも 200 枚で 16MB に収まる大きさ


def test_page_without_mattes_is_unchanged(repo, tmp_path):
    html = build_page(make_round(repo), tmp_path / "p.html").read_text(encoding="utf-8")
    assert 'class="cut"' not in html


def _first_cut_image(html):
    import base64
    import io

    from PIL import Image

    m = re.search(r'class="cut"[^>]*src="data:image/jpeg;base64,([^"]+)"', html)
    return Image.open(io.BytesIO(base64.b64decode(m.group(1)))).convert("RGB")


def test_page_cut_thumbnail_uses_preview_background(repo, tmp_path):
    write(repo, "defaults.yaml", 'style: s\npreview_background: "#ff0000"\n')
    r = _with_all_background_masks(repo)
    cut = _first_cut_image(build_page(r, tmp_path / "p.html", root=repo).read_text(encoding="utf-8"))
    red, green, blue = cut.getpixel((cut.width // 2, cut.height // 2))
    assert red > 200 and green < 60 and blue < 60


def test_page_cut_thumbnail_without_preview_background_uses_checker(repo, tmp_path):
    r = _with_all_background_masks(repo)
    cut = _first_cut_image(build_page(r, tmp_path / "p.html", root=repo).read_text(encoding="utf-8"))
    pixels = {cut.getpixel((x, y)) for x in range(0, cut.width, 4) for y in range(0, cut.height, 4)}
    assert any(abs(p[0] - 0xDF) < 12 and abs(p[2] - 0xE8) < 12 for p in pixels)
    assert any(min(p) > 247 for p in pixels)


def make_expression_round(repo):
    forge = make_forge(repo)
    source = repo / "characters/c1/source/face.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(forge.generate("c1", "face", seeds=[1])[0].read_bytes())
    made = forge.inpaint("c1", "hurt", source=source, seeds=[5, 6])
    return read_round(new_round(repo / "local" / "rounds", "e1", made))


def test_page_shows_expression_name_and_base_face(repo, tmp_path):
    html = build_page(make_expression_round(repo), tmp_path / "p.html", root=repo).read_text(encoding="utf-8")
    assert "表情 hurt" in html
    assert html.count("<figcaption>元の顔") == 1
    assert html.count("番</b>") == 2  # 元の顔には番号を付けない
    assert html.index("<figcaption>元の顔") < html.index("1 番</b>")


def test_page_omits_base_face_that_does_not_match(repo, tmp_path):
    round_ = make_expression_round(repo)
    other = make_forge(repo).generate("c2", "face", seeds=[9])[0]
    (repo / "characters/c1/source/face.png").write_bytes(other.read_bytes())
    html = build_page(round_, tmp_path / "p.html", root=repo).read_text(encoding="utf-8")
    assert "元の顔" not in html and "表情 hurt" in html


def test_page_offers_flip_only_when_there_is_a_face_to_flip(repo, tmp_path):
    only = build_page(make_expression_round(repo), tmp_path / "e.html", root=repo).read_text(encoding="utf-8")
    assert "左右反転" not in only and "番号で教えてください" in only
    faces = build_page(make_round(repo), tmp_path / "f.html", root=repo).read_text(encoding="utf-8")
    assert "左右反転して採用" in faces


def test_page_base_face_is_the_image_that_was_checked(repo, tmp_path, monkeypatch):
    round_ = make_expression_round(repo)
    face = repo / "characters/c1/source/face.png"
    checked = review_page._thumb_uri(face)
    Image.new("RGB", (64, 64), (0, 0, 255)).save(tmp_path / "other.png")
    other = (tmp_path / "other.png").read_bytes()
    real_read = Path.read_bytes

    def read_then_replace(path):
        data = real_read(path)
        if path == face:  # 読んだ直後に、別の install が顔を差し替える
            path.write_bytes(other)
        return data

    real_sha = file_sha256

    def hash_then_replace(path):
        digest = real_sha(path)
        if path == face:
            path.write_bytes(other)
        return digest

    monkeypatch.setattr(Path, "read_bytes", read_then_replace)
    monkeypatch.setattr(review_page, "file_sha256", hash_then_replace, raising=False)
    html = build_page(round_, tmp_path / "p.html", root=repo).read_text(encoding="utf-8")
    assert f'<img alt="元の顔" src="{checked}">' in html
