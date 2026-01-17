# SWAN HQDL Replication

This repository contains a replication of the HQDL (Hybrid Query over Database and LLM) flow from the SWAN paper.

## Setup

1.  **Clone Repository**: The SWAN repository is cloned into `./SWAN`.
2.  **Install Dependencies**: Run `pip install -r requirements.txt`.
3.  **Prepare Databases**: The databases in `SWAN/databases/dev_databases.zip` have been unzipped.

## Replication Script

A Python script `SWAN/HQDL/reproduce_hqdl.py` has been created to demonstrate the flow using the `california_schools` database.

### How it works:
1.  **Database Setup**: Connects to the SQLite database and creates/resets the `llm` table.
2.  **Data Loading**: Reads pre-generated LLM outputs (from 5-shot GPT-4 Turbo) located in `SWAN/HQDL/llm_generations/`.
3.  **Population**: Parses the LLM outputs and inserts them into the `llm` table, effectively "completing" the missing information in the database.
4.  **Evaluation**: 
    - Loads test queries from `SWAN/beyond-database-questions/CASchoolQueries.csv`.
    - Executes the "Gold" query (using the original schema/data).
    - Executes the "HQDL" query (using the `llm` table).
    - Compares the results to calculate accuracy.

### Running the Replication

```bash
cd SWAN/HQDL
python3 reproduce_hqdl.py
```

### Results

The script currently achieves an accuracy of approximately 53% (16/30 queries) on the California Schools dataset using the provided 5-shot GPT-4 Turbo generations.

## Notes

- The replication uses the provided "dev" databases which contain the ground truth data.
- The evaluation compares the result of the query on the "augmented" schema (using LLM predictions) against the query on the "original" schema (ground truth).
- `prefix_keys.p` is used to handle primary keys/identifiers for the LLM outputs.
