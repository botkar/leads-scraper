import argparse
import requests
from bs4 import BeautifulSoup
import csv
import math
import random
from urllib.parse import urlparse, parse_qs
import re
import time

try:
    from ddgs import DDGS
    DDGS_AVAILABLE = True
except ImportError:
    try:
        from duckduckgo_search import DDGS
        DDGS_AVAILABLE = True
    except ImportError:
        DDGS_AVAILABLE = False
        print("Warning: ddgs or duckduckgo-search library not found. Install with: pip install ddgs")

# ------------------------------------------
# SCRAPE FROM DUCKDUCKGO
# ------------------------------------------
def scrape_duckduckgo(query, max_results=100, pages=1):
    results = []

    if DDGS_AVAILABLE:
        try:
            print(f"  -> Searching DDG for: {query}")
            with DDGS() as ddgs:
                search_results = ddgs.text(query, region='uk-en', safesearch='off', max_results=max_results * pages)
                for r in search_results:
                    if 'href' in r and r['href'] and '.co.uk' in r['href']:
                        results.append({"name": r.get('title', ''), "url": r['href']})
            print(f"  -> Found {len(results)} results from DDG.")
        except Exception as e:
            print(f"  -> Error using DDGS: {e}")
    else:
        # Fallback to HTML scraping (may be blocked)
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/109.0.0.0 Safari/537.36"}

        for page in range(pages):
            start = page * 10
            search_url = f"https://duckduckgo.com/html/?q={query.replace(' ', '+')}&kl=us-en&s={start}"

            try:
                print(f"  -> Searching page {page+1}: {search_url}")
                res = requests.get(search_url, headers=headers, timeout=20)
                res.raise_for_status()
                soup = BeautifulSoup(res.text, "html.parser")

                page_results = 0
                for result_elem in soup.find_all('div', class_=re.compile(r'\bresult\b')):
                    classes = result_elem.attrs.get('class', [])
                    if isinstance(classes, list) and 'result--ad' in classes:
                        continue
                    title_elem = result_elem.find('h2', class_='result__title')
                    link_elem = result_elem.find('a', class_='result__a')

                    if title_elem and link_elem and link_elem.has_attr('href'):
                        name = title_elem.get_text(strip=True)
                        href = str(link_elem['href'])

                        if href.startswith('//duckduckgo.com/l/?uddg='):
                            parsed_href = urlparse(href)
                            qs = parse_qs(parsed_href.query)
                            if 'uddg' in qs and qs['uddg'][0]:
                                actual_url = qs['uddg'][0]
                                if 'duckduckgo.com' not in actual_url:
                                    results.append({"name": name, "url": actual_url})
                                    page_results += 1

                    if len(results) >= max_results:
                        break

                print(f"  -> Found {page_results} results on page {page+1}.")

                if len(results) >= max_results:
                    break

            except requests.RequestException as e:
                print(f"  -> Error fetching DDG page {page+1}: {e}")
                break

    print(f"  -> Total found {len(results)} results from DDG.")
    return results[:max_results]


# ------------------------------------------
# SCRAPE WEBSITE FOR CONTACTS
# ------------------------------------------
def scrape_contact_info(url):
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(url, headers=headers, timeout=10)
        res.raise_for_status()
        
        # Use a more general email regex
        emails = re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", res.text)
        email = emails[0] if emails else "no email found"

        # Regex for UK phone numbers (mobile, landline)
        phones = re.findall(r'((?:\+44\s?\(0\)\s?|0)(?:[12378]\d{1,4}\s?\d{3,4}\s?\d{3,4}))', res.text)
        phone = phones[0] if phones else "no number found"
        
        return email, phone

    except requests.RequestException:
        return "scrape failed", "scrape failed"
    except Exception:
        return "error", "error"



