import ijson
import json
import os
import sys

# --- CONFIGURATION ---
INPUT_FILE = 'followers.json'
OUTPUT_FILE = 'business_accounts_only.json'
# Change this key if your data structure uses a different name (e.g., 'is_professional')
BUSINESS_KEY = 'isBusinessAccount' 
# ---------------------

def filter_business_accounts():
    """
    Streams the input JSON file and extracts records where isBusinessAccount is True.
    Writes the filtered results to a new JSON file as a valid list.
    """
    if not os.path.exists(INPUT_FILE):
        print(f"Error: {INPUT_FILE} not found.")
        return

    count = 0
    filtered_count = 0
    
    try:
        with open(INPUT_FILE, 'r', encoding='utf-8') as f_in, \
             open(OUTPUT_FILE, 'w', encoding='utf-8') as f_out:
            
            # Start the output array
            f_out.write('[\n')
            
            # ijson.items streams top-level objects from a list
            # 'item' refers to the array elements if the root is an array
            parser = ijson.items(f_in, 'item')
            
            first_item = True
            
            for record in parser:
                count += 1
                
                # Progress reporting
                if count % 1000 == 0:
                    print(f"Processed {count} records...")

                # Filtering logic
                if record.get(BUSINESS_KEY) is True:
                    if not first_item:
                        f_out.write(',\n')
                    
                    # Write the record to the output file
                    json.dump(record, f_out, indent=2)
                    first_item = False
                    filtered_count += 1
            
            # End the output array
            f_out.write('\n]')
            
        print("-" * 30)
        print("Success!")
        print(f"Total processed: {count}")
        print(f"Business accounts found: {filtered_count}")
        print(f"Filtered data saved to: {OUTPUT_FILE}")

    except ijson.common.IncompleteJSONError:
        print("Error: Malformed JSON detected in input file.")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

if __name__ == "__main__":
    filter_business_accounts()
