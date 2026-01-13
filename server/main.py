from fastapi import FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
import gspread
import os
import json
import sys
import asyncio
import queue
import time


# Add parent directory to sys.path to import scrape_sheet
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scrape_sheet import run_scraping_batch
from qualify_leads import qualify_leads_batch
from verify_websites import verify_websites_batch
from process_all import process_all_pipeline

app = FastAPI()

# Enable CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Logging System ---
# Thread-safe queue for logs from background tasks
import threading
import queue as sync_queue

# Synchronous queue that background tasks can safely write to
log_sync_queue = sync_queue.Queue()

# Global stop flag for cancelling background tasks
stop_flag = threading.Event()

def should_stop():
    """Check if stop was requested"""
    return stop_flag.is_set()

def reset_stop():
    """Reset stop flag for new runs"""
    stop_flag.clear()

async def log_generator():
    """SSE generator that polls the sync queue"""
    while True:
        # Poll the sync queue non-blocking
        try:
            message = log_sync_queue.get_nowait()
            yield f"data: {message}\n\n"
        except sync_queue.Empty:
            # No message available, wait a bit and yield a heartbeat
            await asyncio.sleep(0.5)
            # Optionally yield a heartbeat to keep connection alive
            # yield f"data: \n\n"

def broadcast_log(message: str):
    """Thread-safe function to broadcast logs"""
    log_sync_queue.put(message)
    print(f"[LOG] {message}")


# --- Configuration ---
SHEET_ID = "1vmKvB_EQi2cdJ4ZSxDvokFE79bsXzgmmUH-IGC6C3Uc"
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICE_ACCOUNT_FILE = os.path.join(BASE_DIR, "service_account.json")
CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")
APIFY_TOKEN = os.environ.get("APIFY_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
BUILTWITH_API_KEY = "8db9060a-d107-4bac-90ff-6dd7301ee260"



# --- Models ---
class TabInfo(BaseModel):
    name: str
    total_leads: int
    enriched_count: int
    qualified_count: int
    verified_count: int
    is_hidden: bool

class HideTabRequest(BaseModel):
    name: str

class PipelineRunRequest(BaseModel):
    tab_name: str
    stage: str # "enrich", "qualify", "verify"
    limit: Optional[int] = 100 # New limit parameter

# --- Helpers ---
def get_gc():
    return gspread.service_account(filename=SERVICE_ACCOUNT_FILE)

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            return json.load(f)
    return {"hidden_tabs": []}

def save_config(config):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f)

# --- Routes ---

@app.get("/")
def read_root():
    return {"status": "Instagram Leads Server Running"}

@app.get("/api/logs")
async def get_logs(request: Request):
    return StreamingResponse(log_generator(), media_type="text/event-stream")

@app.post("/api/stop")
def stop_pipeline():
    """Stop all running pipeline tasks"""
    stop_flag.set()
    broadcast_log("🛑 STOP REQUESTED - Pipeline will halt after current item")
    return {"status": "stopped", "message": "Stop signal sent. Tasks will halt after current item."}

# Dashboard cache to prevent 429 quota errors
_dashboard_cache = {
    "data": None,
    "last_fetch": 0
}
CACHE_DURATION = 60  # seconds

@app.get("/api/dashboard", response_model=List[TabInfo])
def get_dashboard():
    global _dashboard_cache
    
    # Return cached data if fresh (within 60 seconds)
    current_time = time.time()
    if _dashboard_cache["data"] and (current_time - _dashboard_cache["last_fetch"]) < CACHE_DURATION:
        print(f"Returning cached dashboard (age: {int(current_time - _dashboard_cache['last_fetch'])}s)")
        return _dashboard_cache["data"]
    
    try:
        gc = get_gc()

        sh = gc.open_by_key(SHEET_ID)
        worksheets = sh.worksheets()
        
        config = load_config()
        hidden_tabs = set(config.get("hidden_tabs", []))
        
        dashboard_data = []
        
        for ws in worksheets:
            tab_name = ws.title
            
            # Check if this is a child tab (Qualified tab)
            is_qualified_tab = " - Qualified" in tab_name
                
            is_hidden = tab_name in hidden_tabs

            
            # Default stats
            total = 0
            enriched = 0
            qualified = 0
            verified = 0
            
            if not is_hidden:
                try:
                    cols = ws.get_all_values() 
                    if cols and len(cols) > 1:
                        # Count only rows with actual usernames in Column A
                        total = sum(1 for row in cols[1:] if row and row[0].strip())
                        # Count enriched (has data in Col B - Followers)
                        enriched = sum(1 for row in cols[1:] if len(row) > 1 and row[1].strip())
                    
                    # Count qualified from corresponding Qualified tab
                    try:
                        qual_ws = sh.worksheet(f"{tab_name} - Qualified")
                        qual_rows = qual_ws.get_all_values()
                        if qual_rows and len(qual_rows) > 1:
                            # Count rows with username (skip header)
                            qualified = sum(1 for row in qual_rows[1:] if row and row[0].strip())
                            # Count verified (has CMS data - column index 13)
                            verified = sum(1 for row in qual_rows[1:] if len(row) > 13 and row[13].strip())
                    except:
                        qualified = 0
                        verified = 0
                        
                except Exception as e:
                    print(f"Error reading tab {tab_name}: {e}")
            
            dashboard_data.append(TabInfo(
                name=tab_name,
                total_leads=total,
                enriched_count=enriched,
                qualified_count=qualified,
                verified_count=verified,
                is_hidden=is_hidden
            ))
        
        # Update cache on success
        _dashboard_cache["data"] = dashboard_data
        _dashboard_cache["last_fetch"] = time.time()
        print(f"Dashboard cache updated with {len(dashboard_data)} tabs")
        
        return dashboard_data

    except Exception as e:
        error_msg = str(e)
        print(f"Error fetching dashboard: {error_msg}")
        
        # If quota exceeded, return cached data if available
        if "429" in error_msg and _dashboard_cache["data"]:
            print("Quota exceeded - returning stale cache")
            return _dashboard_cache["data"]
        
        # Otherwise return error as a tab for visibility
        return [TabInfo(
            name=f"Error: {error_msg[:50]}",
            total_leads=0,
            enriched_count=0,
            qualified_count=0,
            verified_count=0,
            is_hidden=False
        )]