# ------------------------------------------
# MAIN GENERATOR
# ------------------------------------------
def generate_leads(total, split_dict, query_dict, pages=1):
    final_leads = []

    for niche, pct in split_dict.items():
        num_leads = math.ceil(total * (pct / 100))
        print(f"[+] Scraping {niche} ({num_leads} leads)…")

        queries = query_dict.get(niche, [f"{niche} business uk"])

        # Expand queries per city
        expanded_queries = []
        for city in city_list:
            for q in queries:
                expanded_queries.append(f"{q} in {city}")
        queries = expanded_queries

        raw_results = []
        for query in queries:
            raw_results.extend(scrape_duckduckgo(query, max_results=200, pages=pages))

        # Remove duplicates based on URL
        seen_urls = set()
        unique_results = []
        for r in raw_results:
            if r['url'] not in seen_urls:
                unique_results.append(r)
                seen_urls.add(r['url'])

        selected = random.sample(unique_results, min(num_leads, len(unique_results)))

        def scrape_wrapper(item):
            url = item["url"]
            email, phone = scrape_contact_info(url)
            item["email"] = email
            item["phone"] = phone
            return item

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=args.threads) as executor:
            selected = list(executor.map(scrape_wrapper, selected))

        for r in selected:
            r["niche"] = niche

        final_leads.extend(selected)

    return final_leads


# ------------------------------------------
# SAVE CSV
# ------------------------------------------
def save_csv(leads, filename):
    import os
    full_path = os.path.join(args.outdir, filename)
    with open(full_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Niche", "Business Name", "URL", "Email", "Phone"])

        for lead in leads:
            writer.writerow([
                lead["niche"], 
                lead["name"], 
                lead["url"], 
                lead.get("email", "no email found"), 
                lead.get("phone", "no number found")
            ])

    print(f"\n[✓] Saved {len(leads)} leads → {full_path}")


# ------------------------------------------
# PARSE SPLITS
# ------------------------------------------
def parse_split_string(s):
    result = {}
    parts = s.split(",")

    for p in parts:
        niche, pct = p.split("=")
        result[niche.strip().lower()] = float(pct)

    return result


# ------------------------------------------
# DEFAULT QUERY TEMPLATES
# ------------------------------------------
DEFAULT_QUERIES = {
    "roofers": ['"roofing company" uk', '"roofers nearby" uk', '"local roofing" uk', '"roofing services" uk'],
    "wholesalers": ['"wholesale" uk', '"wholesalers nearby" uk', '"local wholesalers" uk', '"wholesale suppliers" uk'],
    "electricians": ['"electrician" uk', '"electricians nearby" uk', '"local electricians" uk', '"electrical services" uk'],
    "cleaners": ['"cleaning company" uk', '"cleaners nearby" uk', '"local cleaners" uk', '"cleaning services" uk'],
    "plumbers": ['"plumbing company" uk', '"plumbers nearby" uk', '"local plumbers" uk', '"plumbing services" uk'],
}


# ------------------------------------------
# ARGUMENTS
# ------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Lead Scraper with Custom Percentages")
    parser.add_argument("--total", type=int, required=True, help="Total number of leads to generate")
    parser.add_argument("--splits", type=str, required=True, help="Format: roofers=30,cleaners=20,plumbers=50")
    parser.add_argument("--cities", type=str, required=True, help="Comma‑separated list of cities. Example: london,manchester,birmingham")
    parser.add_argument("--outfile", type=str, default="leads.csv", help="Output CSV filename")
    parser.add_argument("--outdir", type=str, default=".", help="Output directory to save CSV into")
    parser.add_argument("--pages", type=int, default=3, help="Number of DDG pages to scrape per query (default: 3)")
    parser.add_argument("--threads", type=int, default=5, help="Number of threads for scraping")

    args = parser.parse_args()

    city_list = [c.strip().lower() for c in args.cities.split(",") if c.strip()]

    split_dict = parse_split_string(args.splits)
    leads = generate_leads(args.total, split_dict, DEFAULT_QUERIES, args.pages)
    random.shuffle(leads)
    save_csv(leads, args.outfile)