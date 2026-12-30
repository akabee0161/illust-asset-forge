import re
import sys

import pytest
from PIL import Image
from types import SimpleNamespace

from artgen.config import ConfigError, load_character, load_style, load_template
from artgen.forge import MODEL_NAME, Forge
from artgen.pnginfo import read_params
from artgen.prompt import build_prompt

ENV = {"commit": "abc1234", "diffusers": "0.0", "transformers": "0.0", "torch": "0.0", "gpu": "FakeGPU"}


class FakePipe:
    def __init__(self, color=(0, 0, 200)):
        self.color = color
        self.calls = []

    def _run(self, kind, kw):
        self.calls.append((kind, kw))
        return SimpleNamespace(images=[Image.new("RGB", (kw["width"], kw["height"]), self.color)])

    def text2img(self, **kw):
        return self._run("text2img", kw)

    def inpaint(self, **kw):
        return self._run("inpaint", kw)


def write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


CHARACTER = (
    "name: C\nstyle: s\nsubject: [1boy]\nappearance: [brown hair]\noutfit: [armor]\n"
    "default_expression: normal\nexpressions: {{normal: [serious], hurt: [pain]}}\n"
    "inpaint_box: {box}\n"
)


@pytest.fixture
def repo(tmp_path):
    write(tmp_path, "styles/s.yaml", "prompt: [masterpiece]\nnegative: [lowres]\n")
    write(tmp_path, "templates/face.yaml",
          "width: 1024\nheight: 1024\nprompt: [portrait]\nnegative: [full body]\n"
          "export_size: 256\ninpaint: {strength: 0.6, feather: 24, box: [320, 260, 720, 660]}\n")
    write(tmp_path, "templates/fullbody.yaml",
          "width: 832\nheight: 1216\nprompt: [full body]\nnegative: []\nexport_size: null\n")
    write(tmp_path, "characters/c1/character.yaml", CHARACTER.format(box="[100, 100, 400, 300]"))
    write(tmp_path, "characters/c2/character.yaml", CHARACTER.format(box="[100, 100, 400, 300]"))
    write(tmp_path, "characters/badexpr/character.yaml",
          CHARACTER.format(box="[100, 100, 400, 300]").replace("hurt: [pain]", '"a/b": [pain]'))
    write(tmp_path, "styles/t.yaml", "prompt: [watercolor]\nnegative: []\n")
    write(tmp_path, "characters/nobox/character.yaml", CHARACTER.format(box="null"))
    return tmp_path


@pytest.fixture
def pipe():
    return FakePipe()


@pytest.fixture
def forge(repo, pipe, tmp_path):
    return Forge(pipe, repo, tmp_path / "runs", lambda s: ("gen", s), dict(ENV))


def test_generate_saves_with_params(forge, repo, tmp_path):
    paths = forge.generate("c1", "face", seeds=[7, 8])
    assert [p.name for p in paths] == ["c1_face_7.png", "c1_face_8.png"]
    assert paths[0].parent == paths[1].parent
    assert paths[0].parent.parent.parent.parent == tmp_path / "runs"
    assert re.fullmatch(r"\d{8}_\d{6}", paths[0].parent.name)
    params = read_params(paths[0])
    assert params["seed"] == 7
    assert params["width"] == 1024 and params["height"] == 1024
    assert params["sampler"] == "Euler a"
    assert params["model"] == MODEL_NAME
    assert params["expression"] == "normal"
    assert params["overrides"] == {}
    assert params["commit"] == "abc1234"
    assert params["gpu"] == "FakeGPU"
    assert params["character"] == "c1" and params["template"] == "face" and params["style"] == "s"
    assert params["run_id"] == paths[0].parent.name
    assert Image.open(paths[0]).size == (1024, 1024)


def test_generate_saves_under_char_kind_run(forge, tmp_path):
    p = forge.generate("c1", "face", seeds=[7])[0]
    assert p.parent.parent.parent.parent == tmp_path / "runs"
    assert (p.parent.parent.parent.name, p.parent.parent.name) == ("c1", "face")
    assert re.fullmatch(r"\d{8}_\d{6}", p.parent.name) and read_params(p)["run_id"] == p.parent.name


