"""Writing many runs as a dataset folder that the Hugging Face ``datasets`` library loads.

The folder holds the export's tables as Parquet, one row per agent conversation in
chat-message format, each run's raw files with its agents' ATIF trajectories, the
JSON Schema of each scenario's event log, and a dataset card. Imports no web
framework; ``glossogen export-dataset`` is its only caller.
"""
