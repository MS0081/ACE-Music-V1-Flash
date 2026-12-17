# M1-Music update channel

The M1-Music release channel targets releases in MS0081/ACE-Music-V1-Flash, not official ACE releases. Source mirror updates do not authorize product publication.

The initial branch deliberately has no updater public key. The CLI, service, browser controls and desktop installer fail closed until the update channel is approved. No automatic update requests, downloads, or installations are possible even if old settings opted in. Runtime update URL overrides are not trusted. M1-Music also uses product-scoped update preferences; an earlier ACE installation's opt-ins and skipped version do not transfer to this channel.

Before enabling the channel, establish a separate M1-Music signing key and private-key custody, configure the matching public key, sign and verify a product-owned manifest and installer on a controlled test release, review app identity and versioning, then set the release gate and run updater/recovery tests. Never reuse the upstream signing key or commit private keys. When enabled, automatic checks and downloads remain opt-in.

## Upstream source integration
Keep official mirror branches separate from M1-music. Compare `git merge-base HEAD upstream/main`, then inspect `git log --no-merges HEAD..upstream/main` and each candidate patch. Apply only compatible fixes, preserve Mac-specific changes, test before committing, and record original commit IDs. Never merge upstream wholesale or automatically rebuild dependencies or publish.
2026-12-17: selectively applied 46d7021 (Retake memory), db0f91d (group completion), 5ba60df (bounded playback PCM); 42 targeted tests passed. NVIDIA and vLLM changes are excluded. Remaining playback/UI and shared engine changes require review; product version remains 0.3.0.

The current review baseline is tracked in `docs/m1-upstream-review.json` (including exclusions and deferrals). Run `python3.13 src/tools/review_m1_upstream.py --fetch --check` to fetch official main into the existing upstream tracking ref and enumerate newly unreviewed commits/files; status 2 means manual review is required. Without `--fetch` it is read-only and offline. The official mirror branches remain untouched; this is not a wholesale merge mechanism. Update the baseline only after examining the diff and testing every selected change. The push/PR CI matrix runs checks, not installer packaging; only manual workflow dispatch on M1-music may create candidate packages.