def test_multi_character_run_splits_dirs_with_same_run_id(forge):
    paths = forge.generate(["c1", "c2"], "face", seeds=[7])
    assert paths[0].parent.parent.parent.name == "c1" and paths[1].parent.parent.parent.name == "c2"
    assert paths[0].parent.name == paths[1].parent.name


def test_unsafe_expression_name_stops_before_gpu(forge, pipe):
    adopt(forge, forge.generate("badexpr", "face", seeds=[1])[0])
    pipe.calls.clear()
    with pytest.raises(ConfigError, match="ファイル名に使えない"):
        forge.inpaint("badexpr", "a/b", seeds=[2])
    assert pipe.calls == []


def test_generate_passes_prompt_and_generator(forge, repo, pipe):
    forge.generate("c1", "face", seeds=[7])
    kind, kw = pipe.calls[0]
    expected = build_prompt(
        load_style(repo, "s"), load_template(repo, "face"), load_character(repo, "c1")
    )
    assert kind == "text2img"
    assert kw["generator"] == ("gen", 7)
    assert kw["prompt"] == expected.positive
    assert kw["negative_prompt"] == expected.negative
    assert kw["guidance_scale"] == 5
    assert kw["num_inference_steps"] == 28
    assert kw["output_type"] == "pil"
    assert (kw["width"], kw["height"]) == (1024, 1024)


def test_overrides_recorded_and_applied(forge, pipe):
    paths = forge.generate("c1", "face", seeds=[1], extra="scar on cheek", guidance=6, steps=20)
    params = read_params(paths[0])
    assert "scar on cheek" in params["prompt"]
    assert params["overrides"] == {"extra": ["scar on cheek"], "guidance": 6, "steps": 20}
    assert params["guidance_scale"] == 6
    assert params["num_inference_steps"] == 20
    assert pipe.calls[0][1]["guidance_scale"] == 6


def test_random_seeds_count_and_range(forge):
    paths = forge.generate("c1", "face", n=3)
    assert len(paths) == 3
    for p in paths:
        assert 0 <= read_params(p)["seed"] <= 2**32 - 1


def test_seeds_override_n(forge):
    assert len(forge.generate("c1", "face", n=5, seeds=[1, 2])) == 2


def test_generate_rejects_bad_seed_before_gpu(forge, pipe):
    with pytest.raises(ConfigError):
        forge.generate("c1", "face", seeds=[-1])
    with pytest.raises(ConfigError):
        forge.generate("c1", "face", n=0)
    assert pipe.calls == []


def test_generate_unknown_character_before_gpu(forge, pipe):
    with pytest.raises(ConfigError):
        forge.generate("nobody", "face", n=1)
    assert pipe.calls == []


def test_cleanup_called_per_image(repo, pipe, tmp_path):
    count = []
    f = Forge(pipe, repo, tmp_path / "runs", lambda s: s, dict(ENV), cleanup=lambda: count.append(1))
    f.generate("c1", "face", seeds=[1, 2, 3])
    assert len(count) == 3


def adopt(forge, candidate):
    """生成した候補を採用する（このサーバーでは `cloud adopt` がする操作）。"""
    return forge.selected.adopt(candidate)


def make_source(tmp_path, size=(1024, 1024), color=(200, 0, 0)):
    p = tmp_path / "picked.png"
    Image.new("RGB", size, color).save(p)
    return p


def test_inpaint_requires_box_somewhere(repo, pipe, tmp_path):
    write(repo, "templates/face.yaml",
          "width: 1024\nheight: 1024\nprompt: [portrait]\nnegative: [full body]\n"
          "export_size: 256\ninpaint: {strength: 0.6, feather: 24}\n")
    f = Forge(pipe, repo, tmp_path / "runs", lambda s: s, dict(ENV))
    with pytest.raises(ConfigError) as e:
        f.inpaint("nobox", "hurt", make_source(tmp_path), n=1)
    assert "inpaint_box" in str(e.value) and "selection.json" in str(e.value)
    assert pipe.calls == []


def test_inpaint_rejects_bad_selection_box_naming_its_file(forge, pipe, tmp_path):
    forge.selected.save_box("c1", (10, 10, 2000, 500))
    with pytest.raises(ConfigError) as e:
        forge.inpaint("c1", "hurt", make_source(tmp_path), n=1)
    assert "selection.json" in str(e.value) and "inpaint_box" in str(e.value)
    assert pipe.calls == []


