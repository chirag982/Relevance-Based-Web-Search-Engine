from bs4 import BeautifulSoup
import requests
from urllib.parse import urljoin, urlparse
import time
from heapq import heappush, heappop
import math
from collections import Counter
import threading
from queue import Queue

NUM_THREADS = 5
crawl_queue = Queue()

lock = threading.Lock()

# ================= CONFIG =================
MAX_PAGES = 80
MAX_LINKS_PER_PAGE = 40
CRAWL_DELAY = 1
SCORE_THRESHOLD = 3

# ================= INDEXING =================
inverted_index = {}   # keyword -> set(urls)
page_text_store = {}  # url -> cleaned text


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
TRUSTED_DOMAINS = (
    "wikipedia.org",
    "github.com",
    "medium.com",
    "arxiv.org"
)


# ================= GLOBAL DATA =================
keywords = []
visited_urls = set()
score_list = {}

# ================= TF-IDF DATA =================
document_frequency = {}   # word -> number of documents containing it
total_documents = 0

# ================= PAGE RANK DATA =================
link_graph = {}   # url -> set(outgoing links)
page_rank = {}

doc_term_freq = {}  # url -> {word: count}


def worker():
    while True:
        try:
            url = crawl_queue.get(timeout=3)  # stop if queue empty for 3s
        except:
            break

        with lock:
            if url in visited_urls or len(visited_urls) >= MAX_PAGES:
                crawl_queue.task_done()
                continue
            visited_urls.add(url)

        print(f"🌐 Crawling: {url}")
        html = fetch_page(url)
        if html is None:
            crawl_queue.task_done()
            continue

        page_score = score_page(html)
        clean_text = extract_clean_text(html)

        # index page
        with lock:
            index_page(url, clean_text)
            links = extract_links(html, url)
            link_graph[url] = links

        # add new links based on score & trusted domains
        for link in links:
            domain = urlparse(link).netloc
            if page_score >= SCORE_THRESHOLD or any(d in domain for d in TRUSTED_DOMAINS):
                with lock:
                    if link not in visited_urls:
                        crawl_queue.put(link)

        crawl_queue.task_done()


def threaded_crawl(seed_urls):
    for url in seed_urls:
        crawl_queue.put(url)

    threads = []
    for _ in range(NUM_THREADS):
        t = threading.Thread(target=worker)
        t.start()
        threads.append(t)

    crawl_queue.join()  # wait for all tasks

    for t in threads:
        t.join()

# ================= SEED GENERATION (YOUR LOGIC) =================
def generate_seed_urls(user_input):
    seeds = set()
    words = [w.lower() for w in user_input.split()]

    # single words
    for w in words:
        keywords.append(w)
        seeds.add(f"https://en.wikipedia.org/wiki/{w.capitalize()}")
        seeds.add(f"https://github.com/topics/{w}")
        seeds.add(f"https://medium.com/tag/{w}")

    # full phrase with _ for Wikipedia
    full_phrase = "_".join(words)
    keywords.append(full_phrase)
    seeds.add(f"https://en.wikipedia.org/wiki/{full_phrase.capitalize()}")
    seeds.add(f"https://github.com/topics/{full_phrase}")
    seeds.add(f"https://medium.com/tag/{full_phrase}")

    return list(seeds)



# ================= FETCH PAGE =================
def fetch_page(url):
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        if response.status_code != 200:
            print(f"❌ {response.status_code} → {url}")
            return None

        if "text/html" not in response.headers.get("Content-Type", ""):
            return None
        return response.text
    except requests.RequestException:
        return None

def phrase_match_boost(query, url):
    text = " ".join(page_text_store.get(url, []))
    query = query.lower()

    if query in text:
        return 2.5   # exact phrase
    return 1.0

def is_valid_wiki_article(url):
    if "/wiki/" not in url:
        return True
    title = url.split("/wiki/")[-1]
    return ":" not in title


