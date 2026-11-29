"""Retrieval over written news. Structured facts stay in SQL (`app/database`).

The website owns the articles and passes in the published ones; nothing is stored here.
Search is by words (BM25), not embeddings.
"""