@app.post("/api/tabs/hide")
def hide_tab(req: HideTabRequest):
    config = load_config()
    hidden = set(config.get("hidden_tabs", []))
    hidden.add(req.name)
    config["hidden_tabs"] = list(hidden)
    save_config(config)
    return {"status": "ok"}

@app.post("/api/tabs/show")
def show_tab(req: HideTabRequest):
    config = load_config()
    hidden = set(config.get("hidden_tabs", []))
    if req.name in hidden:
        hidden.remove(req.name)
    config["hidden_tabs"] = list(hidden)
    save_config(config)
    return {"status": "ok"}

class CreateTabRequest(BaseModel):
    tab_name: str

@app.post("/api/tabs/create")
def create_tab(req: CreateTabRequest):
    try:
        gc = get_gc()
        sh = gc.open_by_key(SHEET_ID)
        
        # Check if tab exists
        try:
            sh.worksheet(req.tab_name)
            return {"status": "error", "message": f"Tab '{req.tab_name}' already exists"}
        except:
            pass
            
        # Create new worksheet
        ws = sh.add_worksheet(title=req.tab_name, rows=1000, cols=10)
        
        # Add Headers
        headers = ["Username", "Followers", "Following", "Bio", "Extracted URL", "Verified Business"]
        ws.update(range_name='A1:F1', values=[headers])
        
        # Format Headers (Bold)
        try:
            ws.format('A1:F1', {'textFormat': {'bold': True}})
        except Exception as fmt_err:
            print(f"Formatting warning: {fmt_err}")
            # Continue even if formatting fails (might be permissions or API version)
            
        return {"status": "created", "message": f"Tab '{req.tab_name}' created."}
        
    except Exception as e:
        print(f"Error creating tab: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/run/{stage}")
def run_pipeline(stage: str, req: PipelineRunRequest, background_tasks: BackgroundTasks):
    broadcast_log(f"▶️ Starting {stage} on {req.tab_name} (limit: {req.limit})")
    print(f"Received request to run {stage} on {req.tab_name} (Limit: {req.limit})")
    reset_stop()  # Clear any previous stop flag

    
    if stage == "enrich":

        background_tasks.add_task(
            run_scraping_batch, 
            SHEET_ID, 
            req.tab_name, 
            APIFY_TOKEN, 
            SERVICE_ACCOUNT_FILE,
            req.limit,      # Pass limit
            broadcast_log,  # Pass logging callback
            should_stop     # Pass stop check function
        )
        return {"status": "started", "message": f"Enrichment started for {req.tab_name}"}

        
    elif stage == "qualify":
        target_tab = f"{req.tab_name} - Qualified"
        background_tasks.add_task(
            qualify_leads_batch,
            SHEET_ID,
            req.tab_name,
            target_tab,
            req.limit,              # Pass limit
            broadcast_log,          # Pass logging callback
            SERVICE_ACCOUNT_FILE,   # Pass service account path
            GEMINI_API_KEY,         # Pass Gemini API key
            should_stop             # Pass stop check function
        )

        return {"status": "started", "message": f"Qualification started. Leads moving to '{target_tab}'"}
        
    elif stage == "verify":
        # Verify runs on Qualified tab
        source_tab = f"{req.tab_name} - Qualified"
        background_tasks.add_task(
            verify_websites_batch,
            SHEET_ID,
            source_tab,
            BUILTWITH_API_KEY,
            req.limit,
            broadcast_log,
            SERVICE_ACCOUNT_FILE,
            should_stop
        )
        return {"status": "started", "message": f"Verification started for '{source_tab}'"}
    
    elif stage == "process-all":
        # Complete pipeline: Enrich → Qualify → Extract Handles → Repeat
        target_tab = f"{req.tab_name} - Qualified"
        background_tasks.add_task(
            process_all_pipeline,
            SHEET_ID,
            req.tab_name,
            target_tab,
            broadcast_log,
            SERVICE_ACCOUNT_FILE,
            GEMINI_API_KEY,
            APIFY_TOKEN,
            should_stop
        )
        return {"status": "started", "message": f"Complete pipeline started for '{req.tab_name}'"}
        
    return {"status": "error", "message": "Unknown stage"}
