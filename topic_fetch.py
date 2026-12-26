"""iDeCoプラスと日本版DBSのニュースページ(topics.html)を作る。"""
import datetime
import email.utils
import html
import re
import sys
import time
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET

import requests

JST = datetime.timezone(datetime.timedelta(hours=9))


def google_news(query):
    q = urllib.parse.quote(query)
    return f"https://news.google.com/rss/search?q={q}&hl=ja&gl=JP&ceid=JP:ja"


# ---- 話題の設定 --------------------------------------------------------------

IDECO_PLUS = re.compile(
    r"(iDeCo|イデコ)\s*(\+|＋|プラス)(?!\s*(新?NISA|ＮＩＳＡ|企業型))|中小事業主掛金",
    re.IGNORECASE,
)
IDECO_REFORM = re.compile(
    r"(iDeCo|イデコ|個人型確定拠出年金).*(改正|上限|引き上げ|引上げ|制度変更|拡充)"
    r"|(改正|上限|引き上げ|引上げ|制度変更|拡充).*(iDeCo|イデコ|個人型確定拠出年金)",
    re.IGNORECASE,
)

_DBS_CONTEXT = r"(性犯罪|こども|子ども|子供|児童|保育|学校|教員|教職員|塾|こども家庭庁)"
DBS = re.compile(
    r"日本版\s*DBS|こども性暴力防止|子ども性暴力防止|こまもろう|性犯罪歴確認"
    rf"|DBS.*{_DBS_CONTEXT}|{_DBS_CONTEXT}.*DBS"
)

# 上から順に当てはめる
DBS_GROUPS = [
    ("不具合・延期・懸念", re.compile(
        r"脆弱|不具合|欠陥|停止|延期|見送|漏えい|漏洩|流出|不正アクセス|作り直|改修"
        r"|混乱|批判|懸念|課題|不安|問題|遅れ|間に合わ")),
    ("システム・手続きの更新", re.compile(
        r"システム|こまもろう|稼働|再開|代替|施行|開始|始ま|スタート|申請|認定|確認"
        r"|ガイドライン|指針|公表|説明会")),
    ("その他", re.compile(r"")),
]


# ---- 取得 --------------------------------------------------------------------

def get_with_retry(url):
    for wait in RETRY_WAITS + [None]:
        r = requests.get(url, timeout=20)
        if r.status_code != 429 or wait is None:
            r.raise_for_status()
            return r
        print(f"429(アクセスが多い)のため{wait}秒待って再試行します")
        time.sleep(wait)


def fetch(queries, days):
    """戻り値は(記事の一覧, 一部の検索が失敗したか)。全部失敗したら一覧は None。"""
    items = []
    errors = 0
    for query in queries:
        time.sleep(INTERVAL)
        try:
            items += parse(get_with_retry(google_news(f"{query} when:{days}d")).content)
        except Exception as ex:
            print(f"取得失敗 {query}: {ex}", file=sys.stderr)
            errors += 1
    if errors == len(queries):
        return None, True
    return items, errors > 0


def parse(content):
    items = []
    for item in ET.fromstring(content).findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link.startswith(("https://", "http://")):
            continue
        published = None
        try:
            published = email.utils.parsedate_to_datetime(
                item.findtext("pubDate")).astimezone(JST)
        except (TypeError, ValueError):
            pass
        items.append({"title": title, "link": link, "published": published})
    return items


def headline_key(title):
    """同じ記事かどうかを見分けるためのキー(媒体名や記号の違いは無視する)。"""
    key = unicodedata.normalize("NFKC", title.rsplit(" - ", 1)[0])
    key = re.sub(r"\s*\([^()]*\)\s*$", "", key.split(" | ")[0])
    return re.sub(r"[\W_]+", "", key)


