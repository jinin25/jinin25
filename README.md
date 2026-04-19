# 论文发现 → 入库 → LLM Wiki 的可执行 Workflow

这个仓库把你图里的 6 段 pipeline 落地成了可直接运行的脚本化流程：

1. **论文发现**：从 arXiv API 拉取候选论文（可按 query）
2. **入库 raw/**：把论文元数据写入 `raw/index.jsonl`，并为每篇论文生成原始 Markdown
3. **LLM Wiki 核心编译层**：基于 raw 数据生成 `wiki/`（paper-level、concept-level、gaps）
4. **Obsidian 可视化层**：输出 Obsidian 可读的 markdown（含 wiki link、dataview 字段）
5. **多模型协作入口**：维护 `shared_research.md` 作为 Claude/Gemini/Codex 共用上下文
6. **循环迭代**：通过 `lint` 检查链接健康，下一轮运行自动增量更新

> 设计原则遵循图中的“raw 只增不改；wiki 可持续累积”。

---

## 快速开始

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1) 修改 config.json 中的 query
# 2) 一键跑完整 pipeline
python workflow.py run-all --config config.json

# 查看结果
tree raw wiki gaps || true
```

---

## 目录结构

```text
raw/
  index.jsonl            # 规范化原始论文索引（append-only）
  papers/
    <paper_id>.md        # 每篇论文原始卡片（append-only）
wiki/
  papers/
    <paper_id>.md        # 论文摘要页（paper-level）
  concepts/
    <keyword>.md         # 概念页（跨论文聚合）
  gaps.md                # 研究空白追踪
shared_research.md       # 多模型共享上下文
workflow.py              # 主入口
```

---

## 命令说明

- 发现+入库：

```bash
python workflow.py discover --config config.json
```

- 编译 wiki：

```bash
python workflow.py compile-wiki --config config.json
```

- 链接健康检查（模拟 lint）：

```bash
python workflow.py lint --config config.json
```

- 全流程：

```bash
python workflow.py run-all --config config.json
```

---

## 与图片 pipeline 的映射

- **① arXiv/Semantic Scholar 发现**：`discover` 阶段（默认启用 arXiv，Semantic Scholar 为可选增强）
- **② 入库 raw/**：`raw/index.jsonl` + `raw/papers/*.md`（append-only）
- **③ LLM Wiki 编译层**：`compile-wiki` 生成 `wiki/papers`、`wiki/concepts`、`wiki/gaps.md`
- **④ Obsidian 可视化层**：输出标准 markdown + `[[wikilink]]`，可直接被 Obsidian 消费
- **⑤ 多模型协作**：`shared_research.md` 作为统一上下文文件
- **⑥ 输出回写 wiki/ 下一轮迭代**：`run-all` 可重复执行，基于增量数据持续更新

---

## 可选增强（你后续可接入）

- 在 `compile-wiki` 里替换摘要器为真实 LLM（OpenAI/Claude/Gemini）
- 在 `discover` 阶段补充 Semantic Scholar citation/reference 回溯
- 增加 Zotero / MCP Filesystem 同步脚本
- 增加 GitHub Actions 定时跑（每天自动更新）

