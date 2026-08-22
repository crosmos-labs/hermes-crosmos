<div align="center">

<img src="./docs/banner.png" alt="crosmos for hermes" width="100%" />

# @crosmos/hermes

<p><em>automatic, persistent context for Hermes Agent, powered by Crosmos.</em></p>

</div>

<br>

You use Hermes normally. Relevant context is recalled before meaningful turns,
and completed turns are saved automatically to your selected Crosmos memory
space.

This standalone [Hermes Agent](https://github.com/NousResearch/hermes-agent)
memory provider is powered entirely by the typed Crosmos Python SDK.

For Hermes's provider model and lifecycle, see the [memory provider
guide](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/memory-providers.md)
and [CLI reference](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/reference/cli-commands.md).

> [!IMPORTANT]
> Hermes Agent 0.18.2 or newer is required. Start a new Hermes session after
> setup or configuration changes to activate Crosmos.

## Requirements

- Hermes Agent 0.18.2 or newer
- Python 3.11–3.13
- A Crosmos API key from [console.crosmos.dev](https://console.crosmos.dev)

## Install

```sh
hermes plugins install crosmos-labs/hermes-crosmos
hermes memory setup crosmos
```

The setup wizard stores `CROSMOS_API_KEY` in the active Hermes profile's
`.env`, writes non-secret settings to `$HERMES_HOME/crosmos.json`, and
activates `memory.provider: crosmos`. It prompts for the API URL, default
space, and whether newly ingested memories should be private or
organization-visible.

You can also run the installer:

```sh
curl -fsSL https://raw.githubusercontent.com/crosmos-labs/hermes-crosmos/main/install.sh | bash
```

Start a new Hermes session after setup.

## How It Works

| Lifecycle | Behavior |
| --- | --- |
| Session start | Loads the active profile configuration and credential, then resolves the configured space by name and creates it when missing. |
| Before meaningful turns | Searches Crosmos with hybrid retrieval and injects relevant memories into the turn. |
| After completed turns | Sends the user and assistant exchange to Crosmos. Failed submissions remain buffered for retry. |
| Session boundaries | Retries pending submissions on the next turn, session end, session switch, or shutdown. |
| Profile isolation | Resolves `CROSMOS_API_KEY` through Hermes's profile-aware secret scope. |

## Tools

| Tool | Purpose |
| --- | --- |
| `crosmos_recall` | Search persistent memories with hybrid retrieval. |
| `crosmos_remember` | Queue an explicit durable fact for ingestion. |
| `crosmos_forget` | Forget a memory by ID. |

The tools are available when the Hermes `memory` toolset is enabled.

## Commands

```sh
hermes plugins install crosmos-labs/hermes-crosmos
hermes memory setup crosmos
hermes memory status
hermes plugins update crosmos
hermes config set memory.provider ""
hermes plugins remove crosmos
```

Run setup again to change the API URL, default space, visibility, or API key.
Use `hermes memory status` to confirm the active provider configuration.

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
| --- | --- | --- |
| `api_url` | `https://api.crosmos.dev` | Crosmos API root. |
| `space_name` | `hermes-agent` | Space used for automatic recall and ingestion. |
| `visibility` | `private` | `private` or `org` for newly ingested memories. |

Entering a new API key replaces the profile's current key; leaving the key
blank keeps it. Changing `space_name` switches automatic recall and ingestion
for the next Hermes session. Existing memories remain in the previous Crosmos
space and can be selected again later by rerunning setup.

## Verify

```sh
hermes memory status
```

Start Hermes and ask something that depends on earlier context. Successful
automatic recall is displayed as:

```text
🌌 Crosmos — recalled 3 memories
```

## Troubleshooting

### Configuration changes are not active

Start a new Hermes session after setup or after changing `crosmos.json`.

### Authentication or space setup fails

Run setup again with a valid API key and space configuration:

```sh
hermes memory setup crosmos
```

The configured default space is resolved by name and created automatically when
the account can create it.

### Provider dependencies are unavailable

Update the installed plugin and its declared dependency:

```sh
hermes plugins update crosmos
```

## Development

This project uses uv for environments, dependency resolution, testing, and
lockfile maintenance:

```sh
uv sync
uv run pytest
```

Hermes installs this repository directly as a directory plugin and installs
the declared `crosmos` dependency from `plugin.yaml`. No direct HTTP client or
handwritten Crosmos endpoint calls are used by the provider.

## Uninstall

```sh
hermes config set memory.provider ""
hermes plugins remove crosmos
```

## License

MIT
