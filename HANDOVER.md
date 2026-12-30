# illust-asset-forge 引き継ぎ

## 進捗
作業: forge 本体に切り出しと背景消しを入れる
工程:
1. 設計（docs/superpowers/specs/2026-11-24-cutout-design.md）（完了）
2. 実装計画（docs/superpowers/plans/2026-11-24-cutout.md）（完了）
3. 実装と、一時フォルダでの本物の Modal での確かめ（完了）
4. コピー先の UPSTREAM.md の該当の行を「戻した」に直す（コピー先の PR）（完了）
段階: 完了
次にやること:
- なし

以後このリポジトリは、各作品のリポジトリへ丸ごとコピーして使う（作品ごとの作り込みはコピーの側で行う。`docs/guide.md` 7）。

## 概要

ゲーム用のキャラクターのイラストを Modal（T4）の GPU で生成する汎用のリポジトリ。Modal の道（`artgen.cloud`）は、最初のコピー先で作ったものを持ち帰った（コピー先の顔の切り出し `face_crop`・`crop_review` は、テンプレートごとの切り出しと背景消し `cutout`・`cutout_review`・`matte` に広げて、持ち帰った。`docs/guide.md` 4）。設計は `docs/superpowers/specs/2026-11-21-illust-asset-forge-design.md`。使い方は `docs/guide.md`、作業規約は `CLAUDE.md`。

## 状態

- Modal の道（`python -m artgen.cloud`）を PR #6 で入れた。main（`fc4e601`）を新しく clone し、docs/guide.md の節 2 の手順で騎士の顔 2 枚を T4 で作れた（2026-11-24）。シード 3034254740 は、前回 Modal で作った絵と画素まで一致した。Modal の Volume `illust-asset-forge-models` にモデルが入っている
- 表情の差分は、Modal の道ではまだ作れない（`forge.py` の `Forge.inpaint` を Modal から呼ぶ処理が無い）。以前の生成の道（ノートブック）は今後使わないため文書から外した。コード（`notebooks/`・`requirements-colab.txt`・`picker` など）の削除と、Modal で表情を作る実装は未着手
- GPU なしで動く部分（設定・プロンプト・PNG の条件・マスク・書き出し・`forge.py` の偽パイプラインでのテスト）は pytest で確かめ済み
- ブランチ全体の最終レビュー済み（初期実装の分）。Critical 1・Important 4・Minor 7 をすべて直した
- 型 face（左向き・頭から胸まで）の初期値・既定の範囲（`inpaint.box`）・画風の候補は、調整が要る可能性がある
- 画風 soft-cel を足した。画風はその場で辞書に書いても使える
- 画風 thick-line-flat を、見比べの結果で洗練した（設計は `docs/superpowers/specs/2026-11-22-thick-line-flat-refine-design.md`）。元の定義に、髪の描き込み（`messy hair` など 5 つ）と鮮やかすぎる色（`colorful` など 3 つ）を避けるネガティブを足した。色の指定で服の色が設定より薄くなることがあるが、依頼者は許容した
- 画風は全キャラクター共通のデフォルト（`defaults.yaml` の `style`、今は thick-line-flat）を使う。`character.yaml` の `style` は、1 人だけ別の画風にするときだけ書く（設計は `docs/superpowers/specs/2026-11-22-default-style-design.md`）。見本 4 人とも `style` を書かず、デフォルトに従う
- 生成は `lpw_stable_diffusion_xl` を使うので、75 トークンを超えるプロンプトも切り詰められずに届き、`(tag:1.3)` の重みも効くと判断している（lpw のソースは未確認。標準の SDXL パイプラインは 77 トークンで切り詰める）
- キャラクターは汎用の見本 4 人（`knight`・`mage`・`schoolboy`・`schoolgirl`）だけ。見本の絵は 8 枚（4 人 × 顔・全身）を T4 で作って取り込み、書き出し済み。騎士・魔法使いの 4 枚は、画風を洗練したときに選んだ絵と、同じシード・同じ GPU で画素まで一致した（顔は左右反転して比べた）。制服の 2 人は候補から選んだ（シードは `characters/<id>/params.json`）
