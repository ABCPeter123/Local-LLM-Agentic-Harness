# JARVIS performance

## December 21 tuning and reliability tests

The local tuning lab compared fresh server starts with manual application thermal
mode. The existing GPU protection remained in place. A wider prompt batch gave
about 2% faster requests in the short confirmation, but the real browser widget
trial took 37.4 seconds including checks versus 28.4 seconds with the current
settings. Both passed both browser trials. The default remains unchanged.
Smaller Q3 models were slower in the initial screen and lost accuracy. JSON
grammar alone produced valid shapes with wrong values on the tested tasks.

Focused tests now compile workspace source directly while retaining normal
library caches. On four paired runs of `test_jarvis_fast_math`, median elapsed
time fell from 1.58 to 0.71 seconds versus isolated Python caches. Same-timestamp,
same-size edits are covered by a regression test.

Explicit JSON schema requests use schema validation. Supported transaction
ledgers and active-record sorting are calculated directly from the supplied
values. More complex JSON answers can still be semantically wrong even when the
schema passes. Unsupported requests continue through the normal agent.

The bill-splitter end-to-end probe initially exposed a reassigned JavaScript
constant, incorrect cent and tip calculations, and an incorrect generated
test expectation. Browser evidence now triggers narrowly scoped repairs, and
explicit bill-split expectations are calculated from the entered values. The
latest fresh build passed JARVIS's three cases and four independent browser
cases in 50.97 seconds, including one automatic repair. Earlier fresh builds
failed. Logs are in `E:\LocalAI\jarvis-state\app-system-probe-20261221-010350-ad2cec`
and the earlier `app-system-probe-*` folders.

Run the comparisons from PowerShell with JARVIS stopped so the GPU is free
for the lab.

~~~powershell
Set-Location E:\LocalAI\Local-LLM-Agentic-Harness
python -B .\jarvis_tuning_lab.py --candidates base batch256 --rounds 2 --browser --thermal-mode manual
python -B .\jarvis_tuning_lab.py --candidates base --tasks contract contract_ledger records --rounds 2 --thermal-mode manual
python -B .\jarvis_app_system_probe.py --rounds 1 --thermal-mode manual
~~~

The lab saves settings, results, generated output, and a summary under
`E:\LocalAI\jarvis-state\tuning-lab-*`. Browser checks require the web
dependencies and Chrome or Edge. Manual mode disables JARVIS application
cooldowns and leaves native GPU protection unchanged.

The app probe builds a fresh bill splitter through the normal JARVIS workflow.
It runs four independent browser cases after JARVIS finishes and saves the
task, events, generated files, and timing under `jarvis-state/app-system-probe-*`.
Add `--open` to open the result after all independent cases pass.

## Matched speed and accuracy checks

The retained 33–40 tokens/s measurements used different prompts. In the latest
matched first merge request, MTP depth 2 with lookup decoded at 40.17 tokens/s
and took 4.58 seconds. Depth 1 with lookup took 4.91 seconds at 37.56 tokens/s.
Both passed six bounded merge checks. Repeating the same request warmed lookup
and increased the depth 1 rate to 73.85 tokens/s. The test cannot establish
that rate for fresh requests.

All tested configurations failed the ledger JSON accuracy check. Several
longer runs stopped at the 85 C guard. No new runtime profile qualified, so the
launcher retains its settings. Logs and the browser-tested widget results are
in `E:\LocalAI\jarvis-state\quality-probe-20261220-235944-1732dc` and
`quality-probe-20261220-235427-061ac3`.

The probe checks merge behavior with a bounded interpreter that never executes
generated Python. Unsupported syntax fails this benchmark check. It checks
widget behavior in a real browser and records request and checking times.
The probe can exit with status 1 when no configuration passes every check.

## Lookup and verified app reuse

On this GTX 1050 Ti, three copy-heavy file edits decoded at 95–130 tokens/s.
All six outputs across two lookup settings matched the expected files. Fresh
HTML, Python, JavaScript and prose samples decoded at 28–41 tokens/s. Warming
the lookup pool with a 19-second local source import gave no consistent gain.
The default lookup settings remain unchanged.

