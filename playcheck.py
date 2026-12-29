#!/usr/bin/env python3
"""Playcheck · 发布前检查 HTML5 游戏的目录或 ZIP。Check an HTML5 game folder or ZIP before you publish it.

Python 3.9+, standard library only. Nothing is unpacked, executed or sent anywhere.
"""
import argparse
from collections import Counter
from html import escape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import sys
from typing import NamedTuple
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

# itch.io/docs/creators/html5
ITCH = {"files": 1000, "path": 240, "total": 500 * 1024 ** 2, "file": 200 * 1024 ** 2}

TEXT = {
    "bad-path": ("非法包内路径 {path}", "unsafe path in the package: {path}"),
    "duplicate": ("重复条目 {path}", "listed twice: {path}"),
    "case-twins": ("仅大小写不同 {path} ↔ {other}", "names differ only in case: {path} ↔ {other}"),
    "no-entry": ("根目录缺少 index.html", "no index.html at the top level"),
    "nested-entry": ("根目录缺少 index.html，发现 {found}。请进入入口所在目录后重新打包",
                     "no index.html at the top level, but found {found}. Pack the contents of that folder instead"),
    "many-entries": ("根目录缺少 index.html，发现 {found}", "no index.html at the top level, but found {found}"),
    "not-utf8": ("请保存为 UTF-8", "save this file as UTF-8"),
    "bad-url": ("引用格式错误 {ref}", "malformed reference: {ref}"),
    "external": ("依赖包外资源 {host}", "needs a file from outside the package: {host}"),
    "root-path": ("根路径在子目录部署时可能失效 {ref}", "a path starting with / breaks when the game is served from a subfolder: {ref}"),
    "outside": ("引用越界 {ref}", "points outside the package: {ref}"),
    "case": ("大小写不符 {ref} → {actual}", "wrong upper or lower case: {ref} → {actual}"),
    "missing": ("缺少 {target}", "missing {target}"),
    "misplaced": ("缺少 {target}，包里有 {actual}，可改成 {fix}", "missing {target}, but the package has {actual}. Try {fix}"),
    "bare-import": ("浏览器找不到模块 {ref}，需要 importmap 或先打包", "browsers cannot find the module {ref} without an import map or a bundler"),
    "bad-json": ("不是有效的 JSON", "not valid JSON"),
    "secret": ("可能泄露密钥 {path}", "may leak a secret: {path}"),
    "leftover": ("多余的开发文件 {kind}，{count} 个，{size}", "development files left in: {kind}, {count} file{count:s}, {size}"),
    "itch-files": ("itch.io 最多 {limit} 个文件，现在有 {count} 个", "itch.io allows {limit} files, this has {count}"),
    "itch-path": ("itch.io 要求路径不超过 {limit} 个字符，这个有 {count} 个 {path}", "itch.io allows paths of {limit} characters, this has {count}: {path}"),
    "itch-total": ("itch.io 要求解压后不超过 {limit}，现在是 {size}", "itch.io allows {limit} unpacked, this is {size}"),
    "itch-file": ("itch.io 要求单个文件不超过 {limit}，{path} 是 {size}", "itch.io allows {limit} per file, {path} is {size}"),
    "itch-root": ("以 / 开头的路径在 itch.io 上会失效 {ref}", "a path starting with / fails on itch.io: {ref}"),
}
WORDS = {
    "summary": ("{verdict} · {errors} 个错误 · {warnings} 个提示", "{verdict} · {errors} error{errors:s} · {warnings} warning{warnings:s}"),
    "package": ("{files} 个文件，{size}", "{files} file{files:s}, {size}"),
    "unreadable": ("无法读取发布包 {path} · {why}", "cannot read {path} · {why}"),
    "unused": ("文件名没有在任何文本里出现，可能没用到：{count} 个，{size}", "never mentioned by name, so possibly unused: {count} file{count:s}, {size}"),
    "pass": ("可以发布", "Ready to publish"),
    "fail": ("有 {n} 处需要修", "{n} to fix before publishing"),
    "errors": ("必须修", "Fix these"),
    "warnings": ("请确认", "Check these"),
    "largest": ("最大的文件", "Largest files"),
}
LEFTOVERS = (
    (".git", re.compile(r"(^|/)\.(git|svn|hg)/")),
    ("node_modules", re.compile(r"(^|/)node_modules/")),
    (".DS_Store, __MACOSX", re.compile(r"(^|/)(__MACOSX/|\.DS_Store$|\._)")),
    ("Thumbs.db", re.compile(r"(^|/)(Thumbs\.db|desktop\.ini)$", re.I)),
    ("*.map", re.compile(r"\.(js|mjs|css)\.map$", re.I)),
    ("*.psd, *.blend, *.aseprite", re.compile(r"\.(psd|psb|xcf|kra|blend\d?|aseprite|ase|fla|clip)$", re.I)),
)
SECRET = re.compile(r"(^|/)(\.env(\.(?!example|sample|template)[^/]+)?|\.npmrc|id_(rsa|dsa|ecdsa|ed25519)|[^/]+\.(pem|p12|pfx|jks|keystore))$", re.I)
TEXTUAL = re.compile(r"\.(html?|css|m?js|json|webmanifest|xml|txt|csv|atlas|fnt|tm[xj]|ts[xj]|svg|glsl|gltf|ya?ml)$", re.I)


