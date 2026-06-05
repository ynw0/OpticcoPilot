"""Zemax Knowledge Learner — ingests Samples, Glasscat, and ZOS-API patterns.

Reads:
  - .zmx/.zos files → lens prescriptions, surfaces, glasses, performance
  - .agf files → glass catalog data (nd, Vd, density, cost)
  - Python ZOS-API examples → API usage patterns
  - PDF documentation → optical engineering knowledge

Stores in: data/learned/ directory as structured JSON + Markdown
"""

from __future__ import annotations
import json, os, re, structlog
from pathlib import Path
from typing import Any

logger = structlog.get_logger(__name__)


def learn_from_samples(samples_dir: str, output_dir: str = "data/learned") -> dict:
    """Ingest Zemax sample .zmx/.zos files into design library.
    
    Extracts: lens name, surfaces, glass types, EFL, F/#, FOV
    from each sample file's text content (ZMX files are text-based).
    
    Args:
        samples_dir: Path to Zemax Samples directory
        output_dir: Where to save learned designs
    
    Returns: {"files_processed": N, "designs_extracted": M}
    """
    samples_path = Path(samples_dir)
    output_path = Path(output_dir) / "sample_designs"
    output_path.mkdir(parents=True, exist_ok=True)
    
    designs = []
    zmx_files = list(samples_path.rglob("*.zmx")) + list(samples_path.rglob("*.zos"))
    
    for zfile in zmx_files:
        try:
            design = _parse_zmx_text(zfile)
            if design:
                designs.append(design)
        except Exception as e:
            logger.debug(f"Could not parse {zfile.name}: {e}")
    
    # Save extracted designs
    design_file = output_path / "extracted_designs.json"
    with open(design_file, 'w') as f:
        json.dump(designs, f, indent=2, default=str)
    
    # Generate Markdown summary
    summary_md = output_path / "design_catalog.md"
    with open(summary_md, 'w') as f:
        f.write("# Zemax Sample Design Catalog\n\n")
        f.write(f"Extracted from: {samples_dir}\n")
        f.write(f"Total designs: {len(designs)}\n\n")
        f.write("| Name | EFL | F/# | Elements | Type |\n")
        f.write("|------|-----|-----|----------|------|\n")
        for d in sorted(designs, key=lambda x: x.get('name', '')):
            f.write(f"| {d.get('name','?')} | {d.get('efl','?')} | {d.get('fno','?')} | {d.get('elements','?')} | {d.get('type','?')} |\n")
    
    logger.info(f"Learned {len(designs)} designs from {len(zmx_files)} sample files")
    return {"files_processed": len(zmx_files), "designs_extracted": len(designs)}


def _parse_zmx_text(filepath: Path) -> dict | None:
    """Parse a Zemax .zmx text file to extract design parameters."""
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception:
        return None
    
    design = {"name": filepath.stem, "source_file": str(filepath)}
    
    # Extract system name
    match = re.search(r'NAME\s+(.+)', content)
    if match:
        design["name"] = match.group(1).strip()
    
    # Extract EFL (effective focal length)  
    match = re.search(r'EFFL\s+([\d.]+)', content)
    if match:
        design["efl"] = float(match.group(1))
    
    # Extract surfaces with glass types
    surfaces = []
    glass_count = set()
    for match in re.finditer(r'SURF\s+(\d+).*?GLAS\s+(\S+)', content, re.DOTALL):
        surf_num = int(match.group(1))
        glass = match.group(2)
        if glass not in ('', '___', 'MIRROR'):
            surfaces.append({"surface": surf_num, "glass": glass})
            glass_count.add(glass)
    
    design["surfaces"] = surfaces
    design["glasses"] = list(glass_count)
    design["elements"] = len(surfaces) // 2  # Rough estimate
    design["type"] = _classify_lens_type(filepath.stem.lower())
    
    return design if surfaces else None


