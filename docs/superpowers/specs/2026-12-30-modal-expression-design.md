# 表情の差分を Modal で作る（設計）

## 目的

依頼者は Colab を使わないことにした。表情の差分を作る処理（`Forge.inpaint`）を呼ぶのはノートブックだけだったので、Modal の道から作れるようにする。

やらないこと: 顔の自動検出、枠をドラッグして決める画面、顔以外（全身）の描き直し。

## 描き直す範囲の決め方

| 案 | 決め方 | 代償 |
|---|---|---|
| A（採用） | Claude が顔の元絵を見て `inpaint_box` を書き、赤枠を重ねた承認ページで依頼者が確かめる | 直しは言葉のやり取りになる |
| B | 依頼者がページ上で枠を引き、座標を Claude に貼る | 画面を作って保守する |
| C | Modal で顔を自動検出する | モデルが増え、外れたときは結局 A か B が要る |

A は切り出しの範囲（`cutouts`）と同じ手順になる。依頼者が 2026-12-30 に A を選んだ。

型の既定の範囲 `[320, 260, 720, 660]` は、見本 4 人の全員で目の一部か全部を外す。次のようにする。

- 範囲の置き場は `character.yaml` の `inpaint_box` だけにする
- `templates/face.yaml` の `inpaint.box`、`selection.json`（ノートブックの画面が書いていた）は廃止する。`strength` と `feather` は型に残す
- `inpaint_box` の無いキャラクターの表情のジョブは、Modal を起動する前に止める
- 承認ページは `python -m artgen.inpaint_review <id> [<id> ...]` で作る。顔の元絵に赤枠を重ね、表情の一覧を添える。承認は記録しない（`cutouts` と同じ）

## 使い方

ジョブに `expression` を足す。`template` は `face` だけ。

```json
[{"char": "knight", "template": "face", "expression": "hurt", "n": 4}]
```

任意で `strength`（描き直しの強さ。`expression` のあるジョブだけ）を書ける。ほかのキーは今と同じ。`generate`・`adopt`・`install`・`export` の順も同じ。

## 決めたこと（Claude の判断）

- **元にする顔は、取り込み済みの `characters/<id>/source/face.png`。** リポジトリを clone し直しても表情を足せる。顔を採用し直して `install` していないときは、古い顔で作らないように止める
- **`adopt` も同じ顔と照合する。** 別の顔から作った表情は採用できない
- **候補のページには、見出しの下に元の顔を 1 枚置く。** 候補に番号、元の顔に番号なし。候補の図には表情の名前を出す
- **候補の背景消しは今のまま（既定で行う）。**
- **画風は元の顔に合わせる**（`Forge.inpaint` の今の動き）

## エラー

すべて Modal を起動する前に止める: `expression` が `character.yaml` に無い、`template` が `face` でない、`inpaint_box` が無い・画像の外・`feather` に対して小さい、元の顔が無い・大きさが型と違う・生成の条件が無い、`expression` の無いジョブの `strength`。

## 確かめ方

- pytest（偽のパイプライン）: ジョブの読み込み、実行、`adopt` の照合、候補のページ、承認ページ
- 本物の Modal: 一時フォルダに写して、騎士の `hurt` と `shout` を 4 枚ずつ（T4 で 8 枚と背景消し。10〜20 円の見込み）。四角の外が元の顔と同じことを画素で確かめ、候補のページを依頼者に見せる。動かす前にもう一度伝える
- 見本の 4 人には `inpaint_box` と表情の絵をコミットしない（今と同じ）

## ドキュメント

`README.md`・`README.en.md`・`docs/guide.md`・`CLAUDE.md`・`HANDOVER.md` を直す。ゲームのリポジトリの `new-game/SKILL.md` の Colab の記述は、`docs/guide.md` の節 2 を指すように直す。
