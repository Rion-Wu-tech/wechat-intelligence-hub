#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
codex_root="${CODEX_HOME:-$HOME/.codex}"
explicit_skill_root=""
with_sqlcipher=0
with_html=0
agent_specs=("__rion_sentinel__")
skill_names=("__rion_sentinel__")

usage() {
  cat <<'EOF'
Usage: ./scripts/install.sh [--with-sqlcipher] [--with-html] [--agent <codex|claude|cursor|workbuddy|qoder|all>] [--skill-root <dir>] [--prefix <dir>] [wechat-cli] [wechat-intelligence-hub]
With no skill names, the complete WeChat Intelligence Hub is installed.
--agent accepts a single name, a comma-separated list, or "all" (default: codex).
--skill-root overrides --agent and installs skills directly into the specified directory.
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --with-sqlcipher)
      with_sqlcipher=1
      shift
      ;;
    --with-html)
      with_html=1
      shift
      ;;
    --agent)
      [ "$#" -ge 2 ] || { echo "Missing value for --agent" >&2; exit 2; }
      agent_specs+=("$2")
      shift 2
      ;;
    --agent=*)
      agent_specs+=("${1#--agent=}")
      shift
      ;;
    --skill-root)
      [ "$#" -ge 2 ] && [ -n "$2" ] || { echo "Missing value for --skill-root" >&2; exit 2; }
      explicit_skill_root="$2"
      shift 2
      ;;
    --skill-root=*)
      explicit_skill_root="${1#--skill-root=}"
      [ -n "$explicit_skill_root" ] || { echo "Missing value for --skill-root" >&2; exit 2; }
      shift
      ;;
    --prefix)
      [ "$#" -ge 2 ] && [ -n "$2" ] || { echo "Missing value for --prefix" >&2; exit 2; }
      codex_root="$2"
      shift 2
      ;;
    --prefix=*)
      codex_root="${1#--prefix=}"
      [ -n "$codex_root" ] || { echo "Missing value for --prefix" >&2; exit 2; }
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --*)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
    *)
      skill_names+=("$1")
      shift
      ;;
  esac
done

wechat_hub_source="$repo_root/projects/wechat-intelligence-hub"
wechat_hub_target="$codex_root/share/wechat-intelligence-hub/projects/wechat-intelligence-hub"
wechat_reader_source="$repo_root/projects/rion-wechat-reader"
wechat_reader_target="$codex_root/share/wechat-intelligence-hub/projects/rion-wechat-reader"

resolve_agent_root() {
  case "$1" in
    codex)
      printf '%s\n' "$codex_root/skills"
      ;;
    claude)
      printf '%s\n' "$HOME/.claude/skills"
      ;;
    cursor)
      printf '%s\n' "$HOME/.cursor/skills"
      ;;
    workbuddy)
      printf '%s\n' "$HOME/.workbuddy/skills"
      ;;
    qoder)
      printf '%s\n' "$HOME/.qoder/skills"
      ;;
    *)
      return 1
      ;;
  esac
}

skill_roots=("__rion_sentinel__")
add_skill_root() {
  candidate_root="$1"
  [ -n "$candidate_root" ] || return 0
  for existing_root in "${skill_roots[@]}"; do
    [ "$existing_root" = "$candidate_root" ] && return 0
  done
  skill_roots+=("$candidate_root")
}

if [ -n "$explicit_skill_root" ]; then
  add_skill_root "$explicit_skill_root"
