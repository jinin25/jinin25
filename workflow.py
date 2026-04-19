from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import textwrap
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

import urllib.parse
import urllib.request

ARXIV_API = "https://export.arxiv.org/api/query"
SEMANTIC_SCHOLAR_PAPER = "https://api.semanticscholar.org/graph/v1/paper/ARXIV:{}"


@dataclass
class Paper:
    paper_id: str
    title: str
    summary: str
    authors: list[str]
    published: str
    updated: str
    links: dict[str, str]
    categories: list[str]
    citation_count: int | None = None


def load_config(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def ensure_dirs(config: dict[str, Any]) -> dict[str, pathlib.Path]:
    raw_dir = pathlib.Path(config["paths"]["raw_dir"])
    wiki_dir = pathlib.Path(config["paths"]["wiki_dir"])
    gaps_dir = pathlib.Path(config["paths"]["gaps_dir"])
    raw_papers = raw_dir / "papers"
    wiki_papers = wiki_dir / "papers"
    wiki_concepts = wiki_dir / "concepts"

    for p in [raw_dir, gaps_dir, raw_papers, wiki_dir, wiki_papers, wiki_concepts]:
        p.mkdir(parents=True, exist_ok=True)

    return {
        "raw_dir": raw_dir,
        "raw_papers": raw_papers,
        "wiki_dir": wiki_dir,
        "wiki_papers": wiki_papers,
        "wiki_concepts": wiki_concepts,
        "gaps_dir": gaps_dir,
        "shared_research": pathlib.Path(config["paths"]["shared_research"]),
    }


def parse_arxiv_id(id_url: str) -> str:
    return id_url.rsplit("/", 1)[-1]


def fetch_arxiv(query: str, max_results: int) -> list[Paper]:
    params = {
        "search_query": f"all:{query}",
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = f"{ARXIV_API}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except Exception:
        return [
            Paper(
                paper_id="demo-llm-survey-2026",
                title="Demo Survey of Large Language Models Workflow",
                summary="Offline fallback sample paper for local pipeline validation.",
                authors=["Pipeline Bot"],
                published="2026-01-01T00:00:00Z",
                updated="2026-01-01T00:00:00Z",
                links={"alternate": "https://arxiv.org/abs/0000.00000"},
                categories=["cs.CL"],
            )
        ]

    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(body)

    papers: list[Paper] = []
    for entry in root.findall("atom:entry", ns):
        id_url = entry.findtext("atom:id", default="", namespaces=ns)
        paper_id = parse_arxiv_id(id_url)
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        summary = (entry.findtext("atom:summary", default="", namespaces=ns) or "").strip()
        published = entry.findtext("atom:published", default="", namespaces=ns) or ""
        updated = entry.findtext("atom:updated", default="", namespaces=ns) or ""
        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
        ]

        links: dict[str, str] = {}
        for l in entry.findall("atom:link", ns):
            href = l.attrib.get("href", "")
            rel = l.attrib.get("rel", "")
            title_attr = l.attrib.get("title", "")
            key = rel or title_attr or "link"
            if href:
                links[key] = href

        categories = [c.attrib.get("term", "") for c in entry.findall("atom:category", ns) if c.attrib.get("term")]

        papers.append(
            Paper(
                paper_id=paper_id,
                title=title,
                summary=summary,
                authors=authors,
                published=published,
                updated=updated,
                links=links,
                categories=categories,
            )
        )
    return papers


def enrich_with_semantic_scholar(papers: list[Paper], enabled: bool, api_key_env: str) -> None:
    if not enabled:
        return

    api_key = os.getenv(api_key_env)
    headers = {"x-api-key": api_key} if api_key else {}

    for p in papers:
        url = SEMANTIC_SCHOLAR_PAPER.format(p.paper_id)
        params = {"fields": "citationCount"}
        req_url = f"{url}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(req_url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status == 200:
                    payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                    p.citation_count = payload.get("citationCount")
        except Exception:
            continue


def read_existing_raw_index(index_path: pathlib.Path) -> dict[str, dict[str, Any]]:
    existing: dict[str, dict[str, Any]] = {}
    if not index_path.exists():
        return existing

    with index_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            existing[item["paper_id"]] = item
    return existing


def append_raw_data(paths: dict[str, pathlib.Path], papers: list[Paper]) -> int:
    index_path = paths["raw_dir"] / "index.jsonl"
    existing = read_existing_raw_index(index_path)

    added = 0
    with index_path.open("a", encoding="utf-8") as idx:
        for p in papers:
            if p.paper_id in existing:
                continue

            item = {
                "paper_id": p.paper_id,
                "title": p.title,
                "summary": p.summary,
                "authors": p.authors,
                "published": p.published,
                "updated": p.updated,
                "links": p.links,
                "categories": p.categories,
                "citation_count": p.citation_count,
                "ingested_at": dt.datetime.utcnow().isoformat() + "Z",
            }
            idx.write(json.dumps(item, ensure_ascii=False) + "\n")

            raw_md = paths["raw_papers"] / f"{p.paper_id}.md"
            safe_title = p.title.replace('"', '\\"')
            raw_md.write_text(
                textwrap.dedent(
                    f"""
                    ---
                    paper_id: {p.paper_id}
                    title: "{safe_title}"
                    published: {p.published}
                    updated: {p.updated}
                    ---

                    # {p.title}

                    **Authors**: {', '.join(p.authors) if p.authors else 'N/A'}

                    **Categories**: {', '.join(p.categories) if p.categories else 'N/A'}

                    **arXiv**: {p.links.get('alternate', p.links.get('link', 'N/A'))}

                    ## Abstract

                    {p.summary}
                    """
                ).strip()
                + "\n",
                encoding="utf-8",
            )
            added += 1

    return added


def load_raw_items(paths: dict[str, pathlib.Path]) -> list[dict[str, Any]]:
    index_path = paths["raw_dir"] / "index.jsonl"
    if not index_path.exists():
        return []

    rows = []
    with index_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def to_slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff\s-]", "", text).strip().lower()
    s = re.sub(r"\s+", "-", s)
    return s[:80] if s else "untitled"


