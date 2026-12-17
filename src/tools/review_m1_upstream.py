"""Review official changes without ever merging, switching branches or installing packages."""
import argparse
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
TRACKING = "refs/remotes/upstream/main"
OFFICIAL = "https://github.com/ACE-Music/ACE-Music-V1-Flash.git"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def review(baseline):
    if not re.fullmatch(r"[0-9a-f]{40}", baseline):
        raise ValueError("Reviewed baseline must be a full Git commit SHA")
    latest = git("rev-parse", "--verify", TRACKING + "^{commit}")
    if subprocess.run(["git", "merge-base", "--is-ancestor", baseline, latest], cwd=ROOT).returncode:
        raise ValueError("Reviewed baseline is not an ancestor of official main; manual review required")
    comparison = f"{baseline}..{latest}"
    return {"reviewed": baseline, "official": latest, "pending": latest != baseline,
            "commits": git("log", "--format=%H %s", comparison).splitlines(),
            "files": git("diff", "--name-status", "--no-renames", comparison, "--").splitlines()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Fetch only official main into its tracking ref")
    parser.add_argument("--check", action="store_true", help="Return 2 when unreviewed commits exist")
    args = parser.parse_args()
    if args.fetch:
        if git("remote", "get-url", "upstream") != OFFICIAL:
            parser.error("Unexpected upstream remote; refusing to fetch")
        subprocess.run(["git", "fetch", "--no-tags", "upstream", "refs/heads/main:" + TRACKING], cwd=ROOT, check=True)
    baseline = json.loads((ROOT / "docs/m1-upstream-review.json").read_text())["reviewed"]
    result = review(baseline)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(args.check and result["pending"]) * 2


if __name__ == "__main__":
    raise SystemExit(main())
