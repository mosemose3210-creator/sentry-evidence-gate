# Evidence Gate: observability before automation

A CPU-only experiment in reviewing three synthetic eligibility fields (current status, AI allowance, Japanese residency). The baseline relies on a small local language model. V2 adds a conservative evidence boundary. An otherwise identical lexical-only control checks whether the small model contributed independently.

The 16 synthetic cases are not legal guidance, real contest decisions or an unseen evaluation set. They were previously run during the challenge, then rerun with a reproducible instrumentation harness. A rule marked unknown or requiring contextual review is **not** a prohibition. The harness never applies to contests or transmits private information. It is intentionally conservative and does not claim universal applicability.

## Run locally (no paid inference or credentials)
Requires Python 3.12 (tested), a C/C++ toolchain if no wheel is available, ~500 MB model storage, and a few GB RAM. Install requirements, and retrieve Qwen2.5-0.5B-Instruct GGUF Q4_K_M from its official repository. This model is Apache-2.0. The file SHA-256 in the original test is `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`. Do not redistribute model weights without their license.

```sh
python -m pip install -r requirements.txt huggingface_hub
hf download Qwen/Qwen2.5-0.5B-Instruct-GGUF qwen2.5-0.5b-instruct-q4_k_m.gguf --local-dir .
python run_gate.py --model qwen2.5-0.5b-instruct-q4_k_m.gguf --case 5 --out demo
# full replay (omit --case)
python run_gate.py --model qwen2.5-0.5b-instruct-q4_k_m.gguf --out run_results
```
Each run prints decision + elapsed time and writes `results.json`. In local mode SDK envelopes go to a file rather than a network destination. No real network ingestion is claimed for this mode.

## Actual Sentry ingestion
Use a Sentry Python project's DSN in the environment variable `SENTRY_DSN` (do not publish it), then repeat the above command with `--send` and a fresh output directory. The script only uses synthetic input, records model/tool/agent spans, model token consumption and measured latency. The opt-in Sentry run must be verified by inspecting the resulting spans in the user's project dashboard. No API charge is incurred for the local model; this does not include computing/electricity or Sentry usage beyond its free allocation.

## Reproducible demo

[Open the live runnable notebook in Google Colab](https://colab.research.google.com/github/mosemose3210-creator/sentry-evidence-gate/blob/main/Evidence_Gate_Demo.ipynb).

[Recorded execution of the conditional case](demo.mp4). This silent demo shows the real CLI output from a local model invocation; it is not a simulated verdict. A local machine can also run the same case.
`Evidence_Gate_Demo.ipynb` includes code and a short (case 5) live run. Open from a publicly accessible repository with Google Colab, or launch in Jupyter locally. The public notebook link is provided above; Colab free compute availability and the dependency build are not guaranteed. The recorded execution provides a credential-free demo. Model weights are downloaded from the official repository when the notebook is run. No Sentry credentials needed to run locally. A local-only notebook demo does not replace the actual Sentry dashboard traces required by the contest.

## Credits
- Qwen team: https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF
- llama.cpp and llama-cpp-python: https://github.com/abetlen/llama-cpp-python
- Sentry SDK 3.x manual instrumentation: https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/
- This prototype and synthetic cases were developed during the challenge with extensive ChatGPT assistance.

## Verified Sentry run

On 27 December 2026 the Sentry Agents overview confirmed 48 agent invocations, 89 model calls, 238 tool calls and approximately 4.4K tokens. [Benchmark results](benchmark_results.json) includes the exact measured totals and per-case labels for the run. [Overview screenshot](sentry-overview.jpg), [baseline conversation](sentry-baseline.jpg), [baseline timeline](sentry-baseline-timeline.jpg) and [improved timeline](sentry-v2.jpg) are cropped screenshots of the actual Sentry UI. No credentials, user documents or model weights are included. Sentry did not estimate cost for the local model; the model API charge was zero.
