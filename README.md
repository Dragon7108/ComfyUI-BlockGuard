# ComfyUI-BlockGuard

Abort sampling early when a model renders a flat **"blocked by safety filter"** placeholder, so you stop wasting compute on refused generations.

Built for **Ideogram4**, whose baked-in safety refusal outputs a flat neutral-grey image instead of your prompt. Block Guard watches the model's denoised prediction *during* sampling and, if it collapses to that flat output, **interrupts the run** — reclaiming the remaining steps and skipping any downstream upscale/decode/save. Queue a batch and walk away; blocked prompts bail out in a few steps instead of burning the full generation.

## How it works

It patches the model with a post-CFG hook that measures the spatial standard deviation of the denoised latent (`x0`) each step. Because `x0` is the model's *prediction of the final image*, a flat "blocked" output shows up within the first handful of steps — long before completion. If the std stays below `std_threshold` for `consecutive` checks, it calls ComfyUI's interrupt.

Detection runs in **latent space** (no VAE/RGB decode), so it's format-agnostic and adds negligible overhead.

## Install

**Via ComfyUI-Manager:** "Install via Git URL" → `https://github.com/Dragon7108/ComfyUI-BlockGuard`

**Manual:**
```bash
cd ComfyUI/custom_nodes
git clone https://github.com/Dragon7108/ComfyUI-BlockGuard
```
Restart ComfyUI. No extra dependencies.

## Usage

Insert between your model and the sampler:

```
Load Model → Block Guard → KSampler
```

**For Ideogram4, that's it — just wire it up.** It defaults to **`active (abort)`** with thresholds already tuned for Ideogram4 (`std_threshold=0.75`, `check_after_step=3`, `consecutive=3`), so the moment a generation collapses to the grey "blocked by safety filter" output, Block Guard cancels it within a few steps and the queue rolls on to your next prompt. No training, no setup. When it fires you'll see `[block-guard] FLAT latent at step N … interrupting` in the console.

### Tuning — only for *other* models, or if the defaults misbehave

The threshold is model-specific (it depends on the latent scale, which varies by model). For a model *other* than Ideogram4 that has the same flat-placeholder refusal, do a one-time calibrate pass:

1. Set **mode** = `calibrate (log only)` — it logs the measured std each step and never aborts.
2. Run a few normal generations and one you know gets blocked. Watch the console:
   ```
   [block-guard] calibrate: step=4 std=0.7340 (threshold 0.750)
   ```
3. You'll see two populations — real images log a higher std, the blocked output a lower one. Set **`std_threshold`** between them.
4. Switch **mode** = `active (abort)`.

## Settings

| Input | Default | What it does |
|---|---|---|
| `mode` | **active** | `active` aborts when the flat block appears (default); `calibrate` only logs std values, for tuning on other models. |
| `std_threshold` | 0.75 | Abort when the latent's spatial std drops below this. Tuned for Ideogram4. |
| `check_after_step` | 3 | Skip the first N steps (x0 is rough early). Lower for short/turbo step counts. |
| `check_every` | 1 | Check every N steps after warmup. |
| `consecutive` | 3 | Require this many consecutive flat reads before aborting (avoids one-off trips). |

When it fires you'll see `[block-guard] FLAT latent at step N … interrupting` and the run cancels like a manual stop — the queue continues to your next prompt.

## Notes & limitations

- Catches the **flat-grey block** reliably. Rare "partial" blocks (where some real image content bleeds through alongside the grey) carry real variance and won't be caught — they're uncommon and easy to spot by eye.
- The threshold is **model-specific** (latent scale varies by format) — re-calibrate via `calibrate` mode for any model other than Ideogram4.

## License

[GPL-3.0](LICENSE) — ComfyUI is GPL-3.0 and this node imports its APIs, so it matches the ecosystem.