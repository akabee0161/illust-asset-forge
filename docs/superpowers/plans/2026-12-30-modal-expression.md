# 表情の差分を Modal で作る 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `cloud generate` のジョブに `expression` を書くと、Modal で表情の差分の候補ができ、採用・取り込み・書き出しまで通る。

**Architecture:** ジョブの検査と元の顔の収集はこのサーバー（`jobs.py`）で Modal の起動前に済ませ、Modal の上では `run_jobs` が `Forge.inpaint` を呼ぶ。範囲は `character.yaml` の `inpaint_box` だけから取る。

**Tech Stack:** Python 3.12・Pillow・PyYAML・pytest（偽のパイプライン）・Modal

**Spec:** `docs/superpowers/specs/2026-12-30-modal-expression-design.md`

## Global Constraints

- 依存を増やさない。`modal` は `modal_app.py` の中、torch・diffusers は `forge.load_pipeline()`・`attach()` の中でだけ import する
- 設定の誤りは `ConfigError` で、`<相対パス>: <キーの位置>: <何がおかしいか>` の形（ジョブは `<ファイル名>: [<番号>].<キー>: <理由>`）
- 入力の誤りは、すべて Modal を起動する前に止める
- 見本の 4 人に `inpaint_box` と表情の絵をコミットしない
- コミットは Conventional Commits + 日本語の要約。コードのコミットの直前に `/verify` を流す
- テストは `.venv/bin/pytest`（本物の Modal は呼ばない）

## Review Focus

1. 顔を採用し直して `install` していないまま表情を作る・採用する → 止まって `install` を案内する（Task 2・3）
2. 同じキャラクターの表情と全身を 1 回で頼み、2 つの顔が違う → 黙ってどちらかを使わず、分けるように言って止まる（Task 2）
3. 元の顔を手で直して生成の条件が消えている → Modal の起動前に止まる（Task 2）
4. 廃止した `selection.json` が `local/selected/<id>/` に残っている → `install` が止まらず無視する（Task 1）
5. 候補を作った後に顔を差し替えて `install` し、古い候補を採用する → 採用できない（Task 3）

---

### Task 1: 範囲を `character.yaml` だけにする

**Files:**
- Modify: `src/artgen/config.py`・`forge.py`・`selection.py`・`intake.py`・`cloud.py`、`templates/face.yaml`
- Test: `tests/test_config.py`・`test_forge.py`・`test_selection.py`・`test_intake.py`・`test_repo_configs.py`・`test_cloud.py`

**Interfaces:**
- Produces: `Forge.resolve_box(char_id: str) -> tuple[int, int, int, int]`。`Template` から `inpaint_box` を削除。`SelectionStore.read_box`・`save_box`・`BOX_FILE` を削除

- [ ] **Step 1: テストを直し、足す**

```python
# test_config.py
def test_template_rejects_removed_inpaint_box(tmp_path):
    # inpaint: {strength: 0.6, feather: 24, box: [1, 2, 30, 40]}
    with pytest.raises(ConfigError, match="inpaint.box.*廃止.*inpaint_box"): ...

# test_forge.py
def test_inpaint_without_box_names_the_character_file(forge, pipe):
    with pytest.raises(ConfigError, match=r"characters/nobox/character.yaml: inpaint_box"):
        forge.inpaint("nobox", "hurt", seeds=[1])
    assert pipe.calls == []

# test_cloud.py
def test_install_ignores_leftover_selection_json(cli_env, round_json):
    assert cloud.main(["adopt", str(round_json), "2"]) == 0
    (cli_env / "local/selected/c1/selection.json").write_text("{}", encoding="utf-8")
    assert cloud.main(["install", "c1"]) == 0
    assert not (cli_env / "characters/c1/source/selection.json").exists()
```

`selection.json`・型の既定の範囲を確かめている既存のテストは削除する。`test_repo_configs.py` の型の `box` の検査は `assert "box" not in` に置き換える。

- [ ] **Step 2:** `.venv/bin/pytest -q` で、足した 3 件が失敗することを確かめる
- [ ] **Step 3: 実装する。** `cmd_install` は `selected/<id>/` の `.png` だけを写す。`install_selection` の `selection.json` の読み込みを消し、書き戻しは PNG の条件の `inpaint_box` だけから出す。`templates/face.yaml` から `box` を消す
- [ ] **Step 4:** `.venv/bin/pytest -q` が全部通ることを確かめる
- [ ] **Step 5: Commit** `refactor: 描き直す範囲を character.yaml の inpaint_box だけにする`

### Task 2: ジョブの `expression` と Modal の上の実行

**Files:**
- Modify: `src/artgen/jobs.py`・`local.py`・`cloud.py`
- Test: `tests/test_jobs.py`・`test_cloud.py`

