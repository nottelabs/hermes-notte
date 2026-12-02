# Notte for Hermes Agent

Use a Notte cloud browser with Hermes' `browser_exec` tool. Hermes creates a Notte session when it needs a browser, drives it over Chrome DevTools Protocol (CDP), and stops it during session cleanup.

## Setup

Requires Hermes Agent **0.23.6 or later**.

1. Install the plugin with `hermes plugins install https://github.com/nottelabs/hermes-notte`. Once listed in the Hermes catalog, `hermes plugins install notte` installs the reviewed revision.
2. Get a Notte API key from [the Notte console](https://console.notte.cc/).
3. Run `hermes tools`, open **Browser Automation**, and choose **Notte**. Enter the API key when prompted. If you have a running Hermes gateway, reload its plugins or restart it before starting a new conversation.
4. Ask Hermes to open `https://example.com/` with `browser_exec` and read the title.

Hermes selects Notte when `browser.cloud_provider` is set to `notte`. You can verify that it used the remote browser by checking for `Created Notte session` in Hermes' agent log. If Notte rejects a session request, Hermes can fall back to local Chromium and logs the fallback reason.

## Settings

Set these optional values in the active Hermes profile's `.env` or with `hermes config set`.

| Setting | Value |
| --- | --- |
| `NOTTE_PROXIES` | Two-letter residential proxy country. Defaults to `us`. Set `true` for Notte's default proxy selection or `false` to disable proxies. |
| `NOTTE_MAX_DURATION_MINUTES` | Absolute session lifetime. Notte defaults to 15 minutes. Accepts 1–1440. |
| `NOTTE_IDLE_TIMEOUT_MINUTES` | Time without provider activity before Notte closes the session. Notte defaults to 3 minutes. Accepts 1–30. |
| `NOTTE_API_URL` | HTTPS URL of a custom Notte API. Defaults to `https://api.notte.cc`. |

Hermes can replace cached sessions at the provider's maximum lifetime. With Hermes versions that only track absolute expiry, keep Notte's idle timeout longer than Hermes' `browser.inactivity_timeout` to give Hermes time to retire idle sessions first.

## Network and credentials

Session start and stop requests go to `api.notte.cc` or the HTTPS endpoint you configure. Hermes resolves `NOTTE_API_KEY` for the active profile, and the plugin uses it as a bearer credential for that endpoint. Hermes connects to the secure CDP URL returned by Notte. Sites you browse receive traffic from the hosted browser and, when enabled, its residential proxy. Sessions and proxies may consume Notte credits.

The plugin runs no subprocesses and collects no telemetry. Hermes manages the API key and stores it in the active profile.

## Development

With a supported Hermes source checkout and its test environment, run `PYTHONPATH=/path/to/hermes-agent python -m pytest tests -q` from this directory. Validate the installable package using `hermes plugins validate . --install-deps`.

The provider originated in [Leo's Hermes fork](https://github.com/leo-notte/hermes-agent). It uses the public browser provider and profile credential APIs. The project is licensed under MIT.
