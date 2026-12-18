#!/usr/bin/env python3
"""Seed backdated commits listed in .seed/plan.json, then remove the seeder."""
import json
import os
import subprocess
import sys


def run(*args, env=None):
    merged = {**os.environ, **(env or {})}
    subprocess.run(args, check=True, env=merged)


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write_text(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def apply_op(op):
    path = op["path"]
    kind = op.get("op", "write")
    if kind == "write":
        write_text(path, op["content"] if "content" in op else read_text(op["from"]))
    elif kind == "append":
        extra = op["content"] if "content" in op else read_text(op["from"])
        write_text(path, read_text(path) + extra)
    elif kind == "replace":
        old = op["old"] if "old" in op else read_text(op["src"])
        new = op["new"] if "new" in op else read_text(op["dst"])
        text = read_text(path)
        if text.count(old) != 1:
            sys.exit(f"replace target in {path} matched {text.count(old)}x: {old[:60]!r}")
        write_text(path, text.replace(old, new))
    else:
        sys.exit(f"unknown op {kind!r}")


def main():
    plan_path = ".seed/plan.json"
    if not os.path.exists(plan_path):
        print("no plan file, nothing to seed")
        return
    plan = json.loads(read_text(plan_path))
    author = plan["author"]
    for commit in plan["commits"]:
        for op in commit["ops"]:
            apply_op(op)
        when = commit["date"]
        env = {
            "GIT_AUTHOR_NAME": author["name"],
            "GIT_AUTHOR_EMAIL": author["email"],
            "GIT_COMMITTER_NAME": author["name"],
            "GIT_COMMITTER_EMAIL": author["email"],
            "GIT_AUTHOR_DATE": when,
            "GIT_COMMITTER_DATE": when,
        }
        run("git", "add", "-A")
        run("git", "commit", "-m", commit["message"], env=env)
        print(f"{when}  {commit['message']}")
    if plan.get("test_cmd"):
        run("sh", "-c", plan["test_cmd"])
    run("git", "rm", "-r", "--quiet", ".seed", ".github/workflows/seed-history.yml")
    ident = {
        "GIT_AUTHOR_NAME": author["name"],
        "GIT_AUTHOR_EMAIL": author["email"],
        "GIT_COMMITTER_NAME": author["name"],
        "GIT_COMMITTER_EMAIL": author["email"],
    }
    run("git", "commit", "-m", "chore: remove history seeder", env=ident)
    run("git", "push", "origin", plan.get("branch", "main"))
    print(f"seeded {len(plan['commits'])} commits to {plan.get('branch', 'main')}")


if __name__ == "__main__":
    main()