Longer drafts gave no consistent improvement on the three exact edits. With a 128-token
maximum and a 256-token batch, the edits measured 86–105 tokens/s. With a
256-token maximum and a 512-token batch, they measured 72–93 tokens/s. The
64-token default measured 99–104 tokens/s in the same run. All nine edits
matched exactly. Wider batches were needed to avoid a native server assertion.
The raw results are in `lookup-tuning-20261220-231755-28ac1b` under local state.

One related app experiment reached 84.7 tokens/s with a reference and 37.5
tokens/s without one. Both passed two browser cases after repair where needed.
Total task time was 28.3 and 41.2 seconds respectively. Full-file reference
generation was unreliable in additional integration attempts, so JARVIS uses
saved apps only for identical requests and reruns their browser checks.
The isolated exact-reuse test finished in 2.0 seconds with zero model calls.
New requests still use the normal model path.

The native lookup pool can reuse text that appeared in prompts or earlier
requests. Long accepted drafts explain why repeated source can decode quickly.
Novel text offers fewer matches. The [llama.cpp documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/speculative.md#n-gram-mod-ngram-mod)
describes the shared lookup pool. This custom runtime may differ from upstream.

The experiment scripts and log locations are described in JARVIS.md. Results
are single samples, with cooling and server startup excluded from task timings.

An additional Qwen3.5 0.8B draft model was slower on all three tested new
requests. The existing MTP setup measured 28–41 tokens/s, the GPU draft
14–30 tokens/s, and the CPU draft 6–12 tokens/s. The launcher remains unchanged.

## GTX 1050 Ti laptop measurements

On the i7-8750H laptop with 16 GB of system memory and a 4 GB GTX 1050 Ti,
the installed Qwen3.5-4B Q4_0 and PascalForge build decoded a reused-prefix coding
prompt at a median **39.3 tokens/s with MTP depth 2** and **25.5 tokens/s with MTP off**.
Median request times were 4.65 and 6.86 seconds across three runs. Both passed the
syntax and JSON smoke checks. Depth 4 and sustained prefill tests hit the existing
85 °C cutoff, so there is no comparable sustained result for those settings.

In one copy-heavy edit with 280 output tokens, MTP alone took 7.73 seconds,
prompt lookup alone took 3.17 seconds, and the combination took 3.13 seconds.
All three outputs matched the expected Python syntax tree. Prompt lookup reuses
repeated token sequences, so this result applies to a small edit with a lot of
copied text. The standard JARVIS launch uses prompt lookup alongside MTP.
Run `./start_jarvis.ps1 -Mobile -PromptLookup:$false` to compare against MTP alone.
[llama.cpp speculative decoding](https://github.com/ggml-org/llama.cpp/blob/master/docs/speculative.md#n-gram-mod-ngram-mod)

Two dashboard attempts spent about ten minutes repeating reads, edits, and script
runs. Building a report from an existing JSON file took 66 ms in an isolated JARVIS
session. The stock script fetched its six series and wrote the full report in 3.7
seconds in one run. Network time varies.

In a full browser trial with prompt lookup enabled, the local model ran the
existing stock generator with fresh data for six tickers. The script took 7.1
seconds, including the first interpreter lookup. The report was ready to open
33.1 seconds after submission and visible in the new tab at 33.5 seconds.
The chat response finished at 78.5 seconds after additional model and tool calls.
This trial started with JARVIS already running.

### Qwen4-35B-A3B coding distill

The smallest published pair is a 13.7 GB IQ2_XXS weight file plus an 11.5 GB
IQ4_NL engram table. Some of the table can be mapped from disk, but the laptop's
16 GB RAM and 4 GB VRAM leave little room for useful residency, runtime buffers,
and Windows. Exact resident usage depends on the runtime and memory placement.
The distill remains unmeasured on this laptop. [Model card](https://huggingface.co/banyohavlusu23/Qwen4-35B-A3B-Fable-5-Coding-Distilled-GGUF#two-files-required-quant--engram---ple-table)

Strata tested the same CPU and GPU with 48 GB of RAM and the base Unsloth
UD-IQ3_S model. Its short-context Python benchmark reported about 24 tokens/s
with two-token MTP. Use this as a reference for a possible secondary coding model.
It measures different weights, prompts, and an experimental runtime. [Strata measurements](https://github.com/SirDebugALot/Strata-Qwen3.6-35B-A3B-Pascal-Optimized#qwen4-results-on-a-4-gb-gtx-1050-ti-mobile)

If testing the 35B model on a higher-memory host, start with short context,
CPU-resident experts, and a small GPU cache for frequently used experts. Limit
prefill and KV sizes to leave room for the cache. Compare cold first-token time,
sustained decode, and a complete coding task. An expert cache can help when it
avoids PCIe transfers or CPU work. An oversized cache can crowd out other
allocations. [llama.cpp expert cache](https://github.com/ggml-org/llama.cpp/blob/master/docs/moe-cache.md)

## What the logs showed

The December 18 server logs showed roughly 30 generated tokens per second on the
GTX 1050 Ti. One recent request spent 5.74 seconds processing 1,917 prompt tokens
and 1.97 seconds generating 68 tokens. Another task made 1,071 search calls over
about 86 minutes. These observations vary by request and do not establish a new
speedup. Network searches were much faster than the model turns between them.

V23 reduces unnecessary model turns with bounded, reusable research results,
batch tools, focused tool selection, and evidence-based completion. It also
coalesces slot snapshots and avoids starting worker processes for small indexes.

## Techniques to measure

1. **Prompt reuse.** Keep the system message and tool schemas stable. Hybrid
   models can reuse only from suitable context checkpoints when a prompt changes.
   A larger RAM cache alone does not guarantee a cache hit. Compare prompt tokens,
   cached tokens and full request time.
2. **Speculative decoding.** The installed model has MTP support. Compare MTP off
   and several draft lengths using the same prompts. Acceptance and total latency
   matter. A larger draft can cost more than it saves.
3. **GPU offload and memory.** Compare supported GPU layer counts within the
   available VRAM. Q8 KV is already configured. Test alternative KV types only if
   the installed runtime supports them, and check output quality.
4. **Prefill tuning.** Compare batch size, physical batch size and CPU batch
   threads on realistic long prompts. Measure decode separately from prefill.
5. **Disk cache.** This installed build advertises slot snapshots but not native
   disk prompt cache. Slot snapshots preserve state across restarts. They can
   take several seconds and substantial disk space to write.

The benchmark requires exclusive access to the model GPU. Close the active
JARVIS server before running it. The existing server guard refuses to start when
another model occupies the GPU. No new temperature cutoff is enabled.

Run the normal profile benchmark from the repository with
`python -B jarvis_benchmark.py --modes auto throughput --runs 3`.
For a controlled runtime sweep, use
`python -B jarvis_benchmark.py --tune-runtime --depths 0 2 4 6 --runs 3 --save-profile runtime-profile.json`.
The sweep saves a passing winner only after the requested comparisons complete.
Start JARVIS with `python -B jarvis.py --runtime-profile runtime-profile.json`.
Additional options include `--gpu-layers`, `--threads`, `--batch-threads`,
`--batch-size`, `--checkpoint-step`, `--cache-reuse` and `--kv-types`.
The sweep compares one setting at a time. The code smoke check validates syntax
and structure only. Run your project tests to verify behavior.
Results depend on the model, runtime build, prompt, and hardware. Keep the best
quality-valid configuration only after measuring it on representative tasks.

## References

- [llama.cpp speculative decoding](https://github.com/ggml-org/llama.cpp/blob/master/docs/speculative.md)
- [llama.cpp server parameters and caching](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- [llama.cpp benchmark documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/llama-bench/README.md)
- [Unsloth Qwen3.5 4B MTP model card](https://huggingface.co/unsloth/Qwen3.5-4B-MTP-GGUF)
