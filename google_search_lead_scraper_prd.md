# Google Search Lead Scraper - Product Requirements Document (PRD)
## Version 2.0 - Production Ready

---

## 1. Executive Summary

A Python-based lead generation tool that:
1. Reads search queries from Google Sheets
2. Scrapes Google Search results via Apify
3. Enriches leads by crawling business websites
4. Writes results back to Google Sheets with deduplication

**Critical Design Principle:** All Google Sheets operations must use batched writes with retry logic to handle API rate limits.

---

## 2. API Credentials & Configuration

### 2.1 Google Sheets
```python
# Service Account Authentication
SERVICE_ACCOUNT_FILE = "./service_account.json"
SHEET_ID = "your_google_sheet_id_here"

# Example: SHEET_ID = "1vmKvB_EQi2cdJ4ZSxDvokFE79bsXzgmmUH-IGC6C3Uc"
```

**Setup Steps:**
1. Create Google Cloud Project
2. Enable Google Sheets API
3. Create Service Account → Download JSON key
4. Share target Google Sheet with service account email

### 2.2 Apify (Search Scraping)
```python
APIFY_TOKEN = "your_apify_token_here"

# Actor for Google Search
APIFY_ACTOR = "apify/google-search-scraper"

# Actor for Instagram (if needed)
APIFY_INSTAGRAM_ACTOR = "dSCLg0C3YEZ83HzYX"
```

**Apify Dashboard:** https://console.apify.com/

### 2.3 AI Model (for Lead Qualification)
```python
from google import genai

# Gemini API Key
GEMINI_API_KEY = "your_gemini_api_key_here"

# Model Options:
# gemini-2.5-flash-lite - RECOMMENDED: Lowest latency, balanced quality/cost
# gemini-2.5-flash      - Higher quality, slightly slower
# gemini-2.5-pro        - Best quality, slowest

# Recommended for lead qualification (low latency, 1M context)
GEMINI_MODEL = "gemini-2.5-flash-lite"

# Model Specs:
# - Input: Text, Code, Images, Audio, Video
# - Output: Text
# - Max input tokens: 1,048,576 (1M)
# - Max output tokens: 65,535

# Client initialization
client = genai.Client(api_key=GEMINI_API_KEY)

# Example API call
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Is this a valid Australian business? Bio: We sell handmade jewelry in Sydney"
)
```

### 2.4 Environment Variables Template
```bash
# .env file
GOOGLE_SHEETS_CREDENTIALS_PATH=./service_account.json
SHEET_ID=1vmKvB_EQi2cdJ4ZSxDvokFE79bsXzgmmUH-IGC6C3Uc
APIFY_TOKEN=your_apify_token_here
GEMINI_API_KEY=your_gemini_api_key_here

# Optional tuning
MAX_CONCURRENT_REQUESTS=10
BATCH_SIZE=50
CACHE_DURATION_SECONDS=60
GEMINI_MODEL=gemini-2.5-flash-lite
```

---

## 3. System Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        GOOGLE SHEET                             │
│  ┌─────────────┐    ┌─────────────────────────────────────┐    │
│  │ Input_Queue │    │           Leads_Master              │    │
│  │ (Queries)   │    │ (Results with tracking columns)     │    │
│  └──────┬──────┘    └──────────────────▲──────────────────┘    │
└─────────┼──────────────────────────────┼────────────────────────┘
          │ READ (cached)                │ WRITE (batched)
          ▼                              │
┌─────────────────────────────────────────────────────────────────┐
│                      PYTHON ORCHESTRATOR                        │
│                                                                 │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────┐  │
│  │  STAGE 1 │───▶│  STAGE 2 │───▶│  STAGE 3 │───▶│  STAGE 4 │  │
│  │  Search  │    │  Filter  │    │  Enrich  │    │  Write   │  │
│  │  (Apify) │    │  Dedupe  │    │  (Async) │    │ (Batch)  │  │
│  └──────────┘    └──────────┘    └──────────┘    └──────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

## 3. Google Sheets Integration (CRITICAL)

### 3.1 Rate Limits to Respect
| Operation | Limit | Our Strategy |
|-----------|-------|--------------|
| Read requests | 300/min | Cache for 60 seconds |
| Write requests | 60/min | Batch 50 rows per call, 1.5s delay |
| Cells per request | 100,000 | Well within limits |

### 3.2 REQUIRED: Batched Writes

