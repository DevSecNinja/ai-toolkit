---
name: sops-secrets
description: "Use when creating, editing, generating, reviewing, or validating SOPS-encrypted secret files (for example secret.sops.env) with an Age key held in 1Password, or when troubleshooting SOPS/Age/`op` access, including on Windows. Enforces advance disclosure before any 1Password access, never prints keys or decrypted values, and prefers non-editor flows over `sops edit`. If the repository ships its own sops-secrets skill or scripts, follow those for repo-specific paths, naming and helpers."
targets:
  - copilot
  - claude
  - agent-skills
---

# Manage SOPS secrets safely

Generic procedure for SOPS-encrypted files whose Age identity lives in
1Password. Every `<vault>`, `<item>`, `<field>`, `<target>` and `<app>` below
is a placeholder, never a real reference.

## Repo-specific layer

If the repository has its own helper scripts (generator, validator), its own
`sops-secrets` skill, or file-layout and naming rules, those take precedence
for paths, variable names and sentinel policy. This skill supplies the safety
rules, disclosure, key-access and platform guidance they build on. Do not
invent helper scripts that the repository does not have.

## Hard safety rules

- Never print an Age private key or a decrypted secret value.
- Never print a configured `op://` reference, the value of `SOPS_AGE_KEY_CMD`
  or `SOPS_AGE_KEY`, or the contents of an `op run` env file. Use redacted
  commands (`op read "<reference withheld>"`) in notices.
- Give the [advance disclosure](references/disclosure.md) before every
  operation that may touch 1Password, including indirect access through SOPS
  or a helper, and even when already authenticated.
- Never redirect decrypted SOPS output to a plaintext file, and never commit
  plaintext `.env` files, keys, editor backups or temporary files.
- Keep the encrypted file encrypted before and after every operation.
- After a timeout, denial or failure, do not retry automatically. Explain the
  failure without sensitive output, show the new exact retry plan, and wait
  for the user to confirm. An earlier authorization does not cover a retry.
- Use disposable Age identities in tests; never a production key in CI or
  fixtures.

## Key access

Use the 1Password CLI as the only key source. Require an installed `op`, an
authenticated account and an unlocked 1Password Desktop with CLI integration.

- **macOS/Linux:** SOPS-native `SOPS_AGE_KEY_CMD='op read "op://<vault>/<item>/<field>"'`.
  SOPS invokes the executable itself; do not shell-evaluate the value yourself.
  Prefix each SOPS or helper invocation with the assignment (a bare assignment
  is not exported and later commands will not inherit it). A prefix applies to
  that one command only, so it never overwrites a `SOPS_AGE_KEY_CMD` already set
  in the session. Make sure shell tracing (`set -x`) is off first, because the
  shell would print the assignment, including the reference, before any
  redirect applies. If you must export it instead, do it in a subshell
  (`( export ...; sops ... )`) so the session's existing value is untouched.

  ```sh
  SOPS_AGE_KEY_CMD='op read "op://<vault>/<item>/<field>"' sops decrypt ... 2>/dev/null >/dev/null
  ```

  When no identity works, SOPS can echo the full `SOPS_AGE_KEY_CMD` value in
  its error output. Discard or filter SOPS stderr for key-access commands
  (`2>/dev/null`, keeping the exit status) and report a generic failure
  instead of relaying the raw error.
- **Windows:** `SOPS_AGE_KEY_CMD` does not work with `sops.exe`. Use a temp env
  file containing `SOPS_AGE_KEY=op://<vault>/<item>/<field>` and run the
  command through `op run --env-file=<temp> -- <command>`. The full recipe,
  including Git Bash, `SOPS_BIN` and cleanup, is in
  [references/windows-op-run.md](references/windows-op-run.md).

The Age identity field must hold exactly one `AGE-SECRET-KEY-...` line. A
password field flattened into a comment-prefixed line is invalid; store only
the key line, or use a Secure Note with real newlines.

## Preferred: non-editor flow

Prefer flows that never open a plaintext editor file:

1. Put non-secret structure in the dotenv file and give every random value the
   plaintext sentinel `GENERATE`, then encrypt it in place.
2. Fill each sentinel with a generator script that pipes the value to
   `sops set --value-stdin` (JSON-encoded; requires SOPS 3.11.0 or later,
   check `sops --version`) so it never appears in arguments,
   history, logs or plaintext files. Fill only variables whose decrypted value
   is exactly `GENERATE`, preserve existing values, and write through an
   encrypted temporary file that replaces the target only after SOPS verifies it.
3. Validate (below). Rotation is a deliberate manual step, not part of generation.

Use the repository's generator if it has one; otherwise propose one and get
approval before adding it.

## Fallback: `sops edit`

Use only for human-supplied values or rotation. Disclose in advance that SOPS
writes a temporary plaintext editor file outside the repository, so this is
not an in-memory operation.

```sh
SOPS_EDITOR='code --wait' sops edit "<target>"
```

SOPS infers the format from recognized extensions (`.yaml`, `.json`, `.env`,
`.ini`). For a custom filename, pass matching `--input-type` and
`--output-type` (`dotenv`, `yaml`, `json`, ...) for the file's real format;
never force `dotenv` on a YAML or JSON target.

VS Code Local History can keep a plaintext copy of that temporary file (on
Windows under `%APPDATA%\Code\User\History` and `%TEMP%\<digits>\`). Before
editing, require a `workbench.localHistory.exclude` pattern that matches the
temporary file's actual name, which follows the target's filename (shown
here for `secret*.sops.env`; adapt it for other names such as
`prod.sops.env`), in the workspace or user settings:

```json
"workbench.localHistory.exclude": {
  "**/secret*.sops.env": true,
  "**/Temp/**/secret*.sops.env": true,
  "**/tmp/**/secret*.sops.env": true
}
```

If no pattern matches the target's name, add one first, or temporarily
disable Local History in the editing window; cleanup afterwards does not
protect an interrupted edit. The exclude only applies when the file opens in
a window that uses those settings. After every edit, check the History folder
and delete any entry folder whose `entries.json` `resource` points at the
SOPS temporary file, without printing its contents. Remove temp files and
environment variables in a `finally` block (or equivalent).

## Validate

Without printing values, confirm that the file is SOPS-encrypted
(`sops filestatus` reports plaintext files with a successful exit code, so
inspect its JSON for `"encrypted": true`), that it decrypts
(`sops decrypt ... > /dev/null`), that required variable names exist, and that
no `GENERATE` or `CHANGE_ME` sentinel remains. Stream decrypted output into a
parser; never assign it to a variable or file. Prefer the repository's
validator when it has one. Then check `git status` for the target, scan with
`gitleaks dir --redact .` if available, and confirm no temporary or generated
files remain.

## Troubleshooting

- **`op` missing or unauthenticated:** install it, or ask the user to unlock
  1Password Desktop and enable CLI integration. Show a new retry plan first.
- **Cannot decrypt:** confirm the identity matches a recipient of the target.
- **No standalone identity line / flattened comment line:** see Key access.
- **`sops` not found or `mise` misbehaves on Windows:** resolve it with
  `mise which sops` and follow the Windows recipe.
- **Plain `bash` fails to find `mise` or `SOPS_BIN` on Windows:** it may be WSL;
  call Git Bash by full path.
- **Generation is a no-op:** the values are already populated; expected.

## Optional helper

The user's dotfiles repo is adding an `Invoke-SopsOp` PowerShell helper that
wraps the Windows `op run` recipe. If it is installed, it may be used instead
of the manual recipe; the same disclosure and safety rules still apply. It is
not required.
