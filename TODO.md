============================================================
OPTICCOPILOT_MASTER_IMPLEMENTATION_SPEC_v1
FULL AI-DRIVEN OPTICAL ENGINEERING COPILOT SPECIFICATION
FOR OPENCODE / OPENCLAW / HERMES / MCP AGENTS
============================================================

############################################################
# 0. PROJECT OVERVIEW
############################################################

Project Name:
OpticCopilot

Goal:
Build a fully AI-driven optical engineering copilot system for
ANSYS Zemax OpticStudio 2024 R2.

The system must support:

- AI optical design
- AI lens optimization
- AI optical analysis
- AI report generation
- AI knowledge retrieval
- AI-driven Zemax automation
- Multi-agent orchestration
- MCP tools
- Skills system
- Local/offline deployment

The system should behave like:

“Cursor for Optical Engineering”

############################################################
# 1. ABSOLUTE CORE PRINCIPLE
############################################################

DO NOT:
- use OCR
- click GUI buttons
- automate mouse movement
- automate keyboard shortcuts

NEVER:
AI -> GUI automation -> Zemax

CORRECT ARCHITECTURE:

AI
↓
Tool Calling / MCP / Skills
↓
Python Wrapper
↓
ZOS-API
↓
ANSYS Zemax OpticStudio 2024 R2

AI is NOT allowed to directly control the GUI.

All Zemax operations MUST go through ZOS-API.

############################################################
# 2. FINAL TARGET CAPABILITIES
############################################################

The final system MUST support:

============================================================
2.1 Natural Language Lens Design
============================================================

User Input Example:

"Design a:
- 8mm focal length
- F2.0
- 120 degree FOV
- CRA < 28 degree
- 1/1.8 inch sensor"

System Automatically:
- chooses lens form
- creates Zemax system
- inserts surfaces
- sets glasses
- sets aperture
- builds merit function
- optimizes system
- runs analyses
- generates report
- saves project versions

============================================================
2.2 AI Optimization
============================================================

User Input Example:

"Improve edge MTF"
"Reduce distortion"
"Reduce CRA"
"Reduce field curvature"

System Automatically:
- analyzes current system
- identifies likely causes
- modifies merit function
- adjusts optimization strategy
- runs optimization
- compares before/after results

============================================================
2.3 AI Analysis
============================================================

User Input Example:

"Why is edge MTF low?"

System Automatically:
- runs MTF
- runs spot diagram
- runs ray fan
- runs field curvature
- runs Seidel analysis
- identifies dominant aberrations
- generates engineering explanation

============================================================
2.4 AI Knowledge Assistance
============================================================

User Input Example:

"What are common ways to reduce CRA in wide-angle lenses?"

System Automatically:
- searches knowledge base
- retrieves optical design rules
- retrieves similar Zemax cases
- summarizes engineering practices

############################################################
# 3. HIGH LEVEL SYSTEM ARCHITECTURE
############################################################

============================================================
3.1 LLM Layer
============================================================

Supported Models:

- GPT-5.5
- DeepSeek-V4
- Qwen3.6
- MiniMax-M2.7

Requirements:
- strong tool calling
- long context
- reasoning capability
- planning capability

============================================================
3.2 Agent Layer
============================================================

Required Agents:

1. Planner Agent
2. Lens Architect Agent
3. Zemax Operator Agent
4. Optimization Agent
5. Analysis Agent
6. Knowledge Agent
7. Report Agent
8. Review Agent

============================================================
3.3 Tool Layer
============================================================

Required Tool Categories:

- Lens creation tools
- Zemax system tools
- Analysis tools
- Optimization tools
- Knowledge tools
- Reporting tools

============================================================
3.4 Zemax API Layer
============================================================

Must use:
- ZOS-API
- Python.NET
- OpticStudio API

============================================================
3.5 Knowledge Layer
============================================================

Must include:
- books
- patents
- Zemax examples
- lens design cases
- merit function templates
- optical engineering experience

============================================================
3.6 UI Layer
============================================================

Must support:
- Web UI
- MCP
- VSCode
- OpenClaw
- opencode
- Hermes

############################################################
# 4. REQUIRED PROJECT STRUCTURE
############################################################

