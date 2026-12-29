# Playcheck · HTML5 游戏发布检查

本地能玩，上传后却有一张图不见了？Playcheck 在打包前检查目录，打包后直接读 ZIP，用文件名和行号告诉你哪条引用出了问题。

**Python 3.9+** · 仅标准库 · 无需联网 · 不运行游戏代码或解压到磁盘

## 快速开始

把 [playcheck.py](https://raw.githubusercontent.com/SteinsGatee/playcheck/main/playcheck.py) 下载到项目目录。根据手头的文件选一条命令。

```sh
python3 playcheck.py dist/
python3 playcheck.py game.zip
```

例如，入口写了 `<img src="Hero.png">`，打包的文件却叫 `hero.png`。在区分大小写的服务器上，这张图就会消失。

```text
Playcheck · game.zip
ERROR index.html:7 大小写不符 Hero.png → hero.png
ERROR ui/main.css:3 缺少 ui/bg.png
WARN  index.html:8 依赖包外资源 cdn.example
FAIL · 2 个错误 · 1 个提示
```

| 检查结果 | 如何处理 |
| --- | --- |
| 根目录缺少入口，发现 `dist/index.html` | 进入 `dist` 后把内容压缩到新包，避免多套一层目录。 |
| `index.html:7` 大小写不符 | 找到第 7 行，把图片引用改成与包内文件名完全一致。 |
| `ui/main.css:3` 缺少图片 | CSS 中的相对路径以样式表目录为起点。若图片放在根目录，应改成 `../bg.png`。 |
| 包外资源、根路径、仅大小写不同的文件 | 确认断网、部署到子目录或切换操作系统时仍能正常读取。 |

## 加入发布流程

命令返回 `0` 表示通过（允许提示），`1` 表示发现打包错误，`2` 表示参数有误或无法读取发布包。可以直接用于 CI。

```sh
python3 playcheck.py dist/ &&
  (cd dist && zip -qr ../game.zip .) &&
  python3 playcheck.py game.zip
```

## 检查范围

- 检查入口、非法路径和 ZIP 重复条目。目录扫描跳过符号链接。
- 检查 HTML 中的 `src`、`poster`、`img/source` 的 `srcset`、样式表、图标和预加载资源。报告中的 HTML 行号指向标签开始的位置。
- 检查常见的 CSS `url()` 与 `@import`，包括内联样式。识别百分号编码、版本查询参数和片段标识符。
- 适用于 UTF-8 静态包，按当前文件解析相对路径。自定义 `<base>`、动态加载、JS 模块依赖和服务器重写规则需要在浏览器里另测。

## 验证

在仓库根目录执行 `python3 -B -m unittest -v`。用例涵盖目录与 ZIP 结果一致性、中文路径、响应式图片、行号、重复条目和退出码。
