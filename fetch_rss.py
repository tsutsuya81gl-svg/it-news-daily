import calendar
import html
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from urllib.parse import quote

import feedparser
from googletrans import Translator

translator = Translator()
JST = timezone(timedelta(hours=9))

# 重要トピック: ここに言葉を足すと拾う対象が増える
TOPIC_KEYWORDS = ["マイナポータル", "マイナアプリ"]
TOPIC_DAYS = 3       # 何日前までの記事を拾うか
TOPIC_VISIBLE = 8    # これより多い分は折りたたむ
RETRY_WAIT = 20      # 回数制限（429）で断られたときに待つ秒数
DIGITAL_AGENCY = {"name": "デジタル庁", "url": "https://www.digital.go.jp/rss/news.xml"}

# 画面に出す情報源の名前
SOURCE_LABELS = {
    "Google Official Blog": "Google公式ブログ",
    "Microsoft Blog": "Microsoft公式ブログ",
    "Yahooニュース IT": "Yahoo!ニュース IT",
}


def similar(a, b):
    return SequenceMatcher(None, a, b).ratio()


def has_japanese(text):
    return re.search(r"[ぁ-んァ-ヶ一-龥]", text) is not None


def plain_text(raw):
    # HTMLタグを取り除く（途中で切れたタグも含む）
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.S | re.I)
    text = re.sub(r"<[^>]*(>|$)", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def shorten(text, length=120):
    return text if len(text) <= length else text[:length] + "…"


def lead_text(entry):
    """記事の冒頭の段落を返す（公式ブログの概要は画像の説明だけのことがあるため）"""
    content = entry["content"][0]["value"] if entry.get("content") else ""
    summary = entry.get("summary") or entry.get("description") or ""
    for raw in (content, summary):
        for paragraph in re.findall(r"<p\b[^>]*>(.*?)</p>", raw, flags=re.S | re.I):
            text = plain_text(paragraph)
            if len(text) >= 40:
                return text
    return plain_text(summary or content)


def parse_descriptions(xml_bytes):
    """RSSの各記事の <description> を {URL: 本文} で返す"""
    result = {}
    for item in ET.fromstring(xml_bytes).iter("item"):
        link = (item.findtext("link") or "").strip()
        description = item.findtext("description")
        if link and description:
            result[link] = description
    return result


def read_descriptions(url):
    # Google公式ブログは画像の説明（media:description）が概要として読まれるため、
    # 本来の <description> を直接読む
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "it-news-daily"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return parse_descriptions(response.read())
    except Exception as e:
        print(f"概要の取得失敗 {url}: {e}")
        return {}


def entry_time(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), JST)


failed = []


def read_feed(name, url):
    try:
        feed = feedparser.parse(url)
        if feed.get("status") == 429:
            time.sleep(RETRY_WAIT)
            feed = feedparser.parse(url)
    except Exception as e:
        print(f"取得失敗 {name}: {e}")
        failed.append(name)
        return []
    if not feed.entries and (feed.get("bozo") or feed.get("status", 200) >= 400):
        print(f"取得失敗 {name}: {feed.get('status')} {feed.get('bozo_exception')}")
        failed.append(name)
    return feed.entries


def make_item(entry, src, from_search=False, descriptions=None):
    title = plain_text(entry.get("title", ""))
    source = src["name"]
    if src.get("translate", False):
        description = (descriptions or {}).get(entry.get("link", ""))
        summary = plain_text(description) if description else lead_text(entry)
    else:
        summary = entry.get("summary") or entry.get("description") or ""
        if not summary and entry.get("content"):
            summary = entry["content"][0]["value"]
        summary = plain_text(summary)

    if from_search:
        # Googleニュースの見出しは「見出し - 媒体名」。概要は見出しの繰り返しなので出さない
        publisher = (entry.get("source") or {}).get("title", "")
        if publisher:
            source = publisher
            title = title.removesuffix(f" - {publisher}")
        summary = ""

    return {
        "title": title,
        "link": entry.get("link", ""),
        "summary": summary,
        "time": entry_time(entry),
        "source": source,
        "priority": src.get("priority", 0),
        "kind": src.get("type", ""),
        "translate": src.get("translate", False),
    }


def mentions_topic(item):
    return any(word in item["title"] + item["summary"] for word in TOPIC_KEYWORDS)


def is_recent(item):
    return item["time"] is None or datetime.now(JST) - item["time"] <= timedelta(days=TOPIC_DAYS)


def localize(item):
    """英語の記事は見出しと概要を日本語にする"""
    title = item["title"]
    english = not has_japanese(title)
    if not (english or item["translate"]):
        return item
    summary = item["summary"][:400]
    try:
        if english:
            title = translator.translate(title, dest="ja").text
        if summary and not has_japanese(summary):
            summary = translator.translate(summary, dest="ja").text
    except Exception as e:
        print(f"翻訳失敗 {item['link']}: {e}")
    return dict(item, title=title, summary=summary, english=english,
                translation_failed=english and not has_japanese(title))