OpticCopilot/
  README.md

  docs/
  configs/
  scripts/
  docker/

  opticcopilot/
    __init__.py

    core/
    zemax/
    tools/
    agents/
    skills/
    knowledge/
    reports/
    api/
    web/
    tests/

  data/
    raw_books/
    raw_papers/
    raw_patents/
    raw_zemax_cases/
    processed/
    vector_store/
    lens_cases/
    merit_templates/
    outputs/

  examples/

############################################################
# 5. PHASE 1 - PROJECT INITIALIZATION
############################################################

============================================================
5.1 Create Initial Project
============================================================

Tasks:
- initialize Python project
- create requirements.txt
- create pyproject.toml
- configure logging
- configure environment loader
- configure settings system

============================================================
5.2 Create Documentation
============================================================

Required files:

docs/architecture.md
docs/zemax_api_setup.md
docs/knowledge_pipeline.md
docs/agent_design.md
docs/tool_schema.md
docs/offline_deployment.md

############################################################
# 6. PHASE 2 - ZEMAX API INTEGRATION
############################################################

============================================================
6.1 Environment Detection
============================================================

Create:

scripts/check_zemax_env.py

Must detect:
- OpticStudio installation
- ZOS-API DLL path
- Python.NET availability
- License availability
- .NET runtime
- API compatibility

Must generate:
- JSON report
- console summary

============================================================
6.2 Zemax Connection Module
============================================================

Create:

opticcopilot/zemax/connection.py

Required functions:

connect_zemax()
disconnect_zemax()
new_system()
open_system(path)
save_system(path)
close_system()
get_primary_system()

Support:
- Standalone mode
- Interactive Extension mode

============================================================
6.3 Zemax System Manipulation
============================================================

Create:

opticcopilot/zemax/system.py
opticcopilot/zemax/surfaces.py
opticcopilot/zemax/fields.py
opticcopilot/zemax/wavelengths.py
opticcopilot/zemax/aperture.py
opticcopilot/zemax/materials.py

Required capabilities:

- set units
- add surface
- delete surface
- insert stop
- set radius
- set thickness
- set glass
- set semi-diameter
- set conic
- set asphere
- set variables
- set solves
- set wavelengths
- set fields
- set aperture
- set system title

############################################################
# 7. PHASE 3 - ANALYSIS TOOLS
############################################################

Create:

opticcopilot/zemax/analysis.py

Must support:

============================================================
7.1 Spot Diagram
============================================================

run_spot_diagram()

============================================================
7.2 MTF
============================================================

run_mtf()

============================================================
7.3 Ray Fan
============================================================

run_ray_fan()

============================================================
7.4 Field Curvature
============================================================

run_field_curvature()

============================================================
7.5 Distortion
============================================================

run_distortion()

============================================================
7.6 Wavefront
============================================================

run_wavefront()

============================================================
7.7 Seidel Aberration
============================================================

run_seidel()

============================================================
7.8 Relative Illumination
============================================================

run_relative_illumination()

============================================================
7.9 CRA Analysis
============================================================

run_cra_analysis()

Each analysis must:
- save image
- save raw data
- return structured JSON
- support automated execution

############################################################
# 8. PHASE 4 - RESULT PARSING
############################################################

Create:

opticcopilot/zemax/parsers.py

Must parse:

- EFL
- F-number
- TTL
- CRA
- distortion
- RMS spot
- MTF
- field performance
- chief ray angle
- image height

Return standardized JSON.

############################################################
# 9. PHASE 5 - MERIT FUNCTION ENGINE
############################################################

============================================================
9.1 Merit Template Library
============================================================

Create:

data/merit_templates/

Required templates:

- wide_angle.json
- telephoto.json
- double_gauss.json
- cooke_triplet.json
- mobile_lens.json
- low_distortion.json
- high_mtf.json
- cra_control.json
- compact_ttl.json

============================================================
9.2 Merit Function Generator
============================================================

Create:

opticcopilot/zemax/merit.py

Required function:

build_merit_function(system, template, constraints)

Supported constraints:
- EFL
- F-number
- TTL
- BFL
- MTF
- RMS spot
- distortion
- CRA
- field curvature
- chief ray height
- glass constraints

############################################################
# 10. PHASE 6 - OPTIMIZATION ENGINE
############################################################

Create:

opticcopilot/zemax/optimizer.py

Required capabilities:

============================================================
10.1 Local Optimization
============================================================

run_local_optimization()

============================================================
10.2 Hammer Optimization
============================================================

run_hammer_optimization()

============================================================
10.3 Global Search
============================================================

run_global_search()

============================================================
10.4 Automatic Optimization Loop
============================================================

Create:

opticcopilot/core/optimization_loop.py

Workflow:

Analyze current system
↓
Find dominant issue
↓
Modify variables
↓
Modify merit weights
↓
Run optimization
↓
Re-analyze
↓
Compare results
↓
Save best version

############################################################
# 11. PHASE 7 - KNOWLEDGE INGESTION
############################################################

============================================================
11.1 Source Collection
============================================================

Create:

scripts/collect_optics_sources.py

Collect:
- books
- Zemax examples
- patents
- papers
- optical engineering notes
- public lens examples

DO NOT illegally download copyrighted content.

============================================================
11.2 Document Parsing
============================================================

Create:

opticcopilot/knowledge/ingest.py

Must support:
- PDF
- DOCX
- TXT
- HTML
- Markdown
- ZMX
- ZAR
- CSV
- XLSX

Must extract:
- titles
- formulas
- tables
- optical rules
- optimization flows
- lens prescriptions

############################################################
# 12. PHASE 8 - KNOWLEDGE STRUCTURING
############################################################

Create:

opticcopilot/knowledge/structure.py

Knowledge categories:

knowledge/
  fundamentals/
  aberrations/
  lens_forms/
  optimization/
  tolerancing/
  zemax_usage/
  design_recipes/
  case_studies/

Each entry format:

{
  "title": "",
  "category": "",
  "source": "",
  "problem": "",
  "principle": "",
  "design_rule": "",
  "zemax_action": "",
  "example": "",
  "limitations": "",
  "related_tools": []
}

############################################################
# 13. PHASE 9 - VECTOR KNOWLEDGE BASE
############################################################

Create:

opticcopilot/knowledge/vector_store.py

Must support:
- FAISS
- Chroma
- SQLite FTS

Functions:
- index_documents()
- search_knowledge()
- retrieve_similar_cases()

############################################################
# 14. PHASE 10 - LENS CASE LIBRARY
############################################################

Create:

data/lens_cases/

Required categories:

- cooke_triplet/
- double_gauss/
- wide_angle/
- telephoto/
- fisheye/
- relay/
- microscope/
- mobile_camera/

Each case must include:

case.json
system.zmx
prescription.csv
merit.json
analysis_before.json
analysis_after.json
report.md

############################################################
# 15. PHASE 11 - TOOL SYSTEM
############################################################

Create:

opticcopilot/tools/schemas.py
opticcopilot/tools/optic_tools.py

Required tools:

create_lens_system
open_lens_file
save_lens_file
analyze_lens
optimize_lens
build_merit_function
scan_parameter
compare_versions
generate_report
search_optical_knowledge
recommend_lens_form

All tools must:
- use JSON I/O
- validate schema
- support logging
- support error handling

############################################################
# 16. PHASE 12 - MCP SERVER
############################################################

Create:

opticcopilot/api/mcp_server.py

Required MCP tools:

optic_create_system
optic_open_file
optic_analyze
optic_optimize
optic_build_merit
optic_scan
optic_report
optic_search_knowledge

Also create:

configs/mcp_config_example.json

Support:
- Claude Desktop
- Cursor
- OpenClaw
- opencode
- VSCode
- Hermes

############################################################
# 17. PHASE 13 - SKILLS SYSTEM
############################################################

Create:

opticcopilot/skills/

Required skills:

lens_design.md
zemax_api.md
merit_function.md
optical_analysis.md
optimization_strategy.md
tolerancing.md
report_generation.md

Each skill must include:
- purpose
- workflow
- examples
- tool usage
- limitations
- failure handling

############################################################
# 18. PHASE 14 - AGENT SYSTEM
############################################################

Create:

opticcopilot/agents/

Required agents:

planner_agent.py
lens_architect_agent.py
zemax_operator_agent.py
optimization_agent.py
analysis_agent.py
knowledge_agent.py
report_agent.py
review_agent.py

============================================================
18.1 Planner Agent
============================================================

