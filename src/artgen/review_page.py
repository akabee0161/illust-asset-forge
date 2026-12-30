"""候補のページ（1 枚の HTML）。Artifact で依頼者に見せる。GPU も Modal も要らない。

全部の候補を番号順に、キャラクターごとの見出しの下に並べる（依頼者が全部を目で見る。機械的には外さない）。
絵は長辺 THUMB の JPEG に縮めて data URI で埋め込む（200 枚でもページの上限 16MB に収める）。
候補の隣にマスク（`<名前>.matte.png`。`cloud page` などが Modal で作る）があれば、背景を消した絵も並べる。
背景を消した絵は、defaults.yaml の `preview_background` の色（無ければ市松模様）の上に置く。
"""

from __future__ import annotations

import base64
import hashlib
import html
import io
from pathlib import Path

from PIL import Image

from artgen.config import ConfigError, load_character, load_preview_background
from artgen.matte import candidate_matte_path, harden
from artgen.pnginfo import MissingParamsError, read_params
from artgen.rounds import Candidate, Round

THUMB = 320
THUMB_PAIR = 240  # 背景を消した絵と 2 枚並べるときの長辺
_CHECKER = ((0xDF, 0xE3, 0xE8), (0xFF, 0xFF, 0xFF))
_CHECKER_CELL = 16

_CSS = """
:root{--bg:#faf8f4;--fg:#1f1d1a;--muted:#6b665e;--card:#fff;--line:#d9d3c8;--accent:#8a3b12}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#1a1917;--fg:#ece8e1;--muted:#a39d92;--card:#24221f;--line:#3a3732;--accent:#e8a070}}
:root[data-theme="dark"]{--bg:#1a1917;--fg:#ece8e1;--muted:#a39d92;--card:#24221f;--line:#3a3732;--accent:#e8a070}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
main{max-width:960px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:1.3rem;margin:0 0 4px}
p.lead{color:var(--muted);margin:0 0 20px}
h2{font-size:1.1rem;margin:28px 0 10px;padding-bottom:4px;border-bottom:1px solid var(--line)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
figure{margin:0;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px}
figure img{width:100%;height:auto;display:block;border-radius:4px;background:#fff}
figcaption{margin-top:8px;font-size:.85rem;color:var(--muted);word-break:break-all}
figcaption b{color:var(--fg);font-size:1rem}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:4px}
"""


