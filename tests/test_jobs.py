import json
import re
from pathlib import Path

import pytest
from PIL import Image

from artgen.config import ConfigError
from artgen.forge import Forge
from artgen.jobs import GenerateJob, collect_faces, load_jobs, run_jobs
from artgen.local import local_dirs
from artgen.selection import file_sha256
from artgen.pnginfo import read_params, save_png
from test_forge import ENV, FakePipe, forge, pipe, repo, write  # noqa: F401  (fixtures)

T4_ENV = {**ENV, "gpu": "Tesla T4"}


def write_jobs(tmp_path, entries):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def read_params_bytes(data, tmp_path):
    path = tmp_path / "from_bytes.png"
    path.write_bytes(data)
    return read_params(path)


def test_load_jobs_reads_all_fields(repo, tmp_path):
    f = write_jobs(tmp_path, [{
        "char": "c1", "template": "face", "seeds": [1, 2], "extra": "upper body",
        "remove": "portrait", "remove_negative": "upper body",
    }])
    assert load_jobs(f, repo) == [GenerateJob(
        "c1", "face", seeds=[1, 2], extra="upper body", remove="portrait", remove_negative="upper body",
    )]


@pytest.mark.parametrize("entry, where", [
    ({"char": "nope", "template": "face", "n": 1}, "[0].char"),
    ({"char": "c1", "template": "face"}, "[0].n"),
    ({"char": "c1", "template": "face", "n": 1, "seeds": [1]}, "[0].n"),
    ({"char": "c1", "template": "face", "n": 1, "style": "s"}, "[0].style"),
    ({"char": "c1", "template": "nope", "n": 1}, "[0].template"),
])
def test_load_jobs_errors_name_the_key(repo, tmp_path, entry, where):
    with pytest.raises(ConfigError, match=re.escape(where)):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


def test_load_jobs_error_names_the_file_and_job_index(repo, tmp_path):
    ok = {"char": "c1", "template": "face", "n": 1}
    with pytest.raises(ConfigError, match=r"jobs\.json: \[1\]\.char"):
        load_jobs(write_jobs(tmp_path, [ok, {"char": "nope", "template": "face", "n": 1}]), repo)


def test_load_jobs_rejects_non_array_and_bad_json(repo, tmp_path):
    with pytest.raises(ConfigError, match="jobs.json"):
        load_jobs(write_jobs(tmp_path, {"char": "c1"}), repo)
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigError, match="bad.json"):
        load_jobs(bad, repo)


def test_collect_faces_only_for_non_face_jobs(tmp_path):
    dirs = local_dirs(tmp_path)
    for c in ("c1", "c2"):
        (dirs.selected / c).mkdir(parents=True)
        (dirs.selected / c / "face.png").write_bytes(b"face-" + c.encode())
    jobs = [GenerateJob("c1", "fullbody", n=1), GenerateJob("c2", "face", n=1), GenerateJob("c3", "fullbody", n=1)]
    assert collect_faces(tmp_path, dirs, jobs) == {"c1": b"face-c1"}


def test_run_jobs_returns_relative_pngs_with_commit(repo, tmp_path):
    forge = Forge(FakePipe(), repo, tmp_path / "runs", make_generator=lambda s: s, env=dict(T4_ENV))
    out = run_jobs(
        forge,
        [GenerateJob("c1", "face", seeds=[7]), GenerateJob("c1", "face", seeds=[8], extra="upper body")],
        "abc1234+dirty", {},
    )
    assert [Path(p).name for p, _ in out] == ["c1_face_7.png", "c1_face_8.png"]
    assert not Path(out[0][0]).is_absolute()
    assert (tmp_path / "runs" / out[0][0]).is_file()
    params = read_params_bytes(out[1][1], tmp_path)
    assert params["commit"] == "abc1234+dirty"
    assert params["overrides"]["extra"] == ["upper body"]


def test_run_jobs_refuses_other_gpu(repo, tmp_path):
    pipe = FakePipe()
    forge = Forge(pipe, repo, tmp_path / "runs", make_generator=lambda s: s, env={**ENV, "gpu": "NVIDIA L4"})
    with pytest.raises(RuntimeError, match="Tesla T4"):
        run_jobs(forge, [GenerateJob("c1", "face", n=1)], "abc", {})
    assert pipe.calls == []


def test_run_jobs_places_faces_for_style_inheritance(repo, tmp_path):
    face = tmp_path / "t_face.png"
    save_png(Image.new("RGB", (8, 8)), face, {"style": "t", "character": "c1", "template": "face"})
    forge = Forge(FakePipe(), repo, tmp_path / "runs", make_generator=lambda s: s, env=dict(T4_ENV))
    out = run_jobs(forge, [GenerateJob("c1", "fullbody", seeds=[3])], "abc", {"c1": face.read_bytes()})
    assert read_params_bytes(out[0][1], tmp_path)["style"] == "t"


