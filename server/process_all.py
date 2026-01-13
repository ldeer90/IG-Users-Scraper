"""
Process All Pipeline
Runs complete workflow: Enrich → Qualify → Extract Handles → Repeat (max 3 loops)
"""

import gspread
from google import genai
import time
import json
import os
import re
from apify_client import ApifyClient

# Import from existing modules
from qualify_leads import (
    extract_handles, 
    enrich_single_profile, 
    scrape_linktree, 
    detect_australian_links,
    COMMON_HANDLES,
    LINK_AGGREGATORS
)

# Configuration
MAX_LOOPS = 3
BATCH_SIZE = 10

# Column indices (0-based) - will be detected dynamically
EXPECTED_COLUMNS = [
    'Username', 'Followers', 'Following', 'Bio', 'External URL', 
    'Is Business', 'Enriched', 'Qualified Status', 'Handles Extracted', 'Source Username'
]


def get_or_create_columns(worksheet, log_callback=print):
    """Ensure all required columns exist and return column mapping"""
    headers = worksheet.row_values(1)
    
    # Add missing columns
    for col_name in EXPECTED_COLUMNS:
        if col_name not in headers:
            next_col = len(headers) + 1
            worksheet.update_cell(1, next_col, col_name)
            headers.append(col_name)
            log_callback(f"  📊 Added column: {col_name}")
            time.sleep(0.5)
    
    # Build column map
    col_map = {name: headers.index(name) for name in headers if name}
    return col_map