class Count(int):
    """Formats as 1,234. The spec "s" gives the English plural ending instead."""
    def __format__(self, spec):
        return ("" if self == 1 else "s") if spec == "s" else format(int(self), ",")


class Issue(NamedTuple):
    level: str  # "error" or "warning"
    code: str
    file: str = ""
    line: int = 0
    data: dict = {}

    def say(self, lang="zh"):
        text = TEXT[self.code][lang == "en"].format(**self.data)
        return f"{self.file}{f':{self.line}' if self.line else ''} {text}" if self.file else text


def human(size):
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            break
        size /= 1024
    else:
        unit = "GB"
    return f"{size:.0f} {unit}" if unit == "B" or size >= 100 else f"{size:.1f} {unit}"


def css_links(text, line=1):
    """Yield source line and URL. Preserve line breaks inside comments."""
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    start = 0
    for match in re.finditer(
        r"""(?:url\(\s*|@import\s+)(?:'([^']*)'|"([^"]*)"|([^\s'")]+))""", text, re.I
    ):
        line += text.count("\n", start, match.start())
        start = match.start()
        yield line, next(value for value in match.groups() if value is not None)


_QUOTED = r"""(?:"([^"\\\n]+)"|'([^'\\\n]+)')"""
# Alternatives are tried left to right at each position, so an import inside a comment or string is never seen.
_MODULE = re.compile(
    r"/\*.*?\*/|//[^\n]*"
    r"|(?<![\w$.])(?:import|export)\b(?:[^'\"`;()]*?\bfrom)?\s*" + _QUOTED +
    r"|(?<![\w$.])import\s*\(\s*" + _QUOTED + r"\s*\)"
    r"|\bnew\s+URL\s*\(\s*" + _QUOTED + r"\s*,\s*import\.meta\.url"
    r"""|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.S)


def js_links(text, line=1):
    """Yield source line, specifier and whether it follows module rules (new URL does not)."""
    if "import" not in text and "export" not in text:
        return
    start = 0
    for match in _MODULE.finditer(text):
        found = next((i for i, value in enumerate(match.groups()) if value), None)
        if found is None:
            continue
        where = match.start(found + 1)
        line += text.count("\n", start, where)
        start = where
        yield line, match[found + 1], found < 4


def candidates(srcset):
    """Keep commas embedded in data URLs, and skip density/width descriptors."""
    pos = 0
    while pos < len(srcset):
        found = re.search(r"[^\s,]\S*", srcset[pos:])
        if not found:
            return
        url = found[0]
        yield url.rstrip(",")
        pos += found.end()
        if not url.endswith(","):
            separator = srcset.find(",", pos)
            if separator == -1:
                return
            pos = separator + 1


class Page(HTMLParser):
    """Collect (line, reference) pairs, module imports, the import map and the base path of one page."""
    LINKS = {"stylesheet", "icon", "preload", "modulepreload", "manifest", "apple-touch-icon", "mask-icon"}

    def __init__(self):
        super().__init__()
        self.references, self.modules, self.manifests = [], [], []
        self.imports, self.base = set(), ""
        self.inside, self.held, self.held_line = "", "", 0

    def handle_starttag(self, tag, pairs):
        self.flush()
        attrs = dict(pairs)
        line = self.getpos()[0]
        kind = (attrs.get("type") or "").strip().lower()
        self.inside = {"style": "css", "script": {"module": "js", "importmap": "map"}.get(kind, "")}.get(tag, "")
        for key in ("src", "poster"):
            if attrs.get(key):
                self.references.append((line, attrs[key]))
        if tag == "object" and attrs.get("data"):
            self.references.append((line, attrs["data"]))
        if tag in ("image", "use"):
            self.references.extend((line, attrs[key]) for key in ("href", "xlink:href") if attrs.get(key))
        if tag in ("img", "source") and attrs.get("srcset"):
            self.references.extend((line, ref) for ref in candidates(attrs["srcset"]))
        if tag == "base" and attrs.get("href") and not self.base:
            self.base = attrs["href"].strip()
        if tag == "link" and attrs.get("href"):
            rel = set((attrs.get("rel") or "").lower().split())
            if self.LINKS & rel:
                self.references.append((line, attrs["href"]))
            if "manifest" in rel:
                self.manifests.append(attrs["href"].strip())
        if attrs.get("style"):
            self.references.extend(css_links(attrs["style"], line))

    def handle_data(self, text):
        if self.inside:
            self.held_line = self.held_line or self.getpos()[0]
            self.held += text

    def handle_endtag(self, tag):
        self.flush()

    def flush(self):
        if self.held:
            if self.inside == "css":
                self.references.extend(css_links(self.held, self.held_line))
            elif self.inside == "js":
                self.modules.extend(js_links(self.held, self.held_line))
            else:
                try:
                    self.imports.update(json.loads(self.held).get("imports", {}))
                except (ValueError, AttributeError):
                    pass
        self.inside, self.held, self.held_line = "", "", 0

    def close(self):
        super().close()
        self.flush()


def scan(names, read, sizes=None, itch=False, packed=True):
    """Return every Issue in a package, given its file names and a function that reads one of them."""
    counts, sizes = Counter(iter(names)), sizes or {}
    issues, lookup, by_name = [], {}, {}

    def add(level, code, file="", line=0, **data):
        issues.append(Issue(level, code, file, line, data))

    for name in sorted(counts):
        if name.startswith("/") or ".." in name.split("/") or "\\" in name:
            add("error", "bad-path", path=name)
        if counts[name] > 1:
            add("error", "duplicate", path=name)
        if name.casefold() in lookup:
            add("warning", "case-twins", path=name, other=lookup[name.casefold()])
        lookup[name.casefold()] = name
        by_name.setdefault(posixpath.basename(name).casefold(), []).append(name)
    if "index.html" not in counts:
        entries = sorted(n for n in counts if n.lower().split("/")[-1] == "index.html")
        code = "nested-entry" if len(entries) == 1 and "/" in entries[0] else "many-entries" if entries else "no-entry"
        add("error", code, found=", ".join(entries))

    # What gets uploaded matters most: in a ZIP a leftover secret is an error, in a folder a hint.
    rest = set(counts)
    for kind, pattern in LEFTOVERS:
        found = {n for n in rest if pattern.search(n)}
        rest -= found
        if found:
            add("error" if packed and kind == ".git" else "warning", "leftover", kind=kind, count=Count(len(found)), size=human(sum(sizes.get(n, 0) for n in found)))
    for name in sorted(rest):
        if SECRET.search(name):
            add("error" if packed else "warning", "secret", path=name)

    if itch:
        total = sum(sizes.values())
        if len(counts) > ITCH["files"]:
            add("error", "itch-files", limit=Count(ITCH["files"]), count=Count(len(counts)))
        if total > ITCH["total"]:
            add("error", "itch-total", limit=human(ITCH["total"]), size=human(total))
        for name in sorted(counts):
            if len(name) > ITCH["path"]:
                add("error", "itch-path", limit=ITCH["path"], count=len(name), path=name)
            if sizes.get(name, 0) > ITCH["file"]:
                add("error", "itch-file", limit=human(ITCH["file"]), path=name, size=human(sizes[name]))

    def resolve(source, line, ref, base):
        ref = ref.strip()
        if not ref or ref.startswith(("#", "?")):
            return
        try:
            url = urlsplit(ref)
        except ValueError:
            add("error", "bad-url", source, line, ref=ref)
            return
        if url.scheme in ("data", "blob", "about", "javascript"):
            return
        if url.scheme or url.netloc:
            add("warning", "external", source, line, host=url.hostname or url.scheme)
            return
        path = unquote(url.path)
        if path.startswith("/"):
            add("error" if itch else "warning", "itch-root" if itch else "root-path", source, line, ref=path)
            base = ""
        target = posixpath.normpath(posixpath.join(base, path.lstrip("/")))
        if target == ".." or target.startswith("../"):
            add("error", "outside", source, line, ref=path)
        elif target not in counts:
            actual, twins = lookup.get(target.casefold()), by_name.get(posixpath.basename(target).casefold(), [])
            if actual:
                add("error", "case", source, line, ref=path, actual=actual)
            elif len(twins) == 1:
                add("error", "misplaced", source, line, target=target, actual=twins[0], fix=posixpath.relpath(twins[0], base or "."))
            else:
                add("error", "missing", source, line, target=target)

    def text_of(name):
        try:
            return read(name).decode("utf-8-sig")
        except UnicodeDecodeError:
            add("error", "not-utf8", name)

    skip = re.compile(r"(^|/)(node_modules|\.git)/")
    pages, manifests, mapped = {}, set(), set()
    for name in sorted(counts):
        if name.lower().endswith((".html", ".htm")) and not skip.search(name):
            text = text_of(name)
            if text is not None:
                pages[name] = page = Page()
                page.feed(text)
                page.close()
                mapped |= page.imports

    def modules(source, base, links):
        links = sorted(set(links))
        if any(ref.startswith("node:") for _, ref, _ in links):
            return  # a Node.js script, not something the browser loads
        for line, ref, module in links:
            if module and not re.match(r"(\.{0,2}/|[a-z][a-z+.-]*:)", ref, re.I):
                if not any(ref == key or (key.endswith("/") and ref.startswith(key)) for key in mapped):
                    add("warning", "bare-import", source, line, ref=ref)
            else:
                resolve(source, line, ref, base)

    for source in sorted(counts):
        low, folder = source.lower(), posixpath.dirname(source)
        if skip.search(source):
            continue
        if source in pages:
            page, base = pages[source], folder
            if page.base:
                url = urlsplit(page.base)
                if url.scheme or url.netloc:
                    add("warning", "external", source, host=url.hostname or url.scheme)
                    continue
                if url.path.startswith("/"):
                    add("error" if itch else "warning", "itch-root" if itch else "root-path", source, ref=page.base)
                    base = ""  # taken to be where the package will live
                else:  # only the part up to the last slash counts
                    base = posixpath.normpath(posixpath.join(folder, unquote(url.path).rpartition("/")[0]))
                    base = "" if base == "." else base
            for line, ref in sorted(set(page.references)):
                resolve(source, line, ref, base)
            modules(source, base, page.modules)
            manifests |= {posixpath.normpath(posixpath.join(base, unquote(urlsplit(ref).path).lstrip("/"))) for ref in page.manifests}
        elif low.endswith((".css", ".js", ".mjs")):
            text = text_of(source)
            if text is None:
                continue
            if low.endswith(".css"):
                for line, ref in sorted(set(css_links(text))):
                    resolve(source, line, ref, folder)
            else:
                modules(source, folder, js_links(text))
    for source in sorted(manifests & set(counts)):
        text = text_of(source)
        if text is None:
            continue
        try:
            data = json.loads(text)
            entries = [e for key in ("icons", "screenshots") for e in data.get(key) or []] + [i for s in data.get("shortcuts") or [] for i in s.get("icons") or []]
            refs = [e["src"] for e in entries if isinstance(e.get("src"), str)]
        except (ValueError, AttributeError, TypeError):
            add("error", "bad-json", source)
            continue
        for ref in dict.fromkeys(refs):
            resolve(source, text[:max(0, text.find(ref))].count("\n") + 1, ref, posixpath.dirname(source))
    return list({(i.level, i.code, i.file, i.line, str(i.data)): i for i in issues}.values())


def unused(names, read):
    """Files whose name appears in no text file. Names built at run time look unused too, so this is only a hint."""
    names = [n for n in names if not any(p.search(n) for _, p in LEFTOVERS)]
    corpus = "\n".join(read(n).decode("utf-8", "ignore") for n in names if TEXTUAL.search(n)).casefold()
    corpus += "\n" + unquote(corpus) if "%" in corpus else ""
    out = []
    for name in names:
        base = posixpath.basename(name).casefold()
        stem = base.rsplit(".", 1)[0]
        if base != "index.html" and base not in corpus and (len(stem) < 3 or stem not in corpus):
            out.append(name)
    return out


def open_package(path):
    """Return names, a reader, sizes and whether this is a ZIP."""
    if path.is_dir():
        sizes = {}
        for root, _, files in os.walk(path):
            for name in files:
                file = Path(root, name)
                if not file.is_symlink() and file.is_file():
                    sizes[file.relative_to(path).as_posix()] = file.stat().st_size
        return list(sizes), lambda name: (path / name).read_bytes(), sizes, False
    archive = ZipFile(path)
    entries = [f for f in archive.infolist() if not f.is_dir()]
    return [f.filename for f in entries], archive.read, {f.filename: f.file_size for f in entries}, True


def split(issues, lang="zh"):
    """Errors and warnings as sorted, unique sentences."""
    errors = [i.say(lang) for i in issues if i.level == "error"]
    return errors, sorted({i.say(lang) for i in issues if i.level == "warning"})


def inspect(names, read, lang="zh"):
    return split(scan(names, read), lang)


def check(path, lang="zh"):
    names, read, sizes, packed = open_package(Path(path))
    return split(scan(names, read, sizes, packed=packed), lang)


def annotate(issue, package, packed, lang):
    """One GitHub Actions workflow command, so the problem shows on the changed line."""
    def clean(s, more=""):
        for ch in "%\r\n" + more:
            s = s.replace(ch, f"%{ord(ch):02X}")
        return s
    place = ""
    if issue.file and not packed:
        place = f" file={clean(posixpath.join(package.as_posix(), issue.file), ':,')}" + (f",line={issue.line}" if issue.line else "")
    return f"::{issue.level}{place}::{clean(issue.say(lang))}"


def report(package, issues, sizes, lang):
    """A single HTML page with the result."""
    en = lang == "en"
    word = lambda key, **data: escape(WORDS[key][en].format(**data))
    errors, warnings = split(issues, lang)
    rows = lambda items: "".join(f"<li>{escape(text)}</li>" for text in items)
    top = sorted(sizes.items(), key=lambda kv: -kv[1])[:8]
    biggest = max([size for _, size in top] + [1])
    bars = "".join(f'<tr><td>{escape(name)}</td><td><i style="width:{size / biggest * 100:.1f}%"></i></td><td>{human(size)}</td></tr>' for name, size in top)
    title = word("fail", n=len(errors)) if errors else word("pass")
    return f"""<!doctype html><html lang="{'en' if en else 'zh-CN'}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Playcheck · {title}</title>
<style>:root{{color-scheme:light}}*{{box-sizing:border-box}}body{{margin:0 auto;max-width:920px;padding:40px max(20px,4vw) 60px;background:#fff;color:#10343a;font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
h1{{font-size:clamp(30px,5vw,46px);line-height:1.2;margin:0 0 8px;letter-spacing:-.02em;color:{'#b4422a' if errors else '#17655f'}}}p{{color:#4a6669;margin:0;overflow-wrap:anywhere}}h2{{font-size:19px;margin:38px 0 0;padding-top:16px;border-top:2px solid #10343a}}
ul{{list-style:none;margin:10px 0 0;padding:0}}li{{padding:10px 0;border-bottom:1px solid #dbe6e3;overflow-wrap:anywhere}}table{{width:100%;border-collapse:collapse;margin-top:10px;font-variant-numeric:tabular-nums}}td{{padding:8px 0;border-bottom:1px solid #dbe6e3;overflow-wrap:anywhere}}td:nth-child(2){{width:38%;padding-inline:16px}}td:last-child{{text-align:right;white-space:nowrap}}i{{display:block;height:12px;min-width:3px;border-radius:3px;background:#3f9c98}}</style>
<h1>{title}</h1><p>{escape(str(package))} · {word('package', files=Count(len(sizes)), size=human(sum(sizes.values())))}</p>
{f"<h2>{word('errors')}</h2><ul>{rows(errors)}</ul>" if errors else ''}{f"<h2>{word('warnings')}</h2><ul>{rows(warnings)}</ul>" if warnings else ''}<h2>{word('largest')}</h2><table>{bars}</table></html>
"""


def main(argv=None):
    env = os.environ
    parser = argparse.ArgumentParser(description="检查 HTML5 游戏发布目录或 ZIP 的入口和静态资源 · Check an HTML5 game folder or ZIP before you publish it")
    parser.add_argument("package", type=Path, help="目录或 ZIP · folder or ZIP")
    parser.add_argument("--lang", choices=("zh", "en"), help="输出语言，默认跟随系统 · output language, taken from the system by default")
    parser.add_argument("--itch", action="store_true", help="同时检查 itch.io 的上传限制 · also check the itch.io upload limits")
    parser.add_argument("--unused", action="store_true", help="列出可能没用到的文件 · list files that may be unused")
    parser.add_argument("--json", action="store_true", help="输出 JSON · print JSON")
    parser.add_argument("--html", type=Path, metavar="FILE", help="另存一份网页报告 · also write a web page report")
    args = parser.parse_args(argv)
    lang = args.lang or ("zh" if (env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or "").lower().startswith("zh") else "en")
    word = lambda key, **data: WORDS[key][lang == "en"].format(**data)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        names, read, sizes, packed = open_package(args.package)
        issues = scan(names, read, sizes, args.itch, packed)
        idle = unused(names, read) if args.unused else []
        if args.html:
            args.html.write_text(report(args.package, issues, sizes, lang), encoding="utf-8")
    except (OSError, BadZipFile, RuntimeError, NotImplementedError) as exc:
        print(word("unreadable", path=args.package, why=exc), file=sys.stderr)
        return 2
    errors, warnings = split(issues, lang)
    if args.json:
        entry = lambda i: {"code": i.code, "file": i.file or None, "line": i.line or None, "message": i.say(lang)}
        print(json.dumps({"package": str(args.package), "passed": not errors, "files": len(names), "bytes": sum(sizes.values()),
                          "errors": [entry(i) for i in issues if i.level == "error"], "warnings": [entry(i) for i in issues if i.level == "warning"],
                          **({"unused": idle} if args.unused else {})}, ensure_ascii=False, indent=2))
        return int(bool(errors))
    colour = getattr(sys.stdout, "isatty", lambda: False)() and "NO_COLOR" not in env
    paint = lambda code, text: f"\033[{code}m{text}\033[0m" if colour else text
    print(f"Playcheck · {args.package} · " + word("package", files=Count(len(names)), size=human(sum(sizes.values()))))
    for issue in errors:
        print(paint(31, "ERROR"), issue)
    for issue in warnings:
        print(paint(33, "WARN "), issue)
    if idle:
        print(paint(36, "NOTE "), word("unused", count=Count(len(idle)), size=human(sum(sizes[n] for n in idle))))
        for name in sorted(idle, key=lambda n: -sizes[n])[:20]:
            print(f"      {human(sizes[name]):>8}  {name}")
    print(word("summary", verdict=paint(31, "FAIL") if errors else paint(32, "PASS"), errors=Count(len(errors)), warnings=Count(len(warnings))))
    if env.get("GITHUB_ACTIONS") == "true":
        for issue in issues:
            print(annotate(issue, args.package, packed, lang))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
