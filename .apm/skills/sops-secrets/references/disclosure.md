# Advance disclosure before 1Password access

Show a user-visible preamble, followed by the commands, before invoking
anything that may access 1Password. This covers sign-in, account checks,
SOPS-triggered key reads, generation, editing, validation, troubleshooting and
retries, even when already authenticated.

Include:

1. **Exact commands.** Resolve non-secret inputs (target paths, variable
   names, byte counts). Redact the reference as `op read "<reference withheld>"`
   or `SOPS_AGE_KEY=<reference withheld>`; a redacted command is a preview,
   not something to paste. Describe SOPS-triggered key reads as such, not as
   a standalone preflight.
2. **Purpose.** What each command or phase does and why it needs 1Password.
3. **Read/write scope.** State that the planned 1Password data access is
   read-only and that no vault items are created or changed. Mention
   authentication or session changes separately. Name every local file that
   will be created or changed (including temporary ciphertext and cleanup), or
   say none.
4. **Privacy.** How the Age key reaches SOPS without being printed, and how
   decrypted data is consumed in memory or discarded. For `sops edit`,
   disclose the SOPS-owned temporary plaintext editor file outside the
   repository (and the VS Code Local History risk); never call editing
   entirely in-memory. For `op run`, disclose the temporary env file, which
   holds only the reference, and its cleanup.
5. **Authorization scope.** Tell the user the 1Password prompt grants CLI
   access broadly even though the planned commands are narrow and read-only.
   The plan is a commitment about intended use, not a technically enforced
   least-privilege grant.

A single notice can cover a batch of helper runs only if it enumerates every
possible key-access operation (exact commands, phases, counts, variable names,
branch conditions). Read the helper first and expand loops and conditionals
instead of hiding them behind one command. If the plan changes, stop and show
a new notice.

Metadata and structural checks do not need key access. The count of potential
key reads is not a promise about the number of prompts.

## After a failure

Do not retry automatically. Explain the failure without sensitive output, show
the new exact retry plan (repeated sign-in, account checks and key reads
included), ask whether the user is ready, and wait.
