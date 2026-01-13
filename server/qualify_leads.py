import gspread
from google import genai
import time
import json
import os

import requests
import re
from apify_client import ApifyClient

# Configuration
# These are now passed as parameters from main.py
APIFY_TOKEN = os.environ.get("APIFY_TOKEN")

# Common handles to filter out
COMMON_HANDLES = {
    'instagram', 'facebook', 'twitter', 'tiktok', 'youtube', 
    'spotify', 'snapchat', 'linkedin', 'pinterest', 'threads',
    'whatsapp', 'telegram', 'github', 'discord', 'twitch',
    'paypal', 'venmo', 'cashapp', 'stripe', 'shopify'
}

# Link aggregator domains to detect and scrape
LINK_AGGREGATORS = [
    # Linktree family
    'linktr.ee', 'linktree.com',
    # Bio link tools
    'bio.link', 'bio.site', 'lnk.bio',
    'beacons.ai', 'linkin.bio', 'tap.bio',
    # Other popular ones
    'msha.ke',      # Milkshake
    'sked.link',    # Sked Social
    'linkpop.com',  # Shopify LinkPop
    'solo.to',      # Solo.to
    'campsite.bio', # Campsite
    'hoo.be',       # Hoo.be
    'carrd.co',     # Carrd
    'about.me',     # About.me
    'allmylinks.com',
    'flowpage.com',
    'snipfeed.co',
]

# URL shorteners to follow
URL_SHORTENERS = ['bit.ly', 't.co', 'tinyurl.com', 'ow.ly', 'goo.gl', 'is.gd', 'buff.ly']


def extract_handles(bio, max_handles=3):
    """Extract @handles from bio text, filtering common ones and email addresses"""
    if not bio:
        return []
    # Match @handle but NOT email addresses (no dot before @)
    # Also exclude handles that look like domains (.com, .au, etc)
    handles = re.findall(r'(?<![.\w])@([A-Za-z0-9_]+)', bio)
    # Filter: common handles, short ones, and domain-like endings
    domain_endings = {'com', 'org', 'net', 'au', 'co', 'io', 'me', 'app'}
    filtered = [
        h for h in handles 
        if h.lower() not in COMMON_HANDLES 
        and len(h) > 2 
        and h.lower() not in domain_endings
        and not any(h.lower().endswith(f'.{ext}') for ext in domain_endings)
    ]
    return filtered[:max_handles]



def enrich_single_profile(username, log_callback=print):
    """Enrich a single profile via Apify"""
    try:
        client = ApifyClient(APIFY_TOKEN)
        run = client.actor("dSCLg0C3YEZ83HzYX").call(
            run_input={"usernames": [username]}
        )
        items = client.dataset(run["defaultDatasetId"]).list_items().items
        if items:
            log_callback(f"  📥 Enriched @{username}")
            return items[0]
        return None
    except Exception as e:
        log_callback(f"  ⚠️ Failed to enrich @{username}: {e}")
        return None


def detect_aunz_links(links):
    """Check if any links suggest Australian or NZ business (excluding marketplaces)"""
    aunz_patterns = [
        # Australian patterns
        '.com.au', '.au/', '.au?', 'australia',
        'sydney', 'melbourne', 'brisbane', 'perth', 'adelaide',
        'gold-coast', 'canberra', 'hobart', 'darwin',
        # New Zealand patterns
        '.co.nz', '.nz/', '.nz?', 'newzealand', 'new-zealand',
        'auckland', 'wellington', 'christchurch', 'hamilton', 'dunedin',
        'queenstown', 'tauranga', 'rotorua'
    ]
    # Skip marketplaces - we want the brand's own domain
    marketplace_domains = [
        'amazon.com', 'amazon.co', 'amazon.au', 'ebay.com', 'etsy.com',
        'gumroad.com', 'patreon.com', 'ko-fi.com', 'glnk.io', 'bit.ly'
    ]
    for link in links:
        link_lower = link.lower()
        # Skip if it's a marketplace
        if any(m in link_lower for m in marketplace_domains):
            continue
        for pattern in aunz_patterns:
            if pattern in link_lower:
                # Determine if AU or NZ
                is_nz = any(p in link_lower for p in ['.nz', 'newzealand', 'new-zealand', 'auckland', 'wellington', 'christchurch', 'hamilton', 'dunedin', 'queenstown', 'tauranga', 'rotorua'])
                country = 'NZ' if is_nz else 'AU'
                return True, link, country
    return False, None, None

