# Windows: SOPS with `op run`

On Windows, `SOPS_AGE_KEY_CMD` does not work reliably with `sops.exe`: SOPS
does not pick the key up. Inject `SOPS_AGE_KEY` with `op run` instead, from the
repository root. `<vault>`, `<item>`, `<field>`, `<target>` and `REQUIRED_VAR`
are placeholders supplied by the user; never print or commit a real reference.

```powershell
$envFile = $null
$prevSopsBin = $env:SOPS_BIN
$prevSopsEditor = $env:SOPS_EDITOR
$gitBash = 'C:\Program Files\Git\bin\bash.exe'
try {
    # A unique file per invocation, created inside the cleanup scope.
    $envFile = (New-TemporaryFile).FullName
    Set-Content -Path $envFile -Value 'SOPS_AGE_KEY=op://<vault>/<item>/<field>'
    $sops = mise which sops
    $env:SOPS_BIN = $sops -replace '\\', '/'
    # Preferred: non-editor flow through the repository's scripts.
    op run --env-file=$envFile -- $gitBash scripts/validate-sops-secrets.sh <target> REQUIRED_VAR 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Error 'SOPS validation failed (details withheld).' }
    # Fallback for human edits only (temporary plaintext editor file). Omit
    # --input-type/--output-type for recognized extensions; for a custom
    # filename pass the file's real format (dotenv, yaml, json, ...).
    # $env:SOPS_EDITOR = 'code --wait'
    # op run --env-file=$envFile -- $sops edit <target> 2>$null
} finally {
    if ($envFile) { Remove-Item -LiteralPath $envFile -ErrorAction SilentlyContinue }
    # Restore any pre-existing values; remove only what was previously unset.
    if ($null -eq $prevSopsBin) { Remove-Item Env:SOPS_BIN -ErrorAction SilentlyContinue } else { $env:SOPS_BIN = $prevSopsBin }
    if ($null -eq $prevSopsEditor) { Remove-Item Env:SOPS_EDITOR -ErrorAction SilentlyContinue } else { $env:SOPS_EDITOR = $prevSopsEditor }
}
```

The script name above is an example from a repository that ships such
helpers; use the repository's own scripts, or run `$sops` directly (for
example `op run --env-file=$envFile -- $sops decrypt ... 2>$null > $null` for a
no-output check).

## Rules

- `op run` injects `SOPS_AGE_KEY` only into the child process and masks it in
  output. The env file holds only the `op://` pointer, never the key. Use a
  unique file per invocation (never a fixed name, so concurrent sessions
  cannot overwrite or delete each other's file), create it inside the `try`,
  delete only that file in `finally`, and never print, commit or leave it behind.
- `op run` can echo a rejected `op://` reference in its error (for example an
  item title with unsupported characters). Redirect its stderr (`2>$null`) for
  key-access commands, check the exit code, and report a generic failure
  instead of relaying the raw error.
- Each wrapped command can read 1Password. The advance disclosure still
  applies: access is read-only, and the prompt grants CLI access broadly.
- Use Git Bash by full path (`C:\Program Files\Git\bin\bash.exe`). Plain `bash`
  can resolve to WSL (`C:\Windows\System32\bash.exe`), where `mise` and
  `SOPS_BIN` are invisible.
- Resolve sops with `mise which sops` (a filesystem path, not a secret).
  `SOPS_BIN` may carry only that path; the forward-slash form is for Git Bash
  compatibility. Do not repurpose it for anything else.
- Run from the repository root so relative target paths resolve.
- Remove the env file in a `finally` block and restore `SOPS_BIN` / `SOPS_EDITOR`
  to their previous values (removing them only if they were unset), so later
  commands in the same session neither inherit nor lose them.
- `sops edit` still uses a SOPS-owned plaintext temp file; apply the VS Code
  Local History exclusion and cleanup from the main skill.

## Optional helper

An `Invoke-SopsOp` PowerShell helper in the user's dotfiles repo (in progress)
may wrap this recipe. Using it is optional and does not relax the rules above.
