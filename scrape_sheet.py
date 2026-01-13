import gspread
import time
from apify_client import ApifyClient
from oauth2client.service_account import ServiceAccountCredentials

# Configuration
SHEET_ID = "1vmKvB_EQi2cdJ4ZSxDvokFE79bsXzgmmUH-IGC6C3Uc"
TAB_NAME = "Ecom Equation Usernames"
APIFY_TOKEN = os.environ.get("APIFY_TOKEN") # Using existing token
SERVICE_ACCOUNT_FILE = "service_account.json"
def run_scraping_batch(sheet_id, tab_name, apify_token, service_account_file="service_account.json", limit=100, log_callback=print, should_stop=None):
    log_callback(f"--- Processing Batch for {tab_name} (Limit: {limit}) ---")
    
    # 1. Connect to Google Sheets
    log_callback("Connecting to Google Sheets...")
    gc = gspread.service_account(filename=service_account_file)
    sh = gc.open_by_key(sheet_id)
    worksheet = sh.worksheet(tab_name)
    
    # 2. Cleanup Empty Rows
    log_callback("Checking for empty rows to clean up...")
    all_values = worksheet.col_values(1) # Get all values in Column A
    
    # Find empty indices (1-based for gspread)
    # 2a. Identify empty row indices
    empty_indices = []
    for i, val in enumerate(all_values):
        if not val.strip():
            empty_indices.append(i + 1)
            
    if not empty_indices:
        log_callback("No empty rows found.")
    else:
        log_callback(f"Found {len(empty_indices)} empty rows. optimizing deletion...")
        
        # 2b. Group into contiguous ranges
        ranges = []
        if empty_indices:
            start = empty_indices[0]
            end = empty_indices[0]
            
            for idx in empty_indices[1:]:
                if idx == end + 1:
                    end = idx
                else:
                    ranges.append((start, end))
                    start = idx
                    end = idx
            ranges.append((start, end)) # Add last range
            
        log_callback(f"Grouped into {len(ranges)} deletion ranges.")
        
        log_callback(f"Grouped into {len(ranges)} deletion ranges.")
        
        # 2c. Prepare all deletion requests
        delete_requests = []
        for start, end in reversed(ranges):
            delete_requests.append({
                "deleteDimension": {
                    "range": {
                        "sheetId": worksheet.id,
                        "dimension": "ROWS",
                        "startIndex": start - 1,
                        "endIndex": end
                    }
                }
            })
            
        # 2d. Execute in batches of 100 requests
        CHUNK_SIZE = 100
        for i in range(0, len(delete_requests), CHUNK_SIZE):
            chunk = delete_requests[i : i+CHUNK_SIZE]
            log_callback(f"Executing batch deletion {i//CHUNK_SIZE + 1} ({len(chunk)} ranges)...")
            try:
                sh.batch_update({"requests": chunk})
                time.sleep(2.0) # Sleep to respect write quota
            except Exception as e:
                log_callback(f"Error executing batch deletion: {e}")

        log_callback("Cleanup complete. Reloading data...")
        all_values = worksheet.col_values(1)
        
    # 3. Filter for New Usernames
    log_callback("Scanning for usernames to process...")
    # Get all values from Col A (Usernames) and Col B (Followers Count to check if done)
    # Note: accessing ranges is faster than cell by cell
    total_rows = len(all_values)
    if total_rows == 0:
        log_callback("No usernames found in Column A.")
        return

    # Fetch Col B to check for existing data
    col_b_values = worksheet.col_values(2) # Followers Count
    
    # Determine which rows need processing
    # Row needs processing if Col A has value AND Col B is empty (not enriched yet)
    rows_to_process = []
    already_enriched_count = 0
    
    for i in range(1, total_rows): # Skip header row (index 0)
        username = all_values[i].strip()
        
        # Check if already processed (has data in Col B)
        is_processed = False
        if i < len(col_b_values):
            if col_b_values[i].strip():
                is_processed = True
                already_enriched_count += 1
                
        if username and not is_processed and username.lower() != "username":
            rows_to_process.append({"row": i + 1, "username": username})
    
    log_callback(f"Skipped {already_enriched_count} already enriched. Found {len(rows_to_process)} new usernames to process.")
    
    if not rows_to_process:
        log_callback("Nothing to do - all usernames already enriched!")
        return


    # 4. Scrape with Apify
    client = ApifyClient(APIFY_TOKEN)
    
    # Process in batches
    batch_size = 10 # Hardcode local batch size
    processed_count = 0
    
    # Apply global LIMIT
    processing_limit = limit if limit else 100

    for i in range(0, len(rows_to_process), batch_size):
        # Check for stop signal
        if should_stop and should_stop():
            log_callback("🛑 STOPPED by user request")
            break
            
        if processed_count >= processing_limit:
            log_callback(f"Reached processing limit of {processing_limit}. Stopping.")
            break
            
        batch = rows_to_process[i:i + batch_size]
        # Check if batch exceeds limit
        if processed_count + len(batch) > processing_limit:
             batch = batch[:processing_limit - processed_count]

        usernames = [item['username'] for item in batch]
        log_callback(f"Scraping batch {i//batch_size + 1}: {usernames}")
        
        # Prepare Apify Run Input
        # Using 'apify/instagram-profile-scraper' (dSCLg0C3YEZ83HzYX)
        run_input = {
            "usernames": usernames,
            # "includeAboutSection": False, # Optional based on user snippet
        }
        
        try:
            # Start execution - using proper Actor ID
            run = client.actor("dSCLg0C3YEZ83HzYX").call(run_input=run_input)
            
            # Fetch results
            dataset_items = client.dataset(run["defaultDatasetId"]).list_items().items
            
            # Write back to sheet
            log_callback(f"Fetched {len(dataset_items)} results. Writing to sheet...")
            
            # Map results to usernames (Case Insensitive)
            results_map = {}
            for item in dataset_items:
                # Try 'username' or 'ownerUsername'
                u = item.get("username") or item.get("ownerUsername")
                if u:
                    results_map[u.lower()] = item
            
            for item in batch:
                username = item['username']
                row_idx = item['row']
                
                # Case insensitive lookup
                data = results_map.get(username.lower())
                
                if data:
                    # Fields: Followers, Follows, Bio, External URL, Is Business
                    # Note: keys might differ. Profile scraper often uses:
                    # 'followersCount', 'followsCount', 'biography', 'externalUrl', 'isBusinessAccount'
                    # But sometimes nested. Debug keys above will help confirm.
                    
                    updates = [
                        data.get("followersCount", ""),
                        data.get("followsCount", ""),
                        data.get("biography", ""),
                        data.get("externalUrl", ""),
                        "TRUE" if data.get("isBusinessAccount") else "FALSE"
                    ]
                else:
                    updates = ["Not Found", "", "", "", ""]
                    
                # Using range update for atomicity per row
                worksheet.update(range_name=f"B{row_idx}:F{row_idx}", values=[updates])
                log_callback(f"Updated {username} at Row {row_idx}")
                time.sleep(1.2) # Rate limit protection
            processed_count += len(batch)
            time.sleep(2) # Politeness
            
        except Exception as e:
            log_callback(f"Batch failed: {e}")
            
    log_callback("Done!")

if __name__ == "__main__":
    main()
