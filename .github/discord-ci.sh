#!/usr/bin/env bash
# Posts the CI result to Discord as one embed, in the officekit "CI Pipeline" style.
# Source: lahooks ci/discord-ci.sh, copied into each repo as .github/discord-ci.sh. Wire it as the
# last job (or last step, with `if: ${{ always() }}`) and set the secret with `discord-ci <owner/repo>`.
# always(), not !cancelled(): a cancelled run must post its card too, or the stop reaches no one.
#
#   notify:
#     needs: [<every gate job>]
#     # As every tixena repo: a card for the default branch and for pull requests, not for every branch push
#     if: ${{ always() && github.repository == '<owner/repo>' && (github.event_name == 'pull_request' || github.ref_name == github.event.repository.default_branch) }}
#     runs-on: ubuntu-latest
#     steps:                    # always() on each step too, so a cancelled run cannot skip one
#       - if: always()
#         uses: actions/checkout@<sha> # with: sparse-checkout: .github
#       # A run stopped by hand posts a grey Cancelled card instead of a red one.
#       - if: cancelled()
#         run: echo RUN_CANCELLED=true >> "$GITHUB_ENV"
#       - if: always()
#         run: .github/discord-ci.sh
#         env:
#           DISCORD_WEBHOOK: ${{ secrets.DISCORD_WEBHOOK_URL }}
#           FOOTER: <Name> CI
#           GATES: |                  # one gate per line: <emoji>|<name>|<job result or step outcome>
#             🔍|Lint|${{ needs.lint.result }}
#           REPO: ${{ github.repository }}
#           BRANCH: ${{ github.head_ref || github.ref_name }}
#           COMMIT_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
#           COMMIT_URL: ${{ github.server_url }}/${{ github.repository }}/commit/${{ github.event.pull_request.head.sha || github.sha }}
#           PR_NUMBER: ${{ github.event.pull_request.number }}
#           PR_TITLE: ${{ github.event.pull_request.title }}
#           PR_URL: ${{ github.event.pull_request.html_url }}
#           PR_AUTHOR: ${{ github.event.pull_request.user.login }}
#           PUSH_MSG: ${{ github.event.head_commit.message }}
#           PUSH_AUTHOR: ${{ github.event.head_commit.author.name }}
#           ACTOR: ${{ github.actor }}
#           RUN_URL: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}
#           TIMESTAMP: ${{ github.event.head_commit.timestamp }}
#
# Context goes in through env, never into the script body, so a commit message cannot inject shell.
set -uo pipefail

if [[ -z "${DISCORD_WEBHOOK:-}" ]]; then
  # An annotation, not a log line: a run that should have posted a card says so on its summary.
  # Dependabot runs read Dependabot's own secrets, so the URL must be set there too.
  echo "::warning::Skipping Discord notification: DISCORD_WEBHOOK_URL is not set for ${ACTOR:-this run}"
  exit 0
fi

icon() { case "$1" in success) printf '✅';; failure) printf '❌';; cancelled) printf '⏹️';; *) printf '⏭️';; esac; }

# Only failed or timed-out gates fail the card; a gate skipped after one of them adds nothing. The
# first one gets the run link. In a run cancelled by hand (RUN_CANCELLED=true) a cancelled gate is
# the stop, not a failure.
FAILED=()
STATUS=""
while IFS='|' read -r emoji name result; do
  [[ -z "$name" ]] && continue
  [[ "$result" == failure || ( "$result" == cancelled && "${RUN_CANCELLED:-}" != true ) ]] && FAILED+=("$name")
  STATUS+="${STATUS:+$'\n'}${emoji} ${name}: $(icon "$result")"
done <<< "$GATES"

# A pull request reads as its title and opener; its merge commit would say nothing.
PR=""
if [[ -n "${PR_NUMBER:-}" ]]; then
  MSG="$PR_TITLE"; AUTHOR="${PR_AUTHOR:-$ACTOR}"; PR="[#${PR_NUMBER}: ${PR_TITLE}](${PR_URL})"
else
  MSG=$(printf '%s' "${PUSH_MSG:-}" | head -n1); AUTHOR="${PUSH_AUTHOR:-$ACTOR}"
fi

# The failure card is TixGraft's: red, a siren, and @here so a red build is seen.
FIRST="${FAILED[0]:-}"
if [[ -z "$FIRST" && "${RUN_CANCELLED:-}" == true ]]; then
  TITLE="⏹️ $FOOTER — Cancelled"; DESC="The run was cancelled before it finished; nothing failed."; COLOR=9807270; PING=""
elif [[ -z "$FIRST" ]]; then
  TITLE="✅ CI Pipeline Success"; DESC="All checks passed successfully!"; COLOR=3066993; PING=""
else
  LIST="${FAILED[0]}"; n=${#FAILED[@]}
  for ((i = 1; i < n; i++)); do LIST+=$([[ $i -eq $((n - 1)) ]] && echo " and " || echo ", ")"${FAILED[i]}"; done
  TITLE="🚨 $FOOTER — Failure"; DESC="$LIST failed!"; COLOR=15158332; PING="@here"
fi

PAYLOAD=$(jq -n \
  --arg title "$TITLE" --arg desc "$DESC" --argjson color "$COLOR" \
  --arg repo "$REPO" --arg branch "$BRANCH" --arg author "$AUTHOR" \
  --arg commit "[\`${COMMIT_SHA:0:7}\`](${COMMIT_URL}) ${MSG:-(no message)}" \
  --arg pr "$PR" --arg failed "$FIRST" --arg ping "$PING" --arg run_url "$RUN_URL" --arg status "$STATUS" \
  --arg footer "$FOOTER" --arg ts "${TIMESTAMP:-}" \
  '(if $ping != "" then {content: $ping, allowed_mentions: {parse: ["everyone"]}} else {} end) + {embeds: [({
      title: $title, description: $desc, color: $color,
      fields: (
        [ {name: "Repository", value: $repo, inline: true},
          {name: "Branch", value: $branch, inline: true},
          {name: "Author", value: $author, inline: true},
          {name: "Commit", value: $commit[0:1024]} ]
        + (if $pr != "" then [ {name: "Pull Request", value: $pr[0:1024]} ] else [] end)
        + (if $failed != "" then [ {name: "Failed Step", value: ($failed + " · [View run](" + $run_url + ")")} ] else [] end)
        + [ {name: "Build Status", value: $status} ]
      ),
      footer: {text: $footer}
    } + (if $ts != "" then {timestamp: $ts} else {} end))]}')

RESPONSE=$(mktemp)
SEP='?'; [[ "$DISCORD_WEBHOOK" == *\?* ]] && SEP='&'
CODE=$(curl -s -o "$RESPONSE" -w '%{http_code}' -H 'Content-Type: application/json' -d "$PAYLOAD" "${DISCORD_WEBHOOK}${SEP}wait=true")
if [[ "$CODE" == 200 || "$CODE" == 204 ]]; then
  echo "Discord notification sent (HTTP $CODE)"
else
  # A broken webhook must not turn a green build red, but it must be visible in the log.
  echo "::warning::Discord notification failed (HTTP $CODE): $(cat "$RESPONSE")"
fi
