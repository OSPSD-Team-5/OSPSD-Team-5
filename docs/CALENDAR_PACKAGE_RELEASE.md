# Prepare the team5-calendar 0.2.0 release

[PR #67](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/67) prepares
version 0.2.0 for release. The install command below becomes available after
Team 5 publishes the `team5-calendar-v0.2.0` tag.

## Changes for consumers

- `create_calendar_service(credentials=...)` accepts a user's Google OAuth
  credentials in memory. Refresh updates the supplied credential object so
  the consumer can persist the refreshed access token and expiry. The
  `token_file=...` setup remains available. Supply exactly one argument.
- `list_upcoming(start, end)` reads timed events on the primary Calendar for
  a timezone-aware window. It is a Team 5 extension. The four shared CRUD
  methods and their error model still use `calendar-contract` v0.1.0.
- Python 3.14 or newer is required. See the [package README](../packages/team5-calendar/README.md)
  and [consumer guide](CALENDAR_PACKAGE.md) for setup, scopes, and examples.

[PR #65](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/65) adds both
capabilities. [Issue #64](https://github.com/OSPSD-Team-5/OSPSD-Team-5/issues/64)
tracks the per-user credential request.

## Install from the published tag

```sh
pip install "team5-calendar @ git+https://github.com/OSPSD-Team-5/OSPSD-Team-5.git@team5-calendar-v0.2.0#subdirectory=packages/team5-calendar"
```

For prerelease testing, [build the wheel from the candidate checkout](CALENDAR_PACKAGE.md#verify-installation-outside-this-repository).

## Publication checklist

1. Name a release coordinator and a different teammate verifier. Select the
   reviewed commit containing the package changes and the 0.2.0 version bump.
   Record its CI run and fresh uv and pip consumer-install results.
2. Create an annotated `team5-calendar-v0.2.0` tag at that checked commit.
   Have the verifier install from the tag in a fresh environment and run a
   Google Calendar workflow with independent read-back and cleanup. Record
   the tested revision and which checks used real or controlled providers.
3. Publish a GitHub Release with the install command, compatibility notes,
   limitations, matching verification evidence, and links to PRs #65 and #67.
   Share the immutable install command with Team 6 and update issue #64 with
   the published release link.

Keep published tags fixed. Install a new version to correct a published
release. Changing the installed version leaves prior Google Calendar writes
in place.

## Historical 0.1.0 record

[PR #57](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/57) prepared the
initial implementation now pinned by [`team5-calendar-v0.1.0`](https://github.com/OSPSD-Team-5/OSPSD-Team-5/tree/team5-calendar-v0.1.0).
The [earlier verification record](CALENDAR_PACKAGE_VERIFICATION.md) identifies
the revision and scope of those checks.

Codex assisted with drafting and verification checks.