def select(items, pattern):
    """題名が条件に合うものだけを、重複を除いて新しい順に返す。"""
    seen = set()
    result = []
    oldest = datetime.datetime.min.replace(tzinfo=JST)
    for n in sorted(items, key=lambda n: n["published"] or oldest, reverse=True):
        # 末尾の「 - 媒体名」を除いた部分で判定する
        headline = n["title"].rsplit(" - ", 1)[0]
        key = headline_key(n["title"])
        if key in seen or not pattern.search(headline):
            continue
        seen.add(key)
        result.append(n)
    return result


# ---- ページの組み立て ----------------------------------------------------------

# 見た目は毎朝のニュースページの新デザインに合わせる
STYLE = """
:root { --bg:#f7f6f3; --paper:#fff; --ink:#23262b; --sub:#6b6f76; --line:#e3e0d9; --accent:#2c3e55; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); line-height:1.7; -webkit-text-size-adjust:100%;
  font-family:"Hiragino Kaku Gothic ProN","Noto Sans JP","Yu Gothic","Meiryo",sans-serif; }
.wrap { max-width:760px; margin:0 auto; padding:32px 20px 48px; }
h1,h2 { font-family:"Hiragino Mincho ProN","Noto Serif JP","Yu Mincho",serif; font-weight:600; }
header { border-bottom:2px solid var(--accent); padding-bottom:12px; }
h1 { margin:0; font-size:24px; letter-spacing:.04em; }
h2 { margin:40px 0 8px; font-size:17px; letter-spacing:.06em; color:var(--accent); }
h3 { margin:24px 0 8px; font-size:14px; }
.updated,.meta,.note { font-size:12px; color:var(--sub); }
.updated { margin:4px 0 0; }
.list { list-style:none; margin:0; padding:0 16px; background:var(--paper); border:1px solid var(--line); }
.list li { padding:14px 0; border-bottom:1px solid var(--line); }
.list li:last-child { border-bottom:0; }
a { color:var(--ink); text-decoration:none; }
a:hover { text-decoration:underline; text-underline-offset:3px; }
.title { font-size:15px; font-weight:600; }
.meta { margin:4px 0 0; }
details summary { cursor:pointer; margin:10px 0; font-size:13px; color:var(--sub); }
"""

VISIBLE = 8  # これより多い分は折りたたむ
FAILED = "今回は取得に失敗しました。GitHub の Actions の記録を確認してください。"
PARTIAL = "一部の検索に失敗したため、抜けている記事があるかもしれません。"


def is_new(item, now):
    p = item["published"]
    return p is not None and now - p <= datetime.timedelta(hours=24)


def dbs_digest(items, now):
    """題名をもとにした件数のまとめ(本文は読んでいない)。"""
    groups = {name: [] for name, _ in DBS_GROUPS}
    for n in items:
        headline = n["title"].rsplit(" - ", 1)[0]
        name = next(name for name, p in DBS_GROUPS if p.search(headline))
        groups[name].append(n)

    lines = [
        f"直近7日で{len(items)}件(うち24時間以内が{sum(is_new(n, now) for n in items)}件)",
        "内訳: " + "、".join(f"{k} {len(v)}件" for k, v in groups.items()),
    ]
    words = ["脆弱性", "延期", "停止", "漏えい", "代替", "施行", "認定", "申請"]
    counts = [(w, sum(w in n["title"] for n in items)) for w in words]
    counts = sorted((c for c in counts if c[1]), key=lambda c: -c[1])[:4]
    if counts:
        lines.append("題名によく出る言葉: " + "、".join(f"{w}({c}件)" for w, c in counts))
    return lines, groups


def note(text):
    return f'<p class="note">{html.escape(text)}</p>'


def ul(rows):
    return '<ul class="list">' + "".join(f"<li>{r}</li>" for r in rows) + "</ul>"


