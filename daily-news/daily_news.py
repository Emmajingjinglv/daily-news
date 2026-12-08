"""每日新闻摘要推送:抓取 RSS -> Claude 分类总结成中文 -> 邮件发送。"""
import os
import smtplib
import ssl
import time
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import anthropic
import feedparser

# ========== 配置区 ==========
COUNTRY = "新加坡"

# RSS 源:地址偶尔会变,若某个源抓不到,到对应网站的 RSS 页面更新即可
FEEDS = {
    "CNA 新加坡": "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=10416",
    "CNA 商业": "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6936",
    "海峡时报 新加坡": "https://www.straitstimes.com/news/singapore/rss.xml",
    "海峡时报 商业": "https://www.straitstimes.com/news/business/rss.xml",
}

TOPICS = "社会、经济、商业、教育"
HOURS = 24          # 只取最近多少小时的新闻
MAX_ITEMS = 60      # 送给 AI 的最大条数
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
# ============================


def fetch_items():
    cutoff = datetime.now(timezone.utc) - timedelta(hours=HOURS)
    items = []
    for name, url in FEEDS.items():
        try:
            feed = feedparser.parse(url)
            if not feed.entries:
                print(f"[警告] {name} 没有取到内容,请检查 RSS 地址")
                continue
            for e in feed.entries:
                t = e.get("published_parsed") or e.get("updated_parsed")
                if t:
                    published = datetime.fromtimestamp(time.mktime(t), timezone.utc)
                    if published < cutoff:
                        continue
                items.append({
                    "source": name,
                    "title": e.get("title", "").strip(),
                    "summary": (e.get("summary", "") or "")[:300],
                    "link": e.get("link", ""),
                })
        except Exception as ex:
            print(f"[警告] 抓取 {name} 失败: {ex}")
    # 按标题去重
    seen, unique = set(), []
    for it in items:
        if it["title"] and it["title"] not in seen:
            seen.add(it["title"])
            unique.append(it)
    return unique[:MAX_ITEMS]


def summarize(items):
    today = datetime.now().strftime("%Y年%m月%d日")
    news_text = "\n".join(
        f"- [{i['source']}] {i['title']} | {i['summary']} | {i['link']}" for i in items
    )
    prompt = f"""下面是今天{COUNTRY}主流媒体的新闻条目。请你写一份中文每日简报。

要求:
1. 按「{TOPICS}」分类,没有相关新闻的分类可省略。
2. 每个分类挑最重要的 3-5 条,每条用 1-2 句话概括,并附上原文链接(用 <a> 标签)。
3. 开头先用 2-3 句话写「今日要点」。
4. 只依据下面提供的内容,不要编造信息。
5. 输出纯 HTML 片段(用 h2、ul、li、p、a 标签),不要 markdown,不要 <html>/<body> 标签。

日期:{today}

新闻条目:
{news_text}"""
    client = anthropic.Anthropic()  # 自动读取环境变量 ANTHROPIC_API_KEY
    resp = client.messages.create(
        model=MODEL,
        max_tokens=3000,
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.content[0].text


def plain_digest(items):
    """免费模式:不调用 AI,直接按来源列出标题和链接。"""
    html = "<h2>今日头条(英文原标题)</h2>"
    by_source = {}
    for i in items:
        by_source.setdefault(i["source"], []).append(i)
    for source, lst in by_source.items():
        html += f"<h3>{source}</h3><ul>"
        for i in lst[:10]:
            html += f'<li><a href="{i["link"]}">{i["title"]}</a></li>'
        html += "</ul>"
    return html


def send_email(subject, html_body):
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_PASSWORD"]
    to_addr = os.environ.get("MAIL_TO", user)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to_addr
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx) as s:
            s.login(user, password)
            s.sendmail(user, [to_addr], msg.as_string())
    else:  # 587 等端口使用 STARTTLS(如 Outlook)
        with smtplib.SMTP(host, port) as s:
            s.starttls(context=ctx)
            s.login(user, password)
            s.sendmail(user, [to_addr], msg.as_string())


def main():
    items = fetch_items()
    if not items:
        print("没有抓到新闻,今天不发送。")
        return
    print(f"共抓到 {len(items)} 条新闻")
    if os.environ.get("ANTHROPIC_API_KEY"):
        print("正在用 AI 生成中文摘要...")
        body = summarize(items)
        body = body.replace("```html", "").replace("```", "").strip()
    else:
        print("未设置 ANTHROPIC_API_KEY,使用免费模式(只列标题和链接)")
        body = plain_digest(items)
    subject = f"{COUNTRY}每日简报 · {datetime.now().strftime('%Y-%m-%d')}"
    send_email(subject, body)
    print("邮件已发送。")


if __name__ == "__main__":
    main()
