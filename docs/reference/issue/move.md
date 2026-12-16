---
title: bj issue move
---

# bj issue move

Change the issue type or parent of issues, e.g. turn a story into a sub-task.

## Synopsis

```
bj issue move [OPTIONS] KEYS
```

## Description

Change the issue type or the parent of one or more issues, which `bj issue edit` cannot do because Jira's edit API refuses it. Use it to turn a story into a sub-task of another issue, or a sub-task back into a story. Each issue stays in its project. bj starts a Jira bulk move and waits until it finishes. A sub-task type needs `--parent`. `--no-notify` skips the notification email, which Jira only allows for admins.

## Arguments

| Argument | Description |
| --- | --- |
| `KEYS` | Issue keys to move. _(required)_ |

## Options

| Option | Description |
| --- | --- |
| `-t, --type <text>` | Target issue type, e.g. Story or Subtask. _(required)_ |
| `--parent <text>` | New parent issue key (required for sub-task types). |
| `--notify` | Email watchers about the change. --no-notify needs Jira admin rights. _(default: True)_ |
| `--json` | Output raw JSON. |
| `-q, --jq <text>` | Filter JSON with a jq expression. |

## Examples

```bash
# Turn a story into a sub-task of PROJ-42
bj issue move PROJ-43 --type Subtask --parent PROJ-42

# Turn sub-tasks back into stories
bj issue move PROJ-43 PROJ-44 --type Story
```

## See also

- [`bj issue`](index.md)
