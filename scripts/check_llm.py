"""Try chat models with the LLM key from .env and report which respond, and how fast.

Usage (from the repository root):
    python scripts/check_llm.py gemini-2.5-flash-lite gemini-3.5-flash-lite
With no model names it tests LLM_MODEL from .env.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.errors import ExternalServiceError  # noqa: E402
from app.genai.providers.llm import get_llm  # noqa: E402

llm = get_llm()
if llm is None:
    raise SystemExit("LLM is in mock mode: set LLM_PROVIDER and LLM_API_KEY in .env")
llm.timeout = 45          # give up on a model after 45 s
llm.RETRY_DELAYS = ()     # test each model once, without retries

for model in sys.argv[1:] or [llm.model]:
    llm.model = model
    start = time.time()
    try:
        out = llm.complete("You are helpful.", [{"role": "user", "content": "Reply with exactly: TRACE OK"}],
                           max_tokens=2000)
        print(f"OK    {model:28s} {time.time() - start:5.1f}s  -> {out.strip()[:60]!r}")
    except ExternalServiceError as exc:
        print(f"FAIL  {model:28s} {time.time() - start:5.1f}s  -> {str(exc)[:160]}")