```python
# ❌ NEVER DO THIS - Will hit rate limits immediately
for lead in leads:
    sheet.append_row([lead.name, lead.url, lead.email])
    
# ✅ ALWAYS DO THIS - Batch writes
BATCH_SIZE = 50
all_rows = [[lead.name, lead.url, lead.email] for lead in leads]

for i in range(0, len(all_rows), BATCH_SIZE):
    batch = all_rows[i:i + BATCH_SIZE]
    
    for attempt in range(3):  # Retry logic
        try:
            sheet.append_rows(batch, value_input_option='RAW')
            break
        except Exception as e:
            if "429" in str(e) or "Quota" in str(e):
                wait_time = 30 * (attempt + 1)  # 30s, 60s, 90s
                time.sleep(wait_time)
            else:
                raise
    
    time.sleep(1.5)  # Delay between batches
```

### 3.3 REQUIRED: Dynamic Column Mapping

```python
def get_column_map(worksheet):
    """Read headers and build column index map - NEVER hardcode indices"""
    headers = worksheet.row_values(1)
    return {name: idx for idx, name in enumerate(headers)}

# Usage
col_map = get_column_map(sheet)
email_col = col_map.get('Email', 2)  # Fallback to 2 if not found
```

### 3.4 REQUIRED: Read Caching

```python
class SheetCache:
    def __init__(self, cache_duration=60):
        self._cache = {}
        self._timestamps = {}
        self.duration = cache_duration
    
    def get(self, sheet_name, fetch_func):
        now = time.time()
        if sheet_name in self._cache:
            if (now - self._timestamps[sheet_name]) < self.duration:
                return self._cache[sheet_name]
        
        data = fetch_func()
        self._cache[sheet_name] = data
        self._timestamps[sheet_name] = now
        return data

# Usage
cache = SheetCache(60)
leads = cache.get("Leads_Master", lambda: sheet.get_all_values())
```

---

## 4. Data Schema

### Tab 1: `Input_Queue`
| Column | Type | Description |
|--------|------|-------------|
| A: Search Query | String | "Plumbers in Dallas" |
| B: Country | String | "US" or "AU" |
| C: Status | Enum | Pending / Processing / Completed / Failed |
| D: Attempts | Integer | Number of run attempts |
| E: Last Run | DateTime | Last execution timestamp |
| F: Results Count | Integer | Number of leads found |
| G: Error | String | Error message if failed |

### Tab 2: `Leads_Master`
| Column | Type | Description |
|--------|------|-------------|
| A: Business Name | String | Extracted from page title |
| B: Domain | String | Canonical domain (dedup key) |
| C: Full URL | String | Original URL from search |
| D: Email | String | Primary contact email |
| E: Phone | String | Standardized phone |
| F: LinkedIn | URL | Company LinkedIn |
| G: Facebook | URL | Company Facebook |
| H: Instagram | URL | Company Instagram |
| I: Source Query | String | Original search query |
| J: Date Added | Date | YYYY-MM-DD |
| K: Enriched | Boolean | TRUE/FALSE |
| L: Enrich Status | Enum | Success / Failed / Timeout / 403 |
| M: Last Scraped | DateTime | For retry scheduling |

---

## 5. Stage 1: Search (Apify)

### 5.1 Apify Configuration
```python
APIFY_CONFIG = {
    "actor": "apify/google-search-scraper",
    "params": {
        "queries": [],  # Populated dynamically
        "countryCode": "US",  # Or "AU"
        "maxPagesPerQuery": 1,
        "resultsPerPage": 10,
        "mobileResults": False,
        "includeUnfilteredResults": False
    }
}
```

### 5.2 Blocklist Filter
```python
BLOCKLIST_DOMAINS = [
    'yelp.com', 'yellowpages.com', 'tripadvisor.com',
    'bbb.org', 'manta.com', 'angieslist.com', 'homeadvisor.com',
    'thumbtack.com', 'houzz.com', 'nextdoor.com',
    'facebook.com', 'linkedin.com', 'twitter.com', 'instagram.com',
    'wikipedia.org', 'reddit.com', 'quora.com'
]

BLOCKLIST_EXTENSIONS = ['.gov', '.edu', '.mil', '.org']

def is_valid_lead(url):
    domain = extract_domain(url).lower()
    if any(blocked in domain for blocked in BLOCKLIST_DOMAINS):
        return False
    if any(domain.endswith(ext) for ext in BLOCKLIST_EXTENSIONS):
        return False
    return True
```

---

## 6. Stage 2: Deduplication

