import json
import os
import time
import google.generativeai as genai
from apify_client import ApifyClient
from typing import List, Dict, Optional

# --- CONFIGURATION ---
INPUT_FILE = 'business_accounts_only.json'
OUTPUT_FILE = 'business_accounts_enriched.json'

# API Keys
APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_MODEL_NAME = 'gemini-2.5-flash-lite'

# Processing Config
BATCH_SIZE = 5  # Number of searches to run in parallel
MAX_RECORDS = 5 # Small test run
# ---------------------

# Initialize Clients
apify_client = ApifyClient(APIFY_TOKEN)
genai.configure(api_key=GEMINI_API_KEY)

# Initialize Model with fallback logic
model = None
try:
    model = genai.GenerativeModel(GEMINI_MODEL_NAME)
except Exception as e:
    print(f"Warning: Model {GEMINI_MODEL_NAME} initialization failed: {e}")
    print("Falling back to gemini-1.5-flash")
    model = genai.GenerativeModel("gemini-1.5-flash")

def get_google_search_results(queries: List[str]) -> Dict[str, List[Dict]]:
    """
    Runs a batch of Google searches using Apify.
    Returns a dictionary mapping the query string to a list of organic results.
    """
    print(f"Running Apify Actor for {len(queries)} queries...")
    
    run_input = {
        "queries": "\n".join(queries),
        "resultsPerPage": 5, # We only need top few results
        "maxPagesPerQuery": 1,
        "countryCode": "au", # Focusing on AU results since many leads seemed to be AU based, change if global
    }

    try:
        # Run the Google Search Scraper Actor
        run = apify_client.actor("nFJndFXA5zjCTuudP").call(run_input=run_input)
        
        # Collect results
        results_map = {q: [] for q in queries}
        
        if run:
            dataset_items = apify_client.dataset(run["defaultDatasetId"]).iterate_items()
            for item in dataset_items:
                search_query = item.get('searchQuery', {}).get('term')
                organic_results = item.get('organicResults', [])
                
                # Normalize query matching
                if search_query in results_map:
                    results_map[search_query] = organic_results
        
        return results_map

    except Exception as e:
        print(f"Apify Error: {e}")
        return {q: [] for q in queries}

def evaluate_best_url(lead: Dict, search_results: List[Dict]) -> Optional[str]:
    """
    Uses Gemini to determine the most likely official website URL.
    """
    if not search_results:
        return None

    # Construct context for AI
    profile_info = (
        f"Username: {lead.get('username')}\n"
        f"Full Name: {lead.get('fullName')}\n"
        f"Bio: {lead.get('biography')}\n"
    )
    
    # Simplify search results for token efficiency - Limit to top 3
    search_context = ""
    for idx, res in enumerate(search_results[:3]):
        search_context += f"{idx+1}. {res.get('title')} ({res.get('url')})\n   {res.get('description')}\n"

    prompt = f"""
    Find the official business website for this Instagram profile.
    
    PROFILE:
    User: {lead.get('username')}
    Name: {lead.get('fullName')}
    Bio: {lead.get('biography')}
    
    SEARCH RESULTS:
    {search_context}
    
    Return ONLY the official URL. If none found, return "None".
    """

    try:
        response = model.generate_content(prompt)
        result = response.text.strip()
        if result.lower() == "none":
            return None
        return result
    except Exception as e:
        print(f"Gemini Error: {e}")
        return None

def main():
    if not os.path.exists(INPUT_FILE):
        print(f"{INPUT_FILE} not found!")
        return

    print("Loading leads...")
    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        leads = json.load(f)

    if MAX_RECORDS:
        leads = leads[:MAX_RECORDS]
        print(f"Limiting to first {MAX_RECORDS} records.")

    enriched_leads = []
    
    # Process in batches
    total_leads = len(leads)
    
    for i in range(0, total_leads, BATCH_SIZE):
        batch = leads[i : i + BATCH_SIZE]
        print(f"\nProcessing batch {i // BATCH_SIZE + 1} / {(total_leads + BATCH_SIZE - 1) // BATCH_SIZE}")
        
        # Prepare queries for this batch
        # Query strategy: "{username} {fullName} official site" to ground the search
        queries = []
        batch_mapping = {} # Map query -> lead index in batch
        
        for idx, lead in enumerate(batch):
            username = lead.get('username', '')
            fullname = lead.get('fullName', '')
            query = f"{username} {fullname} official site"
            queries.append(query)
            batch_mapping[query] = idx
            
        # 1. Get Search Results
        search_results_map = get_google_search_results(queries)
        
        # 2. Evaluate with AI
        for query, results in search_results_map.items():
            lead_idx = batch_mapping.get(query)
            if lead_idx is not None:
                lead = batch[lead_idx]
                print(f"  Evaluating: {lead.get('username')}")
                
                best_url = evaluate_best_url(lead, results)
                print(f"    -> Found: {best_url}")
                
                lead['website_url'] = best_url
                enriched_leads.append(lead)
                
        # Save progress continually
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            json.dump(enriched_leads, f, indent=2)

    print("\nDone! Enriched data saved.")

if __name__ == "__main__":
    main()
