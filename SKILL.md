# 文章爬取（scrape）使用指南

项目内置了微信公众号文章爬取工具 `wx-writer scrape`，可以将公众号文章抓取为 Markdown 格式，自动保存到 `examples/` 目录，供生成文章时作为 few-shot 参考。

## 前置条件

```bash
# 安装项目依赖（已安装可跳过）
pip install -e .
```

## 基本用法

```bash
# 爬取单篇文章
wx-writer scrape "https://mp.weixin.qq.com/s/xxxxxxx"

# 爬取多篇文章（空格分隔）
wx-writer scrape \
  "https://mp.weixin.qq.com/s/aaa" \
  "https://mp.weixin.qq.com/s/bbb" \
  "https://mp.weixin.qq.com/s/ccc"
```

## 参数说明

| 参数 | 缩写 | 说明 |
|------|------|------|
| `URLS` | | 必填，微信公众号文章链接，支持传入多个 |
| `--show` | | 爬取后在终端预览文章内容（截取前 2000 字） |
| `--dir <目录>` | `-d` | 指定保存目录（默认使用配置中的 `examples_dir`） |
| `--config <文件>` | `-c` | 指定配置文件路径 |

## 使用示例

```bash
# 爬取并在终端预览
wx-writer scrape "https://mp.weixin.qq.com/s/xxx" --show

# 爬取到自定义目录
wx-writer scrape "https://mp.weixin.qq.com/s/xxx" -d ./my_examples

# 指定配置文件
wx-writer scrape "https://mp.weixin.qq.com/s/xxx" -c ./config.yaml

# 一次爬取多篇，保存到默认 examples 目录
wx-writer scrape \
  "https://mp.weixin.qq.com/s/gEFN8IX3EPAMen1Rhhkn3Q" \
  "https://mp.weixin.qq.com/s/LlcEYfZy8mx7vnfTG38NPw" \
  "https://mp.weixin.qq.com/s/b2RY-xaWLtBfpEGB8hIShw"
```

## 输出格式

爬取的文章自动保存为 `{序号}_{标题前20字}.md`，内容结构：

```markdown
# 文章标题

> 公众号: xxx | 作者: xxx | 发布时间: xxxx-xx-xx

正文内容...
```

文件会自动编号，与 `examples/` 目录中已有文件顺序衔接。

## 实现细节

- 仅支持 `mp.weixin.qq.com` 域名的链接
- 使用 `httpx` 异步请求 + `BeautifulSoup` 解析 HTML
- 自动提取：标题、公众号名称、作者、发布时间、正文
- 正文提取会保留段落结构，去除脚本/样式等无关内容
- 源码位于 `src/wx_writer/scraper.py`
