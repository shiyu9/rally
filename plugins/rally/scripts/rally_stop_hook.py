#!/usr/bin/env python
"""rally_stop_hook.py — Stop フックで ADR の追記を促す(v2: ファイルシステム判定)。

v1 は transcript 解析で rally 使用を判定していたが、リモートコントロールセッションは
transcript をローカルに残さないため常に沈黙になる欠陥があった(実測)。
さらにリモートは内部 session_id が可変で、セッション単位のナッジ上限も成立しない。

v2 の設計(誤動作防止を最優先):
- rally 使用判定 = **cwd に docs/interviews/ が存在するか**。このディレクトリは rally の
  spec-interview だけが作る規約なので、rally を使っていないプロジェクトでは発火しない。
  transcript 不要のため、ローカル・リモートで同一に動く。
- 発火条件 = docs/interviews/ と tests/e2e/ の最終更新時刻が docs/adr.md(または docs/adr/
  配下)より新しい(=ADR に未反映の決定・振る舞い変更がある)。対応済みなら沈黙。
  git 管理下では、変更の無い追跡ファイルの時刻を最後のコミット日時で取る(v0.6.4。
  clone 直後は mtime が書き込み順になり、クラウドセッションの初回 Stop で誤発火した)。
- ループ・連発防止 = stop_hook_active ガード(公式)+ **プロジェクト単位の30分クールダウン**
  (session_id は当てにならないため cwd 基準)。
- 判定不能(cwd 無し・stdin 不正)は常に「何もしない」に倒す。

- 締めの発言の注意 = CLAUDE_CODE_ENTRYPOINT で出し分ける(v0.6.5)。ヘッドレス(sdk-cli)
  だけ要点の再掲を許し、それ以外は再掲させない。一律に「ヘッドレスなら再掲」と頼むと、
  経路の見えないモデルが対話セッションでも本文を繰り返していた。

- 用語の見直し(v0.10.0) = docs/adr.md・docs/adr/・docs/interviews/ の中身が、前回の確認の
  あとで変わっていたら、変えた箇所の語を用語のルールで見直すよう促す。仕様書を作るときの
  採点まで待つと、不適切な語が複数の記録へ広がるため。前回の確認は中身のハッシュで覚える。
  覚えが無いときは、git でコミット後に変わったファイル(未追跡を含む)があるときだけ促す
  (clone 直後に促さない)。git でなければ、記録があれば 1 回促す。ADR の促しと同じ回に
  なったら 1 つの文にまとめる。自分の block で再開したターンでは、見直しの結果を覚え直す。

フック出力: 促す場合のみ {"decision": "block", "reason": "..."} を stdout に出す。
それ以外は何も出力せず exit 0(セッションに一切干渉しない)。
"""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

# Windows では標準入出力が cp932 になり、日本語入りの JSON 出力(decision/reason)が
# UTF-8 前提のフックリーダーで読めなくなる。入出力とも UTF-8 に固定する。
for _stream in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

STATE_DIR = pathlib.Path.home() / ".claude" / "rally" / "hook-state"
STATE_TTL_SECONDS = 7 * 24 * 3600  # 古い state ファイルの掃除しきい値
COOLDOWN_SECONDS = 30 * 60         # 同一プロジェクトへの再ナッジ間隔

NUDGE_PREFIX = "rally: "
NUDGE_ADR = (
    "このセッションで確定・仮決めした設計判断があれば docs/adr.md に一言ずつ追記して"
    "ください(無ければ作成。形式: `- YYYY-MM-DD <決定>。理由: <なぜ>。捨てた案: <あれば>。対立した要件: <X vs Y、あれば>`)。"
    "追記する語は、rally の各スキルの「発言と記録の用語」のルールで選んでください。"
    "すでに最新なら何もせずそのまま終了して構いません。"
)
NUDGE_TERMS = (
    "前回の確認のあとに docs/adr.md・docs/interviews/ の記録が更新されています。更新した箇所の語を、"
    "用語のルールで見直してください(ICT の概念を指す語は、英語の ICT 用語に置き換え、その英語が日本語の"
    "ICT の資料でどう書かれているかと比べる。英語の用語を和語に訳し直した語や、その場の造語・口語・比喩を"
    "使わない。基準は spec-interview スキルの references/term-scoring.md の「意味の正確さ」と「一般性」)。"
    "記録に書いた画面・メッセージの文言(エラーの表など)も見直しの対象です。"
    "合わない語があれば、その語を使ったすべての記録で同じ語に置き換えてください。画面・メッセージの文言を直すときは、"
    "実装の文字列と試験の期待値も同じ文言にそろえてください。見直しの結果(置き換えた語)は"
    "記録に残れば足りるので、利用者への発言には書かないでください。すべて基準に合っていれば、何もせずそのまま"
    "終了して構いません。"
)
# 締めの発言の扱いは経路で分ける。モデルには経路が見えないので hook が見分ける。
CLOSING_HEADLESS = (
    "追記・見直しのあとの締めの発言は、直前にユーザーへ返した本文(質問・手順・要約)を置き換えない"
    "こと。ヘッドレス(claude -p)の経路では最後の発言だけが相手に届くため、要点を再掲するか"
    "1〜2 行の追記に留めてください。"
)
CLOSING_ATTENDED = (
    "追記・見直しのあとの締めの発言は、ADR を更新したかどうかを 1 行で伝えるだけにしてください。"
    "直前にユーザーへ返した本文(質問・手順・要約)は相手の画面に残っているので、繰り返さないこと。"
)
HEADLESS_ENTRYPOINT = "sdk-cli"  # claude -p で起動したとき(2026-10-24 実測。対話は cli)


