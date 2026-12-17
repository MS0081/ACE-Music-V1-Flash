"""ACE-Step 1.5 prompt, single-pass LM sampling and the 5 Hz code format."""

import json
import math

import yaml


FORMAT = "ace-step-1.5-5hz-v1"
RATE = 5
LM_SAMPLING = dict(temperature=0.85, top_p=0.9, top_k=0)
CODEBOOK = 64_000
LM_INSTRUCTION = "Generate audio semantic tokens based on the given conditions:"


def audio_ids(tokenizer):
    """Only the FSQ codebook is legal, even if the LM has more added tokens."""
    vocab = tokenizer.get_vocab()
    first = vocab.get("<|audio_code_0|>")
    if first is None or any(vocab.get(f"<|audio_code_{i}|>") != first + i for i in range(CODEBOOK)):
        raise ValueError("Expected contiguous ACE-Step 1.5 audio code IDs")
    return range(first, first + CODEBOOK)


def chat_prompt(tokenizer, caption, lyrics):
    return tokenizer.apply_chat_template(
        [
            {"role": "system", "content": f"# Instruction\n{LM_INSTRUCTION}\n\n"},
            {"role": "user", "content": f"# Caption\n{caption}\n\n# Lyric\n{lyrics}\n"},
        ],
        tokenize=False,
        add_generation_prompt=True,
    )


def prompt_ids(tokenizer, caption, lyrics, metadata):
    prompt = chat_prompt(tokenizer, caption, lyrics)
    plan = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=True).strip()
    return tokenizer.encode(f"{prompt}<think>\n{plan}\n</think>\n\n", add_special_tokens=False)


def plan_duration(tokenizer, model, backend, metadata, lyrics, maximum, cancelled):
    """Complete only the duration field in the LM's sorted YAML plan.

    The 5 Hz decoder needs its length before it can publish the first window.
    Keep the supplied caption and controls, and never sample audio in this step.
    """
    if backend not in ("mlx", "transformers"):
        raise ValueError("ACE-Step supports only MLX and Transformers on M1-Music")
    if cancelled():
        raise InterruptedError
    chat = chat_prompt(tokenizer, metadata["caption"], lyrics)
    before = {key: metadata[key] for key in ("bpm", "caption") if key in metadata}
    plan = yaml.safe_dump(before, allow_unicode=True, sort_keys=True).strip()
    prompt = tokenizer.encode(f"{chat}<think>\n{plan}\nduration: ", add_special_tokens=False)
    digits = tokenizer.encode("0123456789", add_special_tokens=False)
    (newline,) = tokenizer.encode("\n", add_special_tokens=False)
    if len(digits) != 10 or digits != list(range(digits[0], digits[0] + 10)):
        raise ValueError("Expected single digit tokens for ACE-Step duration planning")

    # Two or three decimal digits, with a newline after a two-digit answer.
    if backend == "mlx":
        settings = dict(temperature=1.0, top_p=1.0, top_k=1)
        tokens = list(
            model.sample(
                prompt,
                range(digits[0], digits[-1] + 1),
                3,
                0,
                settings,
                cancelled,
                stop=newline,
                minimum=2,
            )
        )
    else:
        import torch

        output = model.generate(
            torch.tensor([prompt], device=model.device),
            do_sample=False,
            max_new_tokens=3,
            eos_token_id=newline,
            prefix_allowed_tokens_fn=lambda _, ids: digits if len(ids) < len(prompt) + 2 else digits + [newline],
        )
        tokens = output[0, len(prompt) :].tolist()
    if cancelled():
        raise InterruptedError
    if tokens and tokens[-1] == newline:
        tokens = tokens[:-1]
    if len(tokens) not in (2, 3) or any(token not in digits for token in tokens):
        raise ValueError("ACE-Step LM did not return a duration")
    seconds = int("".join(str(token - digits[0]) for token in tokens))
    return min(maximum or 600, max(10, seconds))


