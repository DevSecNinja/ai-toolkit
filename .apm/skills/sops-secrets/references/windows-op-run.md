# Windows: SOPS with `op run`

On Windows, `SOPS_AGE_KEY_CMD` does not work reliably with `sops.exe`: SOPS
does not pick the key up. Inject `SOPS_AGE_KEY` with `op run` instead, from the
repository root. `<vault>`, `<item>`, `<field>`, `<target>` and `REQUIRED_VAR`
are placeholders supplied by the user; never print or commit a real reference.

```powershell
$envFile = Join-Path $env:TEMP 'sops-age.env'
Set-Content -Path $envFile -Value 'SOPS_AGE_KEY=op://<vault>/<item>/<field>'
$gitBash = 'C:\Program Files\Git\bin\bash.exe'
try {
    $sops = mise which sops
    $env:SOPS_BIN = $sops -replace '\\', '/'
    # Preferred: non-editor flow through the repository's scripts.
    op run --env-file=$envFile -- $gitBash scripts/validate-sops-secrets.sh <target> REQUIRED_VAR
    # Fallback for human edits only (temporary plaintext editor file):
    # $env:SOPS_EDITOR = 'code --wait'
    # op run --env-file=$envFile -- $sops edit --input-type dotenv --output-type dotenv <target>
} finally {
    Remove-Item $envFile -ErrorAction SilentlyContinue
    Remove-Item Env:SOPS_BIN, Env:SOPS_EDITOR -ErrorAction SilentlyContinue
}
```

The script name above is an example from a repository that ships such
helpers; use the repository's own scripts, or run `$sops` directly (for
example `op run --env-file=$envFile -- $sops decrypt ... > $null` for a
no-output check).

## Rules

- `op run` injects `SOPS_AGE_KEY` only into the child process and masks it in
  output. The env file holds only the `op://` pointer, never the key. Delete it
  in `finally`, never print or commit it, and never leave it behind.
- Each wrapped command can read 1Password. The advance disclosure still
  applies: access is read-only, and the prompt grants CLI access broadly.
- Use Git Bash by full path (`C:\Program Files\Git\bin\bash.exe`). Plain `bash`
  can resolve to WSL (`C:\Windows\System32\bash.exe`), where `mise` and
  `SOPS_BIN` are invisible.
- Resolve sops with `mise which sops` (a filesystem path, not a secret).
  `SOPS_BIN` may carry only that path; the forward-slash form is for Git Bash
  compatibility. Do not repurpose it for anything else.
- Run from the repository root so relative target paths resolve.
- Remove the env file and every environment variable you set in a `finally`
  block so later commands in the same session do not inherit them.
- `sops edit` still uses a SOPS-owned plaintext temp file; apply the VS Code
  Local History exclusion and cleanup from the main skill.

## Optional helper

An `Invoke-SopsOp` PowerShell helper in the user's dotfiles repo (in progress)
may wrap this recipe. Using it is optional and does not relax the rules above.