def nudge_reason(entrypoint, adr=True, terms=False):
    """CLAUDE_CODE_ENTRYPOINT と促しの種類に応じた促し文を返す(純関数)。

    見分けられないとき(変数が無い・未知の値)は、重複を生まない対話側の文に倒す。
    ADR の促しと用語の見直しが同じ回になったら、1 つの文にまとめる。
    """
    closing = CLOSING_HEADLESS if entrypoint == HEADLESS_ENTRYPOINT else CLOSING_ATTENDED
    body = (NUDGE_ADR if adr else "") + (NUDGE_TERMS if terms else "")
    return NUDGE_PREFIX + body + closing


def _cleanup_state_dir():
    """TTL を過ぎた state ファイルを消す(失敗しても無視)。"""
    try:
        now = time.time()
        for p in STATE_DIR.iterdir():
            try:
                if now - p.stat().st_mtime > STATE_TTL_SECONDS:
                    p.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _state_file_for(cwd):
    """プロジェクト(cwd)ごとの state ファイルパスを返す。

    名前は cwd の SHA256 先頭 16 桁。cwd 全体を名前にすると、深い cwd で Windows の
    260 文字を超えて書き込みが OSError になり、促しが黙って消えた。"""
    key = hashlib.sha256(str(cwd).encode("utf-8")).hexdigest()[:16]
    return STATE_DIR / f"{key}.json"


def _latest_mtime(paths):
    """ファイル/ディレクトリ群の配下ファイルの最終更新時刻を返す(無ければ None)。"""
    latest = None
    for base in paths:
        base = pathlib.Path(base)
        if base.is_file():
            candidates = [base]
        elif base.is_dir():
            candidates = [p for p in base.rglob("*") if p.is_file()]
        else:
            continue
        for p in candidates:
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if latest is None or m > latest:
                latest = m
    return latest


