import json
import os
import re
import time
import random
import requests
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
FB_COOKIES_RAW = os.environ.get("FB_COOKIES", "")
BOT_NAME = "Yuki 2 (VAA)"
HISTORY_FILE = "seen_gh_posts.json"
ALERT_FLAG = "cookie_alert_sent"

PAGE_URLS = [
    "https://www.facebook.com/drd.vau",
    "https://www.facebook.com/doanhoi.khoangoaingu.vaa",
    "https://www.facebook.com/doanhoikhoakythuathangkhong",
    "https://www.facebook.com/doanhoikhoakhaithachangkhong",
    "https://www.facebook.com/vaa.doanhoikhoaquantrikinhdoanh",
    "https://www.facebook.com/profile.php?id=61576624683756",
    "https://www.facebook.com/doanhoi.kinhtehangkhong.vaa",
    "https://www.facebook.com/DoanTNHoiSV.VAU",
    "https://www.facebook.com/ftas.vaa.vn",
    "https://www.facebook.com/khoangoainguVAA",
    "https://www.facebook.com/clblyluantrevaa",
    "https://www.facebook.com/profile.php?id=100092618240008",
    "https://www.facebook.com/3e.vaaec",
    "https://www.facebook.com/VolleyballClub.VAA",
    "https://www.facebook.com/doanhoikhoacnttvaa",
    "https://www.facebook.com/doanhoiftas",
    "https://www.facebook.com/profile.php?id=61555378444748",
    "https://www.facebook.com/doankhoadientuvaa",
    "https://www.facebook.com/sv5t.hoisinhvien.vaa",
    "https://www.facebook.com/aviationbasketball",
    "https://www.facebook.com/vepc.vaa",
    "https://www.facebook.com/VAA.SocialWork",
    "https://www.facebook.com/TinhNguyenVAA",
    "https://www.facebook.com/FromUAVClub",
    "https://www.facebook.com/aviationmanagementclub",
    "https://www.facebook.com/vaaphotography",
    "https://www.facebook.com/KySuTreVAA",
    "https://www.facebook.com/profile.php?id=100063550779612",
    "https://www.facebook.com/vaa.ys2016"
]

KEYWORDS = [
    "đăng ký", "sự kiện", "tuyển", "link", "form", "mở đơn", 
    "workshop", "minigame", "ctv", "cuộc thi", "hội thảo",
    "chương trình", "tọa đàm", "talkshow", "tình nguyện", 
    "điểm rèn luyện", "đrl", "tham gia"
]
VN_TZ = timezone(timedelta(hours=7))

def parse_netscape_cookies(raw_text):
    cookies = []
    if not raw_text:
        return cookies
    for line in raw_text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.strip().split("\t")
        if len(parts) >= 7:
            cookies.append({
                "domain": parts[0],
                "path": parts[2],
                "secure": parts[3].upper() == "TRUE",
                "expires": int(parts[4]) if parts[4].isdigit() else -1,
                "name": parts[5],
                "value": parts[6]
            })
    return cookies

def load_seen():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_seen(seen_set):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(list(seen_set), f, ensure_ascii=False, indent=2)

def send_telegram(msg):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(url, json={"chat_id": CHAT_ID, "text": msg, "disable_web_page_preview": False}, timeout=15)

def clean_post_url(raw_href):
    if not raw_href:
        return ""
    if raw_href.startswith("/"):
        raw_href = "https://www.facebook.com" + raw_href
    if "permalink.php" in raw_href or "story.php" in raw_href:
        match = re.search(r'(story_fbid=[^&]+&id=[^&]+)', raw_href)
        if match:
            base = raw_href.split("?")[0]
            return f"{base}?{match.group(1)}"
    return raw_href.split("?")[0].rstrip("/")

def extract_post_link(article):
    links = article.locator('a[href*="/posts/"], a[href*="permalink.php"], a[href*="/videos/"], a[href*="/photos/"], a[href*="story.php"]').all()
    for a in links:
        href = a.get_attribute("href")
        if href and ("/posts/" in href or "permalink.php" in href or "/videos/" in href or "story.php" in href):
            return clean_post_url(href)
    return ""

def is_recent_post(article_text):
    header_lines = [l.strip().lower() for l in article_text.splitlines()[:6] if l.strip()]
    header_blob = " | ".join(header_lines)
    if "đã ghim" in header_blob or "pinned" in header_blob:
        return False, ""
    for line in header_lines:
        if any(k in line for k in ["vừa xong", "just now"]):
            return True, "Vừa xong"
        if re.search(r'^\d+\s*(phút|giờ|p|h|mins?|hrs?)\b', line):
            return True, line
    return False, ""

