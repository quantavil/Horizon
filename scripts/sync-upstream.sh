#!/usr/bin/env bash
# Bring new commits from the original Horizon into this fork.
# Paths in REMOVED stay deleted and this fork's README is kept.
set -euo pipefail
cd "$(dirname "$0")/.."

REMOVED=(
    CHANGELOG.md CODE_OF_CONDUCT.md CONTRIBUTING.md SECURITY.md
    Dockerfile docker-compose.yml .dockerignore
    .github/ISSUE_TEMPLATE .github/pull_request_template.md
    .github/workflows/release.yml .github/workflows/deploy-docs.yml
    .github/workflows/daily-summary.yml.disabled
    scripts/release.py scripts/daily-run.sh scripts/pages-language-index.sh scripts/check_mcp.py
    skills docs data/config.github.json data/config.example.json data/presets.json
    profiles/ai-creator profiles/flightsim-news
    # Features this fork does not ship
    src/mcp src/setup/wizard.py src/setup/presets.py src/setup/ai_recommend.py
    src/setup/prompts.py src/setup/tag_aliases.py
    'src/services/email*' 'src/services/webhook*' 'src/services/wechat*'
    src/services/wecom.py src/services/feishu.py src/services/pages.py
    'src/scrapers/twitter*' src/scrapers/openbb.py src/scrapers/gdelt.py
    'tests/test_mcp*' 'tests/test_email*' 'tests/test_webhook*' 'tests/test_wechat*'
    'tests/test_twitter*' 'tests/test_minimax*'
    tests/test_ai_recommend.py tests/test_gdelt.py tests/test_litellm_client.py
    tests/test_openbb_scraper.py tests/test_presets.py tests/test_run_listing_recovery.py
    tests/test_setup_wizard.py tests/test_subscriber_corruption.py
    tests/test_release.py tests/test_horizon_skill.py
)

branch=$(git symbolic-ref --short HEAD)
[ "$branch" = main ] || { echo "Switch to main first (now on $branch)." >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "Commit or stash your changes first." >&2; exit 1; }
git remote get-url upstream >/dev/null 2>&1 || git remote add upstream https://github.com/Thysrael/Horizon.git

git fetch upstream
if git merge-base --is-ancestor upstream/main HEAD; then
    echo "Already up to date."
    exit 0
fi

git -c merge.ours.driver=true merge --no-commit --no-ff upstream/main || true
git rev-parse -q --verify MERGE_HEAD >/dev/null || exit 1
git rm -r -q -f --ignore-unmatch -- "${REMOVED[@]}"

# This fork has newer library versions, so rebuild the lock file from upstream's.
if git diff --name-only --diff-filter=U | grep -qx uv.lock && ! git diff --name-only --diff-filter=U | grep -qx pyproject.toml; then
    git show MERGE_HEAD:uv.lock > uv.lock
    uv lock --upgrade
    git add uv.lock
fi

conflicts=$(git diff --name-only --diff-filter=U)
if [ -n "$conflicts" ]; then
    printf 'These files need a manual fix:\n%s\n' "$conflicts" >&2
    echo "Fix them, then: git add <file> && git commit    (to undo: git merge --abort)" >&2
    exit 1
fi
if ! uv run --extra dev pytest -q; then
    echo "Tests failed, so the merge is not committed. To undo: git merge --abort" >&2
    exit 1
fi
git commit --no-edit
echo "Merged upstream. To publish: git push"
