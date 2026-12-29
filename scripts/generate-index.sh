#!/bin/bash

# Generate INDEX.md from .apm/ and the reviewable external APM snapshots.
#
# .apm/ is the single source of truth. Prompt primitives
# (.apm/prompts/<category>-<name>.prompt.md) carry `title`, `category` and
# `description`; instruction primitives (.apm/instructions/<name>.instructions.md)
# carry `description` and `applyTo`. This script reads those and writes INDEX.md
# plus the auto-generated block in README.md.

set -euo pipefail
shopt -s nullglob

echo "📑 Generating prompt index..."

# Extract a single scalar frontmatter field (handles quoted values and YAML
# block scalars like `description: |` / `>` whose text spans indented lines).
get_field() {
    awk -v key="$2" '
    NR==1 && $0!="---" { exit }
    NR==1 { infm=1; next }
    infm && $0=="---" { exit }
    infm && $0 ~ "^" key ":" {
      sub("^" key ": *", "")
      # Block scalar indicator (| or >, optionally with chomping like |-, >-).
      if ($0 ~ /^[|>][+-]?[0-9]*[[:space:]]*$/) {
        block=1
        next
      }
      gsub(/^["'\'']|["'\'']$/, "")
      print
      exit
    }
    block {
      # A dedented (non-indented) non-blank line ends the block scalar.
      if ($0 ~ /^[^[:space:]]/) { exit }
      line=$0
      sub(/^[[:space:]]+/, "", line)
      if (line=="") next
      out = (out=="" ? line : out " " line)
    }
    END { if (block) print out }
  ' "$1"
}

# Title-case a slug like "home-assistant" -> "Home Assistant".
titlecase() {
    echo "$1" | sed 's/-/ /g' | awk '{ for (i=1;i<=NF;i++){ $i=toupper(substr($i,1,1)) substr($i,2) } print }'
}

print_skill() {
    local skill_dir title description
    skill_dir=$(dirname "$1")
    title=$(titlecase "$(basename "${skill_dir}")")
    description=$(get_field "$1" description)
    echo "- **[${title}](/$1)** - ${description}"
}

