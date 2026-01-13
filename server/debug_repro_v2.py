
import gspread
from google import genai
import os
import time

def debug_full_flow():
    print("--- Starting Full Flow Debug ---")
    
    # 1. Setup
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("Need API Key")
        return

    client = genai.Client(api_key=api_key)
    
    gc = gspread.service_account(filename='../service_account.json')
    sh = gc.open_by_key('1vmKvB_EQi2cdJ4ZSxDvokFE79bsXzgmmUH-IGC6C3Uc')
    ws = sh.worksheet('Ecom Equation Usernames')
    
    data = ws.get_all_values()
    headers = [h.lower().strip() for h in data[0]]
    col_status = headers.index('qualified status')
    
    # Find a target row (Row 2, 3, or 4)
    target_row_idx = 0
    target_username = ""
    target_bio = ""
    
    for i, row in enumerate(data[1:], start=2):
        status = row[col_status] if len(row) > col_status else ""
        if not status and row[0].strip() and row[3].strip(): # Has User, Has Bio, No Status
            target_row_idx = i
            target_username = row[0]
            target_bio = row[3]
            break
            
    if not target_row_idx:
        print("No unchecked row with bio found!")
        return

    print(f"Testing on Row {target_row_idx}: {target_username}")
    
    # 2. AI Call
    print("Calling AI...")
    try:
        response = client.models.generate_content(
            model="gemini-2.0-flash-lite",
            contents=f"Is {target_username} a business? Bio: {target_bio}. JSON only."
        )
        print("AI Success!")
        print(response.text[:50])
    except Exception as e:
        print(f"AI Failed: {e}")
        
    # 3. Write Status
    print("Updating Status column...")
    col_letter = chr(ord('A') + col_status)
    cell = f"{col_letter}{target_row_idx}"
    
    try:
        ws.update_acell(cell, 'Checked')
        print(f"Updated {cell} to 'Checked'")
    except Exception as e:
        print(f"Update Failed: {e}")

if __name__ == "__main__":
    debug_full_flow()
