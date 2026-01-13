"""
Website Verification Script - Stage 3
Uses BuiltWith API for tech stack detection
Uses Wayback Machine for domain age
"""
import requests
import time
import json
import gspread
from urllib.parse import urlparse

# BuiltWith Free API endpoint
BUILTWITH_API_URL = "https://api.builtwith.com/free1/api.json"

def extract_domain(url):
    """Extract clean domain from URL"""
    if not url:
        return None
    if not url.startswith('http'):
        url = 'https://' + url
    try:
        parsed = urlparse(url)
        domain = parsed.netloc or parsed.path
        # Remove www. prefix
        if domain.startswith('www.'):
            domain = domain[4:]
        return domain.split('/')[0]
    except:
        return None

def get_builtwith_data(domain, api_key, log_callback=print):
    """Get technology stack from BuiltWith"""
    if not domain:
        return {}
    
    try:
        url = f"{BUILTWITH_API_URL}?KEY={api_key}&LOOKUP={domain}"
        response = requests.get(url, timeout=15)
        
        if response.status_code != 200:
            log_callback(f"BuiltWith API error: {response.status_code}")
            return {}
        
        data = response.json()
        
        # Parse technology groups
        result = {
            'cms': '',
            'ecommerce': '',
            'analytics': '',
            'marketing': '',
            'hosting': '',
            'frameworks': '',
            'all_tech': []
        }
        
        groups = data.get('groups', [])
        for group in groups:
            group_name = group.get('name', '').lower()
            categories = group.get('categories', [])
            
            for cat in categories:
                cat_name = cat.get('name', '').lower()
                tech_count = cat.get('live', 0)
                
                # Map to our categories
                if 'cms' in cat_name or 'content' in cat_name:
                    if tech_count > 0:
                        result['cms'] = cat.get('name', '')
                elif 'ecommerce' in cat_name or 'shop' in cat_name or 'cart' in cat_name:
                    if tech_count > 0:
                        result['ecommerce'] = cat.get('name', '')
                elif 'analytics' in cat_name or 'tracking' in cat_name:
                    if tech_count > 0:
                        result['analytics'] = cat.get('name', '')
                elif 'marketing' in cat_name or 'email' in cat_name:
                    if tech_count > 0:
                        result['marketing'] = cat.get('name', '')
                elif 'hosting' in cat_name or 'cdn' in cat_name:
                    if tech_count > 0:
                        result['hosting'] = cat.get('name', '')
                        
                if tech_count > 0:
                    result['all_tech'].append(cat.get('name', ''))
        
        return result
        
    except Exception as e:
        log_callback(f"BuiltWith error for {domain}: {e}")
        return {}

def get_wayback_first_date(domain, log_callback=print):
    """Get first indexed date from Wayback Machine"""
    if not domain:
        return ""
    
    try:
        url = f"https://archive.org/wayback/available?url={domain}&timestamp=19900101"
        response = requests.get(url, timeout=10)
        
        if response.status_code != 200:
            return ""
        
        data = response.json()
        snapshots = data.get('archived_snapshots', {})
        closest = snapshots.get('closest', {})
        timestamp = closest.get('timestamp', '')
        
        if timestamp and len(timestamp) >= 8:
            # Format: YYYYMMDD... -> YYYY-MM-DD
            return f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"
        return ""
        
    except Exception as e:
        log_callback(f"Wayback error for {domain}: {e}")
        return ""

def check_ssl(domain, log_callback=print):
    """Check if site has valid SSL"""
    if not domain:
        return "Unknown"
    
    try:
        response = requests.head(f"https://{domain}", timeout=5, allow_redirects=True)
        return "Yes" if response.status_code < 400 else "No"
    except:
        return "No"