# Keep old function name for backward compatibility
def detect_australian_links(links):
    """Wrapper for backward compatibility"""
    found, link, country = detect_aunz_links(links)
    return found, link


def scrape_linktree(url, log_callback=print):

    """Scrape a Linktree or similar link aggregator page and extract all links"""
    if not url:
        return None, []
    
    # Check if it's a link aggregator
    is_aggregator = any(domain in url.lower() for domain in LINK_AGGREGATORS)
    if not is_aggregator:
        return url, []  # Return original URL, no extra links
    
    log_callback(f"  🔗 Detected link aggregator: {url}")
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
        }
        response = requests.get(url, headers=headers, timeout=10)
        
        if response.status_code != 200:
            log_callback(f"  ⚠️ Could not fetch {url} (status: {response.status_code})")
            return url, []
        
        html = response.text
        
        # Extract all URLs from the page
        # Linktree uses various patterns, so we look for common patterns
        url_pattern = r'https?://[^\s<>"\'{}|\\^`\[\]]+(?:\.[a-zA-Z]{2,})[^\s<>"\'{}|\\^`\[\]]*'
        found_urls = re.findall(url_pattern, html)
        
        # Filter out internal/social/tracking/metadata URLs
        exclude_patterns = [
            'linktr.ee', 'linktree.com', 'facebook.com', 'instagram.com', 
            'twitter.com', 'x.com', 'tiktok.com', 'youtube.com', 'linkedin.com',
            'pinterest.com', 'snapchat.com', 'threads.net', 'threads.com',
            'whatsapp.com', 'wa.me', 'discord.com', 'discord.gg', 'telegram.',
            'google.com', 'gstatic.com', 'googleapis.com', 'cloudflare', 'amazonaws.com',
            'cdn.', 'assets.', 'static.', '.js', '.css', '.png', '.jpg', '.svg',
            'schema.org', 'w3.org', 'fonts.', 'apple.com/app', 'play.google.com',
            'spotify.com', 'soundcloud.com', 'bandcamp.com', 'music.amazon',
            'podcasts.apple.com', 'anchor.fm', 'open.spotify.com',
            # Booking/calendar - not the main website
            'calendly.com', 'as.me', 'acuityscheduling.com'
        ]
        
        # Marketplace/affiliate patterns - these are NOT the brand's own website
        marketplace_patterns = [
            'amazon.com', 'amazon.co', 'amazon.au', 'ebay.com', 'etsy.com',
            'gumroad.com', 'patreon.com', 'ko-fi.com',
            'glnk.io', 'bit.ly', 'tinyurl', 'linkr.bio', 't.co',
            'stan.store', 'beacons.ai', 'affiliat'
        ]
        
        business_links = []
        for found_url in found_urls:
            # Skip if it's an excluded pattern
            if any(pattern in found_url.lower() for pattern in exclude_patterns):
                continue
            # Clean up the URL
            found_url = found_url.rstrip('.,;:')
            if found_url not in business_links:
                business_links.append(found_url)
        
        if business_links:
            log_callback(f"  ✅ Found {len(business_links)} business links: {business_links[:3]}...")
            
            # Find the best primary URL (brand's own website, not marketplace)
            primary_url = None
            
            # First pass: look for AU/NZ domains that aren't marketplaces
            for link in business_links:
                link_lower = link.lower()
                is_aunz = '.au' in link_lower or '.nz' in link_lower
                if is_aunz and not any(p in link_lower for p in marketplace_patterns):
                    primary_url = link
                    break
            
            # Second pass: any non-marketplace link
            if not primary_url:
                for link in business_links:
                    if not any(p in link.lower() for p in marketplace_patterns):
                        primary_url = link
                        break
            
            # Fallback: first link
            if not primary_url:
                primary_url = business_links[0]
            
            return primary_url, business_links
        else:
            log_callback(f"  ⚠️ No business links found in Linktree")
            return url, []
            
    except Exception as e:
        log_callback(f"  ⚠️ Error scraping {url}: {e}")
        return url, []


