"""Playcheck · static checks for a web game directory or ZIP. Python 3.9+."""
import argparse
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import os
import posixpath
import re
import sys
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile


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
    def __init__(self):
        super().__init__()
        self.references = []
        self.style = False

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        line = self.getpos()[0]
        self.style = tag == "style"
        for key in ("src", "poster"):
            if attrs.get(key):
                self.references.append((line, attrs[key]))
        if tag in ("img", "source") and attrs.get("srcset"):
            self.references.extend((line, ref) for ref in candidates(attrs["srcset"]))
        if tag == "link" and attrs.get("href"):
            if {"stylesheet", "icon", "preload", "modulepreload"} & set((attrs.get("rel") or "").lower().split()):
                self.references.append((line, attrs["href"]))
        if attrs.get("style"):
            self.references.extend(css_links(attrs["style"], line))

    def handle_data(self, text):
        if self.style:
            self.references.extend(css_links(text, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag == "style":
            self.style = False


def inspect(names, read):
    counts = Counter(iter(names))
    errors, warnings = [], []
    lookup = {}
    for name in sorted(counts):
        if name.startswith("/") or ".." in name.split("/") or "\\" in name:
            errors.append(f"非法包内路径 {name}")
        if counts[name] > 1:
            errors.append(f"重复条目 {name}")
        if name.casefold() in lookup:
            warnings.append(f"仅大小写不同 {name} ↔ {lookup[name.casefold()]}")
        lookup[name.casefold()] = name
    if "index.html" not in counts:
        entries = sorted(n for n in counts if n.lower().split("/")[-1] == "index.html")
        hint = "，发现 " + ", ".join(entries) if entries else ""
        if len(entries) == 1 and "/" in entries[0]:
            hint += "。请进入入口所在目录后重新打包"
        errors.append("根目录缺少 index.html" + hint)
    for source in sorted(counts):
        if not source.lower().endswith((".css", ".html", ".htm")):
            continue
        try:
            text = read(source).decode("utf-8-sig")
        except UnicodeDecodeError:
            errors.append(f"{source} 请保存为 UTF-8")
            continue
        if source.lower().endswith(".css"):
            refs = css_links(text)
        else:
            page = Page()
            page.feed(text)
            page.close()
            refs = page.references
        for line, ref in sorted(set(refs)):
            location = f"{source}:{line}"
            ref = ref.strip()
            if not ref or ref.startswith(("#", "?")):
                continue
            try:
                url = urlsplit(ref)
            except ValueError:
                errors.append(f"{location} 引用格式错误 {ref}")
                continue
            if url.scheme in ("data", "blob"):
                continue
            if url.scheme or url.netloc:
                warnings.append(f"{location} 依赖包外资源 {url.hostname or url.scheme}")
                continue
            path = unquote(url.path)
            if path.startswith("/"):
                warnings.append(f"{location} 根路径在子目录部署时可能失效 {path}")
            base = "" if path.startswith("/") else posixpath.dirname(source)
            target = posixpath.normpath(posixpath.join(base, path.lstrip("/")))
            if target == ".." or target.startswith("../"):
                errors.append(f"{location} 引用越界 {path}")
            elif target not in counts:
                actual = lookup.get(target.casefold())
                problem = f"大小写不符 {path} → {actual}" if actual else f"缺少 {target}"
                errors.append(f"{location} {problem}")
    return errors, sorted(set(warnings))


def check(path):
    if path.is_dir():
        files = []
        for root, _, names in os.walk(path):
            for name in names:
                file = Path(root, name)
                if not file.is_symlink() and file.is_file():
                    files.append(file.relative_to(path).as_posix())
        return inspect(files, lambda name: (path / name).read_bytes())
    with ZipFile(path) as archive:
        return inspect([f.filename for f in archive.infolist() if not f.is_dir()], archive.read)


def main(argv=None):
    parser = argparse.ArgumentParser(description="检查 HTML5 游戏发布目录或 ZIP 的入口和静态资源")
    parser.add_argument("package", type=Path, help="目录或 ZIP 路径")
    args = parser.parse_args(argv)
    try:
        errors, warnings = check(args.package)
    except (OSError, BadZipFile, RuntimeError) as exc:
        print(f"无法读取发布包 {args.package} · {exc}", file=sys.stderr)
        return 2
    print(f"Playcheck · {args.package}")
    for issue in errors:
        print("ERROR", issue)
    for issue in warnings:
        print("WARN ", issue)
    verdict = "FAIL" if errors else "PASS"
    print(f"{verdict} · {len(errors)} 个错误 · {len(warnings)} 个提示")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
