from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from playcheck import check, inspect, main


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
                self.assertEqual(main([tmp]), 0)
                entry.write_text('<img src="menu.png">')
                self.assertEqual(main([tmp]), 1)
                self.assertEqual(main([str(entry)]), 2)
            self.assertIn("PASS · 0 个错误 · 1 个提示", log.getvalue())
            self.assertIn("ERROR index.html:1 缺少 menu.png", log.getvalue())
            self.assertIn("无法读取发布包", log.getvalue())