def render_item(item, with_summary=True):
    link = item["link"] if item["link"].startswith(("http://", "https://")) else "#"
    url = html.escape(link)
    meta = [html.escape(SOURCE_LABELS.get(item["source"], item["source"]))]
    if item["time"]:
        t = item["time"]
        meta.append(f"{t.month}月{t.day}日 {t:%H:%M}")
    meta = " ・ ".join(meta)

    if item.get("english"):
        # 見出しは日本語に翻訳したページへ、原文も残す
        ja_url = html.escape("https://translate.google.com/translate?sl=auto&tl=ja&u=" + quote(link, safe=""))
        tag = "英語記事（翻訳できませんでした）" if item["translation_failed"] else "英語記事を翻訳"
        meta = f'<span class="tag">{tag}</span>{meta} ・ <a href="{url}" target="_blank" rel="noopener">原文（英語）</a>'
        url = ja_url

    out = f'<li><a class="title" href="{url}" target="_blank" rel="noopener">{html.escape(item["title"])}</a>'
    summary = item["summary"]
    # 見出しの繰り返しだけの概要は出さない
    if with_summary and summary and summary.rstrip("。") != item["title"].rstrip("。"):
        out += f'<p class="summary">{html.escape(shorten(summary))}</p>'
    return out + f'<p class="meta">{meta}</p></li>\n'


def render_list(items, with_summary=True, css="list"):
    body = "".join(render_item(localize(i), with_summary) for i in items)
    return f'<ul class="{css}">\n{body}</ul>\n'


# RSS一覧読み込み
with open("rss_list.json", "r", encoding="utf-8") as f:
    rss_sources = json.load(f)["sources"]

items = []
topic_candidates = []

# 重要トピック専用の取得（デジタル庁とGoogleニュース検索）
for entry in read_feed(DIGITAL_AGENCY["name"], DIGITAL_AGENCY["url"]):
    item = make_item(entry, DIGITAL_AGENCY)
    if mentions_topic(item):
        topic_candidates.append(item)

# RSS取得
for src in rss_sources:
    descriptions = read_descriptions(src["url"]) if src.get("translate") else {}
    for entry in read_feed(src["name"], src["url"]):
        item = make_item(entry, src, descriptions=descriptions)
        items.append(item)
        if mentions_topic(item):
            topic_candidates.append(item)

# 回数制限を避けるため、言葉はまとめて1回で検索する
name = "Googleニュース"
words = " OR ".join(f'"{word}"' for word in TOPIC_KEYWORDS)
query = quote(f"{words} when:{TOPIC_DAYS}d")
url = f"https://news.google.com/rss/search?q={query}&hl=ja&gl=JP&ceid=JP:ja"
for entry in read_feed(name, url):
    topic_candidates.append(make_item(entry, {"name": name}, from_search=True))

# 重要トピックは言い回しが似ていても残し、同じ見出し・同じURLだけをまとめる
topics = []
topic_titles = set()
topic_links = set()
for item in topic_candidates:
    if not is_recent(item) or item["title"] in topic_titles or item["link"] in topic_links:
        continue
    topics.append(item)
    topic_titles.add(item["title"])
    topic_links.add(item["link"])
oldest = datetime.min.replace(tzinfo=JST)
topics.sort(key=lambda x: x["time"] or oldest, reverse=True)

# 重複排除（重要トピックに載せた記事は下の一覧から外す）
filtered = []
for item in items:
    if item["title"] in topic_titles or item["link"] in topic_links:
        continue
    is_duplicate = False
    for f in filtered:
        if similar(item["title"], f["title"]) > 0.7:
            if item["priority"] > f["priority"]:
                filtered.remove(f)
                filtered.append(item)
            is_duplicate = True
            break
    if not is_duplicate:
        filtered.append(item)

# ソート
now = datetime.now(JST)
filtered.sort(key=lambda x: (x["priority"], x["time"] or now), reverse=True)

# カテゴリ分割
news_items = [i for i in filtered if i["kind"] == "news"]
official_items = [i for i in filtered if i["kind"] == "official"]

# TOP10
top_news = news_items[:10]
top_official = official_items[:10]

# その他20件
top_keys = {(i["title"], i["link"]) for i in top_news + top_official}
other_items = [i for i in filtered if (i["title"], i["link"]) not in top_keys][:20]

# HTML生成（見た目は style.css）
with open("style.css", "r", encoding="utf-8") as f:
    style = f.read()

updated = f"{now.year}年{now.month}月{now.day}日 {now:%H:%M} 更新"
page = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<title>ITニュース</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
{style}</style>
</head>
<body>
<div class="wrap">
<header>
<h1>ITニュース</h1>
<p class="updated">{updated} ・ <a href="topics.html">iDeCoプラス・日本版DBSのニュース</a></p>
</header>
<section class="topic">
<h2>重要トピック｜マイナポータル・マイナアプリ</h2>
"""

if topics:
    page += render_list(topics[:TOPIC_VISIBLE])
    rest = topics[TOPIC_VISIBLE:]
    if rest:
        page += f"<details><summary>ほか{len(rest)}件を表示</summary>\n{render_list(rest, with_summary=False, css='list compact')}</details>\n"
else:
    page += '<p class="note">直近の新しいニュースは見つかりませんでした。</p>\n'
page += "</section>\n"

page += "<section>\n<h2>主なニュース</h2>\n" + render_list(top_news) + "</section>\n"
page += "<section>\n<h2>公式ブログ</h2>\n" + render_list(top_official) + "</section>\n"
page += "<section>\n<h2>そのほか</h2>\n" + render_list(other_items, with_summary=False, css="list compact") + "</section>\n"

if failed:
    page += f'<p class="note">今回取得できなかった情報源: {html.escape("、".join(failed))}</p>\n'

page += "</div>\n</body>\n</html>\n"

with open("index.html", "w", encoding="utf-8") as f:
    f.write(page)
