#!/usr/bin/env python
"""Generate the MkDocs command reference from the live Typer command tree.

Mirrors how `gh`'s manual is generated from its Cobra tree: one page per command
and per subcommand, each with the same skeleton (title, one-line description,
synopsis, description, arguments, options, examples, see also). Run:

    uv run python scripts/gen_cli_docs.py

Output goes to docs/reference/ (wiped and regenerated each run). Pages are plain
Markdown, so API notation like {workspace} and <key> is literal. The reference
section of the mkdocs.yml nav is regenerated between marker comments so the tree
stays in sync with the CLI.

Typer vendors click, so the command objects are duck-typed (they expose the
usual click attributes: .commands, .params, .param_type_name, .opts, …).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import typer

from bitbucket_jira_cli.main import app

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "docs" / "reference"
MKDOCS_FILE = REPO_ROOT / "mkdocs.yml"
NAV_START = "  # gen:reference:start"
NAV_END = "  # gen:reference:end"
SHORT_OPT_LEN = 2  # a short flag is like "-t"

# Command grouping on the reference landing page (mirrors gh's Core/Actions/…).
GROUPS: list[tuple[str, list[str]]] = [
    ("Core commands", ["auth", "repo", "pr", "issue"]),
    ("Jira planning", ["release", "board", "automation"]),
    ("Pipelines", ["pipeline", "variable"]),
    ("Search and status", ["search", "status"]),
    ("Configuration", ["config", "alias", "ssh-key"]),
    ("Utility", ["skill", "snippet", "ruleset", "webhook", "browse", "api"]),
]

# Extended descriptions for the commands that warrant more than the one-liner.
DESCRIPTIONS: dict[str, str] = {
    "": (
        "`bj` brings the ergonomics of GitHub's `gh` CLI to Bitbucket Cloud and "
        "Jira Cloud. It manages Bitbucket pull requests, repositories and "
        "pipelines and Jira issues from a single noun-first command surface, and "
        "reads the Jira key from your git branch to auto-link and transition "
        "tickets. It works with Bitbucket Cloud and Jira Cloud; Server and Data "
        "Center are not supported yet. See the "
        "[branch-key workflow](../guides/branch-key.md) guide."
    ),
    "auth": (
        "`bj` stores two independent credentials, one for Bitbucket and one for "
        "Jira, because the two products use separate API tokens. Tokens go to "
        "the OS keyring by default, or a 0600 file with `--insecure-storage`. "
        "See the [environment](../../guides/environment.md) guide for the "
        "`BJ_*_TOKEN` overrides."
    ),
    "pr create": (
        "Open a pull request for the current branch. When the branch name "
        "carries a Jira key (e.g. `feature/PROJ-42-thing`), `bj` fills the title "
        "from the ticket, links the PR to the issue, appends a `Jira:` link to "
        "the description, and transitions the ticket to the configured "
        "in-progress state. The `Jira:` line is skipped when the description "
        "already names the key. Use `--no-jira` to skip that, or `--dry-run` to "
        "preview without writing. See "
        "[branch-key workflow](../../guides/branch-key.md)."
    ),
    "pr merge": (
        "Merge a pull request. If the PR's branch carries a Jira key, the linked "
        "ticket is transitioned to the configured done state on success."
    ),
    "pr comment": (
        "Comment on a pull request. With `--pending` the comment is saved as a "
        "draft that only you can see. It is published together with your other "
        "pending comments when you press *Finish review* on the pull request in "
        "Bitbucket, since the Bitbucket Cloud API has no call that publishes "
        "them."
    ),
    "issue view": (
        "View a Jira issue. With no key, the key is read from the current git "
        "branch name."
    ),
    "issue move": (
        "Change the issue type or the parent of one or more issues, which "
        "`bj issue edit` cannot do because Jira's edit API refuses it. Use it to turn "
        "a story into a sub-task of another issue, or a sub-task back into a story. "
        "Each issue stays in its project. bj starts a Jira bulk move and waits until "
        "it finishes. A sub-task type needs `--parent`. `--no-notify` skips the "
        "notification email, which Jira only allows for admins."
    ),
    "issue link": (
        "Link an issue to another issue, or attach a URL to it. A target that "
        "looks like an issue key creates an issue link; anything starting with "
        "`http://` or `https://` is attached as a remote link, using the URL as "
        "its `globalId` so re-linking the same URL updates it instead of adding "
        "a duplicate. `--type` takes the link type name or either direction's "
        "wording: `--type blocks` reads *KEY blocks TARGET*, `--type 'is blocked "
        "by'` reads *KEY is blocked by TARGET* and swaps the two issues in the "
        "payload. Without `--type` the type is picked interactively, or defaults "
        "to `Relates` when there is no terminal."
    ),
    "issue links": (
        "List an issue's links: related issues (with the relationship as Jira "
        "words it) and attached URLs. The `Id` column feeds `bj issue unlink`."
    ),
    "issue unlink": (
        "Remove a link from an issue. The target can be the linked issue's key, "
        "the attached URL, or a link id from `bj issue links`."
    ),
    "issue attachment list": (
        "List the files attached to an issue with their id, name, size and type. "
        "With no key, the key is read from the current git branch."
    ),
    "issue attachment download": (
        "Download files attached to an issue, like `gh release download`. Without "
        "a filter every attachment is saved into `--dir` under its own name. Pick "
        "files with `--name`, `--pattern` or `--id`, or write a single file to "
        "`--output` (`-` writes it to stdout). An existing file stops the download "
        "unless you pass `--clobber` or `--skip-existing`."
    ),
    "issue attachment upload": (
        "Attach local files to an issue, like `gh release upload`. Each file is "
        "uploaded on its own, and bj prints its name, size and the new attachment id. "
        "Every path is checked before the first upload. If Jira refuses a file, the "
        "error names it and lists the files that were already uploaded."
    ),
    "api": (
        "Make an authenticated request against the Bitbucket or Jira REST API and "
        "print the JSON response. Choose the backend with `--backend`; `--field` "
        "adds parameters (query string for GET, JSON body otherwise). For a nested "
        "JSON body, pass it with `--input <file>` (`-` reads stdin), as with "
        "`gh api --input`; `--field` values then go to the query string. A "
        "response that is not JSON, such as an image or a file, is written to "
        "stdout as raw bytes, like `gh api` does."
    ),
    "browse": (
        "Open the repository, the current branch's pull request, or the branch's "
        "Jira issue in your browser. Use `--no-browser` to print the URL instead."
    ),
    "skill": (
        "`bj` ships an [Agent Skill](https://agentskills.io/): a `SKILL.md` "
        "playbook that teaches AI coding agents how to drive `bj`. This mirrors "
        "`gh skill`, but installs the skill bundled with the package rather than "
        "fetching it from a remote repository. See the "
        "[coding agents](../../guides/agents.md) guide."
    ),
    "board": (
        "Jira Software boards and sprints, the closest analog to GitHub Projects. "
        "This uses the Jira agile API, which Atlassian does not allow scoped API "
        "tokens to call, so `bj board` needs an **unscoped** Jira token "
        "(`jira.auth_mode: site`), not a scoped/gateway one."
    ),
    "release": (
        "Jira project versions, the analog of GitHub releases. A version is a "
        "named milestone that issues target with their fix version and that you "
        "eventually mark released."
    ),
    "automation": (
        "Jira automation rules. They live behind the Jira Automation REST API "
        "(`api.atlassian.com/automation/public/jira/{cloudId}/rest/v1`), not the "
        "platform API, and `bj` resolves the cloudId from the site for you. The "
        "rule endpoints need a Jira administrator, and Atlassian documents only "
        "**unscoped** API tokens for this API: a scoped token gets `401 scope does "
        "not match`. If your login uses a scoped token, set `BJ_JIRA_TOKEN` to an "
        "unscoped one for these commands. `export` and `import` copy a rule: "
        "`import` drops the source rule's UUID, timestamps and component ids and "
        "creates the rule disabled unless you pass `--enable`. `update` changes "
        "an existing rule in place from an exported file and keeps its UUID, "
        "component ids and history."
    ),
    "variable": (
        "Bitbucket Pipelines variables. Bitbucket models secrets and plaintext "
        "variables as one resource with a `secured` flag, so `--secured` covers "
        "what `gh secret` does."
    ),
    "config": (
        "Read and write non-sensitive settings in `config.yml` using dotted keys "
        "(e.g. `bitbucket.workspace`). Values are validated against the schema."
    ),
    "search": (
        "Search Bitbucket repositories, code, pull requests and commits, and Jira "
        "issues (JQL). Filter flags such as `--language` or `--assignee` are turned "
        "into Bitbucket search modifiers, BBQL or JQL for you. `search prs` covers "
        "the whole workspace in one request with `--author`; without it, every "
        "repository is queried. `search commits` works on one repository, since "
        "Bitbucket cannot filter commits on the server. Jira issue search is also "
        "available as `bj issue list --jql`."
    ),
    "status": (
        "A dashboard of what needs your attention: open Jira issues assigned to "
        "you and open pull requests in the current repository."
    ),
    "alias": (
        "User-defined command shortcuts, stored in `config.yml` and expanded "
        "before dispatch. `bj alias set co 'pr checkout'` makes `bj co` work."
    ),
    "webhook": (
        "Bitbucket webhooks. Bitbucket registers them on one of two subject "
        "types, a single repository or a whole workspace, so commands default to "
        "the current repository and `--workspace NAME` switches to workspace "
        "scope. Run `bj webhook events` for the event names you can subscribe "
        "to. There is no `forward` subcommand: the `gh webhook` extension's "
        "forwarding relies on a GitHub-side relay that Bitbucket has no "
        "equivalent for."
    ),
    "ssh-key": (
        "Manage your Bitbucket account SSH keys. Needs a token with account "
        "scope; the default login scopes do not include it."
    ),
    "skill install": (
        "Copy the bundled agent skill into an agent's skills directory. The "
        "target follows the same conventions as `gh skill install`: `--scope "
        "project` (default) writes into the current repository, `--scope user` "
        "into your home directory, and `--agent` selects the directory "
        "(`claude-code` uses `.claude/skills`, others share `.agents/skills`). "
        "`--print` writes the `SKILL.md` to stdout instead."
    ),
}

# Curated examples per command (gh-style: real invocations, a few variations).
EXAMPLES: dict[str, list[str]] = {
    "auth login": [
        "# Log in to both backends interactively",
        "bj auth login",
        "",
        "# Only Jira; read the token from stdin (non-interactive)",
        'printf "%s" "$JIRA_TOKEN" | bj auth login --jira --with-token',
    ],
    "auth status": ["bj auth status"],
    "pr create": [
        "# Title/body from the branch's Jira ticket, linked and transitioned",
        "bj pr create",
        "",
        "# From the last commit, into a specific base branch",
        "bj pr create --fill --base main",
        "",
        "# Preview without creating anything",
        "bj pr create --dry-run",
    ],
    "pr list": [
        "bj pr list",
        "bj pr list --state merged --limit 50",
        "bj pr list --json | jq '.[].title'",
    ],
    "pr view": [
        "# The PR for the current branch",
        "bj pr view",
        "bj pr view 42 --comments",
        "bj pr view --web",
    ],
    "pr comment": [
        "bj pr comment 42 --body 'Looks good'",
        "bj pr comment 42 --file src/app.py --line 12 --body 'Typo here'",
        "# Draft review comments, published later from the web UI",
        "bj pr comment 42 --file src/app.py --line 12 --body 'Nit' --pending",
    ],
    "pr merge": [
        "bj pr merge --squash --delete-branch",
        "bj pr merge 42 --dry-run",
    ],
    "issue list": [
        "bj issue list --jql \"project = PROJ AND status = 'In Progress'\"",
        "bj issue list --assignee me --status 'To Do'",
    ],
    "issue view": [
        "# Key from the current branch",
        "bj issue view",
        "bj issue view PROJ-42 --comments",
    ],
    "issue create": [
        'bj issue create --project PROJ --type Bug --summary "Login is broken"',
        "",
        "# A sub-task needs its parent at creation time",
        'bj issue create --project PROJ --type Subtask --parent PROJ-42 --summary "Add tests"',
        "",
        "# A story under an epic",
        'bj issue create --project PROJ --type Story --parent PROJ-10 --summary "Login page"',
    ],
    "issue move": [
        "# Turn a story into a sub-task of PROJ-42",
        "bj issue move PROJ-43 --type Subtask --parent PROJ-42",
        "",
        "# Turn sub-tasks back into stories",
        "bj issue move PROJ-43 PROJ-44 --type Story",
    ],
    "issue transition": [
        "# List available transitions",
        "bj issue transition PROJ-42",
        "# Perform one",
        'bj issue transition PROJ-42 "In Review"',
    ],
    "issue link": [
        "# PROJ-42 blocks PROJ-43",
        "bj issue link PROJ-42 PROJ-43 --type blocks",
        "",
        "# The other direction: PROJ-42 is blocked by PROJ-43",
        "bj issue link PROJ-42 PROJ-43 --type 'is blocked by'",
        "",
        "# Attach a URL to the branch's issue",
        "bj issue link https://example.com/design --title 'Design doc'",
    ],
    "issue links": [
        "bj issue links PROJ-42",
        "bj issue links --json | jq '.remoteLinks[].object.url'",
    ],
    "issue unlink": [
        "bj issue unlink PROJ-42 PROJ-43",
        "bj issue unlink PROJ-42 https://example.com/design --yes",
    ],
    "issue attachment list": [
        "bj issue attachment list PROJ-42",
        "bj issue attachment list PROJ-42 --jq '.[].filename'",
    ],
    "issue attachment download": [
        "# Download every attachment into the current directory",
        "bj issue attachment download PROJ-42",
        "bj issue attachment download PROJ-42 --pattern '*.png' --dir screenshots",
        "bj issue attachment download PROJ-42 --id 10001 --output design.png",
    ],
    "issue attachment upload": [
        "bj issue attachment upload PROJ-42 screenshot.png",
        "bj issue attachment upload PROJ-42 build.log report.pdf --jq '.[].id'",
    ],
    "skill install": [
        "# Install for Claude Code in the current repo",
        "bj skill install --agent claude-code",
        "",
        "# Install for all agents at user scope",
        "bj skill install --scope user",
        "",
        "# Print the SKILL.md instead of installing",
        "bj skill install --print",
    ],
    "repo clone": ["bj repo clone myteam/myrepo"],
    "release list": [
        "bj release list --project PROJ",
        "bj release create 1.2.0 --project PROJ --release-date 2026-01-31",
        "bj release release 10000",
    ],
    "automation list": [
        "bj automation list --project PROJ --state enabled",
        "bj automation list --json | jq -r '.[] | [.uuid, .name] | @tsv'",
    ],
    "automation import": [
        "# Copy a rule: export, change it with jq, import it as a new rule",
        "bj automation export 0192e5ac-0e25-71de-ba7b-d972e6a2049a -o weekly.json",
        "jq '.rule.description = \"Runs once a year\"' weekly.json > yearly.json",
        'bj automation import yearly.json --name "Yearly check"',
    ],
    "automation update": [
        "# Change a rule in place: export, change it with jq, update it",
        "bj automation export 0192e5ac-0e25-71de-ba7b-d972e6a2049a -o rule.json",
        "jq '.rule.description = \"Runs once a month\"' rule.json > changed.json",
        "bj automation update 0192e5ac-0e25-71de-ba7b-d972e6a2049a --input changed.json",
    ],
    "automation disable": [
        "bj automation disable 0192e5ac-0e25-71de-ba7b-d972e6a2049a",
    ],
    "variable set": [
        "bj variable set DEPLOY_ENV production",
        "bj variable set API_TOKEN s3cret --secured",
    ],
    "config set": [
        "bj config get git_protocol",
        "bj config set bitbucket.workspace myteam",
    ],
    "search repos": [
        "bj search repos api --workspace myteam",
        'bj search code "TODO" --workspace myteam --language python',
        'bj search code "TODO" --repo myteam/api --filename "src/*"',
        "bj search issues \"project = PROJ AND status = 'In Progress'\"",
        "bj search issues --assignee @me --state open --label backend",
        "bj search issues -p PROJ --web",
    ],
    "search prs": [
        "# Your merged PRs across the workspace (one request)",
        "bj search prs cache --author @me --state merged",
        "",
        "# Open PRs into main in every repository",
        "bj search prs --state open --base main",
    ],
    "search commits": [
        'bj search commits "fix cache" --repo myteam/api',
        "bj search commits --author @me --since 2026-01-01",
    ],
    "webhook create": [
        "# Subscribe the current repo to pushes and PR events",
        "bj webhook create --url https://example.com/hook -e repo:push -e pullrequest:created",
        "",
        "# Workspace-level, signed, with a label",
        "bj webhook create -W myteam -u https://example.com/hook -e repo:push \\",
        '  --secret "$HOOK_SECRET" -d "CI trigger"',
    ],
    "webhook list": [
        "bj webhook list",
        "bj webhook list --workspace myteam",
        "bj webhook list --json | jq '.[].url'",
    ],
    "webhook events": [
        "bj webhook events",
        "bj webhook events --subject workspace",
    ],
    "alias set": [
        "bj alias set prs 'pr list --state open'",
        "bj alias list",
    ],
    "pipeline run": [
        "bj pipeline run",
        "bj pipeline run --branch main --pipeline deploy",
    ],
    "pipeline logs": [
        "bj pipeline logs 123",
        "bj pipeline logs 123 --step 2",
    ],
    "browse": [
        "bj browse",
        "bj browse pr",
        "bj browse issue --no-browser",
    ],
    "api": [
        "bj api /repositories/{workspace}/{repo_slug}/pullrequests",
        "bj api --backend jira /myself",
        "# Full REST paths from the Jira docs work too",
        "bj api --backend jira /rest/api/3/project/PROJ",
        "bj api --backend jira -X POST /issue/PROJ-42/comment -f body=hi",
        "# Send a nested JSON body from a file or stdin",
        "bj api --backend jira -X PUT /issue/PROJ-42 --input body.json",
        "jq -c . body.json | bj api -b jira -X PUT /issue/PROJ-42 --input -",
        "# Non-JSON responses are written as raw bytes",
        "bj api -b jira /rest/api/3/attachment/content/10001 > file.png",
    ],
}


def _is_group(cmd: Any) -> bool:
    return bool(getattr(cmd, "commands", None))


def _one_liner(cmd: Any) -> str:
    text = (cmd.help or getattr(cmd, "short_help", "") or "").strip()
    return text.split("\n")[0]


def _metavar(param: Any) -> str:
    if param.param_type_name == "option" and getattr(param, "is_flag", False):
        return ""
    choices = getattr(param.type, "choices", None)
    if choices:
        return "{" + "|".join(choices) + "}"
    name = getattr(param.type, "name", "text") or "text"
    return f"<{name.lower()}>"


def _option_name(opt: Any) -> str:
    shorts = [o for o in opt.opts if len(o) == SHORT_OPT_LEN and o.startswith("-")]
    longs = [o for o in opt.opts if o not in shorts]
    return f"{', '.join(shorts + longs)} {_metavar(opt)}".strip()


def _default_note(opt: Any) -> str:
    if opt.required:
        return " _(required)_"
    if opt.default in (None, False, "", [], ()):
        return ""
    return f" _(default: {opt.default})_"


def _split_params(cmd: Any) -> tuple[list[Any], list[Any]]:
    args = [p for p in cmd.params if p.param_type_name == "argument"]
    opts = [p for p in cmd.params if p.param_type_name == "option"]
    return args, opts


def _synopsis(path: list[str], cmd: Any, *, is_group: bool) -> str:
    prefix = " ".join(["bj", *path]).strip()
    if is_group:
        return f"{prefix} <command> [OPTIONS]"
    args, _ = _split_params(cmd)
    parts = [prefix, "[OPTIONS]"]
    for arg in args:
        token = arg.name.upper()
        parts.append(token if arg.required else f"[{token}]")
    return " ".join(parts)


def _render_arguments(args: list[Any]) -> str:
    if not args:
        return ""
    lines = ["## Arguments", "", "| Argument | Description |", "| --- | --- |"]
    for arg in args:
        help_text = (getattr(arg, "help", None) or "").replace("\n", " ")
        required = " _(required)_" if arg.required else ""
        lines.append(f"| `{arg.name.upper()}` | {help_text}{required} |")
    return "\n".join(lines) + "\n"


def _render_options(opts: list[Any]) -> str:
    if not opts:
        return ""
    lines = ["## Options", "", "| Option | Description |", "| --- | --- |"]
    for opt in opts:
        help_text = (opt.help or "").replace("\n", " ")
        lines.append(f"| `{_option_name(opt)}` | {help_text}{_default_note(opt)} |")
    return "\n".join(lines) + "\n"


def _render_examples(key: str) -> str:
    if key not in EXAMPLES:
        return ""
    block = "\n".join(EXAMPLES[key])
    return f"## Examples\n\n```bash\n{block}\n```\n"


def _page(path: list[str], cmd: Any, *, is_group: bool,
          children: list[tuple[str, str, str]] | None = None) -> str:
    key = " ".join(path)
    label = " ".join(["bj", *path]).strip() or "bj"
    out = [
        "---",
        f"title: {label}",
        "---",
        "",
        f"# {label}",
        "",
        _one_liner(cmd),
        "",
        "## Synopsis",
        "",
        "```",
        _synopsis(path, cmd, is_group=is_group),
        "```",
        "",
    ]
    if key in DESCRIPTIONS:
        out += ["## Description", "", DESCRIPTIONS[key], ""]
    if is_group and children:
        out += ["## Commands", "", "| Command | Description |", "| --- | --- |"]
        out += [f"| [`{name}`]({link}) | {desc} |" for name, desc, link in children]
        out.append("")
    else:
        args, opts = _split_params(cmd)
        for section in (_render_arguments(args), _render_options(opts), _render_examples(key)):
            if section:
                out.append(section)
    if path:
        parent_label = " ".join(["bj", *path[:-1]]).strip() or "bj"
        # Group index sits one level below root (../index.md); every leaf sits in
        # the same directory as its parent's index page (index.md).
        target = "../index.md" if is_group else "index.md"
        out += ["## See also", "", f"- [`{parent_label}`]({target})", ""]
    return "\n".join(out)


def _render_root(root: Any) -> str:
    out = [
        "---",
        "title: bj",
        "---",
        "",
        "# bj",
        "",
        "A gh-style CLI for Bitbucket (PRs, repos, pipelines) and Jira (issues).",
        "",
        "## Synopsis",
        "",
        "```",
        "bj <command> [OPTIONS]",
        "```",
        "",
        "## Description",
        "",
        DESCRIPTIONS[""],
        "",
    ]
    for heading, names in GROUPS:
        out += [f"## {heading}", "", "| Command | Description |", "| --- | --- |"]
        for name in names:
            sub = root.commands[name]
            link = f"{name}/index.md" if _is_group(sub) else f"{name}.md"
            out.append(f"| [`bj {name}`]({link}) | {_one_liner(sub)} |")
        out.append("")
    _, opts = _split_params(root)
    out.append(_render_options(opts))
    return "\n".join(out)


def _reference_nav(root: Any) -> list[str]:
    """Build the mkdocs.yml nav lines for the whole command reference.

    Indentation matches the two-space nav in mkdocs.yml: the "Command reference"
    item sits at the nav top level (2 spaces), its entries at 6, and each group's
    subcommands at 10.
    """
    lines = ["  - Command reference:", "      - Overview: reference/index.md"]
    for _, names in GROUPS:
        for name in names:
            cmd = root.commands[name]
            if _is_group(cmd):
                lines.append(f"      - bj {name}:")
                lines += _group_nav([name], cmd, indent=10)
            else:
                lines.append(f"      - bj {name}: reference/{name}.md")
    return lines


def _group_nav(path: list[str], cmd: Any, *, indent: int) -> list[str]:
    """Nav lines for a group's pages; nested groups get their own sub-section."""
    pad = " " * indent
    base = "reference/" + "/".join(path)
    lines = [f"{pad}- Overview: {base}/index.md"]
    for sn, sc in cmd.commands.items():
        if _is_group(sc):
            lines.append(f"{pad}- {sn}:")
            lines += _group_nav([*path, sn], sc, indent=indent + 4)
        else:
            lines.append(f"{pad}- {sn}: {base}/{sn}.md")
    return lines


