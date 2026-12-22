"""Application entrypoint launching the FastAPI REST API + Gradio Dashboard."""
import argparse
import os
import shutil
from pathlib import Path

import uvicorn

from api.app import create_full_app
from config import load_config, resolve_path


def _build_app():
    """Build the FastAPI + Gradio app, redirecting writable paths to /tmp on Vercel."""
    if os.environ.get("VERCEL"):
        cfg = load_config()
        tmp_root = Path("/tmp/crisis_sop")
        tmp_db = tmp_root / "crisis_sop.db"
        tmp_outputs = tmp_root / "outputs"
        tmp_ai_log = tmp_root / "ai_interaction_log"
        tmp_root.mkdir(parents=True, exist_ok=True)
        src_db = resolve_path(cfg["paths"]["db"])
        if not tmp_db.exists() and src_db.exists():
            shutil.copyfile(src_db, tmp_db)
        cfg["paths"]["db"] = str(tmp_db)
        cfg["paths"]["outputs"] = str(tmp_outputs)
        cfg["paths"]["ai_log"] = str(tmp_ai_log)
        return create_full_app(config=cfg, db_path=tmp_db, output_root=tmp_outputs)
    return create_full_app()


app = _build_app()


def main():
    parser = argparse.ArgumentParser(description="Crisis SOP Pipeline Web Application")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
