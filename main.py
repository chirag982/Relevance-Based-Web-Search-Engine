from bs4 import BeautifulSoup
import requests
from urllib.parse import urljoin, urlparse
import time
from collections import deque

# ================= CONFIG =================
MAX_PAGES = 80
MAX_LINKS_PER_PAGE = 40
CRAWL_DELAY = 1
SCORE_THRESHOLD = 10

BAD_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif",
    ".zip", ".rar", ".mp4", ".mp3", ".avi",
    ".svg", ".css", ".js"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0 Safari/537.36"
    )
}

# ================= GLOBAL DATA =================
keywords = []
visited_urls = set()
score_list = {}
crawl_queue = deque()

# ================= SEED GENERATION (YOUR LOGIC) =================
def generate_seed_urls(user_input):
    seeds = set()
    new_word = ""

    for word in user_input.split():
        w = word.lower()
        keywords.append(w)

        seeds.add(f"https://en.wikipedia.org/wiki/{w.capitalize()}")
        seeds.add(f"https://github.com/topics/{w}")
        seeds.add(f"https://medium.com/tag/{w}")

        if not new_word:
            new_word = w
        else:
            new_word = new_word + "_" + w
            keywords.append(new_word)

            seeds.add(f"https://en.wikipedia.org/wiki/{new_word.capitalize()}")
            seeds.add(f"https://github.com/topics/{new_word}")
            seeds.add(f"https://medium.com/tag/{new_word}")

    return list(seeds)

# ================= FETCH PAGE =================
def fetch_page(url):
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        if response.status_code != 200:
            return None
        if "text/html" not in response.headers.get("Content-Type", ""):
            return None
        return response.text
    except requests.RequestException:
        return None

# ================= SCORING (TITLE > HEADING > TEXT) =================
def score_page(html):
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    title = soup.title.get_text(strip=True).lower() if soup.title else ""

    headings = []
    for h in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        headings.append(h.get_text(strip=True).lower())

    paragraphs = " ".join(
        p.get_text(strip=True).lower()
        for p in soup.find_all("p")
    )

    score = 0
    for kw in keywords:
        if kw in title:
            score += 5
        for h in headings:
            if kw in h:
                score += 3
        score += paragraphs.count(kw)

    return score

# ================= LINK EXTRACTION =================
def extract_links(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    links = set()

    for tag in soup.find_all("a", href=True):
        href = urljoin(base_url, tag["href"])
        parsed = urlparse(href)

        if not parsed.scheme.startswith("http"):
            continue

        if href.lower().endswith(BAD_EXTENSIONS):
            continue

        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        links.add(clean_url)

        if len(links) >= MAX_LINKS_PER_PAGE:
            break

    return links

# ================= CRAWLER =================
def crawl():
    while crawl_queue and len(visited_urls) < MAX_PAGES:
        url = crawl_queue.popleft()

        if url in visited_urls:
            continue

        print(f"🌐 Crawling: {url}")
        visited_urls.add(url)

        html = fetch_page(url)
        if html is None:
            continue

        page_score = score_page(html)

        if page_score >= SCORE_THRESHOLD:
            score_list[url] = page_score

            links = extract_links(html, url)
            for link in links:
                if link not in visited_urls:
                    crawl_queue.append(link)

        time.sleep(CRAWL_DELAY)

# ================= MAIN =================
if __name__ == "__main__":
    user_input = input("Enter what you want to search: ").strip().lower()

    seed_urls = generate_seed_urls(user_input)

    for seed in seed_urls:
        crawl_queue.append(seed)

    crawl()

    print("\n🔍 TOP RELEVANT RESULTS:\n")
    results = sorted(score_list.items(), key=lambda x: x[1], reverse=True)[:20]
    for url, score in results:
        print(f"{score:>3} → {url}")
