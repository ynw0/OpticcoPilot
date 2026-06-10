import os
import sys
import time
from pathlib import Path
from docling.document_converter import DocumentConverter

SRC_DIR = Path(r"C:\OpticCopilot\data\pdfs\small_chunks")
DST_DIR = Path(r"C:\OpticCopilot\data\pdfs\markdown")

DST_DIR.mkdir(parents=True, exist_ok=True)

pdf_files = sorted(SRC_DIR.glob("chunk_*.pdf"))
total = len(pdf_files)
converter = DocumentConverter()

print(f"Found {total} PDF chunks in {SRC_DIR}")
print(f"Output directory: {DST_DIR}")
print("=" * 60)

for idx, pdf_path in enumerate(pdf_files, start=1):
    base_name = pdf_path.stem
    md_path = DST_DIR / (base_name + ".md")

    # Skip chunk_001 and chunk_002 explicitly, plus any already done
    if base_name.startswith("chunk_001") or base_name.startswith("chunk_002"):
        print(f"[{idx}/{total}] SKIP (already processed): {pdf_path.name}")
        continue

    if md_path.exists():
        print(f"[{idx}/{total}] SKIP (markdown exists): {pdf_path.name}")
        continue

    print(f"[{idx}/{total}] PROCESSING: {pdf_path.name}")
    start = time.time()

    try:
        result = converter.convert(str(pdf_path))
        markdown_text = result.document.export_to_markdown()

        md_path.write_text(markdown_text, encoding="utf-8")
        elapsed = time.time() - start
        print(f"[{idx}/{total}] DONE ({elapsed:.1f}s): {md_path.name}")
    except Exception as e:
        elapsed = time.time() - start
        print(f"[{idx}/{total}] ERROR ({elapsed:.1f}s): {pdf_path.name} — {e}", file=sys.stderr)
        continue

print("=" * 60)
print("All chunks processed.")
