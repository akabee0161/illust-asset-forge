# illust-asset-forge

A toolkit that generates game character illustrations from a character file, using an image generation AI. It creates the face and full body of the same person in one style, lets a person choose from the candidates, and exports the result for a game.

*[日本語の README](README.md)*

<img src="characters/knight/face.png" height="220" alt="Knight, face"> <img src="characters/knight/fullbody.png" height="220" alt="Knight, full body"> <img src="characters/mage/face.png" height="220" alt="Mage, face"> <img src="characters/mage/fullbody.png" height="220" alt="Mage, full body">

The knight comes from this file (excerpt from [`characters/knight/character.yaml`](characters/knight/character.yaml); 騎士 means "knight").

```yaml
name: 騎士
subject: [1boy, solo, adult]
appearance: [mature male, muscular, broad shoulders, square jaw, short hair, ...]
outfit: [dark grey armor, gold trim, steel shoulder armor, breastplate, gauntlets]
items: [large shield, holding shield]
```

## Features

- **Generate:** combine the character file with a style and a composition, and make a batch of candidates on a cloud GPU
- **Choose:** compare the candidates on one page and adopt one by number
- **Add expressions:** redraw only the eyes-and-mouth area of the adopted face to get the same face with another expression
- **Export:** remove the background and crop to the area and size the game needs

## Usage

You need Python 3.12 or later, [uv](https://docs.astral.sh/uv/), and an account on [Modal](https://modal.com/), which rents out GPUs and charges for what you use.

```bash
uv venv .venv
uv pip install --python .venv/bin/python -e '.[dev,modal]'
.venv/bin/modal token new        # first time only: connect to Modal
mkdir -p local/jobs
echo '[{"char": "knight", "template": "face", "n": 4}]' > local/jobs/knight.json
.venv/bin/python -m artgen.cloud generate --jobs local/jobs/knight.json   # makes a page of candidates
```

Adopt the number you like and export it. Replace `<timestamp>` to match the name of the page.

```bash
.venv/bin/python -m artgen.cloud adopt local/rounds/<timestamp>.json 2
.venv/bin/python -m artgen.cloud install knight
.venv/bin/python -m artgen.export knight   # writes to characters/knight/
```

To use the toolkit for a game, copy this whole repository into the game's repository.

## How it's built

- **Images can be made again:** the settings (prompt, seed, versions) are embedded in each PNG, and the GPU type is fixed to T4. An identical image is still not guaranteed, so the chosen original is kept too
- **One consistent style:** the style lives in its own file, apart from the characters, and everyone shares it by default
- **A person chooses:** no candidate is dropped automatically; all of them are shown

## Development

```bash
.venv/bin/pytest   # needs neither a GPU nor Modal
```

| Path | Contents |
|---|---|
| `characters/` | Character files and finished art, with sample characters |
| `styles/`, `templates/` | Styles, and the composition for each kind of image (face, full body) |
| `src/artgen/` | The toolkit itself |

## Documentation (in Japanese)

- [Guide](docs/guide.md): generating on Modal, removing backgrounds, and settings for a copy
- [`CLAUDE.md`](CLAUDE.md): the rules Claude follows

## License and credits

[MIT License](LICENSE). The image model, [Animagine XL 4.0](https://huggingface.co/cagliostrolab/animagine-xl-4.0), is not included and is used under the CreativeML Open RAIL++-M license. That license also restricts how generated images may be used, so please check it first.
