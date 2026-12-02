#!/usr/bin/env bash
# Type B: if upstream has a release that the base branch doesn't include yet, open a
# pull request that merges it. Run by .github/workflows/typeb-upstream-watch.yml from a
# checkout of the base branch with full history.
#
# Env: UPSTREAM_REPO (makeplane/plane), BASE_BRANCH (typeb/main), GITHUB_REPOSITORY,
# GH_TOKEN. CAN_PUSH=true when GH_TOKEN and the checkout may push branches that contain
# workflow files. Without it, a new release fails the run with the steps to merge by hand,
# and GitHub emails the failure. DRY_RUN=1 prints what it would push and open, and
# changes nothing.
set -euo pipefail

: "${UPSTREAM_REPO:?}" "${BASE_BRANCH:?}" "${GITHUB_REPOSITORY:?}"
CAN_PUSH=${CAN_PUSH:-false}
DRY_RUN=${DRY_RUN:-0}

run() {
  if [ "$DRY_RUN" = "1" ]; then
    echo "[dry run] $*"
  else
    "$@"
  fi
}

# The latest full release; drafts and prereleases are skipped.
tag=$(gh release view --repo "$UPSTREAM_REPO" --json tagName --jq .tagName)
if [[ ! "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "::notice::The latest upstream release, '$tag', isn't a vX.Y.Z tag. Nothing to do."
  exit 0
fi

git fetch --quiet --no-tags "https://github.com/$UPSTREAM_REPO.git" "+refs/tags/$tag:refs/tags/$tag"
sha=$(git rev-parse "refs/tags/$tag^{commit}")
if git merge-base --is-ancestor "$sha" HEAD; then
  echo "$BASE_BRANCH already includes $tag."
  exit 0
fi

branch="upstream/$tag"
title="chore: merge upstream $tag"

if [ "$CAN_PUSH" != "true" ]; then
  echo "::error::Upstream released $tag, which $BASE_BRANCH doesn't include. Add the UPSTREAM_SYNC_TOKEN secret so this workflow can open the merge pull request, or start it by hand (steps in the run summary)."
  cat >>"${GITHUB_STEP_SUMMARY:-/dev/stdout}" <<EOF
### Upstream released $tag

The default token can't push upstream's workflow files, so this run can't open the merge pull request. Add an \`UPSTREAM_SYNC_TOKEN\` secret (see \`deployments/typeb/README.md\`), or start the merge from a clone of this repo:

\`\`\`bash
git fetch --no-tags https://github.com/$UPSTREAM_REPO.git tag $tag
git push origin $tag^{commit}:refs/heads/$branch
\`\`\`

Then open a pull request from \`$branch\` into \`$BASE_BRANCH\`.
EOF
  exit 1
fi

# Any pull request for this release, even a closed one, means it's handled: closing one
# without merging skips that release.
existing=$(gh pr list --repo "$GITHUB_REPOSITORY" --head "$branch" --state all --json url --jq '.[].url')
if [ -n "$existing" ]; then
  echo "This release already has a pull request: $existing"
  exit 0
fi

body=$(mktemp)
cat >"$body" <<EOF
Upstream released [$tag](https://github.com/$UPSTREAM_REPO/releases/tag/$tag), and \`$BASE_BRANCH\` doesn't include it yet.

- [ ] Read the release notes for new migrations, env settings and breaking changes.
- [ ] Resolve any conflicts on \`$branch\`, then check that each file in \`TYPEB_CHANGES.md\` still has our change:
  \`\`\`bash
  git fetch origin
  git switch $branch
  git merge origin/$BASE_BRANCH
  \`\`\`
- [ ] If \`apps/api/migrations_lockfile.txt\` conflicts, keep upstream's line for each upstream app and ours for our own app. The migration check confirms the result.
- [ ] Merge with **Create a merge commit**. Squashing or rebasing drops upstream's history, and the next upstream merge then conflicts everywhere.
- [ ] Deploy the new \`main\` images to staging and smoke-test them, then tag a release.

Close this without merging to skip $tag. The next upstream release gets its own pull request.
EOF

run git push --quiet origin "$sha:refs/heads/$branch"
run gh pr create --repo "$GITHUB_REPOSITORY" --base "$BASE_BRANCH" --head "$branch" --title "$title" --body-file "$body"

if [ "$DRY_RUN" = "1" ]; then
  echo "--- body ---"
  cat "$body"
fi