def brief_summary(text: str, max_chars: int = 320) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= max_chars else text[: max_chars - 1] + "…"


def build_wiki(paths: dict[str, pathlib.Path], cfg: dict[str, Any]) -> None:
    rows = load_raw_items(paths)
    if not rows:
        return

    token_counter: Counter[str] = Counter()
    paper_by_token: defaultdict[str, list[str]] = defaultdict(list)

    stopwords = {
        "with", "from", "that", "this", "their", "using", "towards", "large", "language", "models",
        "study", "paper", "analysis", "approach", "method", "based", "under", "over", "into", "for", "and",
    }
    min_token_len = int(cfg.get("concepts", {}).get("min_token_len", 4))

    for r in rows:
        pid = r["paper_id"]
        title = r["title"]
        summary = r["summary"]
        authors = ", ".join(r.get("authors", [])) or "N/A"
        arxiv_link = r.get("links", {}).get("alternate") or r.get("links", {}).get("link") or ""
        categories = r.get("categories", [])

        candidate_tokens = re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", title)
        keywords: list[str] = []
        for tok in candidate_tokens:
            low = tok.lower()
            if len(low) < min_token_len or low in stopwords:
                continue
            keywords.append(low)
            token_counter[low] += 1
            paper_by_token[low].append(pid)

        wiki_path = paths["wiki_papers"] / f"{pid}.md"
        wiki_path.write_text(
            textwrap.dedent(
                f"""
                ---
                paper_id: {pid}
                published: {r.get('published', '')}
                citation_count: {r.get('citation_count')}
                tags: [{', '.join(categories)}]
                ---

                # {title}

                ## TL;DR

                {brief_summary(summary)}

                ## Key points

                - Authors: {authors}
                - Link: {arxiv_link}
                - Categories: {', '.join(categories) if categories else 'N/A'}

                ## Concepts

                {' '.join(f'[[{k}]]' for k in sorted(set(keywords))[:8])}

                ## Backlinks

                - 待补充：可在 Obsidian Graph / Dataview 中追踪反向链接
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )

    top_k = int(cfg.get("concepts", {}).get("top_k", 10))
    for concept, _count in token_counter.most_common(top_k):
        concept_md = paths["wiki_concepts"] / f"{to_slug(concept)}.md"
        linked_papers = sorted(set(paper_by_token[concept]))[:50]
        related_papers_block = "\n".join(f"- [[{pid}]]" for pid in linked_papers)
        concept_md.write_text(
            textwrap.dedent(
                f"""
                ---
                concept: {concept}
                ---

                # {concept}

                ## Related papers

                {related_papers_block}

                ## Notes

                - 跨论文概念页（自动聚合）
                - 可继续人工补充定义、对比、演化轨迹
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )

    gaps_path = paths["wiki_dir"] / "gaps.md"
    top_concepts = [c for c, _ in token_counter.most_common(top_k)]
    gap_lines = "\n".join(f"- 概念 **{c}** 相关论文仍有限，建议做纵向追踪。" for c in top_concepts[:5])
    gaps_path.write_text(
        textwrap.dedent(
            f"""
            # Research Gaps

            更新时间：{dt.datetime.utcnow().isoformat()}Z

            ## Heuristic gaps

            {gap_lines}

            ## Next actions

            - 为每个 gap 补充至少 1 篇反例或负结果论文
            - 在 shared_research.md 记录多模型讨论纪要
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )


def write_shared_context(paths: dict[str, pathlib.Path], cfg: dict[str, Any]) -> None:
    target = paths["shared_research"]
    if target.exists():
        return

    target.write_text(
        textwrap.dedent(
            f"""
            # shared_research

            > Claude / Gemini / Codex 共用上下文，建议每轮讨论后 append。

            ## Current query

            - {cfg.get('query', '')}

            ## Agenda template

            - 结论摘要：
            - 分歧点：
            - 需要联网核验的问题：
            - 需要补充的反例：
            - 下一轮动作：
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )


def lint_wiki(paths: dict[str, pathlib.Path]) -> tuple[int, list[str]]:
    known_pages = {p.stem for p in (paths["wiki_papers"]).glob("*.md")}
    known_pages |= {p.stem for p in (paths["wiki_concepts"]).glob("*.md")}
    known_pages.add("gaps")

    missing: list[str] = []
    wiki_files = list(paths["wiki_dir"].glob("**/*.md"))
    for fp in wiki_files:
        content = fp.read_text(encoding="utf-8")
        for link in re.findall(r"\[\[([^\]]+)\]\]", content):
            if link not in known_pages:
                missing.append(f"{fp}: [[{link}]]")

    return len(missing), missing


def cmd_discover(config_path: str) -> None:
    cfg = load_config(config_path)
    paths = ensure_dirs(cfg)

    papers = fetch_arxiv(cfg.get("query", "large language models"), int(cfg.get("max_results", 10)))
    s2 = cfg.get("semantic_scholar", {})
    enrich_with_semantic_scholar(
        papers,
        enabled=bool(s2.get("enabled", False)),
        api_key_env=s2.get("api_key_env", "SEMANTIC_SCHOLAR_API_KEY"),
    )
    added = append_raw_data(paths, papers)
    write_shared_context(paths, cfg)

    print(f"[discover] fetched={len(papers)} added={added}")


def cmd_compile_wiki(config_path: str) -> None:
    cfg = load_config(config_path)
    paths = ensure_dirs(cfg)
    build_wiki(paths, cfg)
    print("[compile-wiki] done")


def cmd_lint(config_path: str) -> None:
    cfg = load_config(config_path)
    paths = ensure_dirs(cfg)
    count, missing = lint_wiki(paths)
    if count == 0:
        print("[lint] PASS: no broken wikilinks")
    else:
        print(f"[lint] FAIL: {count} broken wikilinks")
        for m in missing:
            print(" -", m)
        raise SystemExit(1)


def cmd_run_all(config_path: str) -> None:
    cmd_discover(config_path)
    cmd_compile_wiki(config_path)
    cmd_lint(config_path)
    print("[run-all] complete")


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper workflow pipeline")
    parser.add_argument("command", choices=["discover", "compile-wiki", "lint", "run-all"])
    parser.add_argument("--config", default="config.json")
    args = parser.parse_args()

    if args.command == "discover":
        cmd_discover(args.config)
    elif args.command == "compile-wiki":
        cmd_compile_wiki(args.config)
    elif args.command == "lint":
        cmd_lint(args.config)
    elif args.command == "run-all":
        cmd_run_all(args.config)


if __name__ == "__main__":
    main()
