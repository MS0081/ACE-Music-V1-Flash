"""M1-Music PyTorch device selection (no third-party GPU bootstrap)."""


def select_device(name=None):
    """Choose Metal when available, otherwise CPU; reject unsupported explicit devices."""
    import torch

    if name in (None, "", "auto"):
        name = "mps" if torch.backends.mps.is_available() else "cpu"
    if name not in ("mps", "cpu"):
        raise ValueError("M1-Music PyTorch device must be mps, cpu or auto")
    if name == "mps" and not torch.backends.mps.is_available():
        raise ValueError("PyTorch MPS is unavailable; select cpu explicitly")
    return torch.device(name)


def release_cache(device):
    """Return unused allocator blocks after releasing MPS model references."""
    import torch

    if torch.device(device).type == "mps" and torch.backends.mps.is_available():
        torch.mps.empty_cache()