else
  requested_agents=("__rion_sentinel__")
  if [ "${#agent_specs[@]}" -le 1 ]; then
    requested_agents+=("codex")
  else
    for entry in "${agent_specs[@]}"; do
      [ "$entry" = "__rion_sentinel__" ] && continue
      OLD_IFS="$IFS"
      IFS=','
      for raw_part in $entry; do
        trimmed="$(printf '%s' "$raw_part" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' | tr '[:upper:]' '[:lower:]')"
        [ -n "$trimmed" ] || continue
        if [ "$trimmed" = "all" ]; then
          requested_agents+=(codex claude cursor workbuddy qoder)
        else
          if ! resolve_agent_root "$trimmed" >/dev/null; then
            IFS="$OLD_IFS"
            echo "Unknown --agent value: $trimmed (supported: codex, claude, cursor, workbuddy, qoder, all)" >&2
            exit 2
          fi
          requested_agents+=("$trimmed")
        fi
      done
      IFS="$OLD_IFS"
    done
  fi
  if [ "${#requested_agents[@]}" -le 1 ]; then
    requested_agents+=("codex")
  fi
  for agent_name in "${requested_agents[@]}"; do
    [ "$agent_name" = "__rion_sentinel__" ] && continue
    add_skill_root "$(resolve_agent_root "$agent_name")"
  done
fi

if [ "${#skill_names[@]}" -le 1 ]; then
  skill_names=(wechat-cli wechat-intelligence-hub)
else
  clean_names=("__rion_sentinel__")
  for skill_name in "${skill_names[@]}"; do
    [ "$skill_name" = "__rion_sentinel__" ] && continue
    clean_names+=("$skill_name")
  done
  set -- "${clean_names[@]}"
  shift
  skill_names=("$@")
fi

# The intelligence Skill depends on the read-only CLI. Keep the dependency
# automatic so users install one product instead of assembling components.
has_hub=0
has_cli=0
for skill_name in "${skill_names[@]}"; do
  [ "$skill_name" = "wechat-intelligence-hub" ] && has_hub=1
  [ "$skill_name" = "wechat-cli" ] && has_cli=1
done
if [ "$has_hub" -eq 1 ] && [ "$has_cli" -eq 0 ]; then
  skill_names=(wechat-cli "${skill_names[@]}")
fi

# Deduplicate names while preserving order.
# Bash 3.2 with `set -u` treats an empty array expansion as unbound, so keep a
# sentinel until argument construction is complete.
resolved_skills=("__rion_sentinel__")
for skill_name in "${skill_names[@]}"; do
  already_added=0
  for existing in "${resolved_skills[@]}"; do
    [ "$existing" = "$skill_name" ] && already_added=1
  done
  [ "$already_added" -eq 0 ] && resolved_skills+=("$skill_name")
done

set -- "${resolved_skills[@]}"
shift

# Preflight every target before copying anything, so a conflict cannot leave a
# partially installed set of skills behind.
for skill_name in "$@"; do
  source_dir="$repo_root/skills/$skill_name"
  if [ ! -f "$source_dir/SKILL.md" ]; then
    echo "Unknown skill: $skill_name" >&2
    exit 2
  fi
  for root_dir in "${skill_roots[@]}"; do
    [ "$root_dir" = "__rion_sentinel__" ] && continue
    target_dir="$root_dir/$skill_name"
    if [ -e "$target_dir" ] || [ -L "$target_dir" ]; then
      echo "Already exists, not overwritten: $target_dir" >&2
      exit 3
    fi
  done
  if [ "$skill_name" = "wechat-intelligence-hub" ] && { [ -e "$wechat_hub_target" ] || [ -L "$wechat_hub_target" ]; }; then
    echo "Already exists, not overwritten: $wechat_hub_target" >&2
    exit 3
  fi
  if [ "$skill_name" = "wechat-cli" ] && { [ -e "$wechat_reader_target" ] || [ -L "$wechat_reader_target" ]; }; then
    echo "Already exists, not overwritten: $wechat_reader_target" >&2
    exit 3
  fi
  if [ "$skill_name" = "wechat-cli" ] && [ "$with_sqlcipher" -eq 1 ]; then
    for entry in rion-wechat-cli rion-wechat-reader rion-wechat-access; do
      if [ -e "$codex_root/bin/$entry" ] || [ -L "$codex_root/bin/$entry" ]; then
        echo "Already exists, not overwritten: $codex_root/bin/$entry" >&2
        exit 3
      fi
    done
  fi
