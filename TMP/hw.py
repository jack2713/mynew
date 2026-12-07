#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
网页内容提取与过滤工具

功能：
  1. 从 URL 列表抓取内容
  2. 段过滤：排除包含指定关键词的 #genre# 段
  3. 行过滤：排除包含指定关键词的行
  4. 去重：保存前对频道行去重，支持三种维度自由组合
     - by_line 整行完全相同只留第一次
     - by_url  播放地址相同只留第一次（不同频道名指向同一源时只留首个）
     - by_name 频道名相同只留第一次（默认关闭）
"""

from __future__ import annotations

import os
from typing import Iterable, List, Optional, Sequence, Set, Tuple

import requests

GENRE = "#genre#"

DEFAULT_URLS = [
    "https://raw.githubusercontent.com/WangMCweijia/m3u-auto/refs/heads/main/out/live.txt",
    "https://raw.githubusercontent.com/bj123sd/hycg/refs/heads/main/tv.txt",
]
DEFAULT_EXCLUDE_SEGMENT_WORDS = ["IPTV", "直播", "央卫", "代理"]
DEFAULT_EXCLUDE_LINE_WORDS = ["PLTV", "央视", "CGTN", "IPTV", "體育", "卫视"]


class WebContentFilter:
    def __init__(self, tmp_dir: str = "TMP", timeout: int = 10, retries: int = 2):
        self.tmp_dir = tmp_dir
        self.timeout = timeout
        self.retries = retries
        os.makedirs(tmp_dir, exist_ok=True)

    # ---------------- 抓取 ----------------
    def fetch_url_content(self, url: str) -> Optional[str]:
        """获取单个 URL 内容，失败自动重试"""
        last_err: Optional[Exception] = None
        for attempt in range(1, self.retries + 2):
            try:
                resp = requests.get(
                    url,
                    timeout=self.timeout,
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                resp.raise_for_status()
                if not resp.encoding or resp.encoding.lower() in ("iso-8859-1", "ascii"):
                    resp.encoding = resp.apparent_encoding or "utf-8"
                return resp.text
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                print(f"  [第 {attempt} 次] 获取失败: {exc}")
        print(f"获取URL {url} 失败: {last_err}")
        return None

    # ---------------- 段过滤 ----------------
    @staticmethod
    def _split_into_segments(content: str) -> List[List[str]]:
        """按含 #genre# 的行切段，该行作为所属段的首行"""
        segments: List[List[str]] = []
        current: List[str] = []
        for line in content.splitlines():
            if GENRE in line:
                if current:
                    segments.append(current)
                current = [line]
            else:
                current.append(line)
        if current:
            segments.append(current)
        return segments

    def filter_segments(self, content: str, exclude_words: Sequence[str]) -> str:
        """整段丢弃：段内任意一行命中关键词，该段（含分组行）全部删除"""
        if not exclude_words:
            return content

        kept: List[str] = []
        for seg in self._split_into_segments(content):
            has_genre = any(GENRE in ln for ln in seg)
            # 只有带分组标记的段才参与段过滤，无标记的前言内容保留
            if has_genre and any(w in ln for ln in seg for w in exclude_words):
                continue
            kept.extend(seg)
        return "\n".join(kept)

    # ---------------- 行过滤 ----------------
    def filter_lines(self, content: str, exclude_words: Sequence[str]) -> str:
        """逐行丢弃：该行命中关键词即删除"""
        if not exclude_words:
            return content
        return "\n".join(
            ln for ln in content.splitlines()
            if not any(w in ln for w in exclude_words)
        )

    # ---------------- 去重 ----------------
    @staticmethod
    def _split_channel(line: str) -> Tuple[str, str]:
        """拆成 (频道名, 播放地址)；无逗号时地址为空"""
        idx = line.find(",")
        if idx < 0:
            return line.strip(), ""
        return line[:idx].strip(), line[idx + 1:].strip()

    def dedup(
        self,
        lines: Iterable[str],
        by_line: bool = True,
        by_url: bool = True,
        by_name: bool = False,
        keep_genre: bool = False,
    ) -> Tuple[List[str], int]:
        """
        保持首次出现顺序去重。
        返回 (结果行列表, 被去重丢弃的行数)
        """
        seen_lines: Set[str] = set()
        seen_urls: Set[str] = set()
        seen_names: Set[str] = set()
        result: List[str] = []
        dropped = 0

        for raw in lines:
            line = raw.strip()
            if not line:
                continue

            # 分组标记行：按需保留，不计入去重统计
            if GENRE in line:
                if keep_genre:
                    result.append(line)
                continue

            name, url = self._split_channel(line)

            if by_line and line in seen_lines:
                dropped += 1
                continue
            if by_url and url and url in seen_urls:
                dropped += 1
                continue
            if by_name and name and name in seen_names:
                dropped += 1
                continue

            seen_lines.add(line)
            if url:
                seen_urls.add(url)
            if name:
                seen_names.add(name)
            result.append(line)

        return result, dropped

    # ---------------- 主流程 ----------------
    def process_urls(
        self,
        urls: Sequence[str],
        exclude_segment_words: Optional[Sequence[str]] = None,
        exclude_line_words: Optional[Sequence[str]] = None,
        output_file: str = "s.txt",
        header: str = "hycg,#genre#",
        dedup: bool = True,
        dedup_by_line: bool = True,
        dedup_by_url: bool = True,
        dedup_by_name: bool = False,
        drop_genre_lines: bool = True,
    ) -> Optional[str]:
        """处理 URL 列表、过滤、去重并保存结果"""
        exclude_segment_words = list(exclude_segment_words or [])
        exclude_line_words = list(exclude_line_words or [])

        all_lines: List[str] = []
        ok_sources = 0

        for url in urls:
            print(f"正在处理: {url}")
            content = self.fetch_url_content(url)
            if not content:
                continue
            ok_sources += 1
            content = self.filter_segments(content, exclude_segment_words)
            content = self.filter_lines(content, exclude_line_words)
            all_lines.extend(content.splitlines())

        if ok_sources == 0:
            print("所有 URL 均抓取失败，未生成文件")
            return None

        if drop_genre_lines:
            all_lines = [ln for ln in all_lines if GENRE not in ln]

        dropped = 0
        if dedup:
            all_lines, dropped = self.dedup(
                all_lines,
                by_line=dedup_by_line,
                by_url=dedup_by_url,
                by_name=dedup_by_name,
                keep_genre=not drop_genre_lines,
            )

        if header:
            all_lines.insert(0, header)

        print(
            f"抓取成功 {ok_sources}/{len(urls)} 个源，"
            f"去重丢弃 {dropped} 行，最终输出 {len(all_lines)} 行"
        )

        output_path = os.path.join(self.tmp_dir, output_file)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(all_lines) + "\n")
        print(f"处理完成，结果已保存到: {output_path}")
        return output_path


if __name__ == "__main__":
    urls = [
        "https://raw.githubusercontent.com/WangMCweijia/m3u-auto/refs/heads/main/out/live.txt",
        "https://raw.githubusercontent.com/bj123sd/hycg/refs/heads/main/tv.txt",
    ]

    # 段过滤：命中关键词的整个 #genre# 段都被丢弃
    exclude_segment_words = ["IPTV", "直播", "央卫", "代理"]
    # 行过滤：命中关键词的单行被丢弃
    exclude_line_words = ["PLTV", "央视", "CGTN", "IPTV", "體育", "卫视"]

    WebContentFilter().process_urls(
        urls=urls,
        exclude_segment_words=exclude_segment_words,
        exclude_line_words=exclude_line_words,
        output_file="s.txt",
        dedup=True,            # 开启去重
        dedup_by_line=True,    # 整行相同只留第一次
        dedup_by_url=True,     # 播放地址相同只留第一次
    )
