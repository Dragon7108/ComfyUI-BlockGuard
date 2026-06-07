# ComfyUI-BlockGuard — abort sampling on a model's flat "blocked" placeholder output.
# Copyright (C) 2026 Dragon7108
#
# This program is free software: you can redistribute it and/or modify it under the terms
# of the GNU General Public License as published by the Free Software Foundation, either
# version 3 of the License, or (at your option) any later version. It is distributed WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
# PARTICULAR PURPOSE. See the GNU General Public License for more details, a copy of which
# ships in LICENSE and is available at <https://www.gnu.org/licenses/>.
"""
Block Guard — abort sampling early when a model renders a "blocked" placeholder.

Built for Ideogram4, whose baked-in safety refusal renders a FLAT neutral-grey
image ("Image blocked by safety filter"). That flat output corresponds to a
near-uniform (very low spatial variance) denoised latent — and because we
inspect the model's *denoised prediction* (x0) rather than the noisy latent,
the flatness shows up within the first handful of steps, long before the full
gen (and any downstream upscale) finishes.

This node patches the model with a post-CFG hook that measures the spatial std
of the x0 latent each step. If it stays below `std_threshold` for `consecutive`
checks, it calls ComfyUI's interrupt -> the sampler aborts cleanly, reclaiming
the rest of the steps AND skipping the downstream decode/upscale/save (those
nodes never run, exactly like pressing cancel; the queue continues to the next
prompt).

Insert as:  model -> BlockGuard -> KSampler.

DEFAULT is "active (abort)" with thresholds tuned for Ideogram4 — wire it up and
go, no setup. TUNING (only for a DIFFERENT model, or if the defaults misbehave):
switch to "calibrate (log only)" mode — it only PRINTS the measured std each check,
never aborts. Run a few normal gens and one blocked gen, read the console
("[block-guard] calibrate: step=.. std=.."), set std_threshold between the two
populations (blocked logs a small std; real images log a larger one), then switch
back to "active (abort)".

Detection is in LATENT space on purpose: it's format-agnostic (no rgb-decode or
latent packing to handle), so it runs unchanged on any model — only the
threshold is model-specific (re-calibrate via the mode above).
"""
import torch
import comfy.model_management


class BlockGuard:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("MODEL",),
                "mode": (["active (abort)", "calibrate (log only)"], {"tooltip":
                    "active = abort when the flat 'blocked' output appears (DEFAULT; the thresholds below "
                    "are tuned for Ideogram4). calibrate = only LOG the std each step, never aborts — use it "
                    "to find the threshold for a different model."}),
                "std_threshold": ("FLOAT", {"default": 0.75, "min": 0.0, "max": 5.0, "step": 0.005,
                    "tooltip": "Abort when the x0 latent's spatial std falls BELOW this (= flat image). "
                               "In 'calibrate' the blocked output logs a small std and real images log a "
                               "larger one — set the threshold between them. 0.75 is tuned for Ideogram4."}),
                "check_after_step": ("INT", {"default": 3, "min": 0, "max": 1000,
                    "tooltip": "Skip the first N steps — the x0 prediction is too rough that early. "
                               "Lower it for short/turbo step counts so it can still fire in time."}),
                "check_every": ("INT", {"default": 1, "min": 1, "max": 100,
                    "tooltip": "Check every N steps after the warmup."}),
                "consecutive": ("INT", {"default": 3, "min": 1, "max": 50,
                    "tooltip": "Require this many consecutive flat detections before aborting "
                               "(kills one-off false trips). Lower it for very short step counts."}),
            }
        }

    RETURN_TYPES = ("MODEL",)
    FUNCTION = "patch"
    CATEGORY = "Block Guard"
    DESCRIPTION = ("Aborts sampling early when the denoised preview collapses to a flat (near-uniform) "
                   "latent — i.e. Ideogram4's grey 'blocked by safety filter' output — to stop wasting "
                   "compute. Insert: model -> this -> KSampler. Use 'calibrate' first to read std values.")

    def patch(self, model, mode, std_threshold, check_after_step, check_every, consecutive):
        active = mode.startswith("active")
        m = model.clone()
        # Per-patch mutable state shared by the closure across the sampling run.
        state = {"last_sigma": None, "step": 0, "hits": 0}

        def post_cfg(args):
            denoised = args["denoised"]          # the x0 (denoised) prediction latent
            sigma = args["sigma"]
            try:
                s = float(sigma.flatten()[0]) if torch.is_tensor(sigma) else float(sigma)
            except Exception:
                s = 0.0

            # New sampling run (or an SDE restart-noise step, e.g. er_sde) -> sigma goes back up.
            # Reset the counters. Resetting only ever DELAYS a check, never causes a false abort,
            # so erring toward reset is safe.
            if state["last_sigma"] is None or s > state["last_sigma"]:
                state["step"] = 0
                state["hits"] = 0
            state["last_sigma"] = s

            step = state["step"]
            state["step"] += 1
            if step < check_after_step or (step - check_after_step) % check_every != 0:
                return denoised  # MUST return the latent unchanged — we only inspect it.

            # Flatness in LATENT space: flat final image -> near-uniform latent. Per-sample,
            # take the flattest member of the batch (catches a blocked image in a batch).
            try:
                x0 = denoised.float()
                flat_std = x0.flatten(1).std(dim=1).min().item()
            except Exception:
                return denoised

            if not active:
                print(f"[block-guard] calibrate: step={step} std={flat_std:.4f} "
                      f"(threshold {std_threshold:.3f})")
                return denoised

            if flat_std < std_threshold:
                state["hits"] += 1
                if state["hits"] >= consecutive:
                    print(f"[block-guard] FLAT latent at step {step} (std={flat_std:.4f} "
                          f"< {std_threshold:.3f}) x{consecutive} — interrupting sampling.")
                    comfy.model_management.interrupt_current_processing()
            else:
                state["hits"] = 0
            return denoised

        m.set_model_sampler_post_cfg_function(post_cfg)
        return (m,)


NODE_CLASS_MAPPINGS = {"BlockGuard": BlockGuard}
NODE_DISPLAY_NAME_MAPPINGS = {"BlockGuard": "Block Guard"}