def test_load_jobs_rejects_duplicate_seeds_before_modal(repo, tmp_path):
    entry = {"char": "c1", "template": "face", "seeds": [1, 2, 1]}
    with pytest.raises(ConfigError, match=re.escape("[0].seeds")):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


@pytest.mark.parametrize("seeds", [5, "1,2", {"a": 1}])
def test_load_jobs_seeds_must_be_a_list(repo, tmp_path, seeds):
    entry = {"char": "c1", "template": "face", "seeds": seeds}
    with pytest.raises(ConfigError, match=re.escape("[0].seeds")):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


@pytest.mark.parametrize("entry, where", [
    ({"char": "c1/../c1", "template": "face", "n": 1}, "[0].char"),
    ({"char": "c1", "template": "../templates/face", "n": 1}, "[0].template"),
])
def test_load_jobs_rejects_path_like_names_before_modal(repo, tmp_path, entry, where):
    # 設定はパスとしては読めても、Modal の上の保存先の名前で止まる。起動の前に止める
    with pytest.raises(ConfigError, match=re.escape(where)):
        load_jobs(write_jobs(tmp_path, [entry]), repo)



# --- 表情のジョブ -----------------------------------------------------


@pytest.mark.parametrize("entry, message", [
    ({"char": "c1", "template": "face", "expression": "nope", "n": 1}, r"\[0\]\.expression"),
    ({"char": "c1", "template": "face", "expression": 3, "n": 1}, r"\[0\]\.expression"),
    ({"char": "badexpr", "template": "face", "expression": "a/b", "n": 1}, r"\[0\]\.expression"),
    ({"char": "c1", "template": "fullbody", "expression": "hurt", "n": 1}, r"\[0\]\.expression.*face"),
    ({"char": "nobox", "template": "face", "expression": "hurt", "n": 1}, r"\[0\]\.expression.*inpaint_box"),
    ({"char": "c1", "template": "face", "strength": 0.5, "n": 1}, r"\[0\]\.strength"),
    ({"char": "c1", "template": "face", "expression": "hurt", "strength": 2, "n": 1}, r"\[0\]\.strength"),
])
def test_load_jobs_rejects_bad_expression_job(repo, tmp_path, entry, message):
    with pytest.raises(ConfigError, match=message):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


@pytest.mark.parametrize("box", ["[100, 100, 2000, 300]", "[100, 100, 140, 300]"])  # 画像の外・feather に対して小さい
def test_load_jobs_rejects_unusable_box(repo, tmp_path, box):
    config = repo / "characters/c1/character.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("[100, 100, 400, 300]", box), encoding="utf-8")
    entry = {"char": "c1", "template": "face", "expression": "hurt", "n": 1}
    with pytest.raises(ConfigError, match="inpaint"):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


def test_load_jobs_reads_expression_and_strength(repo, tmp_path):
    f = write_jobs(tmp_path, [{"char": "c1", "template": "face", "expression": "hurt", "strength": 0.5, "n": 2}])
    assert load_jobs(f, repo) == [GenerateJob("c1", "face", n=2, expression="hurt", strength=0.5)]


def put_face(path, size=(1024, 1024), color=(200, 0, 0), params=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, color)
    if params:
        save_png(image, path, {"seed": 1, "template": "face", "character": "c1", "style": "s", "overrides": {}})
    else:
        image.save(path)
    return path


def source_face(repo, **kw):
    return put_face(repo / "characters/c1/source/face.png", **kw)


HURT = GenerateJob("c1", "face", seeds=[5], expression="hurt")


def test_run_jobs_makes_expression_from_given_face(repo, tmp_path):
    pipe = FakePipe()
    forge = Forge(pipe, repo, tmp_path / "runs", make_generator=lambda s: s, env=dict(T4_ENV))
    face = source_face(repo)
    job = GenerateJob("c1", "face", seeds=[5], expression="hurt", strength=0.5)
    [(rel, data)] = run_jobs(forge, [job], "abc", {"c1": face.read_bytes()})
    assert rel.startswith("c1/face-hurt/") and rel.endswith("c1_face_hurt_5.png")
    assert [c[0] for c in pipe.calls] == ["inpaint"]
    params = read_params_bytes(data, tmp_path)
    assert params["expression"] == "hurt" and params["strength"] == 0.5 and params["commit"] == "abc"
    assert params["source_sha256"] == file_sha256(face)


def test_collect_faces_uses_installed_source_face(repo):
    face = source_face(repo)
    assert collect_faces(repo, local_dirs(repo), [HURT]) == {"c1": face.read_bytes()}


