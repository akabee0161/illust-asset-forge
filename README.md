# illust-asset-forge

ゲームのキャラクターのイラストを、人物の設定ファイルから画像生成 AI で作る道具です。顔と全身の絵を同じ人物と画風で作り、候補から人が選んで、ゲーム用に書き出すまでを扱います。

*A toolkit that generates game character illustrations (face, full body) from a character file, using an image generation AI. → [English README](README.en.md)*

<img src="characters/knight/face.png" height="220" alt="騎士の顔"> <img src="characters/knight/fullbody.png" height="220" alt="騎士の全身"> <img src="characters/mage/face.png" height="220" alt="魔法使いの顔"> <img src="characters/mage/fullbody.png" height="220" alt="魔法使いの全身">

騎士の元になった設定です（[`characters/knight/character.yaml`](characters/knight/character.yaml) から抜粋）。

```yaml
name: 騎士
subject: [1boy, solo, adult]
appearance: [mature male, muscular, broad shoulders, square jaw, short hair, ...]
outfit: [dark grey armor, gold trim, steel shoulder armor, breastplate, gauntlets]
items: [large shield, holding shield]
```

## できること

- **作る:** 人物の設定を、画風・構図と組み合わせて、クラウドの GPU で候補をまとめて作る
- **選ぶ:** 候補を1枚のページに並べて見比べ、番号で採用する
- **表情を足す:** 採用した顔の目や口のあたりだけを描き直して、表情の違う顔を作る
- **書き出す:** 背景を消し、ゲームに合う範囲と大きさに切り出す

## 使い方

Python 3.12 以上と [uv](https://docs.astral.sh/uv/)、GPU を借りる [Modal](https://modal.com/) のアカウントを使います（料金は使った分だけ）。

```bash
uv venv .venv
uv pip install --python .venv/bin/python -e '.[dev,modal]'
.venv/bin/modal token new        # 初回だけ。Modal につなぐ
mkdir -p local/jobs
echo '[{"char": "knight", "template": "face", "n": 4}]' > local/jobs/knight.json
.venv/bin/python -m artgen.cloud generate --jobs local/jobs/knight.json   # 候補のページができる
```

気に入った番号を採用して、書き出します。`<日時>` は、できたページの名前に合わせます。

```bash
.venv/bin/python -m artgen.cloud adopt local/rounds/<日時>.json 2
.venv/bin/python -m artgen.cloud install knight
.venv/bin/python -m artgen.export knight   # characters/knight/ に書き出す
```

ゲームで使うときは、このリポジトリをゲームのリポジトリの中に丸ごとコピーします。

## 開発における工夫など

- **作り直せる:** 生成の条件（プロンプト・シード・版）を PNG に埋め込み、GPU の種類も T4 に固定する。ただし、完全に同じ絵になるとは限らないので、選んだ元の絵も残す
- **画風をそろえる:** 画風は人物の設定と別のファイルに分け、何も書かなければ全員が同じ画風になる
- **選ぶのは人:** 候補は機械で落とさず、全部を並べて見せる

## 開発

```bash
.venv/bin/pytest   # GPU も Modal も使わない
```

| 場所 | 中身 |
|---|---|
| `characters/` | 人物の設定と、できた絵。見本のキャラクターが入っている |
| `styles/`・`templates/` | 画風と、絵の種類（顔・全身）ごとの構図 |
| `src/artgen/` | 道具の本体 |

## 詳しい文書

- [手引き](docs/guide.md)：Modal での作り方、背景の消し方、コピーして使うときの設定
- [`CLAUDE.md`](CLAUDE.md)：Claude が守る決まり

## ライセンスとクレジット

[MIT License](LICENSE) です。画像生成のモデル [Animagine XL 4.0](https://huggingface.co/cagliostrolab/animagine-xl-4.0) はこのリポジトリに含まれず、CreativeML Open RAIL++-M の条件で使います。このライセンスは生成した絵の使い方にも禁止事項を定めているので、使う前に確かめてください。
