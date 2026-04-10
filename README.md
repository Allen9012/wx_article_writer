# wx-article-writer

微信公众号文章生成 Agent，基于 LLM 的四步流水线自动生成公众号文章：素材分析 → 大纲生成 → 正文撰写 → 润色排版。

支持任何 OpenAI 兼容 API（DeepSeek / 通义千问 / Moonshot / 文心一言等）。

## 快速开始

### 1. 克隆项目

```bash
git clone https://github.com/Allen9012/wx_article_writer.git
cd wx_article_writer
```

### 2. 创建虚拟环境并安装依赖

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

### 3. 配置 LLM

```bash
cp config.example.yaml config.yaml
```

编辑 `config.yaml`，填入你的 API Key 和模型配置：

```yaml
llm:
  base_url: "https://api.deepseek.com/v1"
  api_key: "你的API Key"
  model: "deepseek-chat"
```

### 4. 使用

#### 命令行

```bash
# 基本用法
wx-writer "如何高效学习编程"

# 指定风格和字数
wx-writer "AI时代的职场生存指南" --style casual --words 2000

# 添加关键要点
wx-writer "健康饮食" -p "少油少盐" -p "均衡营养" -p "定时定量"

# 输出到文件
wx-writer "远程办公的利与弊" -o output.md
```

#### Web API

```bash
uvicorn wx_writer.api:app --reload
```

然后访问 `http://localhost:8000/docs` 查看接口文档，或直接调用：

```bash
curl -X POST http://localhost:8000/generate \
  -H "Content-Type: application/json" \
  -d '{"topic": "如何高效学习编程", "style": "casual", "target_words": 1500}'
```

## 项目结构

```
├── config.example.yaml          # 配置示例
├── prompts/                     # Jinja2 提示词模板
│   ├── analyze.j2               #   素材分析
│   ├── outline.j2               #   大纲生成
│   ├── write.j2                 #   正文撰写
│   └── polish.j2                #   润色排版
├── examples/                    # 示例文章（用于 few-shot learning）
└── src/wx_writer/
    ├── config.py                # 配置管理
    ├── prompts.py               # 模板渲染
    ├── cli.py                   # CLI 入口
    ├── api.py                   # FastAPI 入口
    ├── llm/
    │   ├── base.py              # LLM 抽象接口
    │   └── openai_compat.py     # OpenAI 兼容实现
    └── pipeline/
        ├── base.py              # 流水线框架
        └── article.py           # 文章生成流水线
```

## Few-shot 示例

在 `examples/` 目录下放入 `.md` 或 `.txt` 格式的示例文章，生成时会自动注入到 prompt 中，让 LLM 模仿你的写作风格。

可以手动编写，也可以用 `wx-writer scrape` 命令从已有公众号文章中抓取，详见 [SKILL.md](./SKILL.md)。

## License

MIT
