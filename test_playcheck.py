from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile

from playcheck import ITCH, check, inspect, js_links, main, scan, split


def page(html, **assets):
    files = {"index.html": html, **assets}
    return inspect(list(files), lambda name: files[name].encode())


class PlaycheckTests(TestCase):
    def test_css_and_unicode(self):
        files = {"ui/app.css": '@import "base.css"; a {background:url(../海%20风.png?v=1#x)}',
                 "ui/base.css": "/* url(none) */", "海 风.png": ""}
        self.assertEqual(page('<link rel="stylesheet" href="ui/app.css">', **files), ([], []))

    def test_case_and_missing(self):
        errors, _ = page('<script src="game.js"></script><img src="b.png">', **{"Game.js": ""})
        self.assertIn("Game.js", "".join(errors))
        self.assertIn("缺少 b.png", "".join(errors))

    def test_traversal(self):
        errors, _ = page('<video poster="%2e%2e/img.png"></video>')
        self.assertIn("越界", errors[0])

    def test_inline_styles(self):
        errors, _ = page('<style>body{background:url(a.jpg)}</style><p style="mask:url(b.png)">')
        self.assertEqual(len(errors), 2)

    def test_external_and_embedded(self):
        errors, warnings = page('<img src="data:image/png;base64,xx"><img src="//cdn.example/a"><img src="/x.svg">', **{"x.svg": ""})
        self.assertFalse(errors)
        self.assertEqual(len(warnings), 2)

    def test_nested_entry(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "demo.zip"
            with ZipFile(file, "w") as archive:
                archive.writestr("dist/index.html", "")
            self.assertIn("dist/index.html", check(file)[0][0])

    def test_folder_and_zip_match(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "build"
            folder.mkdir()
            (folder / "index.html").write_text('<img src="a.png">')
            file = Path(tmp) / "game.zip"
            with ZipFile(file, "w") as archive:
                archive.write(folder / "index.html", "index.html")
            self.assertEqual(check(file), check(folder))
            self.assertEqual(len(check(file)[0]), 1)

    def test_css_locations(self):
        errors, _ = page('<style>\n/* comment\n   here */\na {background:url(icon.png)}</style>')
        self.assertEqual(errors, ["index.html:4 缺少 icon.png"])
        errors, _ = page("", **{"ui/theme.css": "@import 'base.css';\nbody{background:url(bg.png)}"})
        self.assertEqual(errors, ["ui/theme.css:1 缺少 ui/base.css", "ui/theme.css:2 缺少 ui/bg.png"])

    def test_responsive_images(self):
        html = ('<picture>\n<source srcset="a.webp 1x, b.webp 2x">\n'
                '<img srcset="data:image/png;base64,xyz 1x, x.png 2x"></picture>')
        self.assertEqual(page(html, **{"a.webp": ""}),
                         (["index.html:2 缺少 b.webp", "index.html:3 缺少 x.png"], []))

    def test_duplicate_and_case_variants(self):
        errors, warnings = inspect(["index.html", "a.png", "a.png", "A.png"], lambda _: b"")
        self.assertEqual(errors, ["重复条目 a.png"])
        self.assertEqual(len(warnings), 1)

    def test_command_exit_codes(self):
        with TemporaryDirectory() as tmp:
            entry = Path(tmp, "index.html")
            log = StringIO()
            with redirect_stdout(log), redirect_stderr(log):
                entry.write_text('<img src="https://cdn.example/art.png">')
                self.assertEqual(main([tmp, "--lang", "zh"]), 0)
                entry.write_text('<img src="menu.png">')
                self.assertEqual(main([tmp, "--lang", "zh"]), 1)
                self.assertEqual(main([str(entry), "--lang", "zh"]), 2)
            self.assertIn("PASS · 0 个错误 · 1 个提示", log.getvalue())
            self.assertIn("ERROR index.html:1 缺少 menu.png", log.getvalue())
            self.assertIn("无法读取发布包", log.getvalue())

    def test_module_imports(self):
        code = ("// import './comment.js'\nconst text = \"import './string.js'\"\nimport {a} from './a.js'\nimport './lost.js'\n"
                "export * from './b.js'\nimport three from 'three'\nconst late = () => import('./late.js')\n"
                "const art = new URL('hero.png', import.meta.url)\nfoo.import('./method.js')\n")
        self.assertEqual([(line, ref) for line, ref, _ in js_links(code)],
                         [(3, "./a.js"), (4, "./lost.js"), (5, "./b.js"), (6, "three"), (7, "./late.js"), (8, "hero.png")])
        files = {"js/main.js": code, "js/a.js": "", "js/b.js": "", "js/hero.png": ""}
        errors, warnings = page('<script type="module" src="js/main.js"></script>', **files)
        self.assertEqual(errors, ["js/main.js:4 缺少 js/lost.js", "js/main.js:7 缺少 js/late.js"])
        self.assertIn("three", warnings[0])
        mapped = '<script type="importmap">{"imports":{"three":"./js/a.js"}}</script><script type="module">\nimport "./js/none.js"</script>'
        self.assertEqual(page(mapped, **files)[1], [])
        self.assertIn("index.html:2 缺少 js/none.js", page(mapped, **files)[0])
        self.assertEqual(list(js_links('import{a as b}from"./x.js";export*from"./y.js"'))[1][:2], (1, "./y.js"))
        self.assertEqual(page("", **{"build.mjs": "import fs from 'node:fs'\nimport './gone.mjs'\nimport 'esbuild'"}), ([], []))

    def test_same_name_elsewhere_gets_a_fix(self):
        errors, _ = page("", **{"ui/theme.css": "a{background:url(bg.png)}", "bg.png": ""})
        self.assertEqual(errors, ["ui/theme.css:1 缺少 ui/bg.png，包里有 bg.png，可改成 ../bg.png"])

    def test_base_and_manifest(self):
        html = '<base href="game/"><link rel="manifest" href="app.webmanifest"><img src="a.png">'
        files = {"game/a.png": "", "game/app.webmanifest": '{"icons":[{"src":"icon.png"},\n{"src":"big.png"}]}', "game/icon.png": ""}
        self.assertEqual(page(html, **files), (["game/app.webmanifest:2 缺少 game/big.png"], []))
        errors, warnings = page('<base href="/play/"><img src="a.png">', **{"a.png": ""})
        self.assertEqual((errors, len(warnings)), ([], 1))
        self.assertIn("JSON", page('<link rel="manifest" href="a.json">', **{"a.json": "{"})[0][0])

    def test_leftovers_and_secrets(self):
        names = ["index.html", ".env", ".env.example", ".git/config", ".git/HEAD", "game.js.map", "__MACOSX/._a", "art/.DS_Store"]
        errors, warnings = split(scan(names, lambda _: b"", {n: 1024 for n in names}), "en")
        self.assertEqual(errors, ["development files left in: .git, 2 files, 2.0 KB", "may leak a secret: .env"])
        self.assertEqual(warnings, ["development files left in: *.map, 1 file, 1.0 KB", "development files left in: .DS_Store, __MACOSX, 2 files, 2.0 KB"])
        # In a folder they may never be uploaded, so they are only hints.
        self.assertEqual(split(scan(names, lambda _: b"", packed=False))[0], [])

    def test_itch_limits(self):
        names = ["index.html", "x" * 241] + [f"{i}.png" for i in range(ITCH["files"])]
        sizes = {n: 0 for n in names} | {"0.png": ITCH["file"] + 1, "1.png": ITCH["total"]}
        found = [i.code for i in scan(names, lambda _: b'<img src="/0.png">', sizes, itch=True) if i.level == "error"]
        self.assertEqual(sorted(set(found)), ["itch-file", "itch-files", "itch-path", "itch-root", "itch-total"])
        self.assertEqual([i.code for i in scan(names, lambda _: b"", sizes)], [])

    def test_languages_and_outputs(self):
        with TemporaryDirectory() as tmp:
            game = Path(tmp, "game")
            game.mkdir()
            (game / "index.html").write_text('<img src="menu.png"><img src="</b>.png">\n')
            (game / "never-mentioned.ogg").write_bytes(b"x" * 2048)

            def run(*args, **env):
                out = StringIO()
                with redirect_stdout(out), mock.patch.dict("os.environ", {"LC_ALL": "", "LC_MESSAGES": "", "LANG": "C", "GITHUB_ACTIONS": "", **env}):
                    self.assertEqual(main([str(game), *args]), 1)
                return out.getvalue()
            self.assertIn("missing menu.png", run())
            self.assertIn("FAIL · 2 errors · 0 warnings", run())
            self.assertIn("缺少 menu.png", run(LANG="zh_CN.UTF-8"))
            self.assertIn("never-mentioned.ogg", run("--unused"))
            data = json.loads(run("--json", "--unused"))
            self.assertEqual((data["passed"], data["files"], data["unused"]), (False, 2, ["never-mentioned.ogg"]))
            self.assertEqual(data["errors"][0]["line"], 1)
            self.assertIn(f"::error file={game.as_posix()}/index.html,line=1::index.html:1 missing", run(GITHUB_ACTIONS="true"))
            run("--html", str(Path(tmp, "report.html")))
            html = Path(tmp, "report.html").read_text(encoding="utf-8")
            self.assertIn("2 to fix before publishing", html)
            self.assertNotIn("</b>", html)
