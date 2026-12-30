# Integration patterns

Generic patterns that held up in review and E2E. Adapt them to the service;
do not copy service-specific names, scopes or data shapes.

## API client

- A typed async client in `api/` on HA's shared `aiohttp` session, with no
  HA imports, so it can be unit tested with fixtures alone.
- Parse responses into dataclasses at the edge. Unknown fields are ignored and
  missing required fields raise a parse error, not a `KeyError` deep inside an
  entity.
- Map errors to a small set: auth failed, forbidden or missing scope, rate
  limited (with the `Retry-After` value), unavailable, unexpected. The
  coordinator and config flow act on those, never on raw status codes.
- Probe the service version once at setup and refuse versions below the
  supported minimum with a clear error.

## Config flow and auth

Offer every auth method the service supports, behind a menu step. A typical
set:

- **API token:** a single field, validated with one cheap authenticated call.
  Store it in `entry.data`, never in options or logs.
- **OAuth 2.0 authorization code with PKCE:** subclass
  `config_entry_oauth2_flow.AbstractOAuth2FlowHandler`.
  - When users bring their own client, use `application_credentials`.
  - When the service supports dynamic client registration, register a public
    client per entry, store its `client_id`, and register a
    `LocalOAuth2ImplementationWithPkce` for that entry at setup.
  - Use HA's `async_get_redirect_uri` and document enabling My Home
    Assistant: many services reject plain-HTTP LAN redirect URIs.
- **Client credentials** for headless or machine accounts, when offered.
- An external OIDC provider (for example Pocket ID) usually sits in front of
  the service's own login. The integration still talks OAuth to the service,
  not to the provider. Test the full chain in E2E.

Flow rules:

- `auth` is a reserved step id in the OAuth handler. Name the menu step
  something else (for example `auth_method`), and implement an
  `async_step_<id>` for every menu option.
- Discovery documents may advertise public URLs that HA cannot reach from the
  server. Keep the browser-facing authorization endpoint as discovered, but
  rebase server-to-server endpoints (token, registration, revocation) onto the
  URL the user configured.
- Request the minimum scopes. When optional scopes are missing, set the entry
  up anyway, skip the entities that need them, and raise a repair with a fix
  flow. Never fail setup for an optional scope.
- Implement `reauth` (expired or revoked credentials, `ConfigEntryAuthFailed`)
  and `reconfigure` (URL or method change), keeping the same unique ID.
- "Sign in again" may skip the consent screen when the service remembers
  consent per client. Registering a fresh client forces consent; handle the
  service's registration rate limit with its own abort reason.
- Set the unique ID from a stable account identifier, not the URL or token.

## Coordinator

- One `DataUpdateCoordinator` per entry builds an immutable snapshot of
  everything the entities need in one refresh.
- Respect the service: a sensible default interval, an options-flow override
  with a floor, and on HTTP 429 honour `Retry-After` or the rate-reset header,
  back off, then return to the normal interval.
- Raise `ConfigEntryAuthFailed` for auth errors so HA starts reauth, and
  `UpdateFailed` for transient ones. Never turn an error into zeros.

## Entities

- One service device per entry (`DeviceEntryType.SERVICE`) with a
  `configuration_url`.
- `has_entity_name = True`, translated names via `translation_key`, icons in
  `icons.json`, stable unique IDs from the entry ID plus a key.
- Pick the right platform: `sensor` with device and state classes,
  `binary_sensor` for yes/no, `calendar` for dated items, `todo` for lists,
  `geo_location` for points on the built-in map card.
- `None` or unavailable when the data does not exist. Unknown, unavailable
  and zero are different states.
- Disable noisy or niche entities by default
  (`entity_registry_enabled_default = False`).
- `geo_location` entities cache their name. When the label changes, remove
  and recreate the entity instead of reaching into HA internals.

## Diagnostics, repairs, translations

- `diagnostics.py` uses `async_redact_data` for tokens, client secrets, emails,
  titles and free text, and adds safe summaries (counts, granted and missing
  scopes, service version).
- Repairs for actionable states only: missing scopes, unsupported version,
  deprecated options. Each has a fix flow or clear steps.
- `strings.json` is the source; `translations/en.json` mirrors it. Flow
  description placeholders render in the server language, not the viewer's,
  so keep translated text static rather than building it in placeholders.

## Quality scale

Keep `quality_scale.yaml` honest: `done`, `todo`, or `exempt` with a comment
tied to real behaviour. It is a self-assessment: a custom integration cannot
claim an official tier. Silver is the floor (reauth, unavailable handling,
parallel updates, docs). Aim for Gold (diagnostics, discovery where the
service supports it, reconfigure, repairs, translations, icons, disabled
entities, stale device removal).

## Optional extras

- **Lovelace cards:** when cards should install on their own, ship them as a
  separate Marketplace `plugin` repository. When they belong to the
  integration, use TypeScript and Lit in `frontend/`, built with a pinned
  toolchain into `custom_components/<domain>/www/`, committed, and registered
  at startup with a URL that carries the version and a content digest. CI
  rebuilds and fails on any diff. Use only public HA frontend APIs; a card
  that depends on internals breaks on HA updates.
- **Blueprints:** ship them under `custom_components/<domain>/blueprints/`
  and copy them into HA's blueprint folder after HA has started. Never
  overwrite a user's edited file, copy atomically, and reload automations
  that use a restored blueprint. Document any text format the blueprint parses
  (for example a calendar description) as a contract with a test.
- **Map:** start with `geo_location` entities on HA's built-in map card
  before writing a custom map card.
