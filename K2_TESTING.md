# K2 model testing

JARVIS still defaults to Qwen. Freefall needs the Qwen vision model. Selecting K2 starts standard JARVIS without Freefall. To try K2 with prompt lookup, close any running JARVIS session first, then run

```powershell
Set-Location E:\LocalAI\Local-LLM-Agentic-Harness
.\start_jarvis.ps1 -K2
```

Use `-K2 -PromptLookup:$false` to test without lookup. Use `.\start_jarvis.ps1` with no model options to return to Qwen. The `-K2` option selects the installed K2 GGUF, requests 99 GPU layers, and uses an 8192-token context. Only one model server can use the configured GPU and port at a time.

To compare actual JARVIS tasks, close JARVIS and choose a new output directory outside the checkout

```powershell
python -B jarvis_model_comparison.py --output E:\LocalAI\jarvis-state\k2-comparison-manual --rounds 2 --models qwen k2 k2-lookup --tasks repair bill minesweeper --context 8192 --budget 160
```

The comparison preserves per-task reports, tool events, generated files and browser results in the output directory. Browser checks run headlessly. A pass requires the task result and independent checks to agree. The budget is per task and startup and verification can add time. Reported decode rates use completed server requests and exclude unfinished requests. Generated code runs with your Windows permissions, so use a trusted test environment.

## December 21, 2026 results

On the local GTX 1050 Ti, K2 with lookup passed both live bill-splitter repeats. JARVIS took 65.75 and 53.39 seconds before independent checks. Qwen's two live repeats failed. Later verification fixes made both saved Qwen drafts pass in an offline browser replay. Those fixes have not been confirmed in a new live comparison.

K2 and Qwen both passed the focused code-repair test after the verification-loop fix. Both failed the custom Minesweeper test. K2's completed-request decode rate in the bill repeats was about 23 tokens per second. Qwen's was about 38–49 tokens per second. These small samples do not establish a better general default.

The detailed logs and generated files are under `E:\LocalAI\jarvis-state\k2-integration-20261221` on the test machine. Qwen remains the default. Use `-K2` to try the alternative.
