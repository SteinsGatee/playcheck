[![Playcheck](banner.svg)](playcheck.py)

**Works on your machine, but an image is missing online?** Playcheck looks through an HTML5 game folder or ZIP before you publish it, then names the file, the line and the fix.

[![tests](https://github.com/SteinsGatee/playcheck/actions/workflows/test.yml/badge.svg)](https://github.com/SteinsGatee/playcheck/actions/workflows/test.yml) · [中文](README.md)

## Get started

It is a single file and needs only Python 3.9 or later.

```sh
curl -O https://raw.githubusercontent.com/SteinsGatee/playcheck/main/playcheck.py
python3 playcheck.py game.zip
```

```text
Playcheck · game.zip · 9 files, 4.5 MB
ERROR index.html:7 wrong upper or lower case: Hero.png → hero.png
ERROR js/main.js:2 missing js/gull.js
ERROR ui/main.css:3 missing ui/bg.png, but the package has bg.png. Try ../bg.png
WARN  development files left in: .DS_Store, __MACOSX, 1 file, 6.0 KB
WARN  index.html:8 needs a file from outside the package: cdn.example
FAIL · 3 errors · 2 warnings
```

Folders and ZIPs both work. A ZIP is read directly and never unpacked to disk. No game code runs and nothing goes over the network.

## What it checks

| Area | Details |
| :-- | :-- |
| Entry | `index.html` at the top level. If everything sits one folder too deep, it says so |
| Assets | HTML, CSS, inline styles, responsive images and web manifest icons |
| JS modules | `import`, `export … from`, `import()`, `new URL(…, import.meta.url)` and import maps |
| Letter case | `Hero.png` and `hero.png` are usually the same file on Windows and macOS, but not on most servers |
| Left in by mistake | `.git`, `node_modules`, source maps, art source files, `.env` and private keys |
| Outside files | CDN links, and paths starting with `/` that break in a subfolder |

File names put together at run time cannot be seen this way, so still play the game once in a browser.

## Options

| Option | What it does |
| :-- | :-- |
| `--itch` | Also checks the [itch.io upload limits](https://itch.io/docs/creators/html5): 1,000 files, 500 MB unpacked, 200 MB per file, 240-character paths |
| `--unused` | Lists files whose name appears in no text file, to help you slim the package |
| `--html report.html` | Also writes a web page report |
| `--json` | Prints JSON for other tools |
| `--lang zh` / `--lang en` | Output language, taken from the system by default |

[![The web report, with three things to fix and the largest files](preview-en.png)](preview-en.png)

## In a release script

It returns `0` when the package passes (warnings are allowed), `1` when there are errors and `2` when the package cannot be read.

```sh
python3 playcheck.py dist/ && (cd dist && zip -qr ../game.zip .) && python3 playcheck.py game.zip --itch
```

In GitHub Actions, problems show up on the lines that cause them.

```yaml
- uses: actions/checkout@v7
- uses: SteinsGatee/playcheck@main
  with:
    path: dist
    args: --itch
```

## Tests

```sh
python3 -m unittest -v
```