def test_inpaint_uses_adopted_face_by_default(forge, pipe):
    adopt(forge, forge.generate("c1", "face", seeds=[1])[0])
    p = forge.inpaint("c1", "hurt", seeds=[3])[0]
    assert read_params(p)["source"] == "face.png"


def test_inpaint_without_adopted_face_says_what_to_do(forge, pipe):
    with pytest.raises(ConfigError, match="顔を採用"):
        forge.inpaint("c1", "hurt", seeds=[3])
    assert pipe.calls == []


def test_resolve_box_precedence(forge):
    assert forge.resolve_box("c1") == ((100, 100, 400, 300), "character.yaml")
    assert forge.resolve_box("nobox") == ((320, 260, 720, 660), "型の既定")
    forge.selected.save_box("c1", (10, 10, 500, 500))
    assert forge.resolve_box("c1") == ((10, 10, 500, 500), "selection.json")


def test_inpaint_prints_and_records_box_source(forge, capsys):
    adopt(forge, forge.generate("nobox", "face", seeds=[1])[0])
    p = forge.inpaint("nobox", "hurt", seeds=[3])[0]
    assert read_params(p)["inpaint_box"] == [320, 260, 720, 660]
    assert "型の既定" in capsys.readouterr().out


def test_expression_inherits_face_style(forge):
    adopt(forge, forge.generate("c1", "face", seeds=[1], style="t")[0])
    p = forge.inpaint("c1", "hurt", seeds=[3])[0]
    assert read_params(p)["style"] == "t"
    assert read_params(p)["overrides"]["style"] == "t"


def test_inpaint_rejects_wrong_source_size(forge, pipe, tmp_path):
    with pytest.raises(ConfigError):
        forge.inpaint("c1", "hurt", make_source(tmp_path, (512, 512)), n=1)
    assert pipe.calls == []


def test_inpaint_rejects_box_outside_image_before_gpu(repo, pipe, tmp_path):
    write(repo, "characters/c1/character.yaml", CHARACTER.format(box="[100, 100, 2000, 300]"))
    f = Forge(pipe, repo, tmp_path / "runs", lambda s: s, dict(ENV))
    with pytest.raises(ConfigError):
        f.inpaint("c1", "hurt", make_source(tmp_path), n=1)
    assert pipe.calls == []


def test_inpaint_rejects_unknown_expression_before_gpu(forge, pipe, tmp_path):
    with pytest.raises(ConfigError):
        forge.inpaint("c1", "laugh", make_source(tmp_path), n=1)
    assert pipe.calls == []


def test_inpaint_missing_source_before_gpu(forge, pipe, tmp_path):
    with pytest.raises(ConfigError):
        forge.inpaint("c1", "hurt", tmp_path / "nope.png", n=1)
    assert pipe.calls == []


def test_inpaint_composites_and_records(forge, pipe, tmp_path):
    src = make_source(tmp_path)
    paths = forge.inpaint("c1", "hurt", src, seeds=[5])
    assert [p.name for p in paths] == ["c1_face_hurt_5.png"]
    out = Image.open(paths[0])
    assert out.size == (1024, 1024)
    assert out.getpixel((250, 200)) == (0, 0, 200)
    assert out.getpixel((10, 10)) == (200, 0, 0)

    params = read_params(paths[0])
    assert params["expression"] == "hurt"
    assert params["source"] == "picked.png"
    assert params["inpaint_box"] == [100, 100, 400, 300]
    assert params["strength"] == 0.6
    assert params["feather"] == 24
    assert params["template"] == "face"

    kind, kw = pipe.calls[0]
    assert kind == "inpaint"
    assert kw["mask_image"].size == (1024, 1024)
    assert kw["mask_image"].getpixel((250, 200)) == 255
    assert kw["image"].size == (1024, 1024)
    assert kw["strength"] == 0.6
    assert kw["generator"] == ("gen", 5)
    assert "pain" in kw["prompt"]


def test_module_imports_without_torch():
    import artgen.forge  # noqa: F401

    assert "torch" not in sys.modules
    assert "diffusers" not in sys.modules