def _jpeg_uri(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _background(size: tuple[int, int], color: str | None) -> Image.Image:
    """背景を消した絵を置く下地。color（#rrggbb）が無ければ市松模様。"""
    if color is not None:
        return Image.new("RGBA", size, color)
    base = Image.new("RGBA", size, _CHECKER[1])
    light = Image.new("RGBA", (_CHECKER_CELL, _CHECKER_CELL), _CHECKER[0])
    for y in range(0, size[1], _CHECKER_CELL):
        for x in range(0, size[0], _CHECKER_CELL):
            if (x // _CHECKER_CELL + y // _CHECKER_CELL) % 2 == 0:
                base.paste(light, (x, y))
    return base


def _cut_uri(path: Path, mask_path: Path, size: int, color: str | None) -> str:
    """背景をマスクで消し、表示用の背景色（無ければ市松模様）に置いた絵（書き出しと同じ harden を使う）。"""
    with Image.open(path) as im, Image.open(mask_path) as m:
        rgba = im.convert("RGBA")
        rgba.putalpha(harden(m).resize(rgba.size))
    # アルファを掛けた形で縮め、透明の縁が黒ずむのを防ぐ
    small = rgba.convert("RGBa")
    small.thumbnail((size, size), Image.Resampling.LANCZOS)
    flat = _background(small.size, color)
    flat.alpha_composite(small.convert("RGBA"))
    return _jpeg_uri(flat.convert("RGB"))


def _thumb_uri(source: Path | io.BytesIO, size: int = THUMB) -> str:
    with Image.open(source) as im:
        im = im.convert("RGB")
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
    return _jpeg_uri(im)


def _tags_text(overrides: dict) -> str:
    labels = {"extra": "足す", "remove": "消す", "extra_negative": "ネガティブに足す", "remove_negative": "ネガティブから消す"}
    parts = []
    for key, label in labels.items():
        value = overrides.get(key)
        if value:
            parts.append(f"{label}: {', '.join(value) if isinstance(value, list) else value}")
    return " / ".join(parts) if parts else "足し引きなし"


def _figure(c: Candidate, preview_bg: str | None) -> tuple[str, str, str | None]:
    """(HTML, キャラクター名, 表情の元にした顔の SHA-256 か None) を返す。"""
    try:
        params = read_params(c.path)
    except (MissingParamsError, OSError):
        params = {}
    overrides = params.get("overrides") if isinstance(params.get("overrides"), dict) else {}
    mask = candidate_matte_path(c.path)
    if mask.is_file():  # 背景を消した絵を隣に並べる（2 枚になるので、少し小さく縮める）
        images = (
            f'<div class="pair"><img alt="{c.number} 番" src="{_thumb_uri(c.path, THUMB_PAIR)}">'
            f'<img class="cut" alt="{c.number} 番（背景を消した）" src="{_cut_uri(c.path, mask, THUMB_PAIR, preview_bg)}"></div>'
        )
    else:
        images = f'<img alt="{c.number} 番" src="{_thumb_uri(c.path)}">'
    kind = str(params.get("template", ""))
    if params.get("source"):  # 表情の候補（顔の一部を描き直した絵）
        kind += f"（表情 {params.get('expression', '不明')}）"
    body = (
        f"<figure>{images}"
        f"<figcaption><b>{c.number} 番</b> シード {html.escape(str(params.get('seed', '不明')))}"
        f" / {html.escape(kind)}<br>"
        f"{html.escape(_tags_text(overrides))}<br>{html.escape(c.path.name)}</figcaption></figure>"
    )
    return body, str(params.get("character", "")), params.get("source_sha256")


def _heading(char: str, root: Path | None) -> str:
    """見出しは「名前（ID）」。root が無いか設定が読めなければ ID だけ。"""
    if root is not None and char:
        try:
            name = load_character(root, char).name
        except (ConfigError, OSError):
            name = ""
        if name:
            return html.escape(f"{name}（{char}）")
    return html.escape(char or "不明")


def _base_figure(char: str, root: Path | None, shas: set[str]) -> str:
    """表情の元にした顔（番号なし）。今の source/face.png が候補の元と同じときだけ出す。"""
    if root is None or not shas:
        return ""
    face = root / "characters" / char / "source" / "face.png"
    if not face.is_file():
        return ""
    data = face.read_bytes()  # 照合した中身をそのまま出す（読み直すと、間に差し替わった絵が出る）
    if hashlib.sha256(data).hexdigest() not in shas:
        return ""
    return f'<figure><img alt="元の顔" src="{_thumb_uri(io.BytesIO(data))}"><figcaption>元の顔</figcaption></figure>'


def _preview_background(root: Path | None) -> str | None:
    if root is None:
        return None
    try:
        return load_preview_background(root)
    except (ConfigError, OSError):
        return None


def build_page(round_: Round, out_path: Path, root: Path | None = None) -> Path:
    preview_bg = _preview_background(root)
    groups: dict[str, list[str]] = {}  # 最初に出た順で、キャラクターごとにまとめる
    base_shas: dict[str, set[str]] = {}
    can_flip = False  # 表情の候補は左右反転できない
    for c in sorted(round_.candidates, key=lambda c: c.number):
        fig, char, base_sha = _figure(c, preview_bg)
        groups.setdefault(char, []).append(fig)
        if base_sha:
            base_shas.setdefault(char, set()).add(base_sha)
        else:
            can_flip = True
    chars = [c for c in groups if c]
    sections = "".join(
        f'<h2>{_heading(char, root)}</h2><div class="grid">'
        f'{_base_figure(char, root, base_shas.get(char, set()))}{"".join(figs)}</div>' for char, figs in groups.items()
    )
    how = "（「採用」か「左右反転して採用」）" if can_flip else ""
    title = f"候補 {'・'.join(chars) or '不明'} {round_.run_id}"
    page = (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{_CSS}</style></head><body><main>"
        f"<h1>{html.escape(title)}</h1>"
        f'<p class="lead">採用する候補を、番号で教えてください{how}。'
        "2 枚並んでいるときは、右が背景を消した絵です。</p>"
        f"{sections}</main></body></html>"
    )
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return out_path
