"""描き直す範囲（inpaint_box）を依頼者に確かめてもらうための HTML ページを作る。

`python -m artgen.inpaint_review <id> [<id> ...] [--out PATH]`
取り込み済みの顔（characters/<id>/source/face.png）に範囲を赤枠で描き、表情の一覧を添える。
画像は data URI で埋め込むので、1 ファイルのまま Artifact で公開できる。承認は記録しない。
"""

from __future__ import annotations

import argparse
import base64
import html
import io
from pathlib import Path

from PIL import Image

from artgen.config import ConfigError, load_character, load_template
from artgen.mask import check_box, check_feather, overlay_box

PREVIEW_PX = 512


def _section(root: Path, char_id: str, feather: int) -> str:
    character = load_character(root, char_id)
    where = f"characters/{char_id}/character.yaml"
    box = character.inpaint_box
    if box is None:
        raise ConfigError(f"{where}: inpaint_box: 範囲が無い")
    face = root / "characters" / char_id / "source" / "face.png"
    if not face.is_file():
        raise ConfigError(f"characters/{char_id}/source/face.png: 顔が無い")
    with Image.open(face) as im:
        try:
            check_box(box, im.size)
            check_feather(box, feather)
        except ConfigError as e:
            raise ConfigError(f"{where}: {e}") from e
        framed = overlay_box(im, box, width=max(4, im.width // 128))
    framed.thumbnail((PREVIEW_PX, PREVIEW_PX), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    framed.save(buf, format="JPEG", quality=85)
    uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    title = html.escape(f"{character.name}（{char_id}）")
    expressions = "".join(
        f"<li><b>{html.escape(name)}</b>: {html.escape(', '.join(tags))}</li>"
        for name, tags in character.expressions.items()
    )
    return (
        f'<h2>{title}</h2><img src="{uri}" alt="{title}の顔と範囲">'
        f"<p>範囲 {list(box)}</p><ul>{expressions}</ul>"
    )


def build_review(root: Path, chars: list[str], out: Path) -> Path:
    """全員を検査してからページを書く（1 人でも駄目なら何も書かない）。"""
    root, out = Path(root), Path(out)
    feather = load_template(root, "face").inpaint_feather
    if feather is None:
        raise ConfigError("templates/face.yaml: inpaint: strength と feather が無い")
    sections = "".join(_section(root, char_id, feather) for char_id in chars)
    title = html.escape(f"描き直す範囲の確認 {'・'.join(chars)}")
    page = (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:0 auto;padding:16px}"
        "img{max-width:100%;height:auto}</style></head><body>"
        f"<h1>{title}</h1><p>表情を作るときは、赤枠の中だけを描き直します。"
        "目と口が枠の中にあるかを見てください。</p>"
        f"{sections}</body></html>"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m artgen.inpaint_review", description="描き直す範囲の承認ページを作る")
    parser.add_argument("chars", nargs="+", metavar="char_id")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, default=None, help="ページの置き場（既定は local/check/ の下）")
    args = parser.parse_args(argv)
    out = args.out
    if out is None:
        check = args.root / "local" / "check"
        out = (check / args.chars[0] if len(args.chars) == 1 else check) / "inpaint.html"
    try:
        path = build_review(args.root, args.chars, out)
    except (ConfigError, OSError) as e:
        print(f"止まった: {e}")
        return 1
    print(f"作った: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
