# spec-loom

Run **SpecLoom** — spec-driven, autonomous, governed SDLC — on any machine with Docker:

```bash
npx spec-loom up
```

It writes `~/.specloom/docker` (compose file, private `.env`, editable company packs), pulls the published images,
starts SpecLoom and opens the portal signed in as admin. Then **Settings → Keys** → add `ANTHROPIC_API_KEY`
(or `OPENAI_API_KEY`) → **Start a project**. Products appear in `~/SpecLoomProjects`.

| Command | |
|---|---|
| `npx spec-loom up` | Set up and start (`--port 8000 --workspace <dir> --workers 2 --no-open`) |
| `npx spec-loom signin` | Print the admin sign-in link |
| `npx spec-loom status` / `logs [service] [-f]` | See what is running |
| `npx spec-loom upgrade [--to <version>]` | Pull and start a newer version |
| `npx spec-loom down` | Stop (data kept) |
| `npx spec-loom doctor` | Check Docker and the installation |
| `npx spec-loom uninstall [--purge]` | Remove SpecLoom (products are always kept) |

Agents run in locked-down containers on SpecLoom's own Docker engine — this machine's Docker socket is never given to
SpecLoom. Without Docker for the portal: `pip install spec-loom && specloom start`.

Docs: https://github.com/girish2408/spec-loom
