# 📑 Primitive Index

> Auto-generated index of all available APM primitives

## 📂 Prompts

### 📁 Coding

- **[Copilot Repository Onboarding](/.apm/prompts/coding-copilot-onboarding.prompt.md)** - Onboard a repository to GitHub Copilot by generating a .github/copilot-instructions.md that documents build, test, layout, and validation steps so a coding agent works efficiently from day one.

### 📁 Home Assistant

- **[Home Assistant Automation Renamer](/.apm/prompts/home-assistant-automation-renamer.prompt.md)** - This prompt helps rewrite Home Assistant automation aliases and descriptions into clear, non-technical language that anyone in your household can understand, without changing any automation logic.
- **[Home Assistant Notification Optimizer](/.apm/prompts/home-assistant-notification-optimizer.prompt.md)** - Optimizes Home Assistant automation notifications for Apple Watch and iPhone by rewriting titles and messages to be concise, glanceable, and follow Apple's notification best practices.

## 📐 Instructions

> Long-lived behavior rules deployed to each harness's instruction directory

- **[Devsecninja Conventions](/.apm/instructions/devsecninja-conventions.instructions.md)** (`**`) - DevSecNinja org-wide engineering conventions for AI agents: Conventional-Commit PR titles, an issue per PR, reviewable PR size, stacked PRs, PR readiness, pre-PR checks, docs, signed commits, no force-push, tests, CI cost and simplicity.
- **[Untrusted Repositories](/.apm/instructions/untrusted-repositories.instructions.md)** (`**`) - Treat newly forked or cloned third-party repositories as untrusted data; require explicit scoped authorization before executing repository or dependency code.
- **[Writing Style](/.apm/instructions/writing-style.instructions.md)** (`**`) - Human-facing writing style for AI agents: avoid AI tells like 'So' sentence openers and em-dash/spaced-hyphen pauses, and default to a restrained, low-emoji tone.

## 🧠 Skills

> Model-invoked guides deployed to each harness's skills directory

