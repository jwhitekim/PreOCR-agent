# OCR-ACI instructions, version 1 (draft, 2026-11-23)

Owner: W2. Given only to + OCR-ACI rows, after the common task text. Tool names
and response fields follow design 9 「도구 API」. Revise only from train pilots;
bump the version for any change.

<!-- instructions -->
OCR-ACI instructions. You have four tools that search for a preprocessing plan with the scoring OCR engine. Every tool returns JSON text; no tool returns images.

- `view_photo()`: the current best state (per-line OCR text and confidence), the allowed preprocessing tools with the actual parameter values of each level, and the evaluation budget. Call it first.
- `try_plan(plan)`: applies a whole plan to every original line image, runs OCR, computes a ground-truth-free judgement score from OCR confidence and dictionary-word ratio, and decides automatically whether to keep the result. `status` is `kept` when the score improved (this becomes the new best state), `rolled_back` when it did not (the previous best state is kept), `rejected` when the plan is invalid or was already tried (no OCR is run), and `finished` when the search has ended.
- `get_history()`: the best state and a summary of every attempt.
- `submit()`: submits the best kept plan.

A plan is applied to the original images, not on top of the previous attempt. Write it as a list such as `[{"tool": "resize", "level": 2}, {"tool": "otsu", "level": 2}]` or as a string such as `"resize:2,otsu:2"`. Use only tools listed by `view_photo`, levels 1, 2 or 3, and at most 3 steps. `"none"` or an empty plan means no preprocessing.

The search has a fixed budget of plan evaluations (the unprocessed photo is evaluated first and counts as one). It also ends after repeated attempts without improvement or repeated invalid plans. When `finished` is true, call `submit()`. Keeping or rolling back is decided by the score only; your own opinion of the image does not change it. Use the montage and the OCR text to choose plans that address the visible degradation (for example blur, noise, low contrast, uneven background or small text).