# Everything below is written to INDEX.md through a single redirect so the
# generated file is assembled in one place (and shellcheck stays happy).
{
    cat <<'EOF'
# 📑 Primitive Index

> Auto-generated index of all available APM primitives

EOF

    echo "## 📂 Prompts"
    echo ""

    # Collect categories from frontmatter, unique + sorted.
    categories=$(for f in .apm/prompts/*.prompt.md; do get_field "${f}" category; done | sort -u)

    while IFS= read -r category; do
        [ -n "${category}" ] || continue
        category_title=$(titlecase "${category}")
        echo "### 📁 ${category_title}"
        echo ""
        for f in .apm/prompts/*.prompt.md; do
            file_category=$(get_field "${f}" category)
            [ "${file_category}" = "${category}" ] || continue
            title=$(get_field "${f}" title)
            description=$(get_field "${f}" description)
            echo "- **[${title}](/${f})** - ${description}"
        done
        echo ""
    done <<<"${categories}"

    # Process APM instruction primitives (shipped in the package).
    if compgen -G ".apm/instructions/*.instructions.md" >/dev/null; then
        echo "## 📐 Instructions"
        echo ""
        echo "> Long-lived behavior rules deployed to each harness's instruction directory"
        echo ""
        for f in .apm/instructions/*.instructions.md; do
            title=$(basename "${f}" .instructions.md)
            title=$(titlecase "${title}")
            description=$(get_field "${f}" description)
            applyTo=$(get_field "${f}" applyTo)
            echo "- **[${title}](/${f})** (\`${applyTo}\`) - ${description}"
        done
        echo ""
    fi

    # Process APM skill primitives (shipped in the package).
    if compgen -G ".apm/skills/*/SKILL.md" >/dev/null; then
        echo "## 🧠 Skills"
        echo ""
        echo "> Model-invoked guides deployed to each harness's skills directory"
        echo ""
        for f in .apm/skills/*/SKILL.md; do
            print_skill "${f}"
        done
        echo ""
    fi

    # Only dependency deployments, not ignored local copies or personal skills.
    # The staged snapshot used by stage-index.sh has no Git metadata.
    printed_header=0
    for f in .agents/skills/*/SKILL.md; do
        grep -Fxq "  - ${f}" apm.lock.yaml || continue
        if [ "${printed_header}" -eq 0 ]; then
            echo "## 🤝 Bundled Skills"
            echo ""
            echo "> External skills installed by the full toolkit, not the lean fleet install (see \`apm.yml\`)"
            echo ""
            printed_header=1
        fi
        print_skill "${f}"
    done
    if [ "${printed_header}" -eq 1 ]; then
        echo ""
    fi

    # Process APM agent primitives (shipped in the package).
    if compgen -G ".apm/agents/*.agent.md" >/dev/null; then
        echo "## 🧑‍✈️ Agents"
        echo ""
        echo "> Invocable specialist personas deployed to each harness's agents directory"
        echo ""
        for f in .apm/agents/*.agent.md; do
            title=$(get_field "${f}" name)
            if [ -z "${title}" ]; then
                base=$(basename "${f}" .agent.md)
                title=$(titlecase "${base}")
            fi
            description=$(get_field "${f}" description)
            echo "- **[${title}](/${f})** - ${description}"
        done
        echo ""
    fi

    # Bundled agents materialized from APM dependencies. These are committed under
    # .github/agents/ as a reviewable snapshot (the prompt-hijacking review gate);
    # skip our own agents' deploy copies (those are authored under .apm/agents/).
    if compgen -G ".github/agents/*.agent.md" >/dev/null; then
        printed_header=0
        for f in .github/agents/*.agent.md; do
            base=$(basename "${f}")
            [ -f ".apm/agents/${base}" ] && continue
            if [ "${printed_header}" -eq 0 ]; then
                echo "## 🤝 Bundled Agents"
                echo ""
                echo "> External agents pulled via APM dependencies, committed here as a reviewable snapshot (see \`apm.yml\`)"
                echo ""
                printed_header=1
            fi
            title=$(get_field "${f}" name)
            if [ -z "${title}" ]; then
                title=$(titlecase "${base%.agent.md}")
            fi
            description=$(get_field "${f}" description)
            echo "- **[${title}](/${f})** - ${description}"
        done
        [ "${printed_header}" -eq 1 ] && echo ""
    fi

    # Process .github/prompts directory (repo-local Copilot prompts, not part of the package).
    if [ -d ".github/prompts" ]; then
        echo "## 🤖 GitHub Copilot Prompts"
        echo ""
        echo "> Prompts optimized for use with GitHub Copilot in this repository"
        echo ""
        for f in .github/prompts/*.md; do
            base=$(basename "${f}")
            # Skip APM-deployed copies (their .apm/prompts source is already indexed above).
            [ -f ".apm/prompts/${base}" ] && continue
            title=$(basename "${f}" .md)
            title=$(basename "${title}" .prompt)
            title=$(titlecase "${title}")
            description=$(get_field "${f}" description)
            echo "- **[${title}](/${f})** - ${description}"
        done
    fi

    cat <<'EOF'

---

_This index is automatically generated from `.apm/` and the bundled APM snapshots._
EOF
} >INDEX.md

echo "✅ Index generated successfully!"

echo "📝 Injecting index into README.md..."
if ! awk '
  BEGIN { in_section=0 }
  NR==FNR {
    index_lines[FNR]=$0
    index_end=FNR-3
    next
  }
  /<!-- INDEX_START -->/ {
    starts++
    print
    print "<!-- This section is auto-generated by scripts/generate-index.sh -->"
    print ""
    while (index_end>=5 && index_lines[index_end] ~ /^[[:space:]]*$/) index_end--
    for (i=5; i<=index_end; i++) print index_lines[i]
    print ""
    in_section=1
    next
  }
  /<!-- INDEX_END -->/ { ends++; in_section=0 }
  !in_section { print }
  END {
    if (starts!=1 || ends!=1 || in_section) {
      print "README.md must contain one complete index marker pair" > "/dev/stderr"
      exit 1
    }
  }
' INDEX.md README.md >README.md.tmp; then
    rm -f README.md.tmp
    exit 1
fi
mv README.md.tmp README.md

echo "✅ README.md updated with latest index!"