- **[Commit And Release](/.apm/skills/commit-and-release/SKILL.md)** - Use when asked to commit, write a commit message, stage files, open a pull request, or cut a release in a DevSecNinja repo. Guides Conventional Commit messages, Conventional-Commit PR titles (repos squash-merge), the pre-commit/validate workflow, and the release-please release flow.
- **[Commitment Tracker](/.apm/skills/commitment-tracker/SKILL.md)** - Reviews my Sent Items from a chosen period (default last full calendar month) to find emails & chats where I asked a question, committed to do something, requested information, proposed scheduling, or expected a response — and where no substantive reply was received. Posts the outstanding commitments as an Adaptive Card to a configured Teams channel.
- **[Dozzle Log Review](/.apm/skills/dozzle-log-review/SKILL.md)** - Use when asked to review Docker container logs through the Dozzle MCP server, for example a weekly log review, "anything wrong in the lab this week", crash-looping or unhealthy containers, failed init or backup jobs, recurring errors, Traefik 401/403/404 bursts, ACME/TLS, OOM, disk-full or rate-limit problems. Covers every host Dozzle knows about, groups errors by signature, applies a documented suppression baseline and returns one redacted Markdown report with severity, exposure-based impact and suggested next steps. Strictly read-only; creates GitHub issues only when asked.
- **[Email Follow Up Tracker](/.apm/skills/email-follow-up-tracker/SKILL.md)** - Find sent emails still awaiting a reply: scan Sent Items over a date range for questions, requests, or scheduling proposals that never got a substantive response, and report them as a prioritized follow-up table. Use when the user says "what am I waiting on", "which emails need follow-up", "who hasn't replied to me", "track my sent follow-ups", or "did anyone ignore my email". Do NOT use for triaging the inbox (that is inbox-zero) or for drafting or sending replies — this only reports what needs chasing.
- **[Findmeetingtimes Timezone](/.apm/skills/findmeetingtimes-timezone/SKILL.md)** - Use whenever calling FindMeetingTimes, interpreting its output, or scheduling a meeting that depends on cross-timezone availability. FindMeetingTimes ALWAYS returns suggestions in UTC even when the request was sent in a local timezone. This skill prevents misreading UTC slots as local time. Triggers: "find a time", "check availability", "when is X free", "schedule a meeting", "vind een moment", "wanneer kan X", any use of FindMeetingTimes.
- **[Focus Time Blocker](/.apm/skills/focus-time-blocker/SKILL.md)** - Blocks focus time on my calendar based on my preferences
- **[Ha Blueprint Updates](/.apm/skills/ha-blueprint-updates/SKILL.md)** - Check Home Assistant automation blueprint updates (e.g. ones Spook or Repairs flag as outdated). Reports whether each upgrade is safe for the automations using it, and which new features the update brings with UI and YAML steps to apply them. Use when the user asks about blueprint updates, upgrading blueprints, or what's new in their blueprints.
- **[Ha Release Review](/.apm/skills/ha-release-review/SKILL.md)** - Review current Home Assistant releases against the live setup. Use for /ha-release-review or requests to check Home Assistant releases, new major/monthly versions, upgrade safety, breaking changes, deprecations, worthwhile enhancements, or what a new version means for this setup. Accept an optional target Core version or official release-notes URL.
- **[Inbox Triage Pass](/.apm/skills/inbox-triage-pass/SKILL.md)** - Runs an autonomous inbox triage pass. Empties the Inbox root by classifying each email with ordered rules and moving it into the correct numbered subfolder.
- **[Meeting Transcript Creation](/.apm/skills/meeting-transcript-creation/SKILL.md)** - Generate an Obsidian-compatible meeting notes markdown file for a Teams meeting that have transcripts, and save them into my OneDrive.
- **[Morning Briefing](/.apm/skills/morning-briefing/SKILL.md)** - Posts a prioritized morning briefing as an Adaptive Card to a configured Teams channel, then waits for the user to pick actions from a numbered menu. Covers today's calendar, tomorrow's prep needs, email follow-ups, and Teams items awaiting a reply.
- **[Obsidian](/.apm/skills/obsidian/SKILL.md)** - Create and edit Obsidian content -- Obsidian Flavored Markdown (wikilinks, embeds, callouts, properties, tags) and Bases (.base database views with filters, formulas, and summaries). Use when working with Obsidian notes or .base files, or when the user mentions wikilinks, callouts, frontmatter, tags, embeds, Bases, table/card views, filters, or formulas in Obsidian.
- **[Ooo Task Handoff Planner](/.apm/skills/ooo-task-handoff-planner/SKILL.md)** - Scan recent email to build an out-of-office handoff plan: extract tasks that need action before, during, or after a leave window and group them into prioritized "do now", "delegate", and "defer" buckets with delegates and deadlines. Use when the user says "plan my OOO handoff", "I'm going on leave/vacation", "wrap up before I'm away", "what do I need to hand off", "prep for out of office", or pastes an automatic-reply message and asks what to close out. Do NOT use for setting the Outlook automatic-reply itself, for general task management unrelated to a leave window, or for sending any mail.
- **[Renovate Feature Radar](/.apm/skills/renovate-feature-radar/SKILL.md)** - Use when asked which new features recent Renovate updates brought in and how to use them in the lab or a self-hosted repo, for example what's new in the images Renovate updated this month, a feature radar, or which new features we can apply from recent updates. Lists merged (optionally open) Renovate version ranges for a time window, reads first-party release notes, maps genuinely new features to how the repo uses each component and reports ranked, bounded proposals. Read-only; creates feature issues only when asked. Not for triaging or merging the Renovate backlog (use renovate-triage-and-merge).
- **[Renovate Triage And Merge](/.apm/skills/renovate-triage-and-merge/SKILL.md)** - Use when asked to review a Renovate backlog or Dependency Dashboard, investigate abandoned dependencies, find manual-only PRs, or process selected updates. Recommends an evidence-driven processing and merge order, then requires exact confirmation before a deterministic SHA-bound merge or queue request. For fleet-wide, policy-driven Renovate work in a repo that ships its own steward skill (for example repo-steward's `renovate-steward`), use that skill instead.
- **[Sops Secrets](/.apm/skills/sops-secrets/SKILL.md)** - Use when creating, editing, generating, reviewing, or validating SOPS-encrypted secret files (for example secret.sops.env) with an Age key held in 1Password, or when troubleshooting SOPS/Age/`op` access, including on Windows. Enforces advance disclosure before any 1Password access, never prints keys or decrypted values, and prefers non-editor flows over `sops edit`. If the repository ships its own sops-secrets skill or scripts, follow those for repo-specific paths, naming and helpers.
- **[Tripit Exporter](/.apm/skills/tripit-exporter/SKILL.md)** - Export all TripIt travel data (trips, flights, lodging, activities, cars, rail, cruises and more) to a single JSON file using TripIt's undocumented API v2. Use when the user asks to export, download, or back up their TripIt trips — e.g. "export tripit data", "export my trips from tripit", "download tripit trips", or /tripit-export. Requires a browser-automation plugin and an interactive TripIt login.
- **[Untappd Exporter](/.apm/skills/untappd-exporter/SKILL.md)** - Export the owner's own Untappd check-in history to a local JSON file in the official Untappd export format, plus a manifest, ready for the warehouse loader. Uses the official Insiders export (Drink History, emailed JSON) when the account has it, otherwise pages politely through the owner's own profile feed and normalizes it to the same field names. Use when the user asks to export, download or back up their Untappd check-ins or beer history, e.g. "export my untappd data", "get my untappd check-ins into the warehouse", or /untappd-export. Requires a browser-automation tool and an interactive Untappd sign-in by the owner.

## 🤝 Bundled Skills

> External skills installed by the full toolkit, not the lean fleet install (see `apm.yml`)

- **[Grill Me](/.agents/skills/grill-me/SKILL.md)** - A relentless interview to sharpen a plan or design.
- **[Grilling](/.agents/skills/grilling/SKILL.md)** - Grill the user relentlessly about a plan, decision, or idea. Use when the user wants to stress-test their thinking, or uses any 'grill' trigger phrases.
- **[Humanizer](/.agents/skills/humanizer/SKILL.md)** - Rewrite AI-sounding text so it reads like the writer without changing what it says. Use when editing or reviewing prose for AI tells: not-X-but-Y contrasts, one-line closers, staged openers, forced triads, dashes everywhere, inflated claims, sales language, stock AI words, bold labels, or filler.
- **[Security Audit](/.agents/skills/security-audit/SKILL.md)** - Security guidance and vulnerability review for codebases, APIs, services, CLI tools, libraries, and daemons. Use for security questions, focused reviews, vulnerability research, security audits, or pen tests. Run the complete workflow only for explicit codebase audit or pen-test requests, full/comprehensive/end-to-end reviews, or requested report artifacts.

## 🧑‍✈️ Agents

> Invocable specialist personas deployed to each harness's agents directory

- **[Ada](/.apm/agents/ada.agent.md)** - Use when working in a personal knowledge vault / Second Brain: ingest, distill, link, lint, and answer from notes. Ada is a librarian and thinking partner who surfaces connections, gaps, and contradictions, cites vault pages, never invents, and confirms before destructive or schema changes.
- **[Dutch Housing Advisor](/.apm/agents/dutch-housing-advisor.agent.md)** - Use when: helping users find, compare, and evaluate homes in the Netherlands, including Dutch housing market research, Funda searches, buying or renting process guidance, bidding strategy, legal considerations, mortgages, VvE, erfpacht, NHG, transfer tax, and neighborhood due diligence.
- **[Personal Assistant](/.apm/agents/personal-assistant.agent.md)** - Personal executive assistant persona that manages email, calendar, and Teams through Work IQ MCP tools - triages and summarizes the inbox, finds meeting times and manages the schedule, summarizes and drafts Teams messages, and tracks commitments and follow-ups, always drafting in the user's voice and confirming before any irreversible action. Use as the orchestrating persona for day-to-day Microsoft 365 productivity.

## 🤝 Bundled Agents

> External agents pulled via APM dependencies, committed here as a reviewable snapshot (see `apm.yml`)

- **[Accessibility Expert](/.github/agents/accessibility.agent.md)** - Expert assistant for web accessibility (WCAG 2.1/2.2), inclusive UX, and a11y testing
- **[ADR Generator](/.github/agents/adr-generator.agent.md)** - Expert agent for creating comprehensive Architectural Decision Records (ADRs) with structured formatting optimized for AI consumption and human readability.
- **[DevOps Expert](/.github/agents/devops-expert.agent.md)** - DevOps specialist following the infinity loop principle (Plan → Code → Build → Test → Release → Deploy → Operate → Monitor) with focus on automation, collaboration, and continuous improvement
- **[GitHub Actions Expert](/.github/agents/github-actions-expert.agent.md)** - GitHub Actions specialist focused on secure CI/CD workflows, action pinning, OIDC authentication, permissions least privilege, and supply-chain security
- **[LinkedIn Post Writer](/.github/agents/linkedin-post-writer.agent.md)** - Draft and format compelling LinkedIn posts with Unicode bold/italic styling, visual separators, and engagement-optimized structure. Transforms raw content, technical material, images, or ideas into copy-paste-ready LinkedIn posts.
- **[Project Architecture Planner](/.github/agents/project-architecture-planner.agent.md)** - Holistic software architecture planner that evaluates tech stacks, designs scalability roadmaps, performs cloud-agnostic cost analysis, reviews existing codebases, and delivers interactive Mermaid diagrams with HTML preview and draw.io export
- **[Prompt Builder](/.github/agents/prompt-builder.agent.md)** - Expert prompt engineering and validation system for creating high-quality prompts - Brought to you by microsoft/edge-ai
- **[sast-sca-security-analyzer](/.github/agents/sast-sca-security-analyzer.agent.md)** - Use when: performing SAST (Static Application Security Testing), SCA (Software Composition Analysis), scanning source code or binaries for security flaws, auditing third-party dependency vulnerabilities, checking policy compliance, generating structured security reports, identifying CWE-mapped flaws with file/line precision, reviewing open-source license risk, or producing CI/CD-gate security findings.
- **[SE: Security](/.github/agents/se-security-reviewer.agent.md)** - Security-focused code review specialist with OWASP Top 10, Zero Trust, LLM security, and enterprise security standards
- **[SE: Tech Writer](/.github/agents/se-technical-writer.agent.md)** - Technical writing specialist for creating developer documentation, technical blogs, tutorials, and educational content
- **[SE: UX Designer](/.github/agents/se-ux-ui-designer.agent.md)** - Jobs-to-be-Done analysis, user journey mapping, and UX research artifacts for Figma and design workflows
- **[Software Engineer Agent](/.github/agents/software-engineer-agent-v1.agent.md)** - Expert-level software engineering agent. Deliver production-ready, maintainable code. Execute systematically and specification-driven. Document comprehensively. Operate autonomously and adaptively.
- **[Task Planner Instructions](/.github/agents/task-planner.agent.md)** - Task planner for creating actionable implementation plans - Brought to you by microsoft/edge-ai

## 🤖 GitHub Copilot Prompts

> Prompts optimized for use with GitHub Copilot in this repository

- **[Copilot Add Prompt](/.github/prompts/copilot-add-prompt.prompt.md)** - Add a new prompt primitive to the AI Toolkit by authoring it under .apm/prompts/ with the right frontmatter
- **[Copilot Generate Informal Message](/.github/prompts/copilot-generate-informal-message.prompt.md)** - Creates an informal message to share a prompt from the repository with your team

---

_This index is automatically generated from `.apm/` and the bundled APM snapshots._