def extract_real_title(article, page_title):
    msg_loc = article.locator('[data-ad-preview="message"]').first
    content = msg_loc.inner_text().strip() if msg_loc.count() > 0 else article.inner_text().strip()
    noise_words = {
        page_title.lower(), "theo dõi", "follow", "thích", "like", 
        "bình luận", "comment", "chia sẻ", "share", "xem thêm", "see more",
        "đã ghim", "pinned post", "tất cả cảm xúc:"
    }
    for line in content.splitlines():
        clean = line.strip()
        if not clean or len(clean) < 8:
            continue
        low = clean.lower()
        if low in noise_words or page_title.lower() in low:
            continue
        if re.search(r'^\d+\s*(phút|giờ|ngày|tháng|p|h|d)\b', low):
            continue
        return clean[:160] + ("..." if len(clean) > 160 else "")
    return "Bài viết mới (Xem chi tiết tại link)"

def run_scan():
    seen = load_seen()
    fb_cookies = parse_netscape_cookies(FB_COOKIES_RAW)
    now_vn = datetime.now(VN_TZ).strftime("%d/%m/%Y %H:%M:%S")
    login_blocked_count = 0

    # Trộn ngẫu nhiên danh sách page để tránh quy luật quét máy móc
    shuffled_urls = list(PAGE_URLS)
    random.shuffle(shuffled_urls)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 900},
            locale="vi-VN"
        )
        if fb_cookies:
            context.add_cookies(fb_cookies)
        page = context.new_page()

        for url in shuffled_urls:
            # Dừng ngay lập tức nếu phát hiện tài khoản bị yêu cầu đăng nhập 3 lần
            if login_blocked_count >= 3:
                print("[!] Dừng quét khẩn cấp để bảo vệ tài khoản Facebook!", flush=True)
                break

            try:
                page.goto(url, timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(random.randint(3000, 5000))
                page.mouse.wheel(0, random.randint(900, 1400))
                page.wait_for_timeout(random.randint(1500, 2500))

                current_url = page.url.lower()
                page_title = page.title().replace(" | Facebook", "").split("|")[0].strip()

                if "login" in current_url or "checkpoint" in current_url or "đăng nhập" in page_title.lower():
                    login_blocked_count += 1
                    print(f"[!] Bị chặn đăng nhập tại {url} ({login_blocked_count}/3)", flush=True)
                    continue

                articles = page.locator('[role="article"]').all()[:4]

                for art in articles:
                    full_text = art.inner_text().strip()
                    if not full_text or len(full_text) < 25:
                        continue

                    is_recent, post_age = is_recent_post(full_text)
                    if not is_recent:
                        continue

                    post_link = extract_post_link(art)
                    real_title = extract_real_title(art, page_title)
                    today_str = datetime.now(VN_TZ).strftime("%Y-%m-%d")
                    unique_id = post_link if post_link else f"{url}_{today_str}_{real_title[:50]}"

                    if unique_id in seen:
                        continue
                    seen.add(unique_id)

                    if any(kw in full_text.lower() for kw in KEYWORDS):
                        final_link = post_link if post_link else url
                        msg = (
                            f"📢 [THÔNG BÁO MỚI]\n"
                            f"📰 Tiêu đề: {real_title}\n"
                            f"📌 Tên nhóm đăng: {page_title}\n"
                            f"🕒 Đăng cách đây: {post_age} (Quét lúc {now_vn})\n"
                            f"━━━━━━━━━━━━━━━━━━━━\n"
                            f"🔗 Link bài viết: {final_link}\n"
                            f"━━━━━━━━━━━━━━━━━━━━\n"
                            f"🤖 {BOT_NAME}"
                        )
                        send_telegram(msg)
                        print(f"[+] Đã báo tin mới từ {page_title}: {real_title}", flush=True)

                # Nghỉ ngẫu nhiên 3-6 giây trước khi sang page tiếp theo
                time.sleep(random.randint(3, 6))

            except Exception as e:
                print(f"[!] Lỗi quét {url}: {e}", flush=True)

        browser.close()

    # Chỉ gửi cảnh báo 1 lần duy nhất cho đến khi bạn cập nhật cookie mới
    if login_blocked_count >= 3:
        if ALERT_FLAG not in seen:
            seen.add(ALERT_FLAG)
            send_telegram(f"⚠️ [{BOT_NAME}] Tài khoản Facebook bot tạm bị yêu cầu xác minh. Bot đã tự dừng quét để bảo vệ acc. Bạn hãy mở khóa acc, lấy lại FB_COOKIES mới và bật lại Workflow nhé!")
    else:
        seen.discard(ALERT_FLAG)

    save_seen(seen)

if __name__ == "__main__":
    run_scan()
