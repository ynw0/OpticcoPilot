"""Knowledge management package for OpticCopilot.

This package provides knowledge storage, retrieval, ingestion,
and semantic search for optical engineering knowledge.
"""

from __future__ import annotations

# ChromaDB requires sqlite3 >= 3.35.0. Use pysqlite3-binary
# as a drop-in replacement for systems with older built-in sqlite3.
try:
    __import__("pysqlite3")
    import sys as _sys
    _sys.modules["sqlite3"] = _sys.modules.pop("pysqlite3")
except ImportError:
    pass

from opticcopilot.knowledge.search import search_knowledge
from opticcopilot.knowledge.store import ChromaKnowledgeStore

__all__ = ["ChromaKnowledgeStore", "search_knowledge"]
__version__ = "0.2.0"