def verify_websites_batch(
    sheet_id, 
    source_tab_name, 
    builtwith_api_key,
    limit=100, 
    log_callback=print, 
    service_account_file="service_account.json",
    should_stop=None
):
    """Main verification function for Stage 3"""
    log_callback(f"--- Running Verification for {source_tab_name} (Limit: {limit}) ---")
    
    # Connect to Google Sheets
    try:
        gc = gspread.service_account(filename=service_account_file)
        sh = gc.open_by_key(sheet_id)
        ws = sh.worksheet(source_tab_name)
    except Exception as e:
        log_callback(f"ERROR connecting to Google Sheets: {e}")
        return
    
    # Read all data
    rows = ws.get_all_values()
    if not rows or len(rows) < 2:
        log_callback("No data to verify")
        return
    
    headers = [h.lower().strip() for h in rows[0]]
    data = rows[1:]
    
    # Find URL column
    url_col = -1
    for i, h in enumerate(headers):
        if 'url' in h or 'website' in h:
            url_col = i
            break
    
    if url_col == -1:
        log_callback("ERROR: Could not find URL column")
        return
    
    log_callback(f"Found URL at column {url_col + 1}")
    
    # Check if verification columns exist, if not add them
    new_headers = ['CMS', 'Ecommerce', 'Analytics', 'First Indexed', 'SSL']
    existing_header_count = len(headers)
    
    # Add headers if needed
    headers_to_add = []
    for h in new_headers:
        if h.lower() not in headers:
            headers_to_add.append(h)
    
    if headers_to_add:
        log_callback(f"Adding new columns: {headers_to_add}")
        start_col = len(rows[0]) + 1
        for i, h in enumerate(headers_to_add):
            col_letter = chr(ord('A') + start_col - 1 + i)
            ws.update_acell(f'{col_letter}1', h)
        time.sleep(1)
        # Refresh headers
        rows = ws.get_all_values()
        headers = [h.lower().strip() for h in rows[0]]
    
    # Find output columns
    cms_col = headers.index('cms') if 'cms' in headers else -1
    ecom_col = headers.index('ecommerce') if 'ecommerce' in headers else -1
    analytics_col = headers.index('analytics') if 'analytics' in headers else -1
    indexed_col = headers.index('first indexed') if 'first indexed' in headers else -1
    ssl_col = headers.index('ssl') if 'ssl' in headers else -1
    
    # Process rows
    processed_count = 0
    processing_limit = limit if limit else 100
    
    for i, row in enumerate(data):
        if should_stop and should_stop():
            log_callback("🛑 STOPPED by user request")
            break
            
        if processed_count >= processing_limit:
            log_callback(f"Reached limit of {processing_limit}. Stopping.")
            break
        
        # Skip if already verified (has CMS data)
        if cms_col != -1 and len(row) > cms_col and row[cms_col].strip():
            continue
        
        url = row[url_col] if len(row) > url_col else ""
        domain = extract_domain(url)
        
        if not domain:
            continue
        
        log_callback(f"Verifying: {domain}")
        
        # Get BuiltWith data
        tech = get_builtwith_data(domain, builtwith_api_key, log_callback)
        
        # Get Wayback date
        first_indexed = get_wayback_first_date(domain, log_callback)
        
        # Check SSL
        ssl_status = check_ssl(domain, log_callback)
        
        # Update row
        row_num = i + 2  # 1-indexed, skip header
        updates = []
        
        if cms_col != -1:
            col_letter = chr(ord('A') + cms_col)
            updates.append((f'{col_letter}{row_num}', tech.get('cms', '')))
        if ecom_col != -1:
            col_letter = chr(ord('A') + ecom_col)
            updates.append((f'{col_letter}{row_num}', tech.get('ecommerce', '')))
        if analytics_col != -1:
            col_letter = chr(ord('A') + analytics_col)
            updates.append((f'{col_letter}{row_num}', tech.get('analytics', '')))
        if indexed_col != -1:
            col_letter = chr(ord('A') + indexed_col)
            updates.append((f'{col_letter}{row_num}', first_indexed))
        if ssl_col != -1:
            col_letter = chr(ord('A') + ssl_col)
            updates.append((f'{col_letter}{row_num}', ssl_status))
        
        # Batch update
        for cell, value in updates:
            ws.update_acell(cell, value)
        
        log_callback(f"✓ {domain}: CMS={tech.get('cms', 'N/A')}, Ecom={tech.get('ecommerce', 'N/A')}, Indexed={first_indexed or 'N/A'}")
        
        processed_count += 1
        time.sleep(1.5)  # Rate limit (BuiltWith: 1 req/sec + buffer)
    
    log_callback(f"--- Verification Complete. Processed {processed_count} websites. ---")
