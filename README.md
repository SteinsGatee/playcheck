[![Playcheck](banner.svg)](playcheck.py)

**本地能玩，上传后却少一张图？** Playcheck 在发布前检查 HTML5 游戏的目录或 ZIP，告诉你哪个文件的第几行有问题，以及该怎么改。

Check an HTML5 game before you publish it. Playcheck names the file, the line and the fix.

[![tests](https://github.com/SteinsGatee/playcheck/actions/workflows/test.yml/badge.svg)](https://github.com/SteinsGatee/playcheck/actions/workflows/test.yml) · [English](README.en.md)

## 开始使用

只有一个文件，需要 Python 3.9 以上，不用安装其他东西。

```sh
curl -O https://raw.githubusercontent.com/SteinsGatee/playcheck/main/playcheck.py
python3 playcheck.py game.zip
```

```text
Playcheck · game.zip · 9 个文件，4.5 MB
ERROR index.html:7 大小写不符 Hero.png → hero.png
ERROR js/main.js:2 缺少 js/gull.js
ERROR ui/main.css:3 缺少 ui/bg.png，包里有 bg.png，可改成 ../bg.png
WARN  index.html:8 依赖包外资源 cdn.example
WARN  多余的开发文件 .DS_Store, __MACOSX，1 个，6.0 KB
FAIL · 3 个错误 · 2 个提示
```

目录和 ZIP 都能查。ZIP 直接读取，不解压到磁盘。不运行游戏代码，也不联网。

## 检查什么

| 类别 | 内容 |
| :-- | :-- |
| 入口 | 根目录要有 `index.html`。多套了一层目录时会指出来 |
| 资源 | HTML、CSS、内联样式、响应式图片、网页清单里的图标 |
| JS 模块 | `import`、`export … from`、`import()`、`new URL(…, import.meta.url)`，以及 importmap |
| 大小写 | `Hero.png` 和 `hero.png` 在 Windows 和 macOS 上通常能通用，在多数服务器上不行 |
| 误打包 | `.git`、`node_modules`、source map、工程源文件、`.env` 和私钥 |
| 包外依赖 | CDN 链接，以及放进子目录后会失效的 `/` 开头路径 |

拼接出来的文件名要到运行时才知道，静态检查看不到，仍然需要在浏览器里试玩一遍。

## 选项

| 选项 | 作用 |
| :-- | :-- |
| `--itch` | 同时检查 [itch.io 的上传限制](https://itch.io/docs/creators/html5)：1,000 个文件、解压后 500 MB、单个文件 200 MB、路径 240 个字符 |
| `--unused` | 列出名字没有出现在任何文本里的文件，帮你给包瘦身 |
| `--html report.html` | 另存一份网页报告 |
| `--json` | 输出 JSON，方便接入其他工具 |
| `--lang zh` / `--lang en` | 输出语言，默认跟随系统 |

[![网页报告，列出必须修的 3 处和最大的文件](preview.png)](preview.png)

## 放进发布流程

返回值 `0` 表示通过（允许有提示），`1` 表示有错误，`2` 表示读不了这个包。

```sh
python3 playcheck.py dist/ && (cd dist && zip -qr ../game.zip .) && python3 playcheck.py game.zip --itch
```

在 GitHub Actions 里，问题会直接标在对应的代码行上。

```yaml
- uses: actions/checkout@v7
- uses: SteinsGatee/playcheck@main
  with:
    path: dist
    args: --itch
```

## 测试

```sh
python3 -m unittest -v
```