def _inject_nav(nav_lines: list[str]) -> None:
    lines = MKDOCS_FILE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(NAV_START))
    end = next(i for i, line in enumerate(lines) if line.startswith(NAV_END))
    updated = lines[: start + 1] + nav_lines + lines[end:]
    MKDOCS_FILE.write_text("\n".join(updated) + "\n", encoding="utf-8")


def _write(rel_path: str, content: str) -> None:
    dest = OUT_DIR / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")


def _write_group(path: list[str], cmd: Any) -> None:
    """Write a group's index page and one page per subcommand, nesting subgroups."""
    folder = "/".join(path)
    children = [
        (sn, _one_liner(sc), f"{sn}/index.md" if _is_group(sc) else f"{sn}.md")
        for sn, sc in cmd.commands.items()
    ]
    _write(f"{folder}/index.md", _page(path, cmd, is_group=True, children=children))
    for sn, sc in cmd.commands.items():
        if _is_group(sc):
            _write_group([*path, sn], sc)
        else:
            _write(f"{folder}/{sn}.md", _page([*path, sn], sc, is_group=False))


def main() -> None:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)

    root = typer.main.get_command(app)
    _write("index.md", _render_root(root))

    for name in [n for _, names in GROUPS for n in names]:
        cmd = root.commands[name]
        if _is_group(cmd):
            _write_group([name], cmd)
        else:
            _write(f"{name}.md", _page([name], cmd, is_group=False))

    _inject_nav(_reference_nav(root))

    count = sum(1 for _ in OUT_DIR.rglob("*.md"))
    typer.echo(f"Generated {count} reference pages under {OUT_DIR.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
