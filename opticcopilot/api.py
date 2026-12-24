import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from .agent import run_agent
from .engines import cases, load_source
from .model import Lens, Model
from .tools import INDEPENDENT_TOOLS, TOOLS, execute

root = Path(__file__).parent
app = FastAPI(title="OpticcoPilot")


class Request(Model):
    lens: Lens | None = None
    args: dict = Field(default_factory=dict)


class Task(Model):
    lens: Lens | None = None
    task: str = Field(pattern=r"\S")


@app.get("/api/start")
def start():
    return {
        "lens": Lens.model_validate_json(
            (root / "double_gauss.json").read_text("utf8")
        ),
        "cases": [c["name"] for c in cases()],
        "model": os.getenv("OPTIC_MODEL") if os.getenv("OPTIC_LLM_URL") else None,
    }


@app.post("/api/validate")
def validate(lens: Lens):
    return lens


@app.get("/api/tools")
def schemas():
    return {
        k: {
            "description": v[1],
            "parameters": v[0].model_json_schema(),
            "requires_lens": k not in INDEPENDENT_TOOLS,
        }
        for k, v in TOOLS.items()
    }


@app.get("/api/source/{key}")
def source(key: str):
    try:
        return load_source(key)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/tool/{name}")
def tool(name: str, body: Request):
    if name not in TOOLS:
        raise HTTPException(404, "没有该工具。")
    try:
        return execute(name, body.args, body.lens, detail=True)
    except (ValueError, ArithmeticError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/agent")
def agent(body: Task):
    import httpx

    try:
        return run_agent(body.lens, body.task)
    except httpx.HTTPError as exc:
        raise HTTPException(502, str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc


app.mount("/", StaticFiles(directory=root / "static", html=True))


def main():
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765)


if __name__ == "__main__":
    main()
