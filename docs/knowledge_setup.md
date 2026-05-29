# OpticCopilot Knowledge Base Setup

## Overview
OpticCopilot Knowledge Base provides local/offline semantic search over optical engineering documents.
It uses **ChromaDB** with **ONNX embeddings** for vector storage and **Docling** for PDF parsing.

## Prerequisites
- Python >=3.11
- Active virtual environment
- Installed dependencies

## Installation
```bash
cd ZEMAX-AI
source .venv/bin/activate
pip install -e ".[knowledge]"
```

This installs:
- `chromadb>=0.5` — Vector store with ONNX embeddings
- `docling>=2.0` — PDF parsing and document conversion
- `onnxruntime>=1.18` — ONNX model inference
- `pysqlite3-binary` — SQLite3 upgrade for ChromaDB compatibility

## Quick Start

### Initialize Knowledge Store
```python
from opticcopilot.knowledge import ChromaKnowledgeStore

store = ChromaKnowledgeStore()
print(f"Documents indexed: {store.count()}")
```

### Ingest Documents
```python
from opticcopilot.knowledge.ingest import ingest_markdown, ingest_pdf

# Ingest Markdown
count = ingest_markdown(store, "data/samples/optical_basics.md", category="fundamentals")
print(f"Ingested {count} chunks")

# Ingest PDF (requires docling)
count = ingest_pdf(store, "path/to/paper.pdf", category="research")
print(f"Ingested {count} chunks")
```

### Search Knowledge Base
```python
from opticcopilot.knowledge.search import search_knowledge

# Basic search
result = search_knowledge(store, "spherical aberration causes", n_results=5)
for entry in result.results:
    print(f"[{entry.source}] {entry.content[:100]}...")

# Search with category filter
result = search_knowledge(store, "lens design", category="fundamentals", n_results=3)
print(f"Found {result.total_count} results in {result.search_time_ms:.1f}ms")
```

## Lens Case Library
```python
from opticcopilot.knowledge.lens_cases import list_lens_cases, load_lens_case

# List available cases
cases = list_lens_cases()
print(cases)  # ['cooke_triplet', 'double_gauss', 'fisheye', 'microscope', 'mobile_camera', 'relay', 'telephoto', 'wide_angle']

# Load a specific case
case = load_lens_case("cooke_triplet")
print(f"Name: {case['case']['name']}")
print(f"Elements: {case['case']['elements']}")
print(f"Merit operands: {len(case['merit']['operands'])}")
```

## Skills System
```python
from opticcopilot.skills import list_skills, load_skill

# List available skills
skills = list_skills()
# ['lens_design', 'merit_function', 'optical_analysis', 'optimization_strategy', 'report_generation', 'tolerancing', 'zemax_api']

# Load a skill
skill = load_skill("lens_design")
print(f"Name: {skill['name']}")
print(f"Domain: {skill['domain']}")
print(f"Sections: {'## Purpose' in skill['content']}")

# Content preview
print(skill['content'][:200])
```

## Configuration
Environment variables for `KnowledgeSettings`:
| Variable | Default | Description |
|----------|---------|-------------|
| `OPTICCOPILOT_KNOWLEDGE_EMBEDDING_MODEL` | `ONNXMiniLM_L6_V2` | Embedding model |
| `OPTICCOPILOT_KNOWLEDGE_CHUNK_SIZE` | `800` | Chunk size in words |
| `OPTICCOPILOT_KNOWLEDGE_CHUNK_OVERLAP` | `160` | Overlap between chunks |
| `OPTICCOPILOT_KNOWLEDGE_STORE_PATH` | `data/vector_store/` | ChromaDB storage path |
| `OPTICCOPILOT_KNOWLEDGE_N_RESULTS` | `5` | Default search results |

## Project Structure
```
src/opticcopilot/knowledge/
  __init__.py     — Package init + sqlite3 patch
  store.py        — ChromaKnowledgeStore (PersistentClient + ONNX)
  ingest.py       — PDF/Markdown ingestion pipeline
  search.py       — Semantic search with category filtering
  lens_cases.py   — Lens case library loader

src/opticcopilot/skills/
  loader.py       — Skill loader with frontmatter parsing
  lens_design.md  — Lens design workflow skill
  zemax_api.md    — ZOS-API interaction skill
  merit_function.md — Merit function construction skill
  optical_analysis.md — Optical analysis skill
  optimization_strategy.md — Optimization strategy skill
  report_generation.md — Report generation skill
  tolerancing.md  — Tolerancing skill

data/
  lens_cases/     — 8 lens case entries (Cooke Triplet, etc.)
  vector_store/   — ChromaDB persistent data (auto-created)
  processed/      — Intermediate processing files
  samples/        — Test/sample documents
```

## Troubleshooting

### ChromaDB sqlite3 Error
```
RuntimeError: Your system has an unsupported version of sqlite3.
```
**Solution**: Install `pysqlite3-binary`:
```bash
pip install pysqlite3-binary
```
The knowledge package automatically patches sqlite3 on import.

### ONNX Model Download
On first use, ChromaDB downloads the `all-MiniLM-L6-v2` ONNX model (~79MB).
This is cached in `~/.cache/chroma/onnx_models/` for subsequent use.

### Docling Import Error
```
ImportError: docling requires Python >=3.10
```
**Solution**: PDF ingestion gracefully degrades — `ingest_pdf()` returns 0 with a warning.
Markdown ingestion always works without docling.

### Empty Search Results
- Verify documents were ingested: `print(store.count())`
- Check category filter: try without `category=` parameter
- Ensure ONNX model is downloaded (check `~/.cache/chroma/`)

## Testing
```bash
# Unit tests (mock-based, fast)
pytest tests/unit/test_knowledge_*.py -v

# Integration tests (real ChromaDB, ONNX download required)
pytest tests/integration/test_knowledge_integration.py -v

# Lens case tests
pytest tests/unit/test_lens_cases.py -v

# Skills tests
pytest tests/unit/test_skills.py -v

# Full test suite
pytest tests/unit/ -v
```

## Version
Current