```python
def get_existing_domains(sheet):
    """Fetch all existing domains from Leads_Master"""
    cache = SheetCache(60)
    all_data = cache.get("Leads_Master", lambda: sheet.get_all_values())
    
    col_map = {name: idx for idx, name in enumerate(all_data[0])}
    domain_col = col_map.get('Domain', 1)
    
    return {row[domain_col].lower() for row in all_data[1:] if len(row) > domain_col}

def dedupe_leads(new_leads, existing_domains):
    """Filter out leads that already exist"""
    unique = []
    for lead in new_leads:
        domain = extract_domain(lead['url']).lower()
        if domain not in existing_domains:
            unique.append(lead)
            existing_domains.add(domain)  # Prevent duplicates within batch
    return unique
```

---

## 7. Stage 3: Enrichment (Async Scraper)

### 7.1 Concurrency Control
```python
import asyncio
from asyncio import Semaphore

MAX_CONCURRENT = 10
REQUEST_DELAY = 0.5
TIMEOUT_SECONDS = 10

async def enrich_all(leads):
    sem = Semaphore(MAX_CONCURRENT)
    tasks = [enrich_with_retry(lead, sem) for lead in leads]
    return await asyncio.gather(*tasks, return_exceptions=True)

async def enrich_with_retry(lead, sem, max_attempts=3):
    async with sem:
        for attempt in range(max_attempts):
            try:
                result = await scrape_website(lead['url'])
                await asyncio.sleep(REQUEST_DELAY)
                return {**lead, **result, 'enrich_status': 'Success'}
            except asyncio.TimeoutError:
                if attempt == max_attempts - 1:
                    return {**lead, 'enrich_status': 'Timeout'}
            except Exception as e:
                if "403" in str(e):
                    return {**lead, 'enrich_status': '403'}
                if attempt == max_attempts - 1:
                    return {**lead, 'enrich_status': 'Failed', 'error': str(e)}
        await asyncio.sleep(2 ** attempt)  # Exponential backoff
```

### 7.2 Extraction Patterns
```python
import re

EMAIL_PATTERN = re.compile(
    r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',
    re.IGNORECASE
)

# Filter out common false positives
EMAIL_BLOCKLIST = ['sentry@', 'noreply@', 'wix@', 'wordpress@', 'example@']

PHONE_PATTERNS = {
    'US': re.compile(r'\(?([0-9]{3})\)?[-.\s]?([0-9]{3})[-.\s]?([0-9]{4})'),
    'AU': re.compile(r'(?:\+61|0)[2-478](?:[ -]?[0-9]){8}')
}

def extract_email(html):
    emails = EMAIL_PATTERN.findall(html)
    valid = [e for e in emails if not any(b in e.lower() for b in EMAIL_BLOCKLIST)]
    return valid[0] if valid else ""

def extract_phone(html, country='US'):
    pattern = PHONE_PATTERNS.get(country, PHONE_PATTERNS['US'])
    match = pattern.search(html)
    return format_phone(match.group(), country) if match else ""
```

### 7.3 Contact Page Discovery
```python
CONTACT_PAGE_PATTERNS = [
    r'/contact', r'/about', r'/about-us', r'/reach-us',
    r'/get-in-touch', r'/location', r'/our-team'
]

async def scrape_website(url):
    """Scrape homepage, then contact page if needed"""
    homepage_html = await fetch_page(url)
    
    email = extract_email(homepage_html)
    phone = extract_phone(homepage_html)
    
    # If no email found, try contact page
    if not email:
        contact_links = find_contact_links(homepage_html, url)
        for link in contact_links[:2]:  # Max 2 additional pages
            try:
                page_html = await fetch_page(link)
                email = email or extract_email(page_html)
                phone = phone or extract_phone(page_html)
                if email:
                    break
            except:
                continue
    
    return {
        'email': email,
        'phone': phone,
        'linkedin': extract_social(homepage_html, 'linkedin'),
        'facebook': extract_social(homepage_html, 'facebook'),
        'instagram': extract_social(homepage_html, 'instagram')
    }
```

---

## 8. Stage 4: Write Results

