#!/usr/bin/env python3
import sqlite3
import hashlib
import os
import sys

def char_to_unicode(char):
    return f"{ord(char):x}"

def parse_edict_line(line):
    line = line.strip()
    if not line or line.startswith('？'):
        return None
    
    bracket_start = line.find('[')
    if bracket_start == -1:
        return None
    
    japanese = line[:bracket_start].strip()
    bracket_end = line.find(']', bracket_start)
    if bracket_end == -1:
        return None
    
    kana = line[bracket_start+1:bracket_end].strip()
    definition_start = line.find('/', bracket_end)
    if definition_start == -1:
        return None
    
    definition_end = line.rfind('/')
    if definition_end <= definition_start:
        return None
    
    definition = line[definition_start+1:definition_end].strip()
    if not definition:
        return None
    
    return (japanese, kana, definition)

def main():
    db_path = '/Volumes/lear/instance/cojak.db'
    
    if not os.path.exists(db_path):
        print(f"Error: Database not found at {db_path}")
        sys.exit(1)
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    print("Clearing existing EDICT data...")
    cursor.execute("DELETE FROM edict_index")
    cursor.execute("DELETE FROM edict_entries")
    conn.commit()
    
    edict_file = '/Volumes/lear/edict/EDICT-UTF8.txt'
    
    if not os.path.exists(edict_file):
        print(f"Error: EDICT file not found at {edict_file}")
        sys.exit(1)
    
    print(f"Importing EDICT from {edict_file}...")
    
    entry_count = 0
    index_count = 0
    
    with open(edict_file, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            parsed = parse_edict_line(line)
            if not parsed:
                continue
            
            japanese, kana, definition = parsed
            unique_id = hashlib.md5(
                (japanese + kana + definition).encode('utf-8')
            ).hexdigest()
            
            unicode_string = ""
            char_count = 0
            for char in japanese:
                unicode_hex = char_to_unicode(char)
                unicode_string += f"&#x{unicode_hex};"
                char_count += 1
                
                try:
                    cursor.execute(
                        "INSERT INTO edict_index (cID, cUnicode, cPosition) VALUES (?, ?, ?)",
                        (unique_id, f"&#x{unicode_hex};", str(char_count))
                    )
                    index_count += 1
                except sqlite3.IntegrityError:
                    pass
            
            try:
                cursor.execute(
                    "INSERT INTO edict_entries (cID, cUnicode, cKana, cDefinition, cLength) VALUES (?, ?, ?, ?, ?)",
                    (unique_id, unicode_string, kana, definition, char_count)
                )
                entry_count += 1
            except sqlite3.IntegrityError:
                pass
            
            if entry_count % 500 == 0:
                conn.commit()
                print(f"Processed {entry_count} entries...")
    
    conn.commit()
    conn.close()
    
    print(f"\nImport complete!")
    print(f"  Entries imported: {entry_count}")
    print(f"  Index entries created: {index_count}")

if __name__ == '__main__':
    main()