**Interfaces:**
- Consumes: `Forge.resolve_box`・`Forge.inpaint`
- Produces:
  - `GenerateJob.expression: str | None = None`、`GenerateJob.strength: float | None = None`
  - `local.read_installed(path: Path) -> dict[str, str]`（`cloud._read_installed` を移す）
  - `local.check_face_installed(root: Path, dirs: LocalDirs, char: str) -> Path`: `characters/<char>/source/face.png` を返す。無ければ `ConfigError`。`local/selected/<char>/face.png` があり、その SHA-256 が元の顔とも `installed/<char>.json` の `face.png` とも違えば `ConfigError`（`cloud install <char>` を案内）
  - `jobs.collect_faces(root: Path, dirs: LocalDirs, jobs: list[GenerateJob]) -> dict[str, bytes]`

- [ ] **Step 1: テストを書く**

```python
# test_jobs.py（repo は test_forge の fixture。c1 は inpaint_box と表情 hurt を持つ）
@pytest.mark.parametrize("entry, message", [
    ({"char": "c1", "template": "face", "expression": "nope", "n": 1}, r"\[0\]\.expression"),
    ({"char": "c1", "template": "fullbody", "expression": "hurt", "n": 1}, r"\[0\]\.expression.*face"),
    ({"char": "nobox", "template": "face", "expression": "hurt", "n": 1}, "inpaint_box"),
    ({"char": "c1", "template": "face", "strength": 0.5, "n": 1}, r"\[0\]\.strength"),
    ({"char": "c1", "template": "face", "expression": "hurt", "strength": 2, "n": 1}, r"\[0\]\.strength"),
])
def test_load_jobs_rejects_bad_expression_job(...): ...
# 範囲が画像（型 face の大きさ）の外、feather に対して小さい、の 2 件も同じ形で足す

def test_run_jobs_makes_expression_from_given_face(forge, pipe):
    # faces={"c1": <条件つきの 1024x1024 の PNG の bytes>}
    [(rel, data)] = run_jobs(forge, [GenerateJob("c1", "face", seeds=[5], expression="hurt", strength=0.5)], "abc", faces)
    assert rel.startswith("c1/face-hurt/") and rel.endswith("c1_face_hurt_5.png")
    assert [c[0] for c in pipe.calls] == ["inpaint"]
    # PNG の条件: expression == "hurt"、strength == 0.5、source_sha256 == sha256(faces["c1"])

# collect_faces
def test_collect_faces_uses_installed_source_face(...):          # local/selected が無くても source/face.png の bytes
def test_collect_faces_stops_when_new_face_is_not_installed(...):  # match="install"
def test_collect_faces_accepts_source_edited_after_install(...):   # 記録の SHA が selected と同じなら source を返す
def test_collect_faces_stops_on_two_different_faces(...):          # 表情 + fullbody で違う → match="分けて"
def test_collect_faces_stops_on_face_without_params(...):          # match="条件"
def test_collect_faces_stops_on_wrong_size_face(...):              # match="大きさ"
```

`test_cloud.py` に、`generate` が誤りのある表情のジョブで偽の Modal を呼ばずに 1 を返すテストを 1 件足す。

- [ ] **Step 2:** 失敗を確かめる
- [ ] **Step 3: 実装する。** `run_jobs` は `job.expression` があれば `forge.inpaint`、無ければ今の `forge.generate` を呼ぶ。`collect_faces` は表情のジョブのキャラクターでは `check_face_installed` の顔を使い、同じキャラクターの全身などのジョブが使う `local/selected` の顔と違えば止める
- [ ] **Step 4:** 全テストが通ることを確かめる
- [ ] **Step 5: Commit** `feat: Modal のジョブで表情の差分を作れるようにする`

### Task 3: 表情の候補の採用

**Files:**
- Modify: `src/artgen/selection.py`・`cloud.py`
- Test: `tests/test_cloud.py`

**Interfaces:**
- Consumes: `local.check_face_installed`
- Produces: `SelectionStore.adopt(candidate, flip=False, *, face: Path | None = None, now=...)`。`face` は表情の照合に使う顔（`None` なら今の `selected` の顔）

- [ ] **Step 1: テストを書く**

```python
# 取り込み済みの顔だけがあり local/selected が無い状態で、表情の回りを作る fixture を足す
def test_adopt_expression_then_install(cli_env, expression_round):
    assert cloud.main(["adopt", str(expression_round), "1"]) == 0
    assert cloud.main(["install", "c1"]) == 0
    assert sorted(p.name for p in (cli_env / "characters/c1/source").iterdir()) == ["face.png", "face_hurt.png"]
    assert cloud.main(["adopt", ...]) が前提。続けて export も 0（export.main(["c1", "--root", str(cli_env)])）

def test_adopt_expression_stops_when_source_face_was_replaced(...):   # 1 と「今の顔から作っていない」
def test_adopt_expression_stops_when_new_face_is_not_installed(...):  # 1 と "install"
```