def _classify_lens_type(name: str) -> str:
    name_lower = name.lower()
    if 'cooke' in name_lower or 'triplet' in name_lower: return 'cooke_triplet'
    if 'double' in name_lower and 'gauss' in name_lower: return 'double_gauss'
    if 'tele' in name_lower and 'photo' in name_lower: return 'telephoto'
    if 'wide' in name_lower or 'fisheye' in name_lower: return 'wide_angle'
    if 'zoom' in name_lower: return 'zoom'
    if 'tessar' in name_lower: return 'tessar'
    if 'petzval' in name_lower: return 'petzval'
    return 'general'


def learn_from_glasscat(glasscat_dir: str, output_dir: str = "data/learned") -> dict:
    """Ingest .agf glass catalog files into structured glass database.
    
    AGF files contain: glass name, nd (refractive index), Vd (Abbe number),
    density, thermal expansion, cost, chemical properties.
    
    Args:
        glasscat_dir: Path to Zemax Glasscat directory
        output_dir: Where to save glass database
    """
    glasscat_path = Path(glasscat_dir)
    output_path = Path(output_dir) / "glass_database"
    output_path.mkdir(parents=True, exist_ok=True)
    
    all_glasses = []
    agf_files = list(glasscat_path.rglob("*.agf"))
    
    for afile in agf_files[:50]:  # Limit catalogs
        catalog_name = afile.stem
        glasses = _parse_agf_file(afile, catalog_name)
        all_glasses.extend(glasses)
    
    # Save as JSON database
    db_file = output_path / "glass_database.json"
    with open(db_file, 'w') as f:
        json.dump(all_glasses, f, indent=2)
    
    # Generate Markdown reference
    md_file = output_path / "glass_reference.md"
    with open(md_file, 'w') as f:
        f.write("# Glass Catalog Reference\n\n")
        f.write(f"Extracted from: {glasscat_dir}\n")
        f.write(f"Total glasses: {len(all_glasses)}\n\n")
        f.write("| Glass | nd | Vd | Density | Catalog |\n")
        f.write("|-------|-----|-----|---------|--------|\n")
        for g in sorted(all_glasses, key=lambda x: x.get('name', ''))[:100]:
            f.write(f"| {g.get('name','?')} | {g.get('nd','?')} | {g.get('vd','?')} | {g.get('density','?')} | {g.get('catalog','?')} |\n")
    
    logger.info(f"Learned {len(all_glasses)} glasses from {len(agf_files)} catalogs")
    return {"catalogs_processed": len(agf_files), "glasses_extracted": len(all_glasses)}


def _parse_agf_file(filepath: Path, catalog: str) -> list[dict]:
    """Parse an AGF (ASCII Glass File) to extract glass properties."""
    glasses = []
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()
    except Exception:
        return []
    
    # AGF format: NM <name>\nGC ...\nED <nd> <vd> <density>\n...
    current = {}
    for line in content.split('\n'):
        line = line.strip()
        if line.startswith('NM '):
            if current.get('name'):
                current['catalog'] = catalog
                glasses.append(current)
            current = {'name': line[3:].strip()}
        elif line.startswith('ED '):
            parts = line[3:].split()
            if len(parts) >= 3:
                current['nd'] = float(parts[0]) if parts[0] != '0' else None
                current['vd'] = float(parts[1]) if parts[1] != '0' else None
                current['density'] = float(parts[2]) if parts[2] != '0' else None
        elif line.startswith('CD '):
            current['code'] = line[3:].strip()
    
    if current.get('name'):
        current['catalog'] = catalog
        glasses.append(current)
    
    return [g for g in glasses if g.get('nd') and g.get('vd')]


