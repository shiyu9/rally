#!/usr/bin/env python3
"""rally_handoff_check: 実装に入る直前に、インタビュー記録(プラン資料)に実装の入力になる欄がそろっているかを確かめる。

spec-interview の手順 9 で、実装を始める前に流す。記録に抜けがあるかを、モデルが読んで気づくかに頼らず、
決まった見出しと中身の形で機械的に確かめる。抜けがあれば、足りない欄の名前だけを出して終了コード 1 で止める。

確かめる欄(手順 8 で決めた見出し。`## ` で始まる行。見出しの後ろの「(最終)」のような括弧書きは無視する):
  確定した Gherkin                     … Scenario(シナリオ)の行が 1 つ以上ある(「〜を参照」だけでない)
  判定手段の割り当て                   … 表の各行に A-全域 / A-サンプル / B / C(A だけも可)のどれかがある
  受入テスト計画                       … 表の行が 1 つ以上ある(B の項目が無ければ「なし」)
  判定手段が未定のまま実装に入る項目   … ある(無ければ「なし」)
  技術選定                             … 中身がある
  委任と仮決め                         … ある(無ければ「なし」)
  保留                                 … ある(無ければ「なし」)
  スコープ外                           … ある(無ければ「なし」)

使い方:
  python rally_handoff_check.py [--root <project>] [--record <記録のパス>] [--json]
  記録を指定しなければ docs/interviews/ の最新(ファイル名の順で最後)を見る
終了コード: 0 = そろっている / 1 = 足りない欄がある / 2 = 記録が無い
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

GHERKIN = "確定した Gherkin"
JUDGE = "判定手段の割り当て"
UAT = "受入テスト計画"
UNDECIDED = "判定手段が未定のまま実装に入る項目"
TECH = "技術選定"
DELEGATED = "委任と仮決め"
PENDING = "保留"
OUT = "スコープ外"
REQUIRED = [GHERKIN, JUDGE, UAT, UNDECIDED, TECH, DELEGATED, PENDING, OUT]

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
SUFFIX_RE = re.compile(r"\s*[(（][^()（）]*[)）]\s*$")
SCENARIO_RE = re.compile(r"^\s*(Scenario Outline|Scenario|Example|シナリオ)\s*[:：]", re.I)
JUDGE_TOKEN_RE = re.compile(r"(?<![\w-])(A-全域|A-サンプル|A|B|C)(?![\w-])")
SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{2,}")


def heading_name(text: str) -> str:
    prev = None
    while prev != text:  # 「(最終)(R4 の後)」のような重ねた括弧書きも外す
        prev, text = text, SUFFIX_RE.sub("", text)
    return text.strip()


def sections(md: str) -> dict[str, list[str]]:
    """`## ` の見出しごとの本文(次の同じ深さ以上の見出しまで)。同じ見出しが複数あれば後ろを足す。"""
    out: dict[str, list[str]] = {}
    lines = md.splitlines()
    in_code = False
    current = None
    for line in lines:
        if line.strip().startswith("```"):
            in_code = not in_code
        m = None if in_code else HEADING_RE.match(line)
        if m and len(m.group(1)) <= 2:
            current = heading_name(m.group(2)) if len(m.group(1)) == 2 else None
            if current is not None:
                out.setdefault(current, [])
            continue
        if current is not None:
            out[current].append(line)
    return out


def body_lines(lines: list[str]) -> list[str]:
    return [l for l in lines if l.strip() and not HEADING_RE.match(l)]


def says_none(lines: list[str]) -> bool:
    return any(re.fullmatch(r"[-*・\s]*(なし|無し|ありません|該当なし)[。.]?.*", l.strip()) for l in body_lines(lines))


def table_rows(lines: list[str]) -> list[str]:
    """表のデータ行。見出しの行(直後が区切り線の行)と区切り線は除く。表が複数あってもよい。"""
    rows = [l for l in lines if l.strip().startswith("|")]
    out = []
    for i, r in enumerate(rows):
        if SEPARATOR_RE.match(r):
            continue
        if i + 1 < len(rows) and SEPARATOR_RE.match(rows[i + 1]):
            continue
        out.append(r)
    return out


def check(md: str) -> list[dict]:
    secs = sections(md)
    problems = []
    for name in REQUIRED:
        if name not in secs:
            problems.append({"section": name, "problem": "見出しが無い"})
            continue
        lines = secs[name]
        body = body_lines(lines)
        if not body:
            problems.append({"section": name, "problem": "中身が空"})
            continue
        if name == GHERKIN:
            if not any(SCENARIO_RE.match(l) for l in lines):
                problems.append({"section": name, "problem": "Scenario の本文が無い(「〜を参照」でなく全文を書く)"})
        elif name == JUDGE:
            rows = table_rows(lines)
            if not rows:
                problems.append({"section": name, "problem": "表が無い"})
            else:
                bad = [r.strip() for r in rows if not JUDGE_TOKEN_RE.search(r)]
                if bad:
                    problems.append({"section": name,
                                     "problem": f"A-全域 / A-サンプル / B / C の無い行が {len(bad)} 行",
                                     "rows": bad[:10]})
        elif name == UAT:
            if not table_rows(lines) and not says_none(lines):
                problems.append({"section": name, "problem": "表が無い(B の項目が無ければ「なし」と書く)"})
    return problems


def latest_record(root: pathlib.Path) -> pathlib.Path | None:
    d = root / "docs" / "interviews"
    files = sorted(d.glob("*.md")) if d.is_dir() else []
    return files[-1] if files else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--record")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = pathlib.Path(a.root).resolve()
    rec = pathlib.Path(a.record) if a.record else latest_record(root)
    if rec is None or not rec.is_file():
        print("rally_handoff_check: docs/interviews/ に記録がありません", file=sys.stderr)
        return 2
    problems = check(rec.read_text(encoding="utf-8", errors="replace"))
    if a.json:
        print(json.dumps({"record": str(rec), "ok": not problems, "problems": problems}, ensure_ascii=False, indent=1))
    else:
        print(f"rally_handoff_check: {rec}")
        if not problems:
            print("  そろっています。実装に入れます")
        for p in problems:
            print(f"  - 「## {p['section']}」: {p['problem']}")
            for r in p.get("rows", []):
                print(f"      {r}")
        if problems:
            print("  足りない欄を記録に書いてから、もう一度流してください。実装には入らない")
    return 1 if problems else 0


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