- [ ] **Step 2:** 失敗を確かめる
- [ ] **Step 3: 実装する。** `cmd_adopt` は表情の候補なら `check_face_installed` の結果を `face=` に渡す
- [ ] **Step 4:** 全テストが通ることを確かめる
- [ ] **Step 5: Commit** `feat: 表情の候補を取り込み済みの顔と照合して採用する`

### Task 4: 候補のページに表情の名前と元の顔を出す

**Files:**
- Modify: `src/artgen/review_page.py`
- Test: `tests/test_review_page.py`

- [ ] **Step 1: テストを書く**

```python
def test_page_shows_expression_name_and_base_face(...):
    assert "表情 hurt" in page and page.count("元の顔") == 1
    assert page.count("番</b>") == 候補の数   # 元の顔には番号を付けない
def test_page_omits_base_face_that_does_not_match(...):  # source/face.png の SHA が source_sha256 と違う → "元の顔" なし
```

- [ ] **Step 2:** 失敗を確かめる
- [ ] **Step 3: 実装する。** 図の説明は条件に `source` があれば `face（表情 <名前>）`。元の顔はキャラクターの見出しの下の先頭に置く（`root` が無ければ出さない）
- [ ] **Step 4:** 全テストが通ることを確かめる
- [ ] **Step 5: Commit** `feat: 表情の候補のページに元の顔を並べる`

### Task 5: 範囲の承認ページ

**Files:**
- Create: `src/artgen/inpaint_review.py`
- Test: `tests/test_inpaint_review.py`

**Interfaces:**
- Consumes: `mask.overlay_box`・`check_box`・`check_feather`
- Produces: `build_review(root: Path, chars: list[str], out: Path) -> Path`、`main(argv: list[str] | None = None) -> int`。引数は `<id>...`・`--root`・`--out`（省くと 1 人は `local/check/<id>/inpaint.html`、何人分かは `local/check/inpaint.html`）

- [ ] **Step 1: テストを書く**

```python
def test_review_shows_box_and_expressions(repo, tmp_path):
    # ページに data:image/jpeg が人数分、"[10, 10, 500, 500]" のような範囲の値、表情の名前
def test_review_stops_without_box_or_face(repo, tmp_path, capsys):
    # main は 1 を返し、"止まった:" を出し、ページを作らない（2 人のうち 1 人が駄目でも作らない）
```

- [ ] **Step 2:** 失敗を確かめる
- [ ] **Step 3: 実装する。** `<title>` と見出しを持つ単体の HTML（`review_page` と同じ作り）。絵は長辺 512 の JPEG の data URI
- [ ] **Step 4:** 全テストが通ることを確かめる
- [ ] **Step 5: Commit** `feat: 描き直す範囲の承認ページを作る`

### Task 6: 本物の Modal での確かめと文書

**Files:**
- Modify: `README.md`・`README.en.md`・`docs/guide.md`・`CLAUDE.md`・`HANDOVER.md`

- [ ] **Step 1:** 依頼者に「T4 で 8 枚と背景消し、10〜20 円の見込み」と伝える
- [ ] **Step 2:** scratchpad にリポジトリを写し、`modal` を入れた `.venv` を作る。騎士の `inpaint_box` を元の顔を見て書き、`inpaint_review` のページを依頼者に見せて OK を受ける
- [ ] **Step 3:** `hurt`・`shout` を 4 枚ずつ `cloud generate` する（Modal の呼び出しの timeout は 7200000）
- [ ] **Step 4:** 8 枚とも、範囲の外が元の顔と画素まで同じことを確かめる（`ImageChops.difference` を範囲を黒く塗ってから取り、`getbbox() is None`）。候補のページを依頼者に見せ、選んだ番号で `adopt` → `install` → `export` が通ることを確かめる
- [ ] **Step 5:** 文書を直す。guide の節 2 にジョブの `expression`・`strength`、承認ページ、元の顔の決まりを書き、「まだ作れない」を消す。CLAUDE.md に「`inpaint_box` は Claude が書き、承認ページで依頼者の OK を受けるまで Modal で表情を作らない」を足す。HANDOVER の進捗を直す。README の「できること」に表情の差分を足す
- [ ] **Step 6: Commit** `docs: Modal で表情の差分を作る手順を書く`

### Task 7: ゲームのリポジトリの手順の直し

**Files:**
- Modify: ゲームのリポジトリの `.claude/skills/new-game/SKILL.md`（「イラストを使うなら」の節）

ゲームのリポジトリの作業フォルダには別の作業の未コミットの変更があるので、別の worktree でブランチを切る。

- [ ] **Step 1:** Colab の記述と「forge の README 10」2 か所を、`docs/guide.md` の節 2 の手順に直す。ノートブックの変数と `tests/test_notebook.py` の手順は消し、番号を詰める
- [ ] **Step 2:** `git grep -niE 'colab|README 10|run\.ipynb|test_notebook' -- .claude` が空であることを確かめる
- [ ] **Step 3: Commit** `docs: new-game の illust-asset-forge の手順を Modal だけにする`