def learn_zosapi_patterns(zosapi_examples_dir: str, output_dir: str = "data/learned") -> dict:
    """Analyze ZOS-API Python examples to extract API usage patterns.
    
    Learns: connection methods, surface operations, analysis calls,
    optimization patterns, error handling conventions.
    """
    examples_path = Path(zosapi_examples_dir)
    output_path = Path(output_dir) / "zosapi_patterns"
    output_path.mkdir(parents=True, exist_ok=True)
    
    patterns = {
        "connection": [],
        "surfaces": [],
        "analysis": [],
        "optimization": [],
        "data_extraction": [],
    }
    
    py_files = list(examples_path.rglob("*.py"))
    for pfile in py_files:
        try:
            with open(pfile, 'r', encoding='utf-8', errors='ignore') as f:
                code = f.read()
            
            # Extract API calls
            if 'CreateNewApplication' in code or 'ConnectAsExtension' in code:
                patterns["connection"].append(pfile.name)
            if 'GetSurfaceAt' in code or 'InsertNewSurfaceAt' in code:
                patterns["surfaces"].append(pfile.name)
            if 'New_FftMtf' in code or 'New_SpotDiagram' in code:
                patterns["analysis"].append(pfile.name)
            if 'OpenLocalOptimization' in code or 'OpenHammer' in code:
                patterns["optimization"].append(pfile.name)
            if 'reshape' in code or 'GetDataSeries' in code:
                patterns["data_extraction"].append(pfile.name)
        except Exception:
            pass
    
    # Save patterns
    with open(output_path / "api_patterns.json", 'w') as f:
        json.dump(patterns, f, indent=2)
    
    # Generate reference
    with open(output_path / "api_reference.md", 'w') as f:
        f.write("# ZOS-API Pattern Reference\n\n")
        f.write(f"Analyzed {len(py_files)} Python examples\n\n")
        for category, files in patterns.items():
            f.write(f"## {category.replace('_', ' ').title()} ({len(files)} examples)\n")
            for fn in files[:10]:
                f.write(f"- {fn}\n")
            f.write("\n")
    
    logger.info(f"Learned ZOS-API patterns from {len(py_files)} examples")
    return {"examples_analyzed": len(py_files), "categories": {k: len(v) for k, v in patterns.items()}}


def run_full_ingestion(samples_dir: str | None = None,
                       glasscat_dir: str | None = None,
                       zosapi_examples_dir: str | None = None,
                       output_dir: str = "data/learned") -> dict:
    """Run the complete knowledge ingestion pipeline.
    
    Automatically discovers paths from environment or Zemax installation.
    """
    results = {}
    
    # Auto-detect paths from environment
    if not samples_dir:
        samples_dir = os.environ.get("OPTICCOPILOT_ZEMAX__SAMPLES_DIR", "")
    if samples_dir and os.path.isdir(samples_dir):
        results["samples"] = learn_from_samples(samples_dir, output_dir)
    
    if not glasscat_dir:
        glasscat_dir = os.environ.get("OPTICCOPILOT_ZEMAX__GLASSCAT_DIR", "")
    if glasscat_dir and os.path.isdir(glasscat_dir):
        results["glasscat"] = learn_from_glasscat(glasscat_dir, output_dir)
    
    if not zosapi_examples_dir:
        # Try relative to project
        zosapi_examples_dir = "zemaxdocs/ZOS-API Sample Code/Python"
    if os.path.isdir(zosapi_examples_dir):
        results["zosapi"] = learn_zosapi_patterns(zosapi_examples_dir, output_dir)
    
    # Print summary
    print("\n" + "=" * 50)
    print("  Knowledge Ingestion Complete")
    print("=" * 50)
    for source, result in results.items():
        print(f"  {source}: {result}")
    print(f"  Output: {output_dir}/")
    
    return results


