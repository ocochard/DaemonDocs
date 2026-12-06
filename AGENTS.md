# DaemonDocs — for AI agent

**Before editing `generate-doc.py`, read `CODE_MAP.md` in this
directory.** It points to the load-bearing functions and the
"where do I add X?" patterns. Don't re-derive the structure with
Explore — the map is faster and more accurate.

**Before changing pipeline behavior** (writer prompt, reviewer
prompt, run_chapter ordering, fact-check), also read the
"Pipeline quality issues observed in real runs" section of
`FUTURE_IMPROVEMENTS.md`. Several "obvious" changes have been
tried and broke specific things; the post-mortems are there.

**Execution:** the script runs from this host. The repo,
`~/freebsd-src`, `~/freebsd-doc`, and `~/books` all live here. LLMs
are remote llama-servers — used purely as compute, no repo / source
tree / script there:

- `framework`  → `$FW_URL`
- `framework2` → `$FW2_URL`
- `zbook`  → `$ZBOOK_URL`

This is a public repo, so the LAN addresses are not written down here.
They are in the operator's global `~/.claude/CLAUDE.md` under "Host →
LAN endpoints"; substitute from there, or read them off a running
job with `pgrep -lf runner.sh`.

Set `OPENAI_BASE_URL` to one of those and `OPENAI_MODEL` to the alias the
endpoint actually serves (see below). Do not SSH into the endpoints to
launch jobs. See `CODE_MAP.md` "Execution topology."

**Each recipe has its own alias, so `curl -s <endpoint>/models` does
identify what is loaded.** The launcher (`llmsrv.sh`, outside this repo)
has two models (`MODEL=`), each with or without its MTP draft head
(`SPEC=`), and the alias is one-to-one with the pair:

| `MODEL` | weights | alias (`SPEC=1`, default) | alias (`SPEC=0`) |
|---|---|---|---|
| `qwen4` (default) | ggml-org Qwen4-35B-A3B **Q8_0** MoE + Q8_0 sidecar MTP head | `Qwen4-35B-A3B-Q8_0-MTP` | `Qwen4-35B-A3B-Q8_0` |
| `flashnext` | unsloth Qwen3.8-Flash-Next 125B/6B-active MoE, UD-IQ3_XXS + Q8_0 MTP head | `Qwen3.8-Flash-Next-UD-IQ3_XXS-v3.1-MTP` | `Qwen3.8-Flash-Next-UD-IQ3_XXS-v3.1` |

`SPEC=0` is the same weights with the draft head dropped, so it is the
spec-off fallback for either model. As of 2026-12-06 all three endpoints
serve `Qwen4-35B-A3B-Q8_0-MTP`.

**The pipeline has not been measured on the MoE models.** Every
calibration in this file and in `FUTURE_IMPROVEMENTS.md` (MTP
acceptance, reasoning on vs off, step and token budgets) was taken on
the earlier dense Qwen3.8-27B, and the last MoE regen on the AI-doc
branch (Qwen3.6-35B-A3B) was committed as "too much hallucinations".
Run a canary of a few chapters on a new model before a full regen.

**You normally do not set `MODEL_ALIAS`.** `scripts/regen-runner.sh`
resolves it from the endpoint's own `/v1/models` at startup
(the `resolve_alias` block in `scripts/regen-runner.sh`) and logs which
source it used as
`model_alias=<alias>(endpoint|env|fallback-literal)`. Setting
`MODEL_ALIAS` explicitly still wins, and is only needed to force a
mismatch deliberately. Resolution happens once at startup, so an
endpoint restarted onto another model mid-run keeps receiving the
stale alias; the log line is where that shows up.

Earlier revisions of this file claimed the two recipes deliberately
shared one alias. They never did; that guidance was wrong and is the
reason `curl /models` was previously described as non-diagnostic.

**The runner is deployed, not run from this repo.** `scripts/regen-runner.sh`
is the source of truth; the copy that actually executes lives in the
queue directory as `runner.sh`. They silently diverged in both directions
once before, so the deployed copy ran without alias resolution while this
repo said it had it. Deploy with `deploy-runner.sh` in the queue dir,
which refuses to swap while a runner is alive — overwriting the script a
running `sh` is mid-way through makes it execute garbage.

Because the deployed copy sits outside the checkout, it cannot derive the
repo root from its own location: **launch it with `DAEMONDOCS_DIR` set**.
Run from `scripts/` in a checkout it resolves the root itself and needs
nothing. Either way it refuses to start unless the resolved directory
holds `generate-doc.py`, and the startup log records which it used as
`repo=<path>(env|script-relative)`.

The MTP draft path had a **known fault on `framework`
(FreeBSD/Mesa 26)**: a 2026-08-15 bench recorded a RADV GPUVM fault in
the `draft-mtp` dispatch path on a coin-flip of cold starts, where a
dead load makes throughput *worse* than spec-off. It reproduced with an
unrelated model, so it tracks the MTP code path rather than any one
GGUF, and it was clean on Ubuntu/Mesa 25. **It did not reproduce on
2026-09-03** (numbers below), on one cold start with a clean `dmesg`.
The original was intermittent, so one clean start is evidence, not
proof: re-read `/metrics` after a restart before trusting it.

**Neither `/props` nor `/v1/models` can confirm MTP is live** — both
report only the target model, never the draft head. The speculative
counters in `/metrics` are the only proof, and only after real
decoding: generate a few tokens, then read
`llamacpp:spec_decode_num_draft_tokens_total` and
`..._accepted_tokens_total`. Requires the server to run with
`--metrics`. Interpretation:

- `draft_tokens_total 0` → MTP is not loaded at all.
- `draft > 0, accepted 0` → the FreeBSD dead load. Restart, check
  `dmesg | grep gfxhub`, and restart with `SPEC=0` if it recurs.
- both nonzero → live. Measured 2026-09-03 on the earlier Qwen3.8-27B
  Q8/Q8 pairing, against ~34% for the 2026-08-15 Q4 pairing (not yet
  re-measured on `qwen4`, which runs the head at `--spec-draft-n-max 2`):

  | endpoint | draft | accepted | acceptance | drafts | per-position |
  |---|---|---|---|---|---|
  | `framework` | 62 | 43 | **69.4%** | 16 | 14/11/10/8 |
  | `framework2` | 44 | 33 | **75.0%** | 11 | 10/9/7/7 |

  Small samples; the 69 vs 75 gap is noise. What matters is that both
  are far above the Q4 baseline and both decay monotonically across
  draft positions, which is what a healthy draft head looks like.

Reading the server's argv, log, or HTTP endpoints is read-only
inspection, not "launching a job", and is fine.

**The model is a reasoning model** and both agents keep reasoning
enabled (the measurement below was on Qwen3.8-27B). Do not "optimize" it away: it is ~3x faster per call and far
more expensive per chapter, because the writer substitutes tool calls
for deliberation and stops converging (with thinking off it hit
`max_steps` twice and called one symbol 24 times; with it on, zero and
never above 2x). The post-mortem is in `FUTURE_IMPROVEMENTS.md`.

**Tests:** `tests/run_all.sh` runs every suite (standalone scripts, no
pytest; it picks up `.venv/bin/python`). Run it after any change to
`generate-doc.py` or `scripts/regen-runner.sh`. With three endpoints,
up to three runners share `SRC_ROOT` and `INDEX_DIR`; `_shared_lock` in
`generate-doc.py` serializes the corpus, index and README writes, so a
new writer to any shared file must take it too.

**Do not commit or push.** The user manages git themselves.
Suggest commit messages as text only.
