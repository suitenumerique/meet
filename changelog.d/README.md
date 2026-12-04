# News fragments

Each pull request describes its change in a file of this directory rather than
in `CHANGELOG.md`, so that two pull requests never edit the same lines.
[towncrier](https://towncrier.readthedocs.io/) gathers these files into
`CHANGELOG.md` when a release is prepared, then deletes them.

## Add a fragment

Name the file `<pull request number>.<type>.md`, or `+<short-name>.<type>.md`
when the entry should not end with a pull request number. The type is the
section of the changelog the line goes to: `added`, `changed` or `fixed`.

The file holds the line of the changelog, usually the commit title, without
the leading dash:

```bash
echo "✨(frontend) add AI to the project" > changelog.d/321.added.md
```

or, with towncrier:

```bash
uvx towncrier create --content "✨(frontend) add AI to the project" 321.added.md
```

which gives, in the next release:

```markdown
### Added

- ✨(frontend) add AI to the project #321
```

## Preview the next release

```bash
uvx towncrier build --draft --version X.Y.Z
```

`bin/prepare-release.sh` runs the build for real.