def test_collect_faces_stops_without_source_face(repo):
    with pytest.raises(ConfigError, match=r"characters/c1/source/face\.png.*install"):
        collect_faces(repo, local_dirs(repo), [HURT])


def test_collect_faces_stops_when_new_face_is_not_installed(repo):
    source_face(repo)
    put_face(local_dirs(repo).selected / "c1/face.png", color=(0, 200, 0))
    with pytest.raises(ConfigError, match="cloud install c1"):
        collect_faces(repo, local_dirs(repo), [HURT])


def test_collect_faces_accepts_source_edited_after_install(repo):
    dirs = local_dirs(repo)
    selected = put_face(dirs.selected / "c1/face.png", color=(0, 200, 0))
    dirs.installed.mkdir(parents=True)
    (dirs.installed / "c1.json").write_text(json.dumps({"face.png": file_sha256(selected)}), encoding="utf-8")
    face = source_face(repo)  # 取り込んだ後に手で直した顔
    assert collect_faces(repo, dirs, [HURT]) == {"c1": face.read_bytes()}


def test_collect_faces_stops_on_two_different_faces(repo):
    dirs = local_dirs(repo)
    selected = put_face(dirs.selected / "c1/face.png", color=(0, 200, 0))
    dirs.installed.mkdir(parents=True)
    (dirs.installed / "c1.json").write_text(json.dumps({"face.png": file_sha256(selected)}), encoding="utf-8")
    source_face(repo)
    with pytest.raises(ConfigError, match="分けて"):
        collect_faces(repo, dirs, [HURT, GenerateJob("c1", "fullbody", n=1)])


def test_collect_faces_stops_on_face_without_params(repo):
    source_face(repo, params=False)
    with pytest.raises(ConfigError, match=r"characters/c1/source/face\.png.*条件"):
        collect_faces(repo, local_dirs(repo), [HURT])


def test_collect_faces_stops_on_wrong_size_face(repo):
    source_face(repo, size=(512, 512))
    with pytest.raises(ConfigError, match=r"characters/c1/source/face\.png.*大きさ"):
        collect_faces(repo, local_dirs(repo), [HURT])


def put_face_with(repo, **params):
    path = repo / "characters/c1/source/face.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    base = {"seed": 1, "template": "face", "character": "c1", "overrides": {}}
    save_png(Image.new("RGB", (1024, 1024)), path, {**base, **params})
    return path


@pytest.mark.parametrize("params", [
    {}, {"style": "gone"}, {"style": "gone", "overrides": {"style_definition": {"prompt": []}}},
])
def test_collect_faces_stops_on_unusable_face_style(repo, params):
    put_face_with(repo, **params)
    with pytest.raises(ConfigError, match=r"characters/c1/source/face\.png.*画風"):
        collect_faces(repo, local_dirs(repo), [HURT])


def test_collect_faces_accepts_inline_style_definition(repo):
    face = put_face_with(repo, style="gone", overrides={"style_definition": {"prompt": ["a"], "negative": []}})
    assert collect_faces(repo, local_dirs(repo), [HURT]) == {"c1": face.read_bytes()}


def test_collect_faces_does_not_lend_source_face_to_other_jobs(repo):
    source_face(repo)  # local/selected が無い。同じ回の全身が、表情の顔の画風に変わらないように止める
    with pytest.raises(ConfigError, match="分けて"):
        collect_faces(repo, local_dirs(repo), [HURT, GenerateJob("c1", "fullbody", n=1)])


def test_load_jobs_rejects_strength_that_leaves_no_step(repo, tmp_path):
    entry = {"char": "c1", "template": "face", "expression": "hurt", "strength": 0.01, "n": 1}
    with pytest.raises(ConfigError, match=r"\[0\]\.strength"):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


@pytest.mark.parametrize("name", ["", "a\0b"])
def test_load_jobs_rejects_expression_name_that_cannot_be_adopted(repo, tmp_path, name):
    config = repo / "characters/c1/character.yaml"
    text = config.read_text(encoding="utf-8")
    assert "expressions: {" in text
    config.write_text(text.replace("expressions: {", f"expressions: {{{json.dumps(name)}: [pain], "), encoding="utf-8")
    entry = {"char": "c1", "template": "face", "expression": name, "n": 1}
    with pytest.raises(ConfigError, match=r"\[0\]\.expression"):
        load_jobs(write_jobs(tmp_path, [entry]), repo)


def test_collect_faces_stops_on_face_with_transparency(repo):
    face = source_face(repo)
    params = read_params(face)
    save_png(Image.new("RGBA", (1024, 1024), (200, 0, 0, 0)), face, params)
    with pytest.raises(ConfigError, match=r"face\.png.*RGB.*RGBA"):
        collect_faces(repo, local_dirs(repo), [HURT])
