# wx-article-writer

微信公众号文章生成 Agent，基于 LLM 的多步流水线自动生成公众号文章。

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

## 使用方式

### 通用文章生成

四步流水线：素材分析 → 大纲生成 → 正文撰写 → 润色排版。

```bash
# 基本用法
wx-writer generate "如何高效学习编程"

# 指定风格和字数
wx-writer generate "AI时代的职场生存指南" --style casual --words 2000

# 添加关键要点
wx-writer generate "健康饮食" -p "少油少盐" -p "均衡营养" -p "定时定量"

# 输出到文件（不指定则自动保存到 output/ 目录）
wx-writer generate "远程办公的利与弊" -o output.md
```

### 徒步招募推送（hiking preset）

专为「脆弱馒头冷藏室」徒步活动招募推送设计的三步流水线：亮点文案 → 全文组装 → 润色排版。

有两种使用方式：

#### 方式一：从原始文本自动提取（推荐）

把你手头的活动信息（聊天记录、笔记、任何格式都行）写到一个文本文件里，AI 自动提取结构化信息：

```bash
# 第一步：AI 提取信息，生成 YAML
wx-writer extract info.txt
# 输出 info_extracted.yaml，缺失字段会标注 # TODO

# 第二步：编辑 YAML，补充缺失信息
vim info_extracted.yaml

# 第三步：生成推送文章
wx-writer generate --preset hiking --input info_extracted.yaml
```

也可以一步到位（有必填字段缺失会中断提示你补充）：

```bash
wx-writer generate --preset hiking --raw info.txt
```

#### 方式二：手动填写 YAML

```bash
# 复制输入模板
cp prompts/presets/hiking/input_template.yaml my_trip.yaml

# 编辑填入活动信息
vim my_trip.yaml

# 生成推送
wx-writer generate --preset hiking --input my_trip.yaml
```

YAML 中的字段说明：

| 字段 | 必填 | 说明 |
|------|------|------|
| `topic` | ✅ | 活动主题 |
| `location` | ✅ | 地点 |
| `date` | ✅ | 时间 |
| `highlights` | ✅ | 活动亮点列表（核心卖点） |
| `price_normal` | ✅ | 常规价 |
| `signup_deadline` | ✅ | 报名截止时间 |
| `leader_profiles` | ✅ | 领队名字和一句话人设 |
| `price_member` | 建议 | 馒头价/集赞价 |
| `itinerary` | 建议 | 行程安排 |
| `leader_contacts` | 建议 | 领队微信号 |
| `location_intro` | 建议 | 目的地背景（越详细效果越好） |
| `team_size` | 建议 | 出队人数 |
| `distance` | 建议 | 徒步里程 |
| `fee_included` | 建议 | 额外费用包含项（交通/领队/保险/医疗已内置） |

完整字段参考 `prompts/presets/hiking/input_template.yaml`。

### 爬取示例文章

从已有公众号文章中抓取内容作为 few-shot 示例，详见 [SKILL.md](./SKILL.md)。

```bash
wx-writer scrape "https://mp.weixin.qq.com/s/xxx"
```

## 项目结构

```
├── config.example.yaml          # 配置示例
├── prompts/                     # Jinja2 提示词模板
│   ├── analyze.j2               #   素材分析（通用）
│   ├── outline.j2               #   大纲生成（通用）
│   ├── write.j2                 #   正文撰写（通用）
│   ├── polish.j2                #   润色排版（通用）
│   └── presets/hiking/          #   徒步招募推送专用模板
│       ├── extract.j2           #     信息提取
│       ├── highlights.j2        #     亮点文案
│       ├── assemble.j2          #     全文组装
│       ├── polish.j2            #     润色排版
│       └── input_template.yaml  #     YAML 输入模板
├── examples/                    # 示例文章（用于 few-shot learning）
├── output/                      # 生成的文章输出目录
└── src/wx_writer/
    ├── config.py                # 配置管理
    ├── prompts.py               # 模板渲染
    ├── extract.py               # 信息提取模块
    ├── cli.py                   # CLI 入口
    ├── api.py                   # FastAPI 入口
    ├── llm/
    │   ├── base.py              # LLM 抽象接口
    │   └── openai_compat.py     # OpenAI 兼容实现
    └── pipeline/
        ├── base.py              # 流水线框架
        ├── article.py           # 通用文章生成流水线
        └── hiking.py            # 徒步招募推送流水线
```

## Few-shot 示例

在 `examples/` 目录下放入 `.md` 或 `.txt` 格式的示例文章，生成时会自动注入到 prompt 中，让 LLM 模仿你的写作风格。

可以手动编写，也可以用 `wx-writer scrape` 命令从已有公众号文章中抓取，详见 [SKILL.md](./SKILL.md)。

## License

MIT
