import sqlite3
import json
import csv
import pickle
import os
from io import StringIO
import pandas as pd
import xxhash
from multiprocessing import Process, Queue
import query_module
from SQLs import create_california_llm_table, california_llm_table_insert_records

# --- Configuration ---
DATABASE_NAME = 'california_schools'
DB_PATH = f'../databases/dev_databases/{DATABASE_NAME}/{DATABASE_NAME}.sqlite'
LLM_OUTPUT_FILE = 'llm_generations/5-shots/california_schools_gpt4turbo_5shot.jsonl'
QUERY_FILE = '../beyond-database-questions/CASchoolQueries.csv'
PREFIX_KEYS_FILE = 'prefix_keys.p'

# --- Helper Functions ---

def execute_query_wrapper(db_path, sql, output_queue):
    """Wrapper to call query_module.execute_query in a process."""
    try:
        query_module.execute_query(db_path, sql, output_queue)
    except Exception as e:
        output_queue.put(e)

def evalfunc(sql_source, sql_target, db_path_source, db_path_target):
    if not os.path.isfile(db_path_source):
        print("cannot find file", db_path_source)
        return False, []
    if not os.path.isfile(db_path_target):
        print("cannot find file", db_path_target)
        return False, []
    
    timeout = 120
    output = Queue()
    
    # Run Source Query (Gold)
    query_process = Process(target=execute_query_wrapper, args=(db_path_source, sql_source, output))
    query_process.start()
    
    try:
        source_results = None
        try:
            source_results = output.get(True, timeout+5)
        except Exception:
            pass # Timeout handled by join check

        query_process.join(timeout)
        if query_process.is_alive():
            print("process terminated")
            query_process.terminate()
            query_process.join()
            return False, [Exception('SQL query took too much time to execute.')]
        
        if isinstance(source_results, Exception) or source_results is None:
            # print(f"Source query failed or empty: {source_results}")
            if source_results is None:
                source_results = [] # Assume empty if no result? Or error.
            elif isinstance(source_results, Exception):
                # print(f"Source Query Error: {source_results}")
                return False, [source_results]
            
        # Run Target Query (HQDL) - Run in main process or another process
        # For simplicity, run in main process since we modified the DB
        connection = sqlite3.connect(db_path_target)
        cursor = connection.cursor()
        target_results = cursor.execute(sql_target).fetchall()
        cursor.close()
        connection.close()
        
        if len(source_results) != len(target_results):
            # print(f"Count mismatch: Source {len(source_results)} vs Target {len(target_results)}")
            return False, []
            
        if 'ORDER BY' in sql_target:
            for a, b in zip(source_results, target_results):
                lhs = tuple(sorted(list(a), key=lambda x: hash(x)))
                rhs = tuple(sorted(list(b), key=lambda x: hash(x)))
                if lhs != rhs:
                    return False, []
        else:
            lset, rset = set(), set()
            for a, b in zip(source_results, target_results):
                lset.add(tuple(sorted(list(a), key=lambda x: hash(x))))
                rset.add(tuple(sorted(list(b), key=lambda x: hash(x))))
            if lset != rset:
                return False, []
                
    except Exception as ex:
        print(f"Error in evalfunc: {ex}")
        return False, [ex]
        
    return True, []

# --- Main Logic ---

def main():
    print(f"Processing database: {DATABASE_NAME}")
    
    # Load prefix keys
    if os.path.exists(PREFIX_KEYS_FILE):
        with open(PREFIX_KEYS_FILE, "rb") as f:
            prefix_keys = pickle.load(f)
        print("Loaded prefix_keys.p")
    else:
        print("Warning: prefix_keys.p not found!")
        prefix_keys = {}

    # Setup DB
    if not os.path.exists(DB_PATH):
        print(f"Error: Database not found at {DB_PATH}")
        return

    connection = sqlite3.connect(DB_PATH)
    cursor = connection.cursor()
    cursor.execute('DROP TABLE IF EXISTS llm;')
    connection.commit()
    connection.close()

    connection = sqlite3.connect(DB_PATH)
    cursor = connection.cursor()
    cursor.execute(create_california_llm_table)
    connection.commit()
    connection.close()
    
    print("Created 'llm' table.")

    # Parse LLM output and insert
    print(f"Reading LLM output from {LLM_OUTPUT_FILE}...")
    
    rows = []
    identifier_2_caschools_record = {}
    
    try:
        with open(LLM_OUTPUT_FILE, 'r') as outfile:
            for line in outfile:
                response = json.loads(line)
                rid = response['custom_id']
                result = response['response']['body']["choices"][0]['message']['content']
                
                # Cleanup result string
                result = result.replace(", '", ",'")
                result = result.replace("'s", '\\"s')
                
                data_io = StringIO(result)
                reader = csv.reader(data_io, delimiter=',', quotechar="'")
                
                try:
                    if 'fprm' in rid:
                        fprm_entry = next(reader)
                        fprm_entry = [str(e.strip()) for e in fprm_entry]
                        if len(fprm_entry) < 5:
                            if rid in prefix_keys:
                                fprm_entry = prefix_keys[rid] + fprm_entry
                        
                        if len(fprm_entry) != 5:
                            continue
                        
                        identifier_2_caschools_record[rid] = fprm_entry

                    elif 'schools' in rid:
                        schools_entry = next(reader)
                        schools_entry = [str(e.strip()) for e in schools_entry]
                        if len(schools_entry) < 7:
                            if rid in prefix_keys:
                                schools_entry = prefix_keys[rid] + schools_entry
                        
                        if len(schools_entry) != 7:
                            continue
                            
                        identifier_2_caschools_record[rid] = schools_entry
                        
                except Exception as e:
                    continue

        for rid, entry in identifier_2_caschools_record.items():
            if 'fprm' in rid:
                row = entry + [None] * 7
                rows.append(row)
            elif 'schools' in rid:
                row = [None]*5 + entry
                rows.append(row)
                
        # Bulk Insert
        connection = sqlite3.connect(DB_PATH)
        cursor = connection.cursor()
        cursor.executemany(california_llm_table_insert_records, rows)
        connection.commit()
        connection.close()
        print(f"Inserted {len(rows)} records into 'llm' table.")

    except Exception as e:
        print(f"Error processing LLM output: {e}")
        return

    # Evaluation
    print(f"Running queries from {QUERY_FILE}...")
    try:
        df = pd.read_csv(QUERY_FILE, header=None)
        print(f"Loaded CSV with shape: {df.shape}")
        
        correct_count = 0
        total_count = 0
        
        for index, row in df.iterrows():
            if len(row) < 6:
                continue
            
            question = row[1]
            sql_gold = row[3]
            sql_pred = row[5]
            
            total_count += 1
            
            # Run comparison
            match, exception = evalfunc(sql_gold, sql_pred, DB_PATH, DB_PATH)
            
            if match:
                correct_count += 1
                # print(f"Query {index}: Correct")
            else:
                pass
                # print(f"Query {index}: Incorrect")
                # print(f"Gold: {sql_gold}")
                # print(f"Pred: {sql_pred}")
                # if exception:
                #    print(f"Exception: {exception}")

        print(f"Accuracy: {correct_count}/{total_count} ({correct_count/total_count:.2%})")

    except Exception as e:
        print(f"Error reading query file: {e}")

if __name__ == "__main__":
    main()