def news_list(items, now):
    rows = []
    for n in items:
        date = f"{n['published']:%m月%d日 %H:%M}" if n["published"] else "日付不明"
        new = "新着 ・ " if is_new(n, now) else ""
        rows.append(
            f'<a class="title" href="{html.escape(n["link"])}" target="_blank" rel="noopener">'
            f'{html.escape(n["title"])}</a><p class="meta">{new}{date}</p>')
    out = ul(rows[:VISIBLE])
    if len(rows) > VISIBLE:
        out += (f"<details><summary>残り{len(rows) - VISIBLE}件を表示</summary>"
                f"{ul(rows[VISIBLE:])}</details>")
    return out


def build(results, now):
    """results: {"ideco": (記事 or None, 一部失敗), "dbs": 同じ}。HTML全体を返す。"""
    items, partial = results["dbs"]
    dbs = None if items is None else select(items, DBS)
    ideco_items, ideco_partial = results["ideco"]

    out = [
        "<!DOCTYPE html>",
        '<html lang="ja"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>iDeCoプラス・日本版DBS ニュース</title>",
        f"<style>{STYLE}</style></head><body><div class=\"wrap\">",
        "<header><h1>iDeCoプラス・日本版DBS</h1>",
        f'<p class="updated">{now:%Y年%m月%d日 %H:%M} 更新 ・ '
        '<a href="index.html">毎朝のITニュースへ</a></p></header>',
    ]

    # 日本版DBSの要約をいちばん上に置く
    groups = {}
    out.append("<h2>日本版DBSの要約</h2>")
    if dbs is None:
        out.append(note(FAILED))
    elif not dbs:
        out.append(note("直近7日のニュースはありませんでした。"))
    else:
        lines, groups = dbs_digest(dbs, now)
        out.append(ul(html.escape(x) for x in lines))
        out.append(note("題名から自動で集計しています。本文は読んでいません。"))
    if dbs is not None and partial:
        out.append(note(PARTIAL))

    out.append("<h2>iDeCoプラス(中小事業主掛金納付制度)</h2>")
    if ideco_items is None:
        out.append(note(FAILED))
    else:
        direct = select(ideco_items, IDECO_PLUS)
        if direct:
            out.append(news_list(direct, now))
        else:
            out.append(note("直近30日に、iDeCoプラスを題名にしたニュースはありませんでした。"))
        links = {n["link"] for n in direct}
        related = [n for n in select(ideco_items, IDECO_REFORM) if n["link"] not in links][:5]
        if related:
            out.append("<h3>参考: iDeCo全体の制度改正</h3>")
            out.append(news_list(related, now))
        if ideco_partial:
            out.append(note(PARTIAL))

    if dbs:
        out.append("<h2>日本版DBS(こども性暴力防止法)のニュース</h2>")
        for name, group in groups.items():
            if group:
                out.append(f"<h3>{html.escape(name)}({len(group)}件)</h3>")
                out.append(news_list(group, now))
    out.append("</div></body></html>")
    return "\n".join(out) + "\n"


# ---- 実行 --------------------------------------------------------------------

INTERVAL = 5            # 検索と検索の間の秒数
RETRY_WAITS = [30, 90]  # 429 が返ったときに待つ秒数

# 検索回数を抑えつつ、1回の件数の上限に当たりにくいように分ける
QUERIES = {
    "ideco": (['"iDeCoプラス" OR "イデコプラス" OR "iDeCo+" OR "中小事業主掛金納付制度"',
               "iDeCo 改正"], 30),
    "dbs": (['"日本版DBS"', '"こども性暴力防止法"', "こまもろう"], 7),
}


def main():
    now = datetime.datetime.now(JST)
    results = {}
    for key, (queries, days) in QUERIES.items():
        results[key] = fetch(queries, days)
        items = results[key][0]
        print(f"{key}: " + ("取得失敗" if items is None else f"{len(items)}件取得"))

    # 全部失敗したときは、前回のページを上書きしない
    if all(items is None for items, _ in results.values()):
        sys.exit(1)

    with open("topics.html", "w", encoding="utf-8") as f:
        f.write(build(results, now))
    print("保存: topics.html")

    # 一部だけ失敗したときも、実行結果で気づけるようにする
    if any(partial for _, partial in results.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
