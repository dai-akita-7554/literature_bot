from __future__ import annotations

import json

from literature_bot.models import PaperCandidate


RESEARCH_SCOPE = """
対象研究分野:
- 多点電極アレイ、microelectrode array、MEA
- 神経細胞培養、neuronal culture、neural culture
- PDMS微細構造
- 微細流路、microfluidics、microchannel
- 表面修飾、surface modification
- in vitro電気生理計測

除外対象:
- 臨床EEGのみの研究
- CMOS回路設計のみの研究
- 神経細胞培養を含まない材料研究のみ
- マクロな流体デバイスのみ
- MEAと無関係な一般的神経科学論文
""".strip()


def build_screening_prompt(papers: list[PaperCandidate]) -> str:
    input_payload = [
        {
            "input_id": paper.input_id,
            "source": paper.source,
            "title": paper.title,
            "authors": paper.authors,
            "abstract": paper.abstract,
            "journal": paper.journal,
            "year": paper.year,
            "published_date": paper.published_date,
            "doi": paper.doi,
            "pmid": paper.pmid,
            "url": paper.url,
        }
        for paper in papers
    ]
    return f"""
あなたは文献スクリーニング補助エージェントである。
入力JSONに含まれる各論文について、指定研究分野との関連性を判定せよ。
各論文について、以下のJSON配列のみを返せ。
説明文、Markdown、コードブロックは出力してはならない。

{RESEARCH_SCOPE}

出力形式:
[
  {{
    "input_id": "string",
    "is_relevant": true,
    "relevance_score": 1,
    "summary_ja": "string",
    "tags": ["string"],
    "reason": "string",
    "recommended_action": "keep"
  }}
]

制約:
- relevance_scoreは1から5の整数
- 5は指定分野に非常に強く関連する
- 3以上を採択候補とする
- summary_jaは日本語で200字以内
- tagsは最大8個
- recommended_actionは keep、reject、manual_review のいずれか
- abstractが不足して判断不能な場合はmanual_reviewにする
- 入力に存在しない事実を推測しない
- 入力JSONに含まれるすべてのinput_idについて1件ずつ出力する

入力JSON:
{json.dumps(input_payload, ensure_ascii=False, indent=2)}
""".strip()
