
import gspread
import os
import time

def debug_candidate_selection():
    gc = gspread.service_account(filename='../service_account.json')
    sh = gc.open_by_key('1vmKvB_EQi2cdJ4ZSxDvokFE79bsXzgmmUH-IGC6C3Uc')
    ws = sh.worksheet('Ecom Equation Usernames')
    
    data = ws.get_all_values()
    headers = [h.lower().strip() for h in data[0]]
    
    col_username = headers.index('username')
    col_bio = headers.index('bio')
    col_status = headers.index('qualified status') if 'qualified status' in headers else -1
    
    print(f"Columns: User={col_username}, Bio={col_bio}, Status={col_status}")
    
    candidates = []
    
    print("\n--- Row Analysis ---")
    for i, row in enumerate(data[1:20], start=2): # Check first 20 rows
        username = row[col_username] if len(row) > col_username else ""
        bio = row[col_bio] if len(row) > col_bio else ""
        status = row[col_status] if col_status != -1 and len(row) > col_status else ""
        
        print(f"Row {i}: User='{username}', BioLen={len(bio)}, Status='{status}'")
        
        if status.lower() == 'checked':
            print("  -> SKIPPED (Already checked)")
            continue
            
        if not bio.strip():
            print("  -> SKIPPED (Empty Bio - should be marked checked by script)")
            continue
            
        print("  -> CANDIDATE (Should be processed)")
        candidates.append(username)

    print(f"\nTotal Candidates found in first 20 rows: {len(candidates)}")
    print("If this list is not empty, the script SHOULD be trying to process them.")

if __name__ == "__main__":
    debug_candidate_selection()