def test_inpaint_rejects_feather_too_large_before_gpu(repo, pipe, tmp_path):
    write(repo, "characters/c1/character.yaml", CHARACTER.format(box="[100, 100, 140, 300]"))
    f = Forge(pipe, repo, tmp_path / "runs", lambda s: s, dict(ENV))
    with pytest.raises(ConfigError):
        f.inpaint("c1", "hurt", make_source(tmp_path), n=1)
    assert pipe.calls == []


def test_inpaint_box_error_names_the_character_file(repo, pipe, tmp_path):
    write(repo, "characters/c1/character.yaml", CHARACTER.format(box="[100, 100, 2000, 300]"))
    f = Forge(pipe, repo, tmp_path / "runs", lambda s: s, dict(ENV))
    with pytest.raises(ConfigError) as e:
        f.inpaint("c1", "hurt", make_source(tmp_path), n=1)
    assert str(e.value).startswith("characters/c1/character.yaml: inpaint_box")


@pytest.mark.parametrize("kw", [{"guidance": 0}, {"guidance": -1}, {"steps": 0}, {"steps": 1.5}])
def test_generate_rejects_bad_sampling_args_before_gpu(forge, pipe, kw):
    with pytest.raises(ConfigError):
        forge.generate("c1", "face", seeds=[1], **kw)
    assert pipe.calls == []


@pytest.mark.parametrize("kw", [{"strength": 0}, {"strength": 1.5}, {"steps": 0}, {"guidance": 0}])
def test_inpaint_rejects_bad_sampling_args_before_gpu(forge, pipe, tmp_path, kw):
    with pytest.raises(ConfigError):
        forge.inpaint("c1", "hurt", make_source(tmp_path), seeds=[1], **kw)
    assert pipe.calls == []


def test_overridden_sampling_values_are_recorded_in_overrides(forge, tmp_path):
    p = forge.generate("c1", "face", seeds=[1], guidance=6, steps=20)[0]
    assert read_params(p)["overrides"] == {"guidance": 6, "steps": 20}
    p = forge.inpaint("c1", "hurt", make_source(tmp_path), seeds=[1], strength=0.4)[0]
    assert read_params(p)["overrides"] == {"strength": 0.4}
    p = forge.generate("c1", "face", seeds=[1])[0]
    assert read_params(p)["overrides"] == {}


def fake_gpu_libs(monkeypatch):
    """torch・diffusers・transformers の偽物を入れ、from_pretrained の引数と呼ばれた設定を記録する。"""
    rec = SimpleNamespace(kwargs={}, calls=[])

    class FakeVae:
        def enable_slicing(self): rec.calls.append("vae_slicing")
        def enable_tiling(self): rec.calls.append("vae_tiling")

    class FakePipeObj:
        scheduler = SimpleNamespace(config={})
        vae = FakeVae()
        def to(self, device): return self
        def enable_attention_slicing(self): rec.calls.append("attention_slicing")

    class FakeSDXL:
        @staticmethod
        def from_pretrained(name, **kw):
            rec.kwargs.update(kw)
            return FakePipeObj()

    fake_diffusers = SimpleNamespace(
        __version__="0.42.1",
        StableDiffusionXLPipeline=FakeSDXL,
        EulerAncestralDiscreteScheduler=SimpleNamespace(from_config=lambda c: "sched"),
    )
    fake_torch = SimpleNamespace(
        __version__="2.0", float16="fp16",
        backends=SimpleNamespace(cudnn=SimpleNamespace(deterministic=False, benchmark=True)),
        cuda=SimpleNamespace(get_device_name=lambda i: "FakeGPU", empty_cache=lambda: None),
        Generator=lambda: SimpleNamespace(manual_seed=lambda s: ("gen", s)),
    )
    monkeypatch.setitem(sys.modules, "diffusers", fake_diffusers)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(__version__="5.0"))
    return rec


def test_load_pipeline_passes_custom_revision_without_v_prefix(monkeypatch):
    # diffusers は custom_revision を PyPI の版名（"0.42.1"）と比べ、自分で "v" を付ける。
    # "v0.42.1" を渡すと「存在しない」と止まる
    rec = fake_gpu_libs(monkeypatch)
    from artgen.forge import load_pipeline

    load_pipeline()
    assert rec.kwargs["custom_revision"] == "0.42.1"
    assert rec.kwargs["custom_pipeline"] == "lpw_stable_diffusion_xl"