def learn_from_pdfs(pdf_dir: str, output_dir: str = "data/learned") -> dict:
    """Extract text from PDF documents into the knowledge base.
    
    Supports optical design textbooks, Zemax manuals, lens design references.
    Uses PyPDF2 or pdfplumber if available, falls back to basic extraction.
    
    Args:
        pdf_dir: Directory containing PDF files
        output_dir: Where to save extracted text
    """
    pdf_path = Path(pdf_dir)
    output_path = Path(output_dir) / "pdf_knowledge"
    output_path.mkdir(parents=True, exist_ok=True)
    
    extracted = []
    pdf_files = list(pdf_path.rglob("*.pdf")) if pdf_path.is_dir() else ([Path(pdf_dir)] if Path(pdf_dir).is_file() else [])
    
    for pf in pdf_files:
        try:
            text = _extract_pdf_text(pf)
            if text:
                # Save extracted text
                txt_file = output_path / f"{pf.stem}.txt"
                txt_file.write_text(text[:500000], encoding='utf-8')  # Cap at 500KB
                
                # Extract key optical design sections
                sections = _extract_optical_sections(text)
                sections_file = output_path / f"{pf.stem}_sections.json"
                with open(sections_file, 'w', encoding='utf-8') as f:
                    json.dump(sections, f, ensure_ascii=False, indent=2)
                
                extracted.append({
                    "file": pf.name,
                    "size_chars": len(text),
                    "sections_found": len(sections),
                })
        except Exception as e:
            logger.warning(f"Could not extract PDF {pf.name}: {e}")
    
    # Generate summary
    with open(output_path / "pdf_catalog.md", 'w', encoding='utf-8') as f:
        f.write("# PDF Knowledge Base\n\n")
        for e in extracted:
            f.write(f"- **{e['file']}**: {e['size_chars']:,} chars, {e['sections_found']} optical sections\n")
    
    logger.info(f"Extracted {len(extracted)} PDF documents")
    return {"pdfs_processed": len(pdf_files), "extracted": len(extracted)}


def _extract_pdf_text(filepath: Path) -> str:
    """Extract text from a PDF file. Tries multiple backends."""
    # Try PyPDF2 first
    try:
        from PyPDF2 import PdfReader
        reader = PdfReader(str(filepath))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"PyPDF2 failed for {filepath.name}: {e}")
    
    # Try pdfplumber
    try:
        import pdfplumber
        with pdfplumber.open(str(filepath)) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"pdfplumber failed for {filepath.name}: {e}")
    
    # Fallback: try reading raw text
    try:
        with open(filepath, 'rb') as f:
            raw = f.read()
        # Try to find text streams in PDF
        import re
        texts = []
        for match in re.finditer(rb'BT\s*(.*?)\s*ET', raw, re.DOTALL):
            text = match.group(1).decode('latin-1', errors='ignore')
            text = re.sub(r'\\([()])', r'\1', text)
            text = re.sub(r'\(([^)]*)\)', r'\1', text)
            text = re.sub(r'Tj|TJ|\'|\"', '', text)
            texts.append(text)
        return "\n".join(texts[:10000])  # Limit
    except Exception:
        pass
    
    return ""


def _extract_optical_sections(text: str) -> list[dict]:
    """Extract optical design relevant sections from text."""
    keywords = [
        "\u7126\u8ddd", "\u89c6\u573a", "\u76f8\u5bf9\u5b54\u5f84", "F\u6570", "F/#", "efl", "focal length",
        "\u7403\u5dee", "\u5f57\u5dee", "\u50cf\u6563", "\u573a\u66f2", "\u7578\u53d8", "\u8272\u5dee",
        "spherical", "coma", "astigmatism", "distortion",
        "\u4e09\u7247\u5f0f", "cooke", "triplet", "\u53cc\u9ad8\u65af", "double gauss",
        "\u8bc4\u4ef7\u51fd\u6570", "merit function", "\u4f18\u5316", "optimization",
        "\u73bb\u7483", "\u6298\u5c04\u7387", "\u963f\u8d1d", "nd", "vd", "glass",
        "\u516c\u5dee", "tolerance", "\u975e\u7403\u9762", "asphere",
        "\u521d\u59cb\u7ed3\u6784", "starting", "initial structure",
    ]
    
    sections = []
    paragraphs = [p for p in text.split('\n\n') if len(p) > 50]
    
    for kw in keywords:
        matches = [p[:500] for p in paragraphs if kw.lower() in p.lower()]
        if matches:
            sections.append({
                "keyword": kw,
                "count": len(matches),
                "samples": matches[:3],
            })
    
    return sections
