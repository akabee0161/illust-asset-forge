"""生成のジョブ。ファイルの読み込み（このサーバー）と、Forge に流す実行（Modal の上）。

Modal も torch も import しない。ジョブのファイルの誤りは、Modal を起動する前に止める。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path

from PIL import Image

from artgen.config import ConfigError, inline_style, load_character, load_style, load_template
from artgen.forge import Forge
from artgen.local import LocalDirs, check_face_installed
from artgen.mask import check_box, check_feather
from artgen.pnginfo import MissingParamsError, read_params
from artgen.prompt import Overrides
from artgen.selection import _check_name_part

REQUIRED_GPU = "Tesla T4"

_TEXT_KEYS = ("extra", "remove", "extra_negative", "remove_negative")


@dataclass(frozen=True)
class GenerateJob:
    char: str
    template: str
    n: int | None = None
    seeds: list[int] | None = None
    extra: str = ""
    remove: str = ""
    extra_negative: str = ""
    remove_negative: str = ""
    guidance: float | None = None
    steps: int | None = None
    expression: str | None = None
    strength: float | None = None


def load_jobs(path: Path, root: Path) -> list[GenerateJob]:
    """ジョブの JSON（配列）を読む。誤りは `<ファイル名>: [<番号>].<キー>: <理由>` の ConfigError。"""
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"{path.name}: 読めない: {e}") from e
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path.name}: JSON として読めない: {e}") from e
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"{path.name}: ジョブの配列（1 件以上）でない")
    known = {f.name for f in fields(GenerateJob)}
    jobs = []
    for i, entry in enumerate(raw):
        def fail(key: str, why: str) -> ConfigError:
            return ConfigError(f"{path.name}: [{i}].{key}: {why}")

        if not isinstance(entry, dict):
            raise ConfigError(f"{path.name}: [{i}]: 組（オブジェクト）でない")
        for key in entry:
            if key not in known:
                raise fail(key, f"知らないキー（使えるのは {', '.join(sorted(known))}）")
        for key in ("char", "template", *_TEXT_KEYS):
            if key in entry and not isinstance(entry[key], str):
                raise fail(key, f"文字列でない: {entry[key]!r}")
        for key in ("char", "template"):
            if key not in entry:
                raise fail(key, "必須のキーが無い")
        if (entry.get("n") is None) == (entry.get("seeds") is None):
            raise fail("n", "n と seeds のちょうど一方を書く")
        for key in ("char", "template"):
            # 設定は `knight/../knight` のようなパスでも読めるが、Modal の上の保存先の名前で止まる。起動の前に止める
            try:
                _check_name_part(entry[key], key)
            except ConfigError as e:
                raise fail(key, f"名前に使えない値: {entry[key]!r}") from e
        try:
            character = load_character(root, entry["char"])
        except ConfigError as e:
            raise fail("char", str(e)) from e
        try:
            template = load_template(root, entry["template"])
        except ConfigError as e:
            raise fail("template", str(e)) from e
        if entry.get("seeds") is not None and not isinstance(entry["seeds"], list):
            raise fail("seeds", f"整数の一覧でない: {entry['seeds']!r}")
        try:
            Forge._seeds(entry.get("n"), entry.get("seeds"))
        except ConfigError as e:
            raise fail("seeds" if entry.get("seeds") is not None else "n", str(e)) from e
        seeds = entry.get("seeds")
        if seeds is not None and len(set(seeds)) != len(seeds):
            # 同じシードは同じ名前の絵を 2 回書き、Modal の上で止まって 1 回り分が失われる
            raise fail("seeds", f"同じシードが重複している: {seeds}")
        try:
            Overrides.from_args(*(entry.get(k, "") for k in _TEXT_KEYS))
        except ConfigError as e:
            raise fail("extra", str(e)) from e
        try:
            Forge._check_sampling(entry.get("guidance", 1), entry.get("steps", 1), entry.get("strength"))
        except ConfigError as e:
            raise fail(str(e).split(":", 1)[0], str(e)) from e
        expression = entry.get("expression")
        if expression is None:
            if entry.get("strength") is not None:
                raise fail("strength", "expression のあるジョブでだけ書ける")
        else:
            why = _expression_error(expression, character, template)
            if why:
                raise fail("expression", why)
            strength = entry.get("strength", template.inpaint_strength)
            if strength is None:
                strength = template.inpaint_strength
            steps = entry.get("steps") or template.steps
            if int(steps * strength) < 1:  # 描き直しが 1 段も動かず、Modal の上で止まる
                raise fail("strength", f"steps {steps} では小さすぎる: {strength}")
        jobs.append(GenerateJob(**entry))
    return jobs


def _expression_error(expression, character, template) -> str | None:
    """表情のジョブを Modal で作れない理由。作れるなら None。"""
    if template.name != "face":
        return f"template が face のジョブだけで使える: {template.name!r}"
    if not isinstance(expression, str) or expression not in character.expressions:
        return f"characters/{character.id}/character.yaml の expressions に無い: {expression!r}"
    if not expression or "\0" in expression:
        return f"expression: ファイル名に使えない値: {expression!r}"
    try:
        _check_name_part(expression, "expression")
        if character.inpaint_box is None:
            raise ConfigError(f"characters/{character.id}/character.yaml: inpaint_box: 範囲が無い")
        if template.inpaint_strength is None or template.inpaint_feather is None:
            raise ConfigError("templates/face.yaml: inpaint: strength と feather が無い")
        try:
            check_box(character.inpaint_box, (template.width, template.height))
            check_feather(character.inpaint_box, template.inpaint_feather)
        except ConfigError as e:
            raise ConfigError(f"characters/{character.id}/character.yaml: {e}") from e
    except ConfigError as e:
        return str(e)
    return None


def _check_face_style(root: Path, where: str, params: dict) -> None:
    """表情は元の顔の画風で描く（`Forge.resolve_style`）。Modal の上で止まると、同じ回の絵が全部失われる。"""
    name = params.get("style")
    if not isinstance(name, str) or not name:
        raise ConfigError(f"{where}: 条件に画風（style）が無い")
    overrides = params.get("overrides")
    definition = overrides.get("style_definition") if isinstance(overrides, dict) else None
    try:
        if definition is None:
            load_style(root, name)
        else:
            inline_style({"name": name, **definition})
    except (ConfigError, TypeError) as e:
        raise ConfigError(f"{where}: 顔の画風 {name!r} が使えない: {e}") from e


def _expression_base(root: Path, dirs: LocalDirs, char: str) -> bytes:
    """表情の元にする顔を確かめて返す。"""
    face = check_face_installed(root, dirs, char)
    where = f"characters/{char}/source/face.png"
    try:
        params = read_params(face)
    except (MissingParamsError, OSError) as e:
        raise ConfigError(f"{where}: 生成の条件が読めない（画風を合わせられない）: {e}") from e
    _check_face_style(root, where, params)
    tpl = load_template(root, "face")
    with Image.open(face) as im:
        size = im.size
        mode = im.mode
        transparent = "transparency" in im.info
    if mode != "RGB" or transparent:  # 描き直しは RGB にして行うので、範囲の外の透明度が失われる
        kind = "透明色のある " + mode if transparent else mode
        raise ConfigError(f"{where}: 透明度のない RGB の画像だけを描き直せる: {kind}")
    if size != (tpl.width, tpl.height):
        raise ConfigError(
            f"{where}: 画像の大きさが型 face と違う: {size[0]}x{size[1]}（必要: {tpl.width}x{tpl.height}）"
        )
    return face.read_bytes()


def collect_faces(root: Path, dirs: LocalDirs, jobs: list[GenerateJob]) -> dict[str, bytes]:
    """Modal の上に置く顔を、キャラクターごとに集める。

    表情のジョブは、取り込み済みの顔（characters/<char>/source/face.png）を描き直す元にする。
    全身絵などは、採用した顔（local/selected/<char>/face.png）の画風を引き継ぐ。
    """
    faces: dict[str, bytes] = {}
    for job in jobs:
        if job.expression is not None and job.char not in faces:
            faces[job.char] = _expression_base(Path(root), dirs, job.char)
    expression_chars = set(faces)
    for job in jobs:
        if job.expression is not None or job.template == "face":
            continue
        face = dirs.selected / job.char / "face.png"
        data = face.read_bytes() if face.is_file() else None
        # 採用中の顔が無いのに表情の顔を置くと、このジョブの画風が表情のジョブの有無で変わる
        if job.char in expression_chars and faces[job.char] != data:
            raise ConfigError(
                f"{job.char}: 表情に使う顔（source/face.png）と、ほかのジョブに使う採用中の顔"
                "（local/selected）が違う（または無い）。表情のジョブを分けて実行する"
            )
        if data is not None:
            faces[job.char] = data
    return faces


def run_jobs(
    forge: Forge, jobs: list[GenerateJob], commit: str, faces: dict[str, bytes],
) -> list[tuple[str, bytes]]:
    """ジョブを順に生成し、(forge.out_dir からの相対パス, PNG のバイト) を返す。T4 でなければ何も生成しない。"""
    gpu = forge.env.get("gpu")
    if gpu != REQUIRED_GPU:
        raise RuntimeError(f"GPU が {REQUIRED_GPU} でない（{gpu!r}）。同じシードでも絵が変わるので生成しない")
    forge.env["commit"] = commit
    for char, data in faces.items():
        face = forge.selected.face_path(char)
        face.parent.mkdir(parents=True, exist_ok=True)
        face.write_bytes(data)
    outputs: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    for job in jobs:
        common = dict(
            n=job.n, seeds=job.seeds, extra=job.extra, remove=job.remove,
            extra_negative=job.extra_negative, remove_negative=job.remove_negative,
            guidance=job.guidance, steps=job.steps,
        )
        if job.expression is None:
            paths = forge.generate([job.char], job.template, **common)
        else:
            paths = forge.inpaint(job.char, job.expression, strength=job.strength, **common)
        for p in paths:
            rel = p.relative_to(forge.out_dir).as_posix()
            if rel in seen:
                raise RuntimeError(f"同じ名前の絵が 2 回できた（上書きされる）: {rel}")
            seen.add(rel)
            outputs.append((rel, p.read_bytes()))
    return outputs