def conditioning(args):
    """Pass through user-supplied musical constraints, leaving unknown ones unset."""
    metadata = dict(caption=args.caption, duration=args.seconds, language=args.language)
    for name in ("bpm", "keyscale", "timesignature"):
        value = getattr(args, name)
        if value is not None:
            metadata[name] = value
    return metadata


class AudioOnly:
    """Restrict audio sampling to the contiguous codebook."""

    def __init__(self, allowed):
        self.allowed = allowed

    def __call__(self, input_ids, scores):
        scores[:, : self.allowed.start] = -math.inf
        scores[:, self.allowed.stop :] = -math.inf
        return scores


def load_lm(path, device_name):
    """Use the same causal LM for both offline sampling and streaming."""
    import torch
    from transformers import AutoModelForCausalLM

    from acemusic.backend.pytorch.worker import select_device

    device = select_device(device_name)
    dtype = torch.float32 if device.type == "cpu" else torch.bfloat16
    return AutoModelForCausalLM.from_pretrained(path, local_files_only=True, dtype=dtype).eval().to(device)


def sample(args, prompt, allowed, count, *, model=None, streamer=None, cancelled=None):
    if args.backend not in ("mlx", "transformers"):
        raise ValueError("ACE-Step supports only MLX and Transformers on M1-Music")
    settings = LM_SAMPLING
    if args.backend == "mlx":
        tokens = []
        for token in model.sample(prompt, allowed, count, args.seed, settings, cancelled):
            tokens.append(token)
            if streamer is not None:
                streamer.put_tokens([token])
        if streamer is not None:
            streamer.end()
        return tokens
    import torch

    if model is None:
        model = load_lm(args.lm, args.device)
    torch.manual_seed(args.seed)
    output = model.generate(
        torch.tensor([prompt], device=model.device),
        logits_processor=[AudioOnly(allowed)],
        streamer=streamer,
        stopping_criteria=[lambda ids, scores: cancelled()] if cancelled is not None else None,
        max_new_tokens=count,
        do_sample=True,
        **settings,
    )
    return output[0, len(prompt) :].tolist()


def validate(data):
    if data["format"] != FORMAT:
        raise ValueError("Expected ACE-Step 1.5 codes, not a Flash or YuE2 checkpoint")
    seconds = data["metadata"]["duration"]
    codes = data["codes"]
    if type(seconds) is not int or not 10 <= seconds <= 600 or len(codes) != seconds * RATE:
        raise ValueError("Expected exactly five codes per second for 10–600 seconds")
    if any(type(code) is not int or not 0 <= code < CODEBOOK for code in codes):
        raise ValueError("Invalid ACE-Step 1.5 code")


def load_tokenizer(path):
    from transformers import AutoTokenizer

    config = json.loads((path / "config.json").read_text())
    if config.get("architectures") != ["Qwen3ForCausalLM"]:
        raise ValueError("Use a causal ACE-Step LM such as 0.6B or 4B. Verify 1.7B weight names before loading.")
    return AutoTokenizer.from_pretrained(path, local_files_only=True)


class MusicTokens:
    """Transformers first sends the entire prompt. Only subsequent IDs are music."""

    def __init__(self, prompt, allowed):
        self.prompt = prompt
        self.allowed = allowed
        self.tokens = []

    def put(self, ids):
        if self.prompt is not None:
            if ids.tolist() != [self.prompt]:
                raise ValueError("Expected a single prompt")
            self.prompt = None
            return
        self.put_tokens(ids.flatten().tolist())

    def put_tokens(self, tokens):
        """MLX gives us generated IDs directly, without a prompt tensor."""
        if not tokens or any(token not in self.allowed for token in tokens):
            raise ValueError("Unexpected LM output outside the ACE-Step codebook")
        self.tokens.extend(tokens)
        codes = [token - self.allowed.start for token in tokens]
        self.on_codes(codes)

    def on_codes(self, codes):
        raise NotImplementedError

    def end(self):
        pass