done

installed_wechat_hub=0
installed_wechat_reader=0
primary_skill_root=""

for root_dir in "${skill_roots[@]}"; do
  [ "$root_dir" = "__rion_sentinel__" ] && continue
  if [ -z "$primary_skill_root" ]; then
    primary_skill_root="$root_dir"
  fi
  mkdir -p "$root_dir"
  for skill_name in "$@"; do
    source_dir="$repo_root/skills/$skill_name"
    target_dir="$root_dir/$skill_name"
    cp -R "$source_dir" "$target_dir"
    echo "Installed: $skill_name -> $target_dir"
    if [ "$skill_name" = "wechat-intelligence-hub" ]; then
      installed_wechat_hub=1
    fi
    if [ "$skill_name" = "wechat-cli" ]; then
      installed_wechat_reader=1
    fi
  done
done

if [ "$installed_wechat_reader" -eq 1 ]; then
  mkdir -p "$(dirname "$wechat_reader_target")"
  cp -R "$wechat_reader_source" "$wechat_reader_target"
  echo "Installed reader core -> $wechat_reader_target"

  if [ "$with_sqlcipher" -eq 1 ]; then
    reader_install_args=(--prefix "$codex_root")
    if [ -n "${RION_WECHAT_SQLCIPHER_WHEEL:-}" ]; then
      reader_install_args+=(--sqlcipher-wheel "$RION_WECHAT_SQLCIPHER_WHEEL")
    else
      reader_install_args+=(--with-sqlcipher)
    fi
    if [ -n "${RION_WECHAT_ZSTANDARD_WHEEL:-}" ]; then
      reader_install_args+=(--zstandard-wheel "$RION_WECHAT_ZSTANDARD_WHEEL")
    fi
    "$wechat_reader_target/install.sh" "${reader_install_args[@]}"
  fi

  cat <<'EOF'

Rion WeChat CLI is installed in read-only mode.
Ask Codex to run the installed wechat-cli Skill's reader.sh self-test,
then reader.sh access-plan --pretty. Follow its state before running setup.
For guided first access, ask Codex to run access.sh onboard and follow the
five-step onboarding reference. You do not need to copy keys into the chat.
Installation does not acquire database keys. Never send keys or passwords
to Codex, maintainers, community chats, or Issues.

Without authorized database inputs, macOS notification previews may be
available as an explicitly incomplete incoming-only fallback.
EOF
fi

if [ "$installed_wechat_hub" -eq 1 ]; then
  mkdir -p "$(dirname "$wechat_hub_target")"
  python3 "$wechat_hub_source/scripts/build_release.py" \
    --root "$wechat_hub_source" \
    --out "$wechat_hub_target"
  echo "Installed engine -> $wechat_hub_target"
  if [ "$with_html" -eq 1 ]; then
    bash "$wechat_hub_target/scripts/setup_html.sh"
  else
    echo "For HTML reports, run: bash \"$wechat_hub_target/scripts/setup_html.sh\""
    echo "Pandoc is also required. Markdown commands do not require nh3."
  fi

  cat <<'EOF'

WeChat Intelligence Hub needs a private local Profile before its daily ranking can match your work.
Next, ask Codex:
  $wechat-intelligence-hub 帮我初始化微信个人情报库。先检查个人说明、当前计划和微信标签；缺少时给我准备清单。

The installer also placed the local engine under CODEX_HOME (or --prefix), so no
WECHAT_HUB_HOME setting is required for normal Skill calls.
EOF
fi

echo "Installed primary skill root: $primary_skill_root"
echo "Restart your local AI Agent (Codex / Claude Code / Cursor / WorkBuddy / Qoder / Antigravity) to refresh skill discovery."
