# JARVIS performance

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
