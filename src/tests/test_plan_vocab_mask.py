"""The plan stage may not write music tokens on any backend, as on MLX and C++.

MLX blocks ids ``first..last`` (``<|00000|>``..``<|32767|>``) in the plan stage and C++ does
the same; the portable PyTorch Transformers worker must mask the same range and
leave the plan's text and control tokens, among them ``</think>``, alone. Checked without
model weights.
"""

import importlib.util
import types
import unittest

HAVE_TORCH = importlib.util.find_spec("torch") is not None

# A small vocabulary laid out like the real one: text, then control tokens from the text
# limit (``<|endoftext|>``) up, then the music tokens, then a few rows past them.
VOCAB, LIMIT, THINK, FIRST, LAST = 64, 20, 22, 30, 57
STOPS = [24, 25]


def stage_lm(cls, device="cpu"):
    """An instance of a PyTorch LM class with the vocabulary fields its masks read."""
    lm = object.__new__(cls)
    lm.config = types.SimpleNamespace(vocab_size=VOCAB)
    lm.text_limit, lm.first, lm.last, lm.stops = LIMIT, FIRST, LAST, STOPS
    lm.masks, lm.ids = {}, {}
    lm.device = device
    lm.runner = types.SimpleNamespace(device=device)
    return lm


@unittest.skipUnless(HAVE_TORCH, "torch is not installed")
class PyTorchMasks(unittest.TestCase):
    def classes(self):
        from acemusic.backend.pytorch.lm_transformers import AceMusicFlashTransformersLM

        return [AceMusicFlashTransformersLM]

    def test_the_plan_blocks_exactly_the_music_tokens(self):
        for cls in self.classes():
            with self.subTest(cls.__name__):
                forbidden = stage_lm(cls).mask("plan")
                self.assertEqual(forbidden.nonzero().flatten().tolist(), list(range(FIRST, LAST + 1)))

    def test_the_score_stays_text_only(self):
        for cls in self.classes():
            with self.subTest(cls.__name__):
                forbidden = stage_lm(cls).mask("abc")
                self.assertEqual(forbidden.nonzero().flatten().tolist(), list(range(LIMIT, VOCAB)))

    def test_a_plan_that_prefers_music_writes_text_or_think(self):
        import torch

        from acemusic.backend.pytorch.lm_transformers import AceMusicFlashTransformersLM

        lm = stage_lm(AceMusicFlashTransformersLM)
        recipe = {"temperature": 1.0, "top_k": 0, "top_p": 1.0, "penalty": 1.0, "window": 0}
        logits = torch.zeros(VOCAB)
        logits[FIRST : LAST + 1] = 50.0
        logits[THINK] = 1.0
        generator = torch.Generator().manual_seed(0)
        for _ in range(200):
            token = lm.pick(logits.clone(), "plan", recipe, [], generator)
            self.assertFalse(FIRST <= token <= LAST, token)


if __name__ == "__main__":
    unittest.main()
