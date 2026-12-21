#!/usr/bin/env bash

set -e # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Version of towncrier that builds CHANGELOG.md, run with uvx
TOWNCRIER_VERSION="26.9.0"

# Function to print colored output
print_info() {
  echo -e "${GREEN}[INFO]${NC} $1"
}

print_error() {
  echo -e "${RED}[ERROR]${NC} $1"
}

print_warning() {
  echo -e "${YELLOW}[WARNING]${NC} $1"
}

# Function to update npm package version
update_npm_version() {
  local component=$1
  print_info "Updating $component version..."
  cd "src/$component"
  npm version "$VERSION" --no-git-tag-version
  cd -
}

# Function to update Python project version in pyproject.toml
update_python_version() {
  local component=$1
  print_info "Updating $component version..."
  cd "src/$component"

  if [ ! -f "pyproject.toml" ]; then
    print_error "pyproject.toml not found in src/$component!"
    exit 1
  fi

  if grep -q '^version = "' pyproject.toml; then
    sed -i.bak "s/^version = \".*\"/version = \"$VERSION\"/" pyproject.toml
    rm pyproject.toml.bak
    print_info "Updated pyproject.toml version to $VERSION"
  else
    print_error "Could not find version line in pyproject.toml"
    exit 1
  fi

  cd -
}

# Check if we're in a git repository
if ! git rev-parse --git-dir >/dev/null 2>&1; then
  print_error "Not a git repository. Please run this script from the root of your project."
  exit 1
fi

# Check if working directory is clean
if ! git diff-index --quiet HEAD --; then
  print_error "Working directory is not clean. Please commit or stash your changes first."
  exit 1
fi

# Ask user for release version number
echo ""
read -r -p "Enter release version number (e.g., 1.2.3): " VERSION

# Validate version format (basic semver check)
if ! [[ $VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  print_error "Invalid version format. Please use semantic versioning (e.g., 1.2.3)"
  exit 1
fi

print_info "Release version: $VERSION"

# Check if branch already exists
BRANCH_NAME="release/$VERSION"
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  print_error "Branch $BRANCH_NAME already exists!"
  exit 1
fi

# Create and checkout new branch
print_info "Creating branch: $BRANCH_NAME"
git checkout -b "$BRANCH_NAME"

# Update frontend
update_npm_version "frontend"

# Update SDK
update_npm_version "sdk"

# Update mail
update_npm_version "mail"

# Update backend pyproject.toml
update_python_version "backend"

# Run uv lock in backend
print_info "Running uv lock in backend..."
cd "src/backend"
uv lock
cd -

# Update summary pyproject.toml
update_python_version "summary"

# Run uv lock in summary
print_info "Running uv lock in summary..."
cd "src/summary"
uv lock
cd -

# Update agents pyproject.toml
update_python_version "agents"

# Run uv lock in agents
print_info "Running uv lock in agents..."
cd "src/agents"
uv lock
cd -

# Build CHANGELOG from the news fragments
print_info "Building CHANGELOG with towncrier..."

if [ ! -f "CHANGELOG.md" ]; then
  print_error "CHANGELOG.md not found in project root!"
  exit 1
fi

# Get current date in YYYY-MM-DD format
CURRENT_DATE=$(date +%Y-%m-%d)

if ! find changelog.d -name '*.*.md' | grep -q .; then
  print_warning "No news fragment in changelog.d: the release notes will be empty"
fi

# Gather changelog.d/*.md into a "[version] - YYYY-MM-DD" section of
# CHANGELOG.md, then delete them. The configuration is in towncrier.toml.
uvx "towncrier==$TOWNCRIER_VERSION" build --yes \
  --version "$VERSION" --date "$CURRENT_DATE"
print_info "Updated CHANGELOG.md"

# Update UPGRADE
print_info "Updating UPGRADE..."

if [ ! -f "UPGRADE.md" ]; then
  print_error "UPGRADE.md not found in project root!"
  exit 1
fi

# Upgrade notes are written under [Unreleased] in each pull request. Move them
# under a "v<version> - YYYY-MM-DD" heading and leave [Unreleased] empty for
# the next release. A release without upgrade notes gets no heading.
UPGRADE_UPDATED=false
if ! grep -q '^## \[Unreleased\]' UPGRADE.md; then
  print_warning "Could not find [Unreleased] section in UPGRADE.md"
elif awk '
  /^```/ { in_code = !in_code }
  !in_code && /^## / { in_unreleased = /^## \[Unreleased\]/; next }
  in_unreleased && NF { found = 1 }
  END { exit !found }
' UPGRADE.md; then
  awk -v heading="## v$VERSION - $CURRENT_DATE" '
    !done && /^## \[Unreleased\]/ {
      print
      print ""
      print heading
      done = 1
      next
    }
    { print }
  ' UPGRADE.md >UPGRADE.md.tmp
  mv UPGRADE.md.tmp UPGRADE.md
  UPGRADE_UPDATED=true
  print_info "Updated UPGRADE.md"
else
  print_info "No upgrade notes for this release, UPGRADE.md left unchanged"
fi

# Summary
echo ""
print_info "Release preparation complete!"
echo ""
echo "Summary:"
echo "  - Branch created: $BRANCH_NAME"
echo "  - Version updated to: $VERSION"
echo "  - Files modified:"
echo "      - src/frontend/package.json"
echo "      - src/sdk/package.json"
echo "      - src/mail/package.json"
echo "      - src/backend/pyproject.toml"
echo "      - src/backend/uv.lock"
echo "      - src/summary/pyproject.toml"
echo "      - src/summary/uv.lock"
echo "      - src/agents/pyproject.toml"
echo "      - src/agents/uv.lock"
echo "      - CHANGELOG.md"
echo "      - changelog.d/ (news fragments deleted)"
if [ "$UPGRADE_UPDATED" = true ]; then
  echo "      - UPGRADE.md"
fi
echo ""
print_warning "Next steps:"
echo "  1. Review the changes: git status"
echo "  2. Commit the changes: git add . && git commit -m 'Release $VERSION'"
echo "  3. Push the branch: git push origin $BRANCH_NAME"
echo ""
