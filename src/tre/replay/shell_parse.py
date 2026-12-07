"""Split a recorded Bash command into simple invocations (argv + heredoc stdin), well enough to find external calls.

Not a shell: it handles ; && || | & newlines, quotes, heredocs, simple VAR=value assignments and $VAR / ${VAR} / ~
expansion, and drops wrapper prefixes (timeout, env, sudo, ...). Anything it cannot tokenize falls back to str.split.
"""
from __future__ import annotations

import re
import shlex

HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_]\w*)\2")
REDIR = re.compile(r"\d*>&\d*-?|&>>?\s*\S+|\d*>>?\s*/dev/null")
ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.S)
WRAPPERS = {"timeout", "env", "sudo", "nohup", "time", "command", "exec", "builtin", "nice", "stdbuf"}
KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "time"}
EXTERNAL = {"gh", "gt", "ssh", "scp", "linear", "rsync", "sshpass"}


def _heredocs(cmd: str) -> tuple[str, list[str]]:
    lines, out, bodies, i = cmd.split("\n"), [], [], 0
    while i < len(lines):
        ln = lines[i]
        out.append(ln)
        i += 1
        for m in HEREDOC.finditer(ln):
            body = []
            while i < len(lines) and lines[i].strip() != m.group(3):
                body.append(lines[i])
                i += 1
            i += 1
            bodies.append("\n".join(body))
    return "\n".join(out), bodies


def _tokens(cmd: str) -> list[str]:
    try:
        lx = shlex.shlex(cmd, posix=True, punctuation_chars=";&|\n")
        lx.whitespace = " \t\r"
        lx.whitespace_split = True
        lx.commenters = ""
        return list(lx)
    except ValueError:
        return cmd.replace("\n", " ; ").split()


def invocations(cmd: str, home: str | None = None) -> list[dict]:
    """[{argv, stdin}] for every simple command in `cmd`, variables from earlier assignments expanded."""
    text, bodies = _heredocs(cmd)
    text = REDIR.sub(" ", text)
    segs, cur = [], []
    for t in _tokens(text):
        if t and set(t) <= set(";&|\n"):
            segs.append(cur)
            cur = []
        else:
            cur.append(t)
    segs.append(cur)
    env, out, nbody = {}, [], 0

    def expand(s: str) -> str:
        s = re.sub(r"\$\{(\w+)\}|\$(\w+)", lambda m: env.get(m.group(1) or m.group(2), m.group(0)), s)
        if home and (s == "~" or s.startswith("~/")):
            s = home + s[1:]
        return s

    for seg in segs:
        seg = [x for x in seg if x not in ("(", ")", "{", "}")]
        if seg and seg[0].startswith("("):
            seg[0] = seg[0].lstrip("(")
        stdin = None
        argv = []
        skip = False
        for x in seg:
            if skip:
                skip = False
                continue
            if x.startswith("<<"):
                stdin = bodies[nbody] if nbody < len(bodies) else None
                nbody += 1
                skip = x in ("<<", "<<-")
                continue
            if x in ("<", ">", ">>"):
                skip = True
                continue
            argv.append(x)
        # leading assignments
        while argv and ASSIGN.match(argv[0]):
            k, v = ASSIGN.match(argv[0]).groups()
            env[k] = expand(v)
            argv = argv[1:]
        argv = [expand(a) for a in argv]
        while argv and argv[0] in KEYWORDS:
            argv = argv[1:]
        while argv and argv[0] in WRAPPERS:
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or re.fullmatch(r"\d+[smhd]?", argv[0]) or ASSIGN.match(argv[0])):
                argv = argv[1:]
        if argv:
            out.append({"argv": argv, "stdin": stdin})
    return out


def external_tool(argv: list[str]) -> str | None:
    """'gh' / 'gt' / 'ssh' / ... / 'git-remote' for an invocation that reaches outside the sandbox, else None."""
    b = argv[0].rsplit("/", 1)[-1]
    if b in EXTERNAL:
        return b
    if b == "git":
        rest = [a for a in argv[1:] if not a.startswith("-")]
        if rest and rest[0] in ("push", "pull", "fetch", "clone", "ls-remote"):
            return "git-remote"
    return None


SSH_ARG_OPTS = set("BbcDEeFIiJLlmOoPpQRSWw")


def parse_ssh(argv: list[str]) -> dict:
    i, opts = 1, {}
    while i < len(argv) and argv[i].startswith("-") and len(argv[i]) > 1:
        a = argv[i]
        if a[1] in SSH_ARG_OPTS:
            if len(a) > 2:
                val = a[2:]
            else:
                i += 1
                val = argv[i] if i < len(argv) else ""
            opts.setdefault(a[1], []).append(val)
        i += 1
    dest = argv[i] if i < len(argv) else ""
    return {"dest": dest, "host": dest.split("@")[-1], "cmd": " ".join(argv[i + 1:]),
            "key": (opts.get("i") or [None])[0]}