# ================= SCORING (TITLE > HEADING > TEXT) =================
def score_page(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    title = soup.title.get_text(strip=True).lower() if soup.title else ""
    headings = " ".join(
        h.get_text(strip=True).lower()
        for h in soup.find_all(["h1", "h2", "h3"])
    )
    paragraphs = " ".join(
        p.get_text(strip=True).lower()
        for p in soup.find_all("p")
    )

    score = 0
    query = " ".join(keywords[:2])   # ONLY original phrase

    if query in title:
        score += 40
    if query in headings:
        score += 25

    for kw in keywords:
        score += title.count(kw) * 10
        score += headings.count(kw) * 3
        score += paragraphs.count(kw)

    return score


def extract_clean_text(html):
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    text = " ".join(
        t.get_text(strip=True).lower()
        for t in soup.find_all(["title", "h1", "h2", "h3", "p"])
    )
    return text

def index_page(url, text):
    global total_documents
    if url in page_text_store:
        return

    total_documents += 1
    words = text.split()
    word_freq = Counter(words)

    page_text_store[url] = words
    doc_term_freq[url] = word_freq

    # 1-gram
    for word in word_freq:
        inverted_index.setdefault(word, set()).add(url)
        document_frequency[word] = document_frequency.get(word, 0) + 1

    # 2-gram and 3-gram phrases
    for n in [2, 3]:
        for i in range(len(words)-n+1):
            phrase = " ".join(words[i:i+n])
            inverted_index.setdefault(phrase, set()).add(url)
            document_frequency[phrase] = document_frequency.get(phrase, 0) + 1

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
        _, url = heappop(crawl_queue)

        if url in visited_urls:
            continue

        print(f"🌐 Crawling: {url}")
        visited_urls.add(url)

        html = fetch_page(url)
        if html is None:
            continue

        page_score = score_page(html)
        clean_text = extract_clean_text(html)

        # index all pages
        index_page(url, clean_text)

        # extract links ONCE
        links = extract_links(html, url)
        link_graph[url] = links

        domain = urlparse(url).netloc
        if page_score >= SCORE_THRESHOLD or any(d in domain for d in TRUSTED_DOMAINS):
            score_list[url] = page_score
            for link in links:
                if link not in visited_urls:
                    heappush(crawl_queue, (-max(page_score, 1), link))

        time.sleep(CRAWL_DELAY)

def compute_page_rank(iterations=20, damping=0.85):
    N = len(link_graph)
    if N == 0:
        return

    # initialize
    for url in link_graph:
        page_rank[url] = 1 / N

    for _ in range(iterations):
        new_rank = {}
        for url in link_graph:
            rank_sum = 0
            for other_url, links in link_graph.items():
                if links:
                    if url in links:
                        rank_sum += page_rank[other_url] / len(links)
                else:
                    rank_sum += page_rank[other_url] / N

            new_rank[url] = (1 - damping) / N + damping * rank_sum

        page_rank.update(new_rank)


def search(query):
    query_words = [w for w in query.lower().split() if w]

    if not query_words:
        return []

    # ---------- AND MATCHING ----------
    matched_urls = None
    for word in query_words:
        urls = inverted_index.get(word)
        if not urls:
            matched_urls = set()
            break

        if matched_urls is None:
            matched_urls = urls.copy()
        else:
            matched_urls &= urls

    if not matched_urls:
        return []

    ranked = []

    for url in matched_urls:
        # ---------- HARD FILTERS ----------
        if "wikipedia.org" in url and not is_valid_wiki_article(url):
            continue

        words = page_text_store.get(url)
        if not words:
            continue

        # ---------- SCORING ----------
        tfidf = tf_idf_score(query_words, url)
        pr = page_rank.get(url, 0.0)

        title_boost = 1.5 if "wikipedia.org" in url else 1.0
        phrase_boost = phrase_match_boost(query, url)

        final_score = phrase_boost * title_boost * (
            (0.6 * tfidf) + (0.4 * pr)
        )

        if final_score > 0:
            ranked.append((final_score, url))

    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked[:10]


def tf_idf_score(query_words, url):
    score = 0
    freq = doc_term_freq.get(url, {})
    length = len(page_text_store.get(url, [])) or 1

    for word in query_words:
        tf = freq.get(word, 0) / length
        df = document_frequency.get(word, 1)
        idf = math.log((total_documents + 1) / (df + 1))
        score += tf * idf

    # normalize for document length bias
    return score * math.log(length + 1)



# ================= MAIN =================
if __name__ == "__main__":
    user_input = input("Enter what you want to search: ").strip().lower()
    keywords.clear()
    keywords.extend(user_input.split())
    seed_urls = generate_seed_urls(user_input)

    # Threaded crawl
    threaded_crawl(seed_urls)

    compute_page_rank()

    print("\n🔎 SEARCH RESULTS:\n")
    results = search(user_input)
    for score, url in results:
        print(f"{score:>3} → {url}")
