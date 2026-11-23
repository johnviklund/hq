# Projects

One folder per project, each holding a `project.yml`:

```yaml
name: demo                 # equals the folder name
repos: [my-org/demo]
owners: [my-login]
models: [model-a, model-b]
data: {jev: false, hosted_agents: false, notes: What data may leave the machine}
lanes: []
seats: {}
```

`hq projects` lists them and `hq check projects` validates them.