Responsibilities:
- understand user goals
- split tasks
- define workflow

============================================================
18.2 Lens Architect Agent
============================================================

Responsibilities:
- select lens form
- choose starting structure
- recommend optical topology

============================================================
18.3 Zemax Operator Agent
============================================================

Responsibilities:
- execute API calls
- manage Zemax operations

============================================================
18.4 Optimization Agent
============================================================

Responsibilities:
- build merit functions
- adjust weights
- choose optimization strategy

============================================================
18.5 Analysis Agent
============================================================

Responsibilities:
- interpret optical performance
- identify dominant aberrations

============================================================
18.6 Knowledge Agent
============================================================

Responsibilities:
- search knowledge base
- retrieve similar designs

============================================================
18.7 Report Agent
============================================================

Responsibilities:
- generate engineering reports

============================================================
18.8 Review Agent
============================================================

Responsibilities:
- verify design goals
- identify unresolved issues

############################################################
# 19. PHASE 15 - WEB SYSTEM
############################################################

============================================================
19.1 Backend
============================================================

Create:

opticcopilot/api/server.py

Endpoints:

POST /chat
POST /design
POST /analyze
POST /optimize
POST /report
GET /projects
GET /outputs

============================================================
19.2 Frontend
============================================================

Create:

opticcopilot/web/

Required features:
- chat UI
- project manager
- MTF viewer
- spot viewer
- optimization history
- report preview

############################################################
# 20. PHASE 16 - REPORT SYSTEM
############################################################

Create:

opticcopilot/reports/generator.py

Must generate:
- Markdown
- HTML
- PDF

Reports must include:
- requirements
- lens structure
- optimization history
- prescription
- MTF
- spot
- distortion
- CRA
- engineering analysis
- next-step recommendations

############################################################
# 21. PHASE 17 - DOE & PARAMETER SCAN
############################################################

Create:

opticcopilot/zemax/scan.py

Must support:
- radius scan
- thickness scan
- glass replacement scan
- stop position scan
- asphere scan

Outputs:
- CSV
- plots
- optimal values
- engineering summary

############################################################
# 22. PHASE 18 - VERSION CONTROL
############################################################

Create:

opticcopilot/core/versioning.py

Must automatically save:
- zmx versions
- reports
- analyses
- optimization history

############################################################
# 23. PHASE 19 - TESTING
############################################################

Create:

opticcopilot/tests/

Must test:
- Zemax connection
- system creation
- analysis execution
- optimization
- report generation
- MCP tools
- agents

############################################################
# 24. PHASE 20 - OFFLINE DEPLOYMENT
############################################################

Create:

docker/
  Dockerfile
  docker-compose.yml
  offline_install.sh

============================================================
24.1 Windows Zemax Worker
============================================================

Create:

opticcopilot/api/zemax_worker.py

Windows machine hosts Zemax.

Linux AI server communicates through:
- HTTP
- MCP
- RPC

Endpoints:
- /open
- /save
- /analyze
- /optimize
- /build_merit

############################################################
# 25. MVP PRIORITY
############################################################

DO NOT build full UI first.

FIRST BUILD MVP:

1. Connect Zemax
2. Create Cooke Triplet
3. Set wavelength
4. Set field
5. Set aperture
6. Build simple merit
7. Run local optimization
8. Run MTF
9. Run spot diagram
10. Generate Markdown report

############################################################
# 26. MVP ACCEPTANCE TEST
############################################################

User Input:

"Design a 50mm F4 Cooke Triplet"

System must:
- create lens
- optimize
- analyze
- save zmx
- generate report

############################################################
# 27. ABSOLUTE DO NOTS
############################################################

DO NOT:
- use GUI clicking
- fake API calls
- skip logging
- skip versioning
- rely only on RAG
- ignore Zemax API
- generate fake analysis
- pretend optimization happened

############################################################
# 28. FINAL DELIVERABLES
############################################################

Must deliver:

1. Working OpticCopilot system
2. Zemax API integration
3. MCP server
4. Skills system
5. Agent system
6. Knowledge base
7. Lens case library
8. Optimization engine
9. Analysis engine
10. Report generator
11. Web UI
12. Offline deployment
13. Tests
14. Example projects

############################################################
# END
############################################################