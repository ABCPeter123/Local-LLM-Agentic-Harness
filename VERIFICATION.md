# Verification

Run checks from this directory before committing and pushing changes.

```powershell
python -B jarvis_ci.py static
python -B jarvis_ci.py integration
python -B jarvis_ci.py prompts
python -B jarvis_ci.py full
```

Each level includes the earlier levels. Static parses Python and checks tool registration. It does not connect to live tools or prove that the microphone, GPU, network, accounts or model are ready. Integration tests tool coordination, locking, cancellation and task outcomes. Prompt tests exercise mode changes and multi-step requests with simulated services. Full runs the complete JARVIS Python regression suite and browser-facing JavaScript tests. GitHub Actions runs these checks for pushes and pull requests.

Simulated tests do not establish that a real model, microphone or desktop works. Before reporting a hardware or live service change as verified, run the affected workflow against the real local setup and describe any parts that were not exercised. Do not record credentials, private messages, microphone audio or screenshots in test artifacts. Existing external accounts and desktop state should not be changed by automated CI.

To test the actual local Qwen model with a normal JARVIS tool request and two consecutive Freefall responses, first close the running JARVIS model server, then run `python -B jarvis_live_verify.py`. The test starts its own server with the standard model and uses temporary workspace and state. It does not test the microphone, real desktop actions or live web access. This check is optional on GitHub-hosted runners because they do not have the local model or GPU.

For future project changes, run the relevant checks, inspect the diff, and commit and push the verified changes to the current project branch. Report the commit, push result, and any untested live behavior. Do not force push or include local credentials, models, caches or logs.
