# AGENTS.md

This is an hq instance repo. It holds the factory's data, not its code: `hq.yml` names the
instance, `routing.yml` says who builds and who reviews each kind of task, `projects/` records each
project's repos and rules, and `learnings/` keeps the team's mistakes and fixes. The `hq` command
reads all of it.

## Working here

- Search learnings before a task: `hq learn search <keywords>`.
- Before a pull request: `hq check all` must pass.
- Changes that are public or paid wait for a human: they carry the gate label in `hq.yml`, and only
  a human removes it.
- Log decisions and their reasons in [DECISIONS.md](DECISIONS.md), newest first.