```python
def write_leads_batch(sheet, leads, col_map):
    """Write leads in batches with retry logic"""
    BATCH_SIZE = 50
    
    rows = []
    for lead in leads:
        row = [''] * (max(col_map.values()) + 1)
        row[col_map['Business Name']] = lead.get('name', '')
        row[col_map['Domain']] = lead.get('domain', '')
        row[col_map['Full URL']] = lead.get('url', '')
        row[col_map['Email']] = lead.get('email', '')
        row[col_map['Phone']] = lead.get('phone', '')
        row[col_map['LinkedIn']] = lead.get('linkedin', '')
        row[col_map['Facebook']] = lead.get('facebook', '')
        row[col_map['Instagram']] = lead.get('instagram', '')
        row[col_map['Source Query']] = lead.get('source_query', '')
        row[col_map['Date Added']] = datetime.now().strftime('%Y-%m-%d')
        row[col_map['Enriched']] = 'TRUE'
        row[col_map['Enrich Status']] = lead.get('enrich_status', 'Success')
        rows.append(row)
    
    # Batch write with retry
    for i in range(0, len(rows), BATCH_SIZE):
        batch = rows[i:i + BATCH_SIZE]
        batch_num = (i // BATCH_SIZE) + 1
        total_batches = (len(rows) + BATCH_SIZE - 1) // BATCH_SIZE
        
        for attempt in range(3):
            try:
                sheet.append_rows(batch, value_input_option='RAW')
                print(f"✓ Wrote batch {batch_num}/{total_batches} ({len(batch)} leads)")
                break
            except Exception as e:
                if "429" in str(e) or "Quota" in str(e):
                    wait = 30 * (attempt + 1)
                    print(f"⏳ Rate limited, waiting {wait}s...")
                    time.sleep(wait)
                else:
                    print(f"❌ Error writing batch: {e}")
                    break
        
        time.sleep(1.5)  # Delay between batches
```

---

## 9. Error Handling Matrix

| Error Type | Detection | Action |
|------------|-----------|--------|
| 429 Rate Limit | `"429" in str(e)` | Wait 30/60/90s, retry 3x |
| 403 Forbidden | HTTP 403 | Mark as "403", skip enrichment |
| Timeout | asyncio.TimeoutError | Mark as "Timeout", skip |
| No Results | Empty Apify response | Mark query as "No Results" |
| Connection Error | aiohttp.ClientError | Retry with backoff |
| Invalid HTML | BeautifulSoup error | Mark as "Parse Error" |

---

## 10. Logging & Monitoring

```python
import logging
from datetime import datetime

def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)s | %(message)s',
        handlers=[
            logging.FileHandler(f'scraper_{datetime.now():%Y%m%d}.log'),
            logging.StreamHandler()
        ]
    )

# Log format examples:
# 2024-01-20 14:30:15 | INFO | Starting query: Plumbers in Dallas
# 2024-01-20 14:30:20 | INFO | Apify returned 10 results
# 2024-01-20 14:30:21 | INFO | After dedupe: 7 new leads
# 2024-01-20 14:30:45 | INFO | Enriched 7/7 leads (5 success, 2 timeout)
# 2024-01-20 14:30:47 | INFO | ✓ Wrote batch 1/1 (7 leads)
```

---

## 11. Implementation Checklist

### Phase 1: Foundation (Day 1-2)
- [ ] Set up Google Cloud project and service account
- [ ] Create Sheet with correct schema
- [ ] Implement `SheetCache` class
- [ ] Implement `get_column_map()` function
- [ ] Implement batched `write_leads_batch()` with retry

### Phase 2: Search (Day 3)
- [ ] Set up Apify account and token
- [ ] Implement Apify search function
- [ ] Implement blocklist filtering
- [ ] Implement deduplication

### Phase 3: Enrichment (Day 4-5)
- [ ] Implement async scraper with semaphore
- [ ] Implement email/phone extraction
- [ ] Implement contact page discovery
- [ ] Implement retry logic

### Phase 4: Integration (Day 6-7)
- [ ] Connect all stages
- [ ] Add query status updates
- [ ] Add comprehensive logging
- [ ] Test with 50 real queries
- [ ] Optimize concurrency settings

---

## 12. Environment Variables

```bash
# .env file
GOOGLE_SHEETS_CREDENTIALS_PATH=./service_account.json
SHEET_ID=your_google_sheet_id
APIFY_TOKEN=your_apify_token

# Optional
MAX_CONCURRENT_REQUESTS=10
BATCH_SIZE=50
CACHE_DURATION_SECONDS=60
```

---

## 13. Dependencies

```txt
# requirements.txt
apify-client>=1.6.0
gspread>=5.12.0
google-auth>=2.25.0
aiohttp>=3.9.0
beautifulsoup4>=4.12.0
lxml>=5.0.0
validators>=0.22.0
python-dotenv>=1.0.0
```