def process_all_pipeline(
    sheet_id, 
    source_tab_name, 
    target_tab_name,
    log_callback=print, 
    service_account_file="../service_account.json", 
    gemini_api_key=None,
    apify_token=None,
    should_stop=None
):
    """
    Complete pipeline: Enrich → Qualify → Extract Handles → Loop
    """
    log_callback(f"=== PROCESS ALL PIPELINE: {source_tab_name} ===")
    
    # Connect to Google Sheets
    gc = gspread.service_account(filename=service_account_file)
    spreadsheet = gc.open_by_key(sheet_id)
    source_ws = spreadsheet.worksheet(source_tab_name)
    
    # Get or create target worksheet with proper headers
    QUALIFIED_HEADERS = ['Username', 'Bio', 'External URL', 'Email', 'Phone', 'Website', 'Location', 'Business Type']
    try:
        target_ws = spreadsheet.worksheet(target_tab_name)
        # Check if headers exist
        existing_headers = target_ws.row_values(1)
        if not existing_headers or existing_headers[0] != 'Username':
            target_ws.update('A1:H1', [QUALIFIED_HEADERS])
            log_callback(f"  📋 Added headers to {target_tab_name}")
    except gspread.WorksheetNotFound:
        target_ws = spreadsheet.add_worksheet(title=target_tab_name, rows=1000, cols=20)
        target_ws.update('A1:H1', [QUALIFIED_HEADERS])
        log_callback(f"  📄 Created target tab: {target_tab_name}")
    
    # Ensure columns exist in source
    col_map = get_or_create_columns(source_ws, log_callback)
    log_callback(f"  📋 Source columns: {list(col_map.keys())}")
    
    # Initialize Gemini
    client = None
    if gemini_api_key:
        client = genai.Client(api_key=gemini_api_key)
    
    # Initialize Apify
    apify_client = None
    if apify_token:
        apify_client = ApifyClient(apify_token)
    
    # Stats
    total_enriched = 0
    total_qualified = 0
    total_rejected = 0
    total_handles_extracted = 0
    
    for loop_num in range(1, MAX_LOOPS + 1):
        if should_stop and should_stop():
            log_callback("🛑 STOPPED by user request")
            break
            
        log_callback(f"\n{'='*50}")
        log_callback(f"📍 LOOP {loop_num} of {MAX_LOOPS}")
        log_callback(f"{'='*50}")
        
        # Refresh data each loop
        data = source_ws.get_all_values()
        headers = data[0] if data else []
        rows = data[1:] if len(data) > 1 else []
        
        # Update column map
        col_map = {name: headers.index(name) for name in headers if name in headers}
        
        # Column indices - check for 'Extracted URL' first (older sheets), then 'External URL'
        col_username = col_map.get('Username', 0)
        col_followers = col_map.get('Followers', 1)
        col_following = col_map.get('Following', 2)
        col_bio = col_map.get('Bio', 3)
        col_url = col_map.get('Extracted URL', col_map.get('External URL', 4))  # Check both!
        col_is_business = col_map.get('Is Business', 5)
        col_enriched = col_map.get('Enriched', 6)
        col_qualified = col_map.get('Qualified Status', 7)
        col_handles_extracted = col_map.get('Handles Extracted', 8)
        col_source = col_map.get('Source Username', 9)
        
        # ========== STAGE 1: ENRICH (BATCHED) ==========
        log_callback(f"\n🔄 STAGE 1: ENRICHING (batched)...")
        enriched_this_loop = 0
        
        # Collect all rows that need enrichment
        rows_to_enrich = []
        for idx, row in enumerate(rows):
            username = row[col_username] if len(row) > col_username else ""
            enriched = row[col_enriched] if len(row) > col_enriched else ""
            
            if username and enriched != "TRUE":
                rows_to_enrich.append({"row_num": idx + 2, "username": username})
        
        if not rows_to_enrich:
            log_callback(f"  ✓ All profiles already enriched!")
        else:
            log_callback(f"  Found {len(rows_to_enrich)} profiles to enrich")
            
            # Process in batches of 10
            for i in range(0, len(rows_to_enrich), BATCH_SIZE):
                if should_stop and should_stop():
                    break
                
                batch = rows_to_enrich[i:i + BATCH_SIZE]
                usernames = [item['username'] for item in batch]
                log_callback(f"  📦 Batch {i//BATCH_SIZE + 1}: {usernames}")
                
                try:
                    if apify_client:
                        # Single Apify call for entire batch
                        run = apify_client.actor("dSCLg0C3YEZ83HzYX").call(
                            run_input={"usernames": usernames}
                        )
                        items = apify_client.dataset(run["defaultDatasetId"]).list_items().items
                        
                        # Map results by username
                        results_map = {item.get("username", "").lower(): item for item in items}
                        
                        # Collect ALL updates for this batch into a single API call
                        all_batch_data = []
                        profiles_to_log = []
                        
                        for batch_item in batch:
                            row_num = batch_item['row_num']
                            username = batch_item['username']
                            profile = results_map.get(username.lower())
                            
                            if profile:
                                # Update each column individually to handle non-consecutive columns
                                updates = [
                                    (col_followers, str(profile.get("followersCount", ""))),
                                    (col_following, str(profile.get("followsCount", ""))),
                                    (col_bio, profile.get("biography", "")),
                                    (col_url, profile.get("externalUrl", "")),
                                    (col_is_business, "TRUE" if profile.get("isBusinessAccount") else "FALSE"),
                                    (col_enriched, "TRUE")
                                ]
                                
                                for col_idx, value in updates:
                                    cell_ref = f"{chr(65 + col_idx)}{row_num}"
                                    all_batch_data.append({'range': cell_ref, 'values': [[value]]})
                                
                                profiles_to_log.append(f"{username}: {profile.get('followersCount', 0)}")
                                enriched_this_loop += 1
                                total_enriched += 1
                            else:
                                # Mark as enriched (no data found)
                                cell_ref = f"{chr(65 + col_enriched)}{row_num}"
                                all_batch_data.append({'range': cell_ref, 'values': [['TRUE']]})
                                profiles_to_log.append(f"{username}: No data")
                        
                        # Single batch update for ALL profiles in this batch
                        if all_batch_data:
                            for attempt in range(3):
                                try:
                                    source_ws.batch_update(all_batch_data, value_input_option='RAW')
                                    for p in profiles_to_log:
                                        log_callback(f"    ✓ {p}")
                                    break
                                except Exception as write_error:
                                    if attempt < 2:
                                        log_callback(f"    ⚠️ Write error, retrying in 10s: {write_error}")
                                        time.sleep(10)
                                    else:
                                        log_callback(f"    ❌ Failed after 3 attempts: {write_error}")
                        
                        time.sleep(1.5)  # Delay between batches
                        
                except Exception as e:
                    log_callback(f"    ⚠️ Batch error: {e}")
                    time.sleep(2)
        
        log_callback(f"  ✓ Enriched {enriched_this_loop} profiles this loop")
        
        # ========== STAGE 2: QUALIFY ==========
        log_callback(f"\n🔄 STAGE 2: QUALIFYING...")
        qualified_this_loop = 0
        rejected_this_loop = 0
        
        # Refresh data after enrichment
        data = source_ws.get_all_values()
        rows = data[1:] if len(data) > 1 else []
        
        for idx, row in enumerate(rows):
            if should_stop and should_stop():
                break
                
            row_num = idx + 2
            
            # Get values
            username = row[col_username] if len(row) > col_username else ""
            bio = row[col_bio] if len(row) > col_bio else ""
            url = row[col_url] if len(row) > col_url else ""
            enriched = row[col_enriched] if len(row) > col_enriched else ""
            qualified = row[col_qualified] if len(row) > col_qualified else ""
            
            if not username or qualified == "Checked" or enriched != "TRUE":
                continue  # Skip already qualified or not enriched
            
            if not bio and not url:
                # No data to qualify - mark as checked and skip
                source_ws.update_acell(f"{chr(65 + col_qualified)}{row_num}", "Checked")
                log_callback(f"  ⏭️ Skipped (no bio or url): {username}")
                time.sleep(0.5)
                continue
            
            log_callback(f"  [{qualified_this_loop + rejected_this_loop + 1}] Qualifying: {username}")
            
            try:
                # Scrape Linktree if applicable
                actual_url, extra_links = scrape_linktree(url, log_callback)
                
                # Check for AU/NZ indicators
                from qualify_leads import detect_aunz_links
                has_aunz_link, aunz_link, country = detect_aunz_links(extra_links) if extra_links else (False, None, None)
                if has_aunz_link:
                    flag = '🇳🇿' if country == 'NZ' else '🇦🇺'
                    log_callback(f"    {flag} Found {country} link: {aunz_link}")
                
                # Build AI prompt
                links_context = ""
                if extra_links:
                    links_context = f"\nExtracted Links: {', '.join(extra_links[:5])}"
                
                aunz_context = ""
                if has_aunz_link:
                    aunz_context = f"\n\n⚠️ IMPORTANT: This profile has a {'NEW ZEALAND' if country == 'NZ' else 'AUSTRALIAN'} website: {aunz_link}"
                
                prompt = f"""Analyze this Instagram profile to determine if it's a REAL BUSINESS in Australia or New Zealand.

Username: {username}
Bio: {bio}
External URL: {actual_url}{links_context}{aunz_context}

IMPORTANT: Extract any contact information from the bio text:
- Look for email addresses (e.g., name@domain.com)
- Look for phone numbers (Australian: 04xx, +61 / NZ: 02x, +64)
- The website is the External URL or best link from the Linktree

Respond with ONLY a valid JSON object:
{{
  "is_australian_business": true/false,
  "is_nz_business": true/false,
  "reason": "Brief explanation",
  "confidence": "High/Medium/Low",
  "email": "Email address found in bio, or empty string if none",
  "phone": "Phone number found in bio, or empty string if none",
  "website": "Primary website URL from the profile",
  "location": "City/state/country if identified, or empty string",
  "business_type": "Type of business (e.g., Fitness, Fashion, Beauty)"
}}

QUALIFY if: Australian OR New Zealand business with products/services, contact info, professional indicators.
REJECT if: personal account, no business indicators, not in AU/NZ, influencer without products."""

                # Call Gemini
                if client:
                    response = client.models.generate_content(
                        model="gemini-2.0-flash",
                        contents=prompt
                    )
                    response_text = response.text.strip()
                    
                    # Parse JSON
                    if response_text.startswith("```"):
                        response_text = response_text.split("```")[1]
                        if response_text.startswith("json"):
                            response_text = response_text[4:]
                    
                    result = json.loads(response_text)
                    
                    # Qualify if AU or NZ business
                    is_qualified = result.get("is_australian_business") or result.get("is_nz_business")
                    
                    if is_qualified:
                        country = "NZ" if result.get("is_nz_business") else "AU"
                        log_callback(f"    ✓ QUALIFIED ({country}): {result.get('reason', '')[:60]}")
                        qualified_this_loop += 1
                        total_qualified += 1
                        
                        # Add to target tab
                        new_row = [
                            username, bio, actual_url,
                            result.get("email", ""),
                            result.get("phone", ""),
                            result.get("website", ""),
                            result.get("location", ""),
                            result.get("business_type", "")
                        ]
                        target_ws.append_row(new_row, value_input_option='RAW')
                    else:
                        log_callback(f"    ✗ Rejected: {result.get('reason', '')[:60]}")
                        rejected_this_loop += 1
                        total_rejected += 1
                    
                    # Mark as checked
                    source_ws.update_acell(f"{chr(65 + col_qualified)}{row_num}", "Checked")
                    time.sleep(1.5)
                    
            except Exception as e:
                log_callback(f"    ⚠️ Error qualifying {username}: {e}")
                source_ws.update_acell(f"{chr(65 + col_qualified)}{row_num}", "Checked")
                time.sleep(1)
        
        log_callback(f"  ✓ Qualified: {qualified_this_loop}, Rejected: {rejected_this_loop}")
        
        # ========== STAGE 3: EXTRACT HANDLES (BATCHED) ==========
        log_callback(f"\n🔄 STAGE 3: EXTRACTING HANDLES...")
        handles_this_loop = 0
        rows_scanned = 0
        
        # Refresh data after qualification
        data = source_ws.get_all_values()
        rows = data[1:] if len(data) > 1 else []
        
        # Get existing usernames to avoid duplicates
        existing_usernames = set(
            row[col_username].lower() for row in rows 
            if len(row) > col_username and row[col_username]
        )
        
        # Collect all rows that need scanning and all new handles to add
        rows_to_mark = []
        handles_to_add = []
        
        for idx, row in enumerate(rows):
            if should_stop and should_stop():
                break
                
            row_num = idx + 2
            
            # Get values
            username = row[col_username] if len(row) > col_username else ""
            bio = row[col_bio] if len(row) > col_bio else ""
            handles_extracted = row[col_handles_extracted] if len(row) > col_handles_extracted else ""
            
            if not username or handles_extracted == "TRUE":
                continue  # Skip already extracted
            
            rows_scanned += 1
            rows_to_mark.append(row_num)
            
            # Extract handles from bio
            handles = extract_handles(bio)
            
            if handles:
                for handle in handles:
                    if handle.lower() not in existing_usernames:
                        handles_to_add.append({
                            'handle': handle,
                            'source': username
                        })
                        existing_usernames.add(handle.lower())
        
        log_callback(f"  📊 Scanned {rows_scanned} rows, found {len(handles_to_add)} new handles")
        
        # Batch mark all scanned rows as extracted (in chunks of 50)
        if rows_to_mark:
            log_callback(f"  📝 Marking {len(rows_to_mark)} rows as extracted...")
            for i in range(0, len(rows_to_mark), 50):
                if should_stop and should_stop():
                    break
                chunk = rows_to_mark[i:i+50]
                batch_data = []
                for row_num in chunk:
                    cell_ref = f"{chr(65 + col_handles_extracted)}{row_num}"
                    batch_data.append({'range': cell_ref, 'values': [['TRUE']]})
                source_ws.batch_update(batch_data, value_input_option='RAW')
                time.sleep(0.5)
        
        # Append new handles in batches of 10 (with retry logic)
        if handles_to_add:
            log_callback(f"  ➕ Adding {len(handles_to_add)} new handles in batches of 10...")
            BATCH_SIZE_APPEND = 10
            
            for i in range(0, len(handles_to_add), BATCH_SIZE_APPEND):
                if should_stop and should_stop():
                    break
                
                batch = handles_to_add[i:i + BATCH_SIZE_APPEND]
                batch_num = i // BATCH_SIZE_APPEND + 1
                total_batches = (len(handles_to_add) + BATCH_SIZE_APPEND - 1) // BATCH_SIZE_APPEND
                
                # Build rows for batch
                rows_to_append = []
                for item in batch:
                    new_row = [''] * (col_source + 1)
                    new_row[col_username] = item['handle']
                    new_row[col_source] = item['source']
                    rows_to_append.append(new_row)
                
                # Retry logic for rate limiting
                for attempt in range(3):
                    try:
                        source_ws.append_rows(rows_to_append, value_input_option='RAW')
                        handles_this_loop += len(batch)
                        total_handles_extracted += len(batch)
                        handle_names = [item['handle'] for item in batch]
                        log_callback(f"    📝 Batch [{batch_num}/{total_batches}] Added: {handle_names}")
                        break
                    except Exception as e:
                        if "429" in str(e) or "Quota" in str(e):
                            wait_time = 30 * (attempt + 1)  # 30s, 60s, 90s
                            log_callback(f"    ⏳ Rate limited, waiting {wait_time}s...")
                            time.sleep(wait_time)
                        else:
                            log_callback(f"    ⚠️ Error adding batch: {e}")
                            break
                
                # Delay between batches
                time.sleep(2)
        
        log_callback(f"  ✓ Extracted {handles_this_loop} new handles this loop")
        
        # Check if we should continue looping
        if handles_this_loop == 0:
            log_callback(f"\n✅ No new handles found. Pipeline complete!")
            break
    
    # ========== SUMMARY ==========
    log_callback(f"\n{'='*50}")
    log_callback(f"📊 PIPELINE COMPLETE")
    log_callback(f"{'='*50}")
    log_callback(f"  Total Enriched: {total_enriched}")
    log_callback(f"  Total Qualified: {total_qualified}")
    log_callback(f"  Total Rejected: {total_rejected}")
    log_callback(f"  Total Handles Extracted: {total_handles_extracted}")
    
    return {
        "enriched": total_enriched,
        "qualified": total_qualified,
        "rejected": total_rejected,
        "handles_extracted": total_handles_extracted
    }
