# illust-asset-forge の手引き

ゲーム用のキャラクターのイラスト（顔・全身絵）を、Modal の GPU で生成するリポジトリ。

- キャラクターの設定を YAML で持ち、画風・絵の種類（型）と組み合わせてプロンプトを組み立てる
- 生成の条件（プロンプト・シード・版）を PNG に埋め込み、採用した絵を作り直せるようにする
- 採用した絵を、受け渡しの形（顔は 256×256、全身は元の大きさ、`params.json`）に書き出す

GPU を使う処理は、Claude が Modal で動かす（[2. Modal で作る](#2-modal-で作る)）。GPU を使わない処理（設定・プロンプト・書き出し）はサーバーで Claude が動かす。
この文書は**人間向けの手引き**である。Claude が守る作業規約は [`CLAUDE.md`](../CLAUDE.md) にある。

**目次**

1. [ファイルの地図](#1-ファイルの地図)
2. [Modal で作る](#2-modal-で作る)
3. [採用した後の流れ](#3-採用した後の流れ)
4. [切り出しと背景消し](#4-切り出しと背景消し)
5. [ライセンスと再現の限界](#5-ライセンスと再現の限界)
6. [テストの実行](#6-テストの実行)
7. [コピーして使う](#7-コピーして使う)
8. [見本の 4 人](#8-見本の-4-人)

---

## 1. ファイルの地図

| ファイル | 内容 |
|---|---|
| `defaults.yaml` | 全キャラクター共通の設定。`style` がデフォルトの画風（今は `thick-line-flat`） |
| `styles/<name>.yaml` | 画風（プロンプトとネガティブ）。複数ある |
| `templates/face.yaml`・`fullbody.yaml` | 絵の種類（大きさ・構図のタグ・書き出しの大きさ・表情を描き直すときの強さとぼかし幅） |
| `characters/<id>/character.yaml` | キャラクターの設定（外見・表情の一覧・描き直す範囲 `inpaint_box`）。画風 `style` は、デフォルトと違う画風にするときだけ書く |
| `characters/<id>/source/` | 採用した元の画像（受け取ったもの） |
| `characters/<id>/face.png` など・`params.json` | 書き出した受け渡しの形 |
| `characters/<id>/matte/` | 背景のマスク（`cloud matte` が Modal で作る）と、その記録 `matte.json`。リポジトリに入れる（書き出しを Modal 無しで再現するため） |
| `src/artgen/` | `config`（読み込み）・`prompt`（組み立て）・`pnginfo`（条件の読み書き）・`mask`（描き直す範囲）・`selection`（採用した絵の置き場・run の置き場の名前）・`intake`（採用した絵の取り込み）・`export`（書き出し）・`forge`（生成。Modal の上で動く）・`jobs`（Modal のジョブ）・`local`（`local/` の置き場）・`rounds`（1 回りの候補の記録）・`review_page`（候補のページ）・`matte`（背景のマスクの置き場と読み込み・候補のマスクのキャッシュ）・`cutout`（範囲の切り抜きと背景を透明にする描画）・`cutout_review`（切り出しの承認用ページ）・`inpaint_review`（描き直す範囲の承認ページ）・`modal_app`（Modal の入口）・`cloud`（Modal の道の CLI） |

---

## 2. Modal で作る

たくさんの候補を作るときは、Claude がこのサーバーから Modal の GPU（T4）で作る。依頼者は、候補のページ（Artifact）を見て番号で答えるだけ。型 face は、左向きの頭から胸までの構図で作る（右向きに出た顔は、採用のときに `--flip` で反転する）。画風は、`character.yaml` に `style` があればその画風、無ければ `defaults.yaml` の `style` になる。

### 最初の一度

1. 依頼者が Modal のアカウントを作り（Starter）、管理画面で使う金額の上限を決める（任意）
2. `uv venv .venv && uv pip install -e '.[dev,modal]'`（Modal のライブラリを venv に入れる）
3. このサーバーで、Claude が `.venv/bin/modal token new` を実行する。出た URL を依頼者がブラウザで開いて承認する。鍵は `~/.modal.toml` に入り、リポジトリには入らない（同じサーバーで一度承認していれば要らない）

### 流れ（forge のフォルダで実行する）

1. ジョブのファイル（JSON の配列）を `local/jobs/` に書く。例: 騎士の顔を、決まったシードの 1 枚と新しいシードの 3 枚

   ```json
   [
     {"char": "knight", "template": "face", "seeds": [3034254740]},
     {"char": "knight", "template": "face", "n": 3}
   ]
   ```

   キーは `char`・`template` と、`n`（枚数）か `seeds`（シードの一覧）のどちらか一方、任意で `extra`・`remove`・`extra_negative`・`remove_negative`・`guidance`・`steps`（タグの追加・削除と、生成の強さ・段数）。画風（`style`）は書けない（デフォルトの画風か、`character.yaml` の `style` で作る）。誤りは Modal を起動する前に、`ファイル名: [番号].キー: 理由` で止まる。表情の差分のキーは[表情の差分を作る](#表情の差分を作る)。顔以外（全身など）のジョブは、`local/selected/<id>/face.png` があればそれを Modal の上に置き、顔の画風を引き継ぐ
2. `.venv/bin/python -m artgen.cloud generate --jobs local/jobs/<ファイル>.json` — Modal で作り、`local/runs/` に置き、回りの記録（`local/rounds/<日時>.json`）と候補のページ（同名の `.html`）を作る
3. 候補のページを Artifact で依頼者に見せる。番号で答えてもらう
4. `.venv/bin/python -m artgen.cloud adopt local/rounds/<日時>.json <番号> [--flip]` で採用する（`--flip` は顔だけ左右反転する）。ページを作り直すときは `page <回りの記録>`
5. `.venv/bin/python -m artgen.cloud install <id> [<id> ...]` で `characters/<id>/source/` に取り込む。入れるのは、前回の `install` の後に採用し直した絵だけ（前回入れた絵は `local/installed/<id>.json` に記録する）。採用し直していない絵（顔・全身・表情）は、今の `source/` から持ち越す（手で直した絵を、古い採用に戻さないため）。ただし顔を採用し直したときは、表情（`face_*.png`）を持ち越さない（古い顔から作ったので検査で落ちる）。今の設定に無い名前（`expressions` から消した表情など）も持ち越さない。採用し直した絵が無ければ止まる。出力に書き戻しの一覧と次のコマンドが出る。以降（書き戻し・`python -m artgen.export <id>`）は [3. 採用した後の流れ](#3-採用した後の流れ)

`--root` は `cloud` の直後に置く（`cloud --root DIR adopt …`）。`generate` だけは、Modal に送るフォルダ（`artgen` を入れたフォルダ）と違うフォルダを `--root` で指すと止まる。別のフォルダで作るときは、そのフォルダの `.venv` で実行する。

候補（`local/runs/`）と回りの記録（`local/rounds/`）は、同じ名前のものが既にあれば置き換えずに止まる。

### 表情の差分を作る

取り込み済みの顔の一部（`character.yaml` の `inpaint_box`）だけを描き直して、表情の違う顔を作る。枠の外は元の顔と画素まで同じになる。

1. `character.yaml` の `expressions` に表情を書く。`inpaint_box: [x0, y0, x1, y1]`（顔の元絵の画素）は、Claude が `source/face.png` を見て書く。型に既定の範囲は無い
2. `.venv/bin/python -m artgen.inpaint_review <id> [<id> ...]` — 顔の元絵に赤枠を重ねた承認ページを作る（1 人なら `local/check/<id>/inpaint.html`、何人分かなら `local/check/inpaint.html`）。Artifact で依頼者に見せ、OK を受ける
3. ジョブに `expression` を足して `cloud generate` する（`template` は `face` だけ）

   ```json
   [{"char": "knight", "template": "face", "expression": "hurt", "n": 4}]
   ```

   任意の `strength`（描き直しの強さ。0 より大きく 1 以下）で、型の値（0.8）を変えられる（1.0 まで上げると顔が描き直され、範囲の端がぼやける）。`expression` の無いジョブには書けない
4. 候補のページ（元の顔を 1 枚並べる）を見て番号で答え、`adopt`（`--flip` は使えない）→ `install` → `export`

描き直す元は、取り込み済みの `characters/<id>/source/face.png`（clone し直しても表情を足せる）。顔を採用し直して `install` していないときは、`generate` も `adopt` も止まる。元の顔が生成の条件を持たない・大きさが型 face と違う・透明度がある（RGB でない）・範囲が絵の外、などの誤りは、Modal を起動する前に止まる。画風は元の顔に合わせる。表情と全身を 1 回で頼み、使う顔が 2 通りになるときは止まるので、ジョブのファイルを分ける。

顔を採用し直して `install` すると、前の顔から作った表情は持ち越さない。顔が変わったら、`inpaint_box` も承認ページで確かめ直す。

### `local/` の中身（リポジトリに入れない）

| 場所 | 内容 |
|---|---|
| `local/runs/<キャラクター>/<種類>/<日時>/` | Modal で作った候補 |
| `local/selected/<id>/` | 採用した絵（`face.png`・`face_<表情>.png`・`fullbody.png`）。顔を採り直すと、前の顔の表情は `replaced/<日時>/` へ退く |
| `local/rounds/` | 回りの記録（`.json`）と候補のページ（`.html`） |
| `local/installed/<id>.json` | 前回の `install` で `local/selected/<id>/` から入れた絵の名前と SHA-256 |
| `local/jobs/` | ジョブのファイル |

### 候補は全部見て選ぶ

候補のページには、作った候補を、キャラクターごとの見出し（`名前（ID）`）の下に番号順に全部並べる。頭が切れているか・背景がどうかを、画素を数えて機械的に外す仕組みは入れていない（試したところ、髪と鎧を区別できず、収まっている絵まで外したため。依頼者が全部を目で見て選ぶ）。

### 回りをまとめる・候補の背景を消す

- `generate`・`page`・`merge` は、既定でページを作る前に、マスクがまだ無い候補を 40 枚ずつ Modal（CPU）に送り、候補の隣に `<名前>.matte.png` を置く。ページには候補と、背景を消した絵（`defaults.yaml` の `preview_background` の色の上。無ければ市松模様）が 2 枚並ぶ。選んだ後に背景が消えないと分かると選び直しになるため、選ぶ前に見せる。区切りごとに保存するので、途中で落ちても済んだ分は残り、`page` でやり直すと残りだけ送る。`--no-matte` を付けると送らない。候補はテンプレートを問わず全部送る
- `merge <回りの記録> <回りの記録> [...]`: 2 つ以上の回りの候補を、元の番号順に通し番号を振り直して 1 つの記録（`merged_<日時>.json`）とページにする。元の記録は変えない。Modal の 1 回は 1 時間で打ち切られて絵が全部失われるので、人数が多いときは分けて動かし、あとでまとめる
- `matte <id> [<id> ...]`: 採用した絵の背景のマスクを作る（[4](#4-切り出しと背景消し)）

### GPU・版・料金

- GPU は T4 だけ。T4 でなければ絵を返さずに止める。同じシードでも GPU の種類が違うと絵が変わり、前と同じ見た目の絵が出なくなるため。T4 が空いていないときも、別の GPU に替えずに待つかやり直す
- 版は `src/artgen/modal_app.py` で固定している
- Modal には、手元のコードと設定をそのまま送る。push しなくても試せる
- 条件の `commit` は、このサーバーで調べた値を記録する。未コミットの変更があるときは `+dirty` が付く
- モデル（約 7GB）は Modal の Volume（`modal_app.py` の `VOLUME_NAME`）に置く。初回だけ取るので遅い
- T4 は 1 枚 20 秒ほど。12 枚の 1 回りでモデルの読み込みを含めて数分、10 円前後が見込み

---

## 3. 採用した後の流れ

1. `cloud install` の出力にある書き戻しの一覧（PNG の条件の `overrides`）を、`character.yaml` などの設定に戻す
2. 必要なら `python -m artgen.pnginfo characters/<id>/source/*.png` で PNG の条件を確かめる
3. `python -m artgen.export <id>` で書き出す（`cutouts` が無いテンプレートの絵は、顔は 256×256 に縮め、全身はそのまま写す。`params.json` を作る）
4. 背景を透明にして切り出したいときは、`character.yaml` に `cutouts` を書き（[4](#4-切り出しと背景消し)）、`python -m artgen.cloud matte <id>`（`background: matte` のとき）→ `python -m artgen.export <id>` → `python -m artgen.cutout_review <id>` の順に進め、承認用ページを依頼者に見せて承認を受ける
5. push は依頼者が頼んだときだけ行う

---

## 4. 切り出しと背景消し

採用した絵から、注目するもの（顔・全身・将来は武器など）だけを残して背景を透明にし、用途に合う範囲で切り抜いた絵（RGBA の PNG）を書き出す。注目するものは絵の種類（テンプレート）で決まり、どこを切り出すかは用途で変わる。範囲は依頼者が用途を言い、Claude が元の絵を見て座標に直して `character.yaml` に書く。承認用ページで依頼者が見て決める。

### 設定（`character.yaml` の `cutouts`）

テンプレートの名前ごとに書く。`face` の設定は、顔（`face.png`）と表情（`face_<表情>.png`）の全部に同じ範囲で効く（表情は顔を描き直しただけで構図が同じため）。書かないテンプレートは、今までどおりの書き出し（顔は `export_size` に縮める、全身は写す）。

```yaml
cutouts:
  face:
    background: matte          # matte | colors | none
    erase:                     # matte のときだけ。マスクが体の一部と見た背景の飾りを消す多角形（元の絵の画素の座標）。省いてよい
      - [[10, 20], [80, 20], [60, 90]]
    outputs:
      - {suffix: "", box: [212, 120, 812, 720], width: 256}
      - {suffix: "-small", box: [312, 180, 712, 580], width: 128}
  fullbody:
    background: matte
    outputs:
      - {suffix: "", box: null, width: null}
```

- `background`
  - `matte`: `characters/<id>/matte/` のマスクで透明にする。マスクの値の 128 以下を透明・200 以上を不透明にし、その間だけをなだらかにする（`harden`。迷った値をそのまま透明度にすると、背景の白が半透明のもやで残るため）。その後 `erase` の多角形の中を透明にする
  - `colors`: 切り出した範囲の四辺から続く白（全チャンネル 240 以上）と、`clear_colors` に当たる色を透明にする。範囲の内側にあって外につながらない白（白目・服の白）は残る。`clear_colors` は `{min, max_rg, max_gb, min_rg?}` の一覧（`background: colors` のときだけ書ける）。全チャンネルの最小値が `min` 以上、`r-g <= max_rg`、`g-b <= max_gb`、`min_rg` があれば `r-g >= min_rg`。背景が赤みの強い薄い茶で、服が赤みの弱いクリーム色のように、上限だけでは見分けられないときに `min_rg` を使う
  - `none`: 透明にしない（切り抜いて縮めるだけ）
- `outputs`: 1 つ以上。`suffix` は出力の名前に付ける文字（`face.png` → `face-small.png`）。`""`（元と同じ名前）か、`-` で始まる半角英数字・`_`・`-` の文字列だけ書ける（書き出しが古い出力を消す対象を、元の名前の `-` 付きに決めているため）。同じテンプレートの中で重ならない
- `box`: `[x0, y0, x1, y1]`（元の絵の画素）。`null` は絵の全体。元の絵の外にはみ出したら止まる
- `width`: 書き出す幅。高さは範囲の縦横の比で決まる（四捨五入）。`null` は縮めない。縮めるときはアルファを掛けた形で縮め、透明の縁が黒ずむのを防ぐ
- 別の入力の出力が同じ名前になる（表情名 `normal` と `normal-small` など）ときは、書く前に止まる

### 流れ

1. `character.yaml` に `cutouts` を書く
2. `background: matte` なら `.venv/bin/python -m artgen.cloud matte <id> [<id> ...]`。`cutouts` で `background: matte` のテンプレートの元の絵（`source/`）を Modal の CPU に送り、`characters/<id>/matte/` にマスクを置く。`matte.json` に、モデルと元の絵の SHA-256 を記録する。応答を待つあいだに元の絵が差し替わったら止まる
3. `python -m artgen.export <id>`: 切り抜いて背景を消した絵を `characters/<id>/` に書き、`params.json` の `cutouts` に使った設定・元の絵・マスクの SHA-256 を記録する。透明にした画素を赤で塗った確認図を `local/check/<id>/` に置く（リポジトリに入れない）。元の絵を差し替えたのにマスクを作り直していないと止まり、`cloud matte` を案内する。`cutouts` を消した・出力を減らしたときは、前の書き出しの RGBA・`-small`・確認図を消す。すべての入力を検査してから書くので、検査で止まったときは何も書かれない（書き込みの途中でディスクなどが失敗した場合は除く）。`characters/<id>/` の `<元の名前>-*.png`（`face-small.png` など）と、前回の書き出しの記録にあった名前の絵は、書き出しが管理して消す対象になる（手でそこに置かない）
4. `python -m artgen.cutout_review <id> [<id> ...] [--out PATH] [--variants]`: 承認用ページを作る（1 人なら `local/check/<id>/review.html`、何人分かなら 1 枚）。元の絵に範囲を色違いの枠で描いた絵、確認図、書き出した絵を書き出した大きさで（市松模様の上と、`preview_background` があればその色の上）並べる。表情（`face_<表情>.png`）は `--variants` を付けたときだけ並べる。範囲や `erase` を直した・マスクを作り直したのに書き出していないときは、ページを作らず止まる（古い絵で承認すると承認が意味を失うため）。何人分かのページは、全員を先に検査し、1 人でも通らなければ作らない
5. ページを Artifact で依頼者に見せ、承認を受ける

`defaults.yaml` に `preview_background: "#rrggbb"` を書くと、候補のページの背景を消した絵と、承認用ページの書き出した絵をその色の上に置く（作品の画面の背景色に合わせるため。forge の `defaults.yaml` には書かず、コピーした先で書く）。書かなければ市松模様。

### マスクを Modal で作る理由

背景除去のモデル（anime-seg の `isnetis.onnx`）は、推論の途中結果に 2〜3GB 使う。このサーバー（メモリ 1.9GB）で動かすとスワップで応答しなくなったので、Modal の CPU（2 コア・4GB）の中でだけ動かす。onnxruntime・numpy は、このサーバーの `.venv` にも `pyproject.toml` の依存にも入れない（`matte.py` の `isnet_mask` と `modal_app.py` の `matte_remote` の中でだけ import する）。モデルの SHA-256 を固定してあり、取得元が差し替わっていたらマスクを作らない。マスクはリポジトリに入れる。

見本の 4 人の `character.yaml` には `cutouts` を書いていない（見本の書き出しの結果を変えないため）。書き方の実例はこの節の YAML を見る。

---

## 5. ライセンスと再現の限界

- モデル `cagliostrolab/animagine-xl-4.0` は CreativeML Open RAIL++-M。ライセンスを出した側は生成物に権利を主張せず、商用利用も認められている。生成物の使い方の責任は使う側が負い、禁止用途には使えない。モデルを配らないので、ライセンスの写しを付ける決まりは関係しない（Hugging Face のモデルのページと SDXL の LICENSE.md、2026-11-21 取得。法律の専門家の判断ではない）
- 同じシードでも、GPU の種類やライブラリの版が変わると同じ絵にならないことがある。版を固定し条件を記録しても、完全な再現は保証できない。採用した元の画像を `source/` に残すのはそのため

---

## 6. テストの実行

```sh
uv venv .venv && uv pip install -e '.[dev]' && .venv/bin/pytest
```

`src/artgen/forge.py` の `load_pipeline()`・`attach()` だけが torch・diffusers を使う。それ以外は、どちらが無くても動く。

---

## 7. コピーして使う

このリポジトリは、汎用の部品（エンジン・道具・画風・テンプレート）と見本だけを持つ。作品で使うときは、その作品のリポジトリへ**丸ごとコピー**し、コピーの中で作品のキャラクターを作る。

1. Modal で作るときは、`src/artgen/modal_app.py` の 2 つの名前を、その作品の名前に書き換える（テストは無い）
   - `APP_NAME`: Modal の管理画面に出るアプリの名前（既定は `illust-asset-forge`）
   - `VOLUME_NAME`: モデル（約 7GB）を置く Modal の Volume の名前（既定は `illust-asset-forge-models`）。新しい名前にすると、最初の生成でモデルを新しい Volume へ取り直す（数分。それ以後は取らない）
2. コピー先のリポジトリ名・フォルダ名が禁止語（`tests/test_repo_configs.py` の `forbidden`）を含むときは、`test_repo_does_not_mention_the_game` が落ちる。このテストは `tests/` の外のファイルを調べる。`forbidden` の一覧から外すか、禁止語を含まない名前にする（どちらにするかはコピーする側が決める）
3. 画風・テンプレート・道具を直したときは、コピー元へ戻す候補として控えておく。コピー元の改善は、必要なときに手で持ってくる（自動では届かない）

---

## 8. 見本の 4 人

`characters/` には、画風と構図の手本になる見本の 4 人だけを置く。作品のキャラクターは、コピーした先で作る。

| ID | 表示名 | 何の見本か |
|---|---|---|
| `knight` | 騎士 | 鎧と盾を持つ成人男性（持ち物あり） |
| `mage` | 魔法使い | ローブと杖の若い女性（持ち物あり） |
| `schoolboy` | 男子生徒 | 現代の制服（ブレザー）の男子。持ち物なし |
| `schoolgirl` | 女子生徒 | 現代の制服（ブレザー）の女子。持ち物なし |

4 人とも、`character.yaml` に `style`・`inpaint_box` は書かない（デフォルトの画風 thick-line-flat）。絵は顔と全身だけ。顔は 4 人とも左向き。

顔のテンプレートは、頭が上の辺で切れず切り出す余地が残るよう、`portrait` でなく `upper body`（上半身）で描く形にした。見本の顔 4 枚は、古いテンプレート（`portrait`）で作ったままで、作り直していない。