def test_attach_builds_forge_with_env_and_runs_dir(monkeypatch, tmp_path):
    fake_gpu_libs(monkeypatch)
    from artgen.forge import attach

    f = attach(object(), tmp_path, tmp_path / "base")
    assert f.env["diffusers"] == "0.42.1" and f.env["gpu"] == "FakeGPU"
    assert f.out_dir == tmp_path / "base" / "runs" and f.out_dir.is_dir()
    assert f.selected.selected_dir == tmp_path / "base" / "selected"


def test_attach_rereads_commit_each_call(monkeypatch, tmp_path):
    fake_gpu_libs(monkeypatch)
    import artgen.forge as F

    commits = iter(["aaa1111", "bbb2222"])
    monkeypatch.setattr(F, "_git_commit", lambda root: next(commits))
    assert F.attach(object(), tmp_path, tmp_path / "b").env["commit"] == "aaa1111"
    assert F.attach(object(), tmp_path, tmp_path / "b").env["commit"] == "bbb2222"


def test_load_pipeline_skips_memory_saving_by_default_for_speed(monkeypatch):
    rec = fake_gpu_libs(monkeypatch)
    from artgen.forge import load_pipeline

    load_pipeline()
    assert "attention_slicing" not in rec.calls and "vae_tiling" not in rec.calls


def test_load_is_removed():
    import artgen.forge as F

    assert not hasattr(F, "load")


def test_generate_multiple_characters_in_one_run(forge):
    paths = forge.generate(["c1", "c2"], "face", seeds=[7, 8])
    assert [p.name for p in paths] == ["c1_face_7.png", "c1_face_8.png", "c2_face_7.png", "c2_face_8.png"]
    assert len({p.parent.name for p in paths}) == 1 and len({p.parent for p in paths}) == 2


def test_generate_checks_all_characters_before_gpu(forge, pipe):
    with pytest.raises(ConfigError, match="characters/nope/character.yaml"):
        forge.generate(["c1", "nope"], "face", seeds=[1])
    assert pipe.calls == []


def test_style_argument_overrides_and_is_recorded(forge, pipe):
    p = forge.generate("c1", "face", seeds=[1], style="t")[0]
    assert "watercolor" in pipe.calls[0][1]["prompt"]
    assert read_params(p)["style"] == "t"
    assert read_params(p)["overrides"]["style"] == "t"


def test_same_style_as_config_is_not_recorded(forge):
    p = forge.generate("c1", "face", seeds=[1], style="s")[0]
    assert "style" not in read_params(p)["overrides"]


def test_fullbody_inherits_adopted_face_style(forge, pipe, capsys):
    face = forge.generate("c1", "face", seeds=[1], style="t")[0]
    forge.selected.adopt(face)
    p = forge.generate("c1", "fullbody", seeds=[2])[0]
    assert read_params(p)["style"] == "t"
    assert "採用した顔" in capsys.readouterr().out


def test_face_generation_does_not_inherit(forge):
    forge.selected.adopt(forge.generate("c1", "face", seeds=[1], style="t")[0])
    assert read_params(forge.generate("c1", "face", seeds=[2])[0])["style"] == "s"


def test_generate_rejects_duplicate_characters_before_gpu(forge, pipe):
    with pytest.raises(ConfigError, match="重複.*c1"):
        forge.generate(["c1", "c2", "c1"], "face", seeds=[1])
    assert pipe.calls == []


def test_inpaint_with_face_lacking_params_says_to_readopt(forge, pipe):
    face = forge.selected.face_path("c1")
    face.parent.mkdir(parents=True)
    Image.new("RGB", (1024, 1024)).save(face)
    with pytest.raises(ConfigError, match="採用し直す"):
        forge.inpaint("c1", "hurt", seeds=[3])
    assert pipe.calls == []