def _git_lines(top, *args):
    """git を top で実行し、-z 区切りの出力を list で返す(失敗は None)。"""
    try:
        p = subprocess.run(["git", "-C", str(top), *args], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    return [s for s in p.stdout.decode("utf-8", "replace").split("\0") if s]


def _latest_time_git(paths, top):
    """git 管理下での最終更新を返す(無ければ None)。git で判定できなければ例外 LookupError。

    clone 直後の mtime は書き込み順で決まり、同じコミットの ADR が記録より数 ms 古く
    見える(クラウドセッションで実測)。変更の無い追跡ファイルは最後のコミット日時で比べ、
    mtime は変更中・未追跡のファイルにだけ使う。
    """
    rels = [str(pathlib.Path(p).relative_to(top).as_posix()) for p in paths]
    tracked = _git_lines(top, "ls-files", "-z", "--", *rels)
    changed = _git_lines(top, "diff", "--name-only", "-z", "HEAD", "--", *rels)
    if tracked is None or changed is None:
        raise LookupError
    clean = set(tracked) - set(changed)
    latest = None
    for base in paths:
        base = pathlib.Path(base)
        files = [base] if base.is_file() else ([p for p in base.rglob("*") if p.is_file()]
                                                if base.is_dir() else [])
        for p in files:
            if p.relative_to(top).as_posix() in clean:
                continue
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if latest is None or m > latest:
                latest = m
    if clean:
        out = _git_lines(top, "log", "-1", "--format=%ct", "HEAD", "--", *sorted(clean))
        if not out:
            raise LookupError
        committed = float(out[0].strip())
        if latest is None or committed > latest:
            latest = committed
    return latest


def _latest_time(paths, top):
    """git 管理下ならコミット日時を使い、そうでなければ(判定不能も含め)mtime に戻す。"""
    if top is not None:
        try:
            return _latest_time_git(paths, top)
        except (LookupError, ValueError):
            pass
    return _latest_mtime(paths)


def _git_toplevel(root):
    out = _git_lines(root, "rev-parse", "--show-toplevel")
    if not out:
        return None
    try:
        return pathlib.Path(out[0].strip()).resolve()
    except OSError:
        return None


TERM_TARGETS = (("docs", "adr.md"), ("docs", "adr"), ("docs", "interviews"))


def _term_files(root):
    """用語の見直しの対象のファイルを、パスの順に返す。"""
    files = []
    for parts in TERM_TARGETS:
        base = root.joinpath(*parts)
        if base.is_file():
            files.append(base)
        elif base.is_dir():
            files.extend(p for p in base.rglob("*") if p.is_file())
    return sorted(files)


def terms_digest(root):
    """対象のファイルのパスと中身から作るハッシュ(読めないファイルは飛ばす)。"""
    h = hashlib.sha256()
    for p in _term_files(root):
        try:
            data = p.read_bytes()
        except OSError:
            continue
        h.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()


def _terms_uncommitted(root, top):
    """前回の確認の覚えが無いときの判定。コミット後に変わった・未追跡の対象があるか。

    git で判定できなければ、対象のファイルがあるかで答える(記録があれば 1 回促す)。
    """
    files = _term_files(root)
    if not files:
        return False
    if top is None:
        return True
    rels = [p.relative_to(top).as_posix() for p in files]
    changed = _git_lines(top, "diff", "--name-only", "-z", "HEAD", "--", *rels)
    untracked = _git_lines(top, "ls-files", "--others", "--exclude-standard", "-z", "--", *rels)
    if changed is None or untracked is None:
        return True
    return bool(changed or untracked)


def should_nudge_terms(scan, state, now):
    """用語の見直しを促すべきか判定する(純関数)。

    - rally 未使用 → しない
    - 前回の確認のハッシュがあり、今と同じ → しない
    - 覚えが無い → コミット後に変わった対象があるときだけ(scan["terms_uncommitted"])
    - クールダウン中 → しない(記録は聞き取りの往復ごとに変わるため)
    """
    if not scan["rally_used"]:
        return False
    last = state.get("terms_digest")
    if last is not None:
        if last == scan["terms_digest"]:
            return False
    elif not scan["terms_uncommitted"]:
        return False
    last_at = state.get("last_terms_nudge_at")
    if last_at is not None and (now - last_at) < COOLDOWN_SECONDS:
        return False
    return True


def scan_project(cwd):
    """プロジェクトのファイル状態から rally 使用と ADR 鮮度を判定する(純関数)。

    返り値: dict
      rally_used: docs/interviews/ が存在するか(rally の spec-interview だけが作る)
      last_decision_mtime: docs/interviews/ と tests/e2e/ 配下の最終更新
      adr_mtime: docs/adr.md および docs/adr/ 配下の最終更新(無ければ None)
    """
    result = {"rally_used": False, "last_decision_mtime": None, "adr_mtime": None,
              "terms_digest": None, "terms_uncommitted": False}
    if not cwd:
        return result
    root = pathlib.Path(cwd)
    interviews = root / "docs" / "interviews"
    if not interviews.is_dir():
        return result
    result["rally_used"] = True
    root = root.resolve()
    top = _git_toplevel(root)
    result["last_decision_mtime"] = _latest_time(
        [root / "docs" / "interviews", root / "tests" / "e2e"], top)
    result["adr_mtime"] = _latest_time([root / "docs" / "adr.md", root / "docs" / "adr"], top)
    result["terms_digest"] = terms_digest(root)
    result["terms_uncommitted"] = _terms_uncommitted(root, top)
    return result


def should_nudge(scan, last_nudge_at, now):
    """ナッジすべきか判定する(純関数)。

    - rally 未使用(docs/interviews/ 無し) → しない(他プロジェクトに一切干渉しない)
    - 決定の痕跡(記録/E2E)が無い → しない(まだ決定が出ていない)
    - ADR が決定より新しい → しない(対応済み)
    - クールダウン中 → しない(リモートの session_id 可変対策)
    """
    if not scan["rally_used"]:
        return False
    if scan["last_decision_mtime"] is None:
        return False
    if scan["adr_mtime"] is not None and scan["adr_mtime"] >= scan["last_decision_mtime"]:
        return False
    if last_nudge_at is not None and (now - last_nudge_at) < COOLDOWN_SECONDS:
        return False
    return True


def _read_state(state_file):
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(state_file, state):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state), encoding="utf-8")


def main():
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0  # 入力が読めなければ何もしない

    cwd = payload.get("cwd")
    if not cwd:
        return 0
    state_file = _state_file_for(cwd)

    # 自分の block によって再開したターンでは絶対に再発火しない(公式ループガード)。
    # 促しに応えて直した記録を、次の回に「変わった」と数えないよう、ハッシュだけ覚え直す。
    if payload.get("stop_hook_active"):
        root = pathlib.Path(cwd)
        if (root / "docs" / "interviews").is_dir() and state_file.exists():
            state = _read_state(state_file)
            if "terms_digest" in state:
                try:
                    state["terms_digest"] = terms_digest(root.resolve())
                    _write_state(state_file, state)
                except OSError:
                    pass
        return 0

    scan = scan_project(cwd)
    state = _read_state(state_file) if state_file.exists() else {}

    now = time.time()
    adr = should_nudge(scan, state.get("last_nudge_at"), now)
    terms = should_nudge_terms(scan, state, now)
    if not (adr or terms):
        return 0

    if adr:
        state["last_nudge_at"] = now
    if terms:
        state["last_terms_nudge_at"] = now
        state["terms_digest"] = scan["terms_digest"]
    try:
        _write_state(state_file, state)
        _cleanup_state_dir()
    except OSError:
        # state が書けない場合はナッジしない(連発防止を最優先)
        return 0

    reason = nudge_reason(os.environ.get("CLAUDE_CODE_ENTRYPOINT"), adr=adr, terms=terms)
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