def qualify_leads_batch(sheet_id, source_tab_name, target_tab_name, limit=100, log_callback=print, service_account_file="../service_account.json", gemini_api_key=None, should_stop=None):
    log_callback(f"--- Running Qualification for {source_tab_name} (Limit: {limit}) ---")

    
    # 1. Connect
    try:
        gc = gspread.service_account(filename=service_account_file)
        sh = gc.open_by_key(sheet_id)
        source_ws = sh.worksheet(source_tab_name)
    except Exception as e:
        log_callback(f"ERROR connecting to Google Sheets: {e}")
        return
    
    # Check if target tab exists, else create (with retry for transient errors)
    target_ws = None
    max_retries = 3
    
    for attempt in range(max_retries):
        try:
            target_ws = sh.worksheet(target_tab_name)
            log_callback(f"Found existing target tab: {target_tab_name}")
            break
        except gspread.exceptions.WorksheetNotFound:
            log_callback(f"Creating target tab: {target_tab_name}")
            try:
                target_ws = sh.add_worksheet(title=target_tab_name, rows=1000, cols=15)
                # Add headers - Strict column order
                headers = [
                    'Username', 'Followers', 'Bio', 'External URL', 'Is Business',
                    'Is Australian', 'AI Reason', 'Confidence',
                    'Email', 'Phone', 'Website', 'Location', 'Business Type'
                ]
                target_ws.update('A1:M1', [headers])
                try:
                    target_ws.format('A1:M1', {'textFormat': {'bold': True}})
                except:
                    pass
                log_callback(f"✅ Created target tab: {target_tab_name}")
                break
            except Exception as create_err:
                log_callback(f"ERROR creating target tab (attempt {attempt+1}): {create_err}")
                if attempt < max_retries - 1:
                    wait_time = (attempt + 1) * 3  # 3s, 6s, 9s
                    log_callback(f"Retrying in {wait_time} seconds...")
                    time.sleep(wait_time)
                else:
                    return
        except Exception as e:
            log_callback(f"ERROR accessing tab (attempt {attempt+1}): {e}")
            if attempt < max_retries - 1:
                wait_time = (attempt + 1) * 3
                log_callback(f"Retrying in {wait_time} seconds...")
                time.sleep(wait_time)
            else:
                log_callback(f"ERROR: Failed after {max_retries} attempts")
                return
    # 2. Read Enriched Rows
    rows = source_ws.get_all_values()
    if not rows: 
        log_callback("No data found in source tab.")
        return
    
    source_headers = [h.lower().strip() for h in rows[0]]
    data = rows[1:]
    
    # Dynamic column mapping - find columns by name
    def find_col(names_to_try):
        for name in names_to_try:
            if name.lower() in source_headers:
                return source_headers.index(name.lower())
        return -1
    
    col_username = find_col(['username', 'user', 'handle'])
    col_followers = find_col(['followers', 'follower count', 'followerscount'])
    col_following = find_col(['following', 'follows', 'followscount'])
    col_bio = find_col(['bio', 'biography', 'description'])
    col_url = find_col(['external url', 'url', 'externalurl', 'extracted url', 'website'])
    col_is_business = find_col(['is business', 'verified business', 'isbusinessaccount'])
    
    # Check for or add "Qualified Status" column
    col_qualified_status = find_col(['qualified status', 'qual status', 'qualifiedstatus'])
    
    if col_qualified_status == -1:
        # Add the column header
        col_qualified_status = len(source_headers)
        col_letter = chr(ord('A') + col_qualified_status)
        log_callback(f"Adding 'Qualified Status' column at {col_letter}")
        try:
            source_ws.update_acell(f'{col_letter}1', 'Qualified Status')
            # Refresh headers
            source_headers.append('qualified status')
        except Exception as e:
            log_callback(f"Warning: Could not add status column: {e}")
    
    log_callback(f"Column mapping: username={col_username}, bio={col_bio}, url={col_url}, status={col_qualified_status}")
    
    if col_username == -1:
        log_callback("ERROR: Could not find Username column in source tab")
        return

    
    # 3. Process with Gemini
    # Filter for those with Bio content AND not already checked (via status column)
    candidates = []
    skipped_count = 0
    status_col_letter = chr(ord('A') + col_qualified_status)
    processing_limit = limit if limit else 100
    
    for i, row in enumerate(data):
        row_num = i + 2  # 1-indexed for sheets, +1 for header
        
        # Get values by mapped column indices
        username = row[col_username] if col_username != -1 and len(row) > col_username else ""
        bio = row[col_bio] if col_bio != -1 and len(row) > col_bio else ""
        
        # Skip if already checked
        status = row[col_qualified_status].lower().strip() if col_qualified_status != -1 and len(row) > col_qualified_status else ""
        if status == "checked":
            skipped_count += 1
            continue

        # Skip rows without username entirely
        if not username.strip():
            continue  
            
        # Collect candidate (even if empty bio) - sequential processing
        candidates.append({
            "row_idx": row_num,
            "data": row,
            "username": username.strip(),
            "followers": row[col_followers] if col_followers != -1 and len(row) > col_followers else "",
            "following": row[col_following] if col_following != -1 and len(row) > col_following else "",
            "bio": bio.strip(),
            "has_bio": bool(bio.strip()), # Flag to check later
            "url": row[col_url] if col_url != -1 and len(row) > col_url else "",
            "is_business": row[col_is_business] if col_is_business != -1 and len(row) > col_is_business else ""
        })
        
        # Stop collecting if we have enough work for this run
        if len(candidates) >= processing_limit:
            break

    
    log_callback(f"Skipped {skipped_count} already processed. Found {len(candidates)} candidates to process.")

    
    if not candidates:
        log_callback("No candidates to qualify. All rows already checked.")
        return




    # Process in batches of 10 to respect AI limits
    # Process in batches of 10 to respect AI limits
    BATCH_SIZE = 10
    
    # Configure Gemini (New SDK)
    api_key = gemini_api_key or os.environ.get("GEMINI_API_KEY")
    if not api_key or api_key == "YOUR_API_KEY_HERE":
        log_callback("ERROR: No valid Gemini API key provided. Set GEMINI_API_KEY env var.")
        return
        
    client = genai.Client(api_key=api_key)

    # Statistics counters
    processed_count = 0
    qualified_count = 0
    rejected_count = 0
    skipped_no_data = 0
    error_count = 0
    total_candidates = len(candidates)
    processing_limit = limit if limit else 100
    inserted_rows_offset = 0  # Track row shifts from inserted handles

    for i in range(0, len(candidates), BATCH_SIZE):
        # Check for stop signal
        if should_stop and should_stop():
            log_callback("🛑 STOPPED by user request")
            break
            
        if processed_count >= processing_limit:
            log_callback(f"Reached limit of {processing_limit}. Stopping.")
            break

        batch = candidates[i:i+BATCH_SIZE]
        if processed_count + len(batch) > processing_limit:
            batch = batch[:processing_limit - processed_count]

        log_callback(f"Processing batch {i//BATCH_SIZE + 1}...")

        
        for item in batch:
            # Use extracted values from mapping
            username = item['username']
            bio = item['bio']
            url = item['url']

            # Only skip if BOTH bio AND url are empty (truly no data to analyze)
            if not item['has_bio'] and not url.strip():
                log_callback(f"⏭️ Skipped (no bio or url): {username}")
                status_col_letter = chr(ord('A') + col_qualified_status)
                cell_id = f'{status_col_letter}{item["row_idx"]}'
                for attempt in range(3):
                    try:
                        source_ws.update_acell(cell_id, 'Checked')
                        break
                    except Exception as e:
                        if "429" in str(e):
                            time.sleep(2 * (attempt + 1))
                        else:
                            log_callback(f"⚠️ Status update failed: {e}")
                            break
                time.sleep(1.2)
                skipped_no_data += 1
                continue


            # Scrape Linktree if applicable
            actual_url, extra_links = scrape_linktree(url, log_callback)
            
            # Check for Australian indicators in links
            has_au_link, au_link = detect_australian_links(extra_links) if extra_links else (False, None)
            if has_au_link:
                log_callback(f"  🇦🇺 Found Australian link: {au_link}")
            
            # Build links context for AI
            links_context = ""
            if extra_links:
                links_context = f"\nExtracted Links from Linktree: {', '.join(extra_links[:5])}"
            
            # Add Australian context if detected
            au_context = ""
            if has_au_link:
                au_context = f"\n\n⚠️ IMPORTANT: This profile has an AUSTRALIAN website/link: {au_link}"
            
            # Enhanced prompt with STRICT business qualification criteria
            prompt = f"""Analyze this Instagram profile to determine if it's a REAL BUSINESS.

Username: {username}
Bio: {bio}
External URL: {actual_url}{links_context}{au_context}


You MUST respond with ONLY a valid JSON object (no markdown, no explanation) with these exact fields:
{{
  "is_australian_business": true/false,
  "reason": "Brief explanation",
  "confidence": "High/Medium/Low",
  "email": "extracted email or empty string",
  "phone": "extracted phone number or empty string", 
  "website": "extracted website URL or empty string",
  "location": "City/state if identified",
  "business_type": "Type of business or empty string"
}}

QUALIFICATION CRITERIA - Must have AT LEAST ONE of these BUSINESS INDICATORS:
- Offers products or services (shop, store, order, book now)
- Business keywords: DM to purchase, enquiries, bookings, appointments
- Professional contact info (business email, website, phone)
- Business terms: ABN, shipping, wholesale, retail
- Service provider terms: coach, consultant, trainer, therapist

DO NOT QUALIFY if:
- Just mentions a city/location without business context
- Is clearly a personal/lifestyle account 
- Is a meme page, fan page, or content creator without business offering
- Has no clear product/service being sold
- Is just a hobby account (photography, travel, food blogger without services)

OPTIONAL BONUS - Note if Australian (helps prioritize but NOT required to qualify):
- AU phone (04xx, +61), .com.au domain, ABN, Australian cities

Return ONLY the JSON, no other text."""


            
            try:
                # NEW SDK usage
                response = client.models.generate_content(
                    model="gemini-2.0-flash-lite", 
                    contents=prompt
                )
                text = response.text.strip()

                
                # Clean up response
                if text.startswith("```json"):
                    text = text.replace("```json", "").replace("```", "").strip()
                elif text.startswith("```"):
                    text = text.replace("```", "").strip()
                
                result = json.loads(text)
                
                is_aus = result.get("is_australian_business", False)
                
                if is_aus:
                    log_callback(f"✓ QUALIFIED: {username} - {result.get('reason', 'N/A')}")
                    qualified_count += 1
                else:
                    log_callback(f"✗ Rejected: {username} - {result.get('reason', 'N/A')}")
                    rejected_count += 1

                
                # Mark this row as "Checked" with RETRY logic
                status_col_letter = chr(ord('A') + col_qualified_status)
                cell_id = f'{status_col_letter}{item["row_idx"]}'
                
                for attempt in range(3):
                    try:
                        source_ws.update_acell(cell_id, 'Checked')
                        break
                    except Exception as e:
                        if "429" in str(e):
                            log_callback(f"  ⚠️ Rate limit updating status (attempt {attempt+1}). Waiting...")
                            time.sleep(2 * (attempt + 1))
                        else:
                            # Log but don't crash, try next attempt or fail gracefully
                            log_callback(f"Error updating status: {e}")
                            time.sleep(1)

                
                # Only add qualified leads to target tab
                if is_aus:
                    # Sanitize function to clean text for spreadsheet
                    def sanitize(text):
                        if not text:
                            return ""
                        # Replace newlines with spaces, remove tabs
                        return str(text).replace('\n', ' ').replace('\r', ' ').replace('\t', ' ').strip()
                    
                    # Use mapped values for consistent column alignment - ALL SANITIZED
                    new_row = [
                        sanitize(item['username']),
                        sanitize(item['followers']),
                        sanitize(item['bio']),  # Bio is the main culprit
                        sanitize(item['url']),
                        sanitize(item['is_business']) or "Yes",
                        "Yes",  # Is Australian
                        sanitize(result.get("reason", "")),
                        sanitize(result.get("confidence", "Medium")),
                        sanitize(result.get("email", "")),
                        sanitize(result.get("phone", "")),
                        sanitize(result.get("website", "")) or sanitize(item['url']),
                        sanitize(result.get("location", "")),
                        sanitize(result.get("business_type", ""))
                    ]
                    
                    # Use value_input_option to prevent formula interpretation issues
                    target_ws.append_row(new_row, value_input_option='RAW')
                    time.sleep(1)
                else:
                    time.sleep(0.5)  # Shorter delay for non-qualified
                
                # === HANDLE EXTRACTION ===
                # Extract @handles from bio and process them inline
                log_callback(f"  🔍 Checking for handles in: {bio[:50]}..." if bio else "  🔍 No bio to check")
                extracted_handles = extract_handles(bio)
                if extracted_handles:
                    log_callback(f"  🔎 Found {len(extracted_handles)} handles in bio: {extracted_handles}")
                    
                    # Get existing usernames to avoid duplicates
                    existing_usernames = set(r[col_username].lower() for r in data if len(r) > col_username and r[col_username])
                    
                    for handle in extracted_handles:
                        if handle.lower() in existing_usernames:
                            log_callback(f"    ⏭️ @{handle} already exists, skipping")
                            continue
                        
                        # Insert new row directly below current profile
                        log_callback(f"    📝 Adding @{handle} to sheet...")
                        try:
                            # Calculate actual insert position (accounting for previously inserted rows)
                            insert_row = item['row_idx'] + 1 + inserted_rows_offset
                            
                            # Insert empty row at that position
                            source_ws.insert_row([''] * (col_qualified_status + 1), insert_row)
                            source_ws.update_acell(f'A{insert_row}', handle)
                            inserted_rows_offset += 1  # Track that we've shifted rows
                            log_callback(f"    📍 Inserted at row {insert_row}")
                            time.sleep(1.2)  # Rate limit
                            
                            # Enrich via Apify
                            log_callback(f"    🔄 Enriching @{handle}...")
                            profile_data = enrich_single_profile(handle, log_callback)
                            
                            if profile_data:
                                # Write enrichment data
                                updates = [
                                    profile_data.get("followersCount", ""),
                                    profile_data.get("followsCount", ""),
                                    profile_data.get("biography", ""),
                                    profile_data.get("externalUrl", ""),
                                    "TRUE" if profile_data.get("isBusinessAccount") else "FALSE"
                                ]
                                source_ws.update(range_name=f"B{insert_row}:F{insert_row}", values=[updates])
                                log_callback(f"    📊 Enrichment data written")
                                time.sleep(1.2)


                                
                                # Add to candidates for qualification
                                new_bio = profile_data.get("biography", "")
                                new_url = profile_data.get("externalUrl", "")
                                if new_bio or new_url:
                                    candidates.append({
                                        "row_idx": insert_row,
                                        "data": [handle] + updates,
                                        "username": handle,
                                        "followers": str(profile_data.get("followersCount", "")),
                                        "following": str(profile_data.get("followsCount", "")),
                                        "bio": new_bio,
                                        "has_bio": bool(new_bio),
                                        "url": new_url,
                                        "is_business": "TRUE" if profile_data.get("isBusinessAccount") else "FALSE"
                                    })
                                    log_callback(f"    ✅ @{handle} queued for qualification")
                            
                            existing_usernames.add(handle.lower())
                            
                        except Exception as e:
                            log_callback(f"    ⚠️ Error processing @{handle}: {e}")
                            time.sleep(1)
                    

            except json.JSONDecodeError as e:
                log_callback(f"⚠️ JSON Error on {username}: Could not parse AI response")
                error_count += 1
                # Still mark as checked to avoid re-processing bad responses
                status_col_letter = chr(ord('A') + col_qualified_status)
                for attempt in range(3):
                    try:
                        source_ws.update_acell(f'{status_col_letter}{item["row_idx"]}', 'Checked')
                        break
                    except:
                        time.sleep(2 * (attempt + 1))
                time.sleep(0.5)
            except Exception as e:
                log_callback(f"⚠️ AI Error on {username}: {e}")
                error_count += 1
                # Mark as checked to prevent infinite retries on problematic profiles
                status_col_letter = chr(ord('A') + col_qualified_status)
                for attempt in range(3):
                    try:
                        source_ws.update_acell(f'{status_col_letter}{item["row_idx"]}', 'Checked')
                        break
                    except:
                        time.sleep(2 * (attempt + 1))
                time.sleep(1)


                
        processed_count += len(batch)
        time.sleep(2)
    
    # Summary Statistics
    log_callback(f"")
    log_callback(f"=== Qualification Complete ===")
    log_callback(f"Total Processed: {processed_count}")
    log_callback(f"  ✓ Qualified: {qualified_count}")
    log_callback(f"  ✗ Rejected: {rejected_count}")
    log_callback(f"  ⏭️ Skipped (no data): {skipped_no_data}")
    log_callback(f"  ⚠️ Errors: {error_count}")

