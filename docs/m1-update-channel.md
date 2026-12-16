# M1-Music update channel

The M1-Music release channel targets releases in MS0081/ACE-Music-V1-Flash, not official ACE releases. Source mirror updates do not authorize product publication.

The initial branch deliberately has no updater public key. The CLI, service, browser controls and desktop installer fail closed until the update channel is approved. No automatic update requests, downloads, or installations are possible even if old settings opted in. Runtime update URL overrides are not trusted. M1-Music also uses product-scoped update preferences; an earlier ACE installation's opt-ins and skipped version do not transfer to this channel.

Before enabling the channel, establish a separate M1-Music signing key and private-key custody, configure the matching public key, sign and verify a product-owned manifest and installer on a controlled test release, review app identity and versioning, then set the release gate and run updater/recovery tests. Never reuse the upstream signing key or commit private keys. When enabled, automatic checks and downloads remain opt-in.
