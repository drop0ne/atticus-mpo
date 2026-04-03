# TEST_MATRIX.md — ATTICUS

## Gate results (verified in this environment)

| Gate | Command | Result |
|---|---|---|
| Install | `python -m pip install -e '.[dev]'` | **Passed** |
| Tests | `pytest -qq` | **550 passed** |
| Compile | `python -m compileall core persistence providers plugins services ui tests main.py __init__.py` | **Passed** |
| Lint | `ruff check .` | **0 errors** |
| Type check | `mypy .` | **0 errors, 44 source files** |

## Patch scope snapshot (v4.6.2)

| Area | Status |
|---|---|
| OpenAI catalog filtering | Live and cached OpenAI model catalogs now preserve API metadata and exclude non-chat models from the UI dropdown |
| OpenAI cache format | `model_cache.json` upgraded to schema v2 for richer model metadata, while schema v1 remains readable |
| Gemini default model | Blank/fallback Gemini selections resolve to `gemini-2.5-flash` |
| Gemini system instructions | Provider passes system prompt via `GenerateContentConfig(system_instruction=...)` |
| Gemini contents payload | Provider now sends structured conversation history instead of the Atticus bridge envelope string |
| Regression coverage | Added OpenAI cache/filter tests and Gemini payload/default-model tests |

## Outstanding operator-side check

| Check | Status |
|---|---|
| Windows default-audio TTS smoke test | **Pending operator confirmation on the MP3 playback path** |
