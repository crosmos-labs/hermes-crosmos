# Crosmos for Hermes

**Persistent context for Hermes Agent.**

Crosmos gives Hermes structured long-term memory that evolves across sessions.
It turns conversations into a living context graph and recalls the right
context automatically, so every interaction builds on the last instead of
starting from zero.

This standalone [Hermes Agent](https://github.com/NousResearch/hermes-agent)
memory provider is powered entirely by the typed Crosmos Python SDK.

## Requirements

- Hermes Agent 0.18.2 or newer
- Python 3.11–3.13
- A Crosmos API key from [console.crosmos.dev](https://console.crosmos.dev)

## Install

```bash
hermes plugins install crosmos-labs/hermes-crosmos
hermes memory setup crosmos
```

The setup wizard stores `CROSMOS_API_KEY` in the active Hermes profile's
`.env`, writes non-secret settings to `crosmos.json`, and activates
`memory.provider: crosmos`. It prompts for the API URL, default space, and
whether newly ingested memories should be private or organization-visible.

You can also run the installer:

```bash
curl -fsSL https://raw.githubusercontent.com/crosmos-labs/hermes-crosmos/main/install.sh | bash
```

Start a new Hermes session after setup.

## Behavior

- **Automatic recall:** calls `client.search.hybrid(...)` before meaningful
  turns. Hermes places the results inside its protected memory-context block.
- **Automatic ingest:** calls `client.conversations.ingest(...)` after every
  completed user/assistant exchange. Failed submissions remain buffered and
  are retried on the next turn, session end, session switch, or shutdown.
  Hermes performs this work on its serialized background memory worker.
- **Automatic space setup:** resolves the configured space by name and creates
  it through `client.spaces.create(...)` when it does not exist.
- **Profile-aware credentials:** resolves `CROSMOS_API_KEY` through Hermes's
  secret scope so multiplexed profiles cannot borrow another profile's key.

## Tools

| Tool | Purpose |
|---|---|
| `crosmos_recall` | Search persistent memories with hybrid retrieval |
| `crosmos_remember` | Queue an explicit durable fact for ingestion |
| `crosmos_forget` | Forget a memory by ID |

The tools are available when the Hermes `memory` toolset is enabled.

## Configuration

Credentials live in the active profile's `.env`:

```dotenv
CROSMOS_API_KEY=csk_your_key_here
```

Behavioral settings live in `$HERMES_HOME/crosmos.json`:

```json
{
  "api_url": "https://api.crosmos.dev",
  "space_name": "hermes-agent",
  "visibility": "private"
}
```

| Setting | Default | Description |
|---|---|---|
| `api_url` | `https://api.crosmos.dev` | Crosmos API root |
| `space_name` | `hermes-agent` | Space used for automatic recall and ingest |
| `visibility` | `private` | `private` or `org` for newly ingested memories |

Run setup again to change these values:

```bash
hermes memory setup crosmos
```

Entering a new API key replaces the profile's current key; leaving the key
blank keeps it. Changing `space_name` switches automatic recall and ingestion
for the next Hermes session. Existing memories remain in the previous Crosmos
space and can be selected again later by rerunning setup.

## Verify

```bash
hermes memory status
```

Then start Hermes and ask something that depends on earlier context. Successful
automatic recall is displayed as:

```text
🌌 Crosmos — recalled 3 memories
```

## Development

This project uses uv for environments, dependency resolution, testing, and
lockfile maintenance:

```bash
uv sync
uv run pytest
```

Hermes installs this repository directly as a directory plugin and installs
the declared `crosmos` dependency from `plugin.yaml`. No direct HTTP client or
handwritten Crosmos endpoint calls are used by the provider.

## Uninstall

```bash
hermes config set memory.provider ""
hermes plugins remove crosmos
```

## License

MIT