def test_inpaint_records_source_hash_and_adopt_blocks_after_readopt(forge):
    import hashlib

    face = adopt(forge, forge.generate("c1", "face", seeds=[1])[0])
    expr = forge.inpaint("c1", "hurt", seeds=[3])[0]
    assert read_params(expr)["source_sha256"] == hashlib.sha256(face.read_bytes()).hexdigest()
    adopt(forge, forge.generate("c1", "face", seeds=[2])[0])  # 顔を採用し直す
    with pytest.raises(ConfigError, match="今の顔から作っていない"):
        adopt(forge, expr)


# --- その場の画風 -----------------------------------------------------

SOFT = {"name": "soft", "prompt": ["flat color", "thin lines"], "negative": ["gradient"]}


def test_generate_with_inline_style_records_definition(forge, pipe):
    p = forge.generate("c1", "face", seeds=[1], style=SOFT)[0]
    assert "flat color" in pipe.calls[0][1]["prompt"]
    assert "gradient" in pipe.calls[0][1]["negative_prompt"]
    params = read_params(p)
    assert params["style"] == "soft"
    assert params["overrides"]["style"] == "soft"
    assert params["overrides"]["style_definition"] == {
        "prompt": ["flat color", "thin lines"], "negative": ["gradient"],
    }


def test_inline_style_matching_character_style_name_is_still_recorded(forge):
    p = forge.generate("c1", "face", seeds=[1], style={"name": "s", "prompt": ["mine"]})[0]
    o = read_params(p)["overrides"]
    assert o["style"] == "s" and o["style_definition"] == {"prompt": ["mine"], "negative": []}


def test_inline_style_wins_over_repo_style_of_same_name(forge, pipe):
    forge.generate("c1", "face", seeds=[1], style={"name": "t", "prompt": ["inline-tag"]})
    prompt = pipe.calls[0][1]["prompt"]
    assert "inline-tag" in prompt and "watercolor" not in prompt


def test_repo_style_name_records_no_definition(forge):
    p = forge.generate("c1", "face", seeds=[1], style="t")[0]
    assert "style_definition" not in read_params(p)["overrides"]


def test_generate_rejects_bad_inline_style_before_gpu(forge, pipe):
    with pytest.raises(ConfigError, match="prompt"):
        forge.generate("c1", "face", seeds=[1], style={"name": "x", "prompt": []})
    assert pipe.calls == []


def test_inpaint_with_inline_style(forge, pipe):
    adopt(forge, forge.generate("c1", "face", seeds=[1])[0])
    pipe.calls.clear()
    p = forge.inpaint("c1", "hurt", seeds=[3], style=SOFT)[0]
    assert "flat color" in pipe.calls[0][1]["prompt"]
    assert read_params(p)["overrides"]["style_definition"]["prompt"] == ["flat color", "thin lines"]


def test_inline_style_inherited_by_expression_and_fullbody(forge, pipe, capsys):
    adopt(forge, forge.generate("c1", "face", seeds=[1], style=SOFT)[0])
    pipe.calls.clear()
    expr = forge.inpaint("c1", "hurt", seeds=[3])[0]
    body = forge.generate("c1", "fullbody", seeds=[2])[0]
    assert "flat color" in pipe.calls[0][1]["prompt"]
    assert "flat color" in pipe.calls[1][1]["prompt"]
    for p in (expr, body):
        params = read_params(p)
        assert params["style"] == "soft"
        assert params["overrides"]["style_definition"] == {
            "prompt": ["flat color", "thin lines"], "negative": ["gradient"],
        }
    assert "採用した顔" in capsys.readouterr().out


def test_inherited_style_without_repo_file_or_definition_is_an_error(forge, pipe):
    from artgen.pnginfo import save_png

    face = adopt(forge, forge.generate("c1", "face", seeds=[1])[0])
    params = read_params(face)
    params["style"] = "gone"
    save_png(Image.open(face).convert("RGB"), face, params)
    pipe.calls.clear()
    with pytest.raises(ConfigError, match="gone.*styles/gone.yaml|styles/gone.yaml.*gone"):
        forge.inpaint("c1", "hurt", seeds=[3])
    assert pipe.calls == []


def test_style_argument_beats_inherited_definition(forge, pipe):
    adopt(forge, forge.generate("c1", "face", seeds=[1], style=SOFT)[0])
    p = forge.generate("c1", "fullbody", seeds=[2], style="t")[0]
    assert read_params(p)["style"] == "t"
    assert "style_definition" not in read_params(p)["overrides"]
