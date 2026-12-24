"""AutoHeal for any table: find, explain and repair problems without knowing the dataset beforehand.

    files.py     read CSV, Excel, JSON and Parquet files
    columns.py   find out what each column is (number, date, category, ID, text) and what looks normal in it
    guess.py     fill missing values, and measure how good the guesses are
    healer.py    the main loop: find -> explain -> fix -> check again
    faults.py    damage a dataset on purpose, to test the repairs
"""
