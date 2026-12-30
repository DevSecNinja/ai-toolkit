# Testing and end-to-end proof

Two layers: fast offline unit tests that gate every commit, and a container
suite that proves the integration against the real service.

## Unit tests

- Use `pytest-homeassistant-custom-component`. Its `hass` fixture runs a real
  HA core in-process; sockets are disabled, so every upstream call goes
  through a fake client or recorded fixtures.
- Shared `conftest.py` and a `common.py` with a fake API client, entry
  factories per auth method, and seeded data shapes. Tests mirror modules:
  `test_config_flow.py`, `test_coordinator.py`, `test_sensor.py`, and so on.
- Snapshot entity states, attributes, device info and diagnostics with
  syrupy. Review snapshot diffs like code; never update them blindly.
- Cover every config flow branch: each auth method, each error, reauth,
  reconfigure, missing scopes, already configured, rate-limited
  registration.
- 100% branch coverage is the gate. When a line is hard to reach, refactor it
  rather than excluding it.
- Run the same suite against the floor: `mise run test-minimum` syncs the
  `minimum` group into its own venv (`.venv-minimum`) and coverage file.
- Avoid importing heavy HA integrations (for example `mobile_app`) in unit
  tests; they pull optional dependencies. Use a narrow stand-in and keep the
  real behaviour for E2E.
- Do not silence logging globally; it breaks HA's `caplog` fixture. When
  patching a stdlib function HA also uses (for example `shutil.copyfile`),
  scope the fake to your own paths and accept every keyword argument.

## E2E stack

For a cloud-only service there is no upstream container. Run HA against a
small fake server that implements the recorded contract, and add an opt-in,
read-only live smoke test that stays inside the public rate budget. Never put
real account credentials in the repository.

Containers for a self-hostable service, pinned by tag and managed by
Renovate:

- the upstream service at its minimum supported version,
- the OIDC provider when OAuth runs through one (for example Pocket ID),
- Home Assistant at the version under test, with the integration mounted
  from the working tree,
- Playwright, for browser checks of cards and dashboards.

Design rules:

- Put the containers in one network namespace (or give them consistent
  hostnames) so the same URLs work from the host, from HA's server side and
  from the browser. Mismatched URLs are the most common OAuth failure.
- Seed everything through public APIs: create the HA owner with onboarding,
  the upstream account and data, the OIDC client and user. Credentials are
  throwaway and live only in the compose files or generated at start.
- A single driver script (`tests/e2e/run.sh`) with subcommands, for example
  `up` (start, seed and smoke test), `test`, `down`, `reset-ha`, `demo`, `probe`, `pull`,
  `logs`, plus card commands when cards exist. CI calls the same subcommands,
  so local and CI runs match.
- Guard shared stacks with `flock` so parallel agents or terminals do not
  restart containers under each other's tests.
- Restarting the container that owns a shared network namespace breaks every
  container that joins it; restart those too. Restarting a joiner (for
  example HA) on its own is fine.
- HA persists config entry changes asynchronously. Poll for the expected
  state with a timeout instead of sleeping or asserting at once.

Scenarios worth covering, per auth method:

- set up, entities appear with real values,
- missing optional scope: entry loads, entities skipped, repair raised,
- revoke or expire the credential: reauth starts and recovers,
- token refresh and rotation across an HA restart,
- upstream outage and recovery: unavailable, then back without a reload,
- diagnostics download is redacted.

Simulated expiry and restarts are not a multi-day soak. Report them as what
they are.

## Browser checks and the demo

- Approve the OAuth consent with a plain HTTP client against the real
  provider, which is faster and steadier than a browser. Use Playwright for
  cards and dashboards. With streaming map tiles, `networkidle` never settles; wait for concrete elements with a
  bounded timeout.
- Store screenshots as CI artifacts within the repository's retention cap
  (often 7 days).
- `run.sh demo` resets HA in the disposable stack, onboards it, adds a
  sample dashboard and prints the URL and throwaway logins. It leaves the
  integration unconfigured, so the user can try every sign-in method in the
  browser.

## E2E in CI

- A separate `e2e.yml`, triggered on pull requests and pushes to `main` that
  touch the integration, frontend, `tests/e2e`, lockfiles or tool pins.
- Pull images in the background while the unit environment installs. An
  image cache rarely pays off for images over 1 GB.
- Publish JUnit results, upload container logs on failure, and keep every
  step a single command so the shared inline-script lint passes.
