# HobOps fork of Plane: maintenance guide

This repository is a fork of [makeplane/plane](https://github.com/makeplane/plane), the Community
Edition of Plane (AGPL-3.0-only). HobOps maintains it to run its own instance. It is not an official
Plane distribution and it is not affiliated with or endorsed by Plane Software, Inc.

The fork exists because the Community Edition lacks two things that instance needs:

- **Time tracking (worklogs).** Upstream has no model, API or UI for it.
- **An importer** that loads an existing workspace and keeps its authors, dates and work item
  numbers. The public API cannot set those fields.

Everything else is upstream's code, unchanged. `README.md` and the rest of the documentation in this
repository are upstream's and describe upstream's product.

## Policy

1. **Upstream release tags only.** A work branch starts from an upstream release tag, never from
   `preview`, upstream's default branch, which runs ahead of the releases.
2. **Minimal diff.** Only what upstream lacks and the instance needs goes in: worklogs (model,
   session API, an `api/v1` API and UI) and the importer. Anything else is proposed upstream or left
   out.
3. **Isolated backend.** The fork's backend code lives in its own Django app, `apps/api/plane/ext/`,
   with its own tables and migrations. Upstream models and migrations are not modified. The goal is
   that upstream's images can still run against the same database. Once an instance has applied one
   of the fork's migrations, that migration is never edited again; later changes get a new one.
4. **Every modified upstream file is registered** in the
   [ledger](#upstream-files-modified-by-this-fork), in the same pull request that modifies it. A pull
   request that changes an upstream file without a ledger entry is not merged.
5. **The worklog API is pinned by contract tests.** Clients written against Plane Cloud's worklog API
   must keep working: same routes (`issues/<id>/worklogs/`, `work-items/<id>/worklogs/` and
   `total-worklogs/`) and same fields. See [Worklog API](#worklog-api).
6. **No secrets and no real data.** This repository is public. Fixtures reproduce the shape of real
   API responses, never their content.

## Branches, tags and versions

| Ref | What it is |
| --- | --- |
| `hobops/v<upstream>`, today `hobops/v1.5.3` | The work branch for one upstream release: the upstream tag plus the fork's commits. The newest one is the default branch. |
| `v<upstream>`, today `v1.5.3` | The upstream release tag, pushed here unchanged. It is the base of the work branch. |
| `v<upstream>-hobops.N`, first `v1.4.3-hobops.1` | A fork release, cut from the work branch. Container images carry the same tag. |

The fork's whole diff is always one command away:

```sh
git diff --stat v1.5.3..hobops/v1.5.3
git log --oneline v1.5.3..hobops/v1.5.3
```

It is also at <https://github.com/HobOps/plane/compare/v1.5.3...hobops/v1.5.3>.

### Branch protection

The ruleset `hobops-release-branches` applies to every `hobops/*` branch and nobody bypasses it,
administrators included:

- Changes arrive through pull requests. No approvals are required, but the `api` and `web` checks of
  [`ci.yml`](#github-actions) are: they must pass on the pull request.
- Pull requests are merged with **squash** or **rebase**. Merge commits are disabled, so the fork's
  commits stay a linear series on top of the upstream tag.
- No force-pushes and no branch deletion. Old work branches stay: earlier releases were built from
  them.

Three things GitHub does that are easy to miss:

- **A rebase merge drops the signatures.** GitHub recreates each commit with the person who merged as
  committer, unsigned. The signed originals stay in the pull request, under `refs/pull/<number>/head`.
- **Pushing an open pull request's head commit straight to its base branch merges it.** GitHub accepts
  the push and marks the pull request as merged, because the commit already satisfies the rules. Merge
  with the button instead, so the merge method is the one the rules allow.
- **"Sync fork" is not how this fork follows upstream.** It offers to merge upstream's default branch,
  `preview`, which runs ahead of the releases. New upstream releases come in as described in
  [Moving to a new upstream release](#moving-to-a-new-upstream-release).

GitHub's "require linear history" rule is deliberately not used. Upstream's release tags point at
merge commits (`v1.4.3` and `v1.5.0` do), so that rule rejects creating a work branch at a tag.

## Moving to a new upstream release

```sh
git remote add upstream https://github.com/makeplane/plane.git    # once
git fetch --no-tags upstream tag v1.5.1

# 1. Publish the base: the upstream tag, unchanged, and a new work branch at it.
git push origin refs/tags/v1.5.1
git push origin 'v1.5.1^{commit}:refs/heads/hobops/v1.5.1'

# 2. Re-apply the fork's commits, oldest first, on a topic branch.
git switch -c bump/v1.5.1 v1.5.1
git -c merge.renameLimit=20000 cherry-pick -x v1.5.0..origin/hobops/v1.5.0
```

3. Resolve the conflicts, walk the ledger to check that every entry still applies, and run the tests.
4. Open a pull request from `bump/v1.5.1` into `hobops/v1.5.1` and merge it with **rebase**, so that
   each fork commit survives as its own commit.
5. Make `hobops/v1.5.1` the default branch and tag the release `v1.5.1-hobops.1`.

This was first done in full for v1.5.0 (2026-11). A patch release is lighter: for v1.5.1 the fork's
commits went over with `git rebase --onto v1.5.1 v1.5.0 bump/v1.5.1` (same result as the cherry-pick),
and the only conflicts were upstream's workflows that the fork deletes (`git rm` them again).
v1.5.3 (2026-12) went the same way and also brought a new workflow, `i18n-hardcoded-check`. The fork's
Caddy change was dropped: upstream raised the static asset limit to 3000 requests per minute and made it
configurable (`WEB_ASSET_RATE_LIMIT`, `ADMIN_ASSET_RATE_LIMIT`).
What the v1.5.0 move taught:

- **Give git a high rename limit.** Upstream moved `apps/web/core/` up into `apps/web/`. With
  `merge.renameLimit` raised, the cherry-picks follow most of the moved files; the ones it loses show
  up as "deleted by us" and are re-applied by hand at the new path.
- **Drop the backports the new release already has.** Skip those commits in the cherry-pick and remove
  their ledger rows.
- **The fork's own frontend files use upstream's component library**, and upstream replaces it from
  time to time (v1.5.0 went from `@plane/ui` and `lucide-react` to `@makeplane/propel` and
  `@plane/blocks`). `check:types` lists what to port; a sibling upstream component shows the new idiom.
- **Prefer the place upstream now shares.** When upstream folds two modified files into one component,
  move the fork's change there and drop the old rows (the sidebar and the peek overview became
  `sidebar-sections.tsx`).
- **New upstream guards apply to the fork too:** the migrations lockfile has to list the fork's app,
  and new upstream workflows have to be removed.
- **Read the release's migrations before deploying.** Database migrations are not reversible, and the
  images of the previous release may not run on the migrated database.

## Upstream files modified by this fork

One row per upstream file, added by the pull request that modifies it. Inside the file, every modified
block starts with a comment that begins with `Fork (see FORK.md)`, so all of them can be found:

```sh
git grep -n "Fork (see FORK.md)"
```

| File | Why | Pull request |
| --- | --- | --- |
| `apps/api/plane/settings/common.py` | Registers the fork's Django app, `plane.ext`. | #2 |
| `apps/api/plane/urls.py` | Mounts the fork's routes: the session API (`plane.ext.urls`) under `api/` and the public worklog API (`plane.ext.api.urls`) under `api/v1/`. | #2, #6 |
| `apps/api/plane/bgtasks/issue_activities_task.py` | Worklog activity: handlers for created, updated and deleted entries, and their keys in the activity mapper. | #2 |
| `apps/api/plane/app/views/issue/activity.py` | Hides worklog activity from project guests in the issue history. | #2 |
| `apps/api/plane/api/views/issue.py`, `apps/api/plane/app/views/workspace/base.py`, `apps/api/plane/app/views/workspace/user.py` | The same rule in the v1 activity endpoints, the workspace user activity and its CSV export (`plane/ext/worklog_visibility.py`). | #19 |
| `apps/api/pyproject.toml`, `apps/api/uv.lock` | Add `opentelemetry-instrumentation-asgi`, `-psycopg` and `-celery` (same release as upstream's `-django`) for the fork's traces and metrics, `plane/ext/otel.py`. After a merge conflict, keep upstream's versions and run `uv lock` again. | #14 |
| `apps/api/migrations_lockfile.txt` | Lists the fork's app, `ext`, with its latest migration. `makemigrations` writes the file and upstream's check compares it with the migration graph. | #11 |
| `apps/web/tsconfig.json` | The `@/plane-web/*` alias for the fork's frontend files in `apps/web/ce/`. | #2 |
| `apps/web/components/issues/issue-detail/issue-activity/root.tsx` | The "Log time" button next to the activity tabs, who can see worklogs and log time, and worklog entries in the "Activity" tab. | #2, #11 |
| `apps/web/components/issues/issue-detail/issue-activity/filter-root.tsx` | The worklog filter, shown only where worklogs can exist. The component becomes an observer. | #2 |
| `apps/web/components/issues/issue-detail/issue-activity/activity-comment-root.tsx` | Renders worklog entries in the activity feed. | #2 |
| `apps/web/components/issues/issue-detail/sidebar-sections.tsx` | The "Time Tracking" property of a work item. Upstream shares this component between the sidebar and the peek overview since v1.5.0; before, the fork changed `sidebar.tsx` and `peek-overview/properties.tsx`. | #2, #11 |
| `apps/web/components/project/project-feature-update.tsx` | Uses the fork's features list, which adds the time tracking toggle. | #2 |
| `apps/web/store/issue/issue-details/activity.store.ts` | Gives worklog activity its own activity type. | #2 |
| `packages/constants/src/issue/filter.ts` | The `WORKLOG` activity filter, selected by default. | #2 |
| `packages/types/src/project/projects.ts` | `is_time_tracking_enabled` in `IProject`. | #2 |
| `apps/web/app/(all)/[workspaceSlug]/(projects)/star-us-link.tsx` | The GitHub link points to this repository instead of upstream's: the [source code offer](#source-code-offer). | #4 |
| `packages/i18n/src/constants/namespaces.ts` | Registers `worklog`, the fork's i18n namespace. Its strings are in English and Spanish; other languages fall back to English. | #7 |
| `packages/types/src/settings.ts` | `features_time_tracking`, the project settings tab for time tracking. | #7 |
| `packages/constants/src/settings/project.ts` | That tab, under Features in the project settings. | #7 |
| `apps/web/components/settings/project/sidebar/item-icon.tsx` | The icon of that tab. | #7 |
| `apps/web/app/routes/core.ts` | The route of that tab's page. | #7 |
| `apps/api/plane/authentication/adapter/error.py` | Error codes 5126 `OIDC_NOT_CONFIGURED` and 5127 `OIDC_OAUTH_PROVIDER_ERROR` for the [OpenID Connect login](#openid-connect-login). | #15 |
| `apps/api/plane/authentication/adapter/base.py` | `ENABLE_OIDC_SYNC`, the profile sync switch of the OpenID Connect provider. | #15 |
| `apps/api/plane/authentication/urls.py`, `apps/api/plane/authentication/views/__init__.py` | The OpenID Connect routes: `/auth/oidc/`, its callback, and the same under `spaces/`. | #15 |
| `apps/api/plane/license/api/views/instance.py` | `is_oidc_enabled` and `oidc_provider_name` in the public instance config, for the login button. | #15 |
| `apps/api/plane/utils/instance_config_variables/core.py` | The `OIDC_*` instance settings, seeded from the environment. | #15 |
| `packages/types/src/instance/auth.ts`, `packages/types/src/instance/base.ts` | The `oidc` authentication mode, its settings keys and the instance config fields. | #15 |
| `packages/constants/src/auth/core.ts`, `packages/constants/src/auth/index.ts`, `packages/utils/src/auth.ts` | The `oidc` login medium label and the messages of error codes 5126 and 5127. | #15 |
| `apps/web/hooks/oauth/core.tsx`, `apps/space/hooks/oauth/core.tsx` | The "Continue with <provider name>" button. | #15 |
| `apps/web/helpers/authentication.helper.tsx`, `apps/space/helpers/authentication.helper.tsx` | The messages of error codes 5126 and 5127. | #15 |
| `apps/admin/hooks/oauth/core.tsx`, `apps/admin/app/routes.ts`, `apps/admin/components/common/header/core.ts` | OpenID Connect in the admin's authentication list, its settings page route and breadcrumb. | #15 |
| `.github/workflows/` | Removed: all of upstream's workflows. In v1.5.0 they are `build-branch`, `check-version`, `codeql`, `copyright-check`, `feature-deployment`, `i18n-sync-check`, `migration-check`, `pull-request-build-lint-api`, `pull-request-build-lint-web-apps` and `react-doctor`. The fork's own `ci.yml` and `images.yml` are not upstream files. See [GitHub Actions](#github-actions). | #3, #11 |

Files that the fork adds are not upstream files and are not listed: this file, the
`apps/api/plane/ext/` app, the fork's own frontend files (`apps/web/ce/`, the time tracking settings
page in `features/time-tracking/` and the `worklog.json` i18n files), the OpenID Connect provider and
views (`oidc.py` under `apps/api/plane/authentication/`) and its admin page (`authentication/oidc/`,
`oidc-config.tsx`), and tests.

## Upstream fixes ahead of the release

v1.5.3 was released on 2026-12-21, and upstream merged many security and permission fixes right after it.
This branch carries the ones that bring no database migration, cherry-picked with `-x` from upstream's
`preview`, plus the few small commits they need. They are the one exception to
[policy](#policy) 1.

- They are upstream's code. The files that only they change are not in the ledger.
- **Drop them all on the next version bump**: start from the new tag and pick only the fork's own
  commits, then check that the release has every pull request below.
- `#10800` keeps the page `parent` field, which `preview` removed with a migration. The texts for Swedish,
  a language that v1.5.3 does not have, are left out.

| Upstream pull request | Title |
| --- | --- |
| [#10565](https://github.com/makeplane/plane/pull/10565) | [SECU-265] fix: cap image count, size and time in PDF export |
| [#10560](https://github.com/makeplane/plane/pull/10560) | [SECU-325] fix: cap the date range of cycles and modules |
| [#10564](https://github.com/makeplane/plane/pull/10564) | [SECU-311] fix: embed only inline raster images in exported PDFs |
| [#10588](https://github.com/makeplane/plane/pull/10588) | [SECU-293] fix: record only validated fields for public intake activity |
| [#10572](https://github.com/makeplane/plane/pull/10572) | [SECU-282] fix: throttle asset presign and duplicate per user |
| [#10567](https://github.com/makeplane/plane/pull/10567) | [SECU-317] fix: close sockets that send a client BroadcastStateless message |
| [#10575](https://github.com/makeplane/plane/pull/10575) | [SECU-310] fix: apply the restricted-guest rule to comment edit and delete |
| [#10578](https://github.com/makeplane/plane/pull/10578) | [SECU-305] fix: only let a draft's creator delete it |
| [#10582](https://github.com/makeplane/plane/pull/10582) | [SECU-301] fix: drop script-capable types from the attachment allow-list |
| [#10583](https://github.com/makeplane/plane/pull/10583) | [SECU-266] fix: apply the restricted-guest rule when binding assets to issues |
| [#10584](https://github.com/makeplane/plane/pull/10584) | [SECU-292] fix: limit space asset changes to the caller's own comment images |
| [#10587](https://github.com/makeplane/plane/pull/10587) | [SECU-295] fix: keep triage work items out of the generic work item PATCH |
| [#10591](https://github.com/makeplane/plane/pull/10591) | [SECU-313] fix: honour skip_activity only for description-only updates |
| [#10592](https://github.com/makeplane/plane/pull/10592) | [SECU-314] fix: cap and de-duplicate bulk work item date updates |
| [#10593](https://github.com/makeplane/plane/pull/10593) | [SECU-321] fix: ignore subscriber, mention and intake filters on the public board issue list |
| [#10581](https://github.com/makeplane/plane/pull/10581) | [SECU-279] fix: bound password-reset mail, magic-code lockout and email-change guessing |
| [#10579](https://github.com/makeplane/plane/pull/10579) | [SECU-258] fix: stop email-check and admin sign-in revealing which accounts exist |
| [#10731](https://github.com/makeplane/plane/pull/10731) | [SECU-7] revert: allow anonymous anchor lookup for published boards |
| [#10734](https://github.com/makeplane/plane/pull/10734) | [SECU-747] fix: limit analytics chart cycle and module lookups to the project |
| [#10736](https://github.com/makeplane/plane/pull/10736) | [SECU-748] fix: link a duplicated page only to the project it was duplicated in |
| [#10735](https://github.com/makeplane/plane/pull/10735) | [SECU-747] fix: only accept a replacement estimate point from the same estimate |
| [#10720](https://github.com/makeplane/plane/pull/10720) | [SECU-734] fix: reset the workspace role when a project invite brings back a removed member |
| [#10773](https://github.com/makeplane/plane/pull/10773) | [SECU-770] fix: validate route params in legacy redirect loaders |
| [#10721](https://github.com/makeplane/plane/pull/10721) | [SECU-745] fix: count only visible work items in cycle and module totals for restricted guests |
| [#10774](https://github.com/makeplane/plane/pull/10774) | [SECU-809] fix: v1 work item link create and update in an archived project follow the web app |
| [#10775](https://github.com/makeplane/plane/pull/10775) | [SECU-807] fix: page duplicate, restore, edit and delete follow page access for page files |
| [#10772](https://github.com/makeplane/plane/pull/10772) | [SECU-804] fix: keep the avatar text field server-side and use only internal avatars in emails |
| [#10770](https://github.com/makeplane/plane/pull/10770) | [SECU-807] fix: check page access before serving page files from the project asset routes |
| [#10771](https://github.com/makeplane/plane/pull/10771) | [SECU-805] fix: find the work item for v1 PATCH and PUT the same way the read does |
| [#10136](https://github.com/makeplane/plane/pull/10136) | [INFRA-1240] fix(security): trust only private ranges in the AIO proxy |
| [#10785](https://github.com/makeplane/plane/pull/10785) | [WEB-8401] fix: limit Space bulk bind to own comment images |
| [#10787](https://github.com/makeplane/plane/pull/10787) | [SECU-791] fix: only accept a parent label from the same project |
| [#10788](https://github.com/makeplane/plane/pull/10788) | [SECU-779] fix: global search lists only workspaces with an active membership |
| [#10786](https://github.com/makeplane/plane/pull/10786) | [SECU-784] fix: apply the server CSV text rule to the analytics export |
| [#10789](https://github.com/makeplane/plane/pull/10789) | [SECU-790] fix: apply the restricted guest rule to the deleted work items list |
| [#10790](https://github.com/makeplane/plane/pull/10790) | [SECU-797] fix: board writes need a work item the board shows |
| [#10791](https://github.com/makeplane/plane/pull/10791) | [SECU-800] fix: encode public board path segments and check route ids |
| [#10793](https://github.com/makeplane/plane/pull/10793) | [SECU-772] fix: trust only private ranges in the bundled proxy by default |
| [#10795](https://github.com/makeplane/plane/pull/10795) | [SECU-768] fix: apply the PDF export image limits to every image |
| [#10797](https://github.com/makeplane/plane/pull/10797) | [SECU-753] fix: validate email and separate counters for magic codes |
| [#10798](https://github.com/makeplane/plane/pull/10798) | [SECU-765] fix: keep a project's auto-close state inside the project |
| [#10801](https://github.com/makeplane/plane/pull/10801) | [SECU-766] fix: keep limiting queued messages after a live socket signs in |
| [#10802](https://github.com/makeplane/plane/pull/10802) | [SECU-757] fix: check display names for URLs |
| [#10803](https://github.com/makeplane/plane/pull/10803) | [SECU-782] fix: set webhook audit fields on the server only |
| [#10804](https://github.com/makeplane/plane/pull/10804) | [SECU-763] fix: limit link edits per user and bound the link crawl |
| [#10805](https://github.com/makeplane/plane/pull/10805) | [SECU-764] fix: export each selected project once and limit exports |
| [#10806](https://github.com/makeplane/plane/pull/10806) | [SECU-761] fix: throttle uploads and clear unconfirmed files |
| [#10809](https://github.com/makeplane/plane/pull/10809) | [SECU-778] fix: delete and restore editor files only for own edits |
| [#10834](https://github.com/makeplane/plane/pull/10834) | [SECU-755] fix: purge keeps active sub-work items of a deleted parent |
| [#10841](https://github.com/makeplane/plane/pull/10841) | [SECU-753] fix: count one IPv6 network as one client in API limits |
| [#10810](https://github.com/makeplane/plane/pull/10810) | [SECU-777] fix: count email change attempts per account |
| [#10792](https://github.com/makeplane/plane/pull/10792) | [SECU-783] fix: limit estimate writes to project admins |
| [#10808](https://github.com/makeplane/plane/pull/10808) | [SECU-760] fix: render links with the editor's own target, rel and class |
| [#10837](https://github.com/makeplane/plane/pull/10837) | [SECU-776] fix: require a verified email to add an instance admin |
| [#10827](https://github.com/makeplane/plane/pull/10827) | [SECU-785] fix: limit how many columns and rows a table cell can span |
| [#8055](https://github.com/makeplane/plane/pull/8055) | fix: restore issue deletion webhook notifications |
| [#10796](https://github.com/makeplane/plane/pull/10796) | [SECU-755] fix: non-admin deletes keep other people's sub-work items |
| [#10208](https://github.com/makeplane/plane/pull/10208) | fix(api): scope comment external_id check to the work item |
| [#10395](https://github.com/makeplane/plane/pull/10395) | fix(api): reject a PATCH that gives a row another row's external id and source |
| [#10807](https://github.com/makeplane/plane/pull/10807) | [SECU-789] fix: only the uploader or an admin confirms an attachment |
| [#10800](https://github.com/makeplane/plane/pull/10800) | [SECU-795] fix: apply page lock and archive to every page edit |
| [#10817](https://github.com/makeplane/plane/pull/10817) | [SECU-767] fix: close open page connections when page access ends |
| [#10839](https://github.com/makeplane/plane/pull/10839) | [SECU-801] fix: limit wrong passwords per account on new browsers |
| [#10799](https://github.com/makeplane/plane/pull/10799) | [SECU-758] fix: limit invite requests and keep active members' roles |
| [#10844](https://github.com/makeplane/plane/pull/10844) | [SECU-782] fix: set audit fields on the server only on every endpoint |
| [#10833](https://github.com/makeplane/plane/pull/10833) | [SECU-812] chore: update axios to 1.22.0 |

## Code ported from Hangar

The worklog feature is ported from [Hangar](https://github.com/szymczag/hangar), another AGPL-3.0-only
fork of Plane: its pull requests [2](https://github.com/szymczag/hangar/pull/2),
[12](https://github.com/szymczag/hangar/pull/12) and [13](https://github.com/szymczag/hangar/pull/13),
as they stand on its `preview` branch at commit `d16a63297d63c0a300f86531b949b3cdd3c52626`
(2026-11-05). Nothing else is taken from Hangar.

- **Ported files keep Hangar's header**, unchanged: `Copyright (c) 2026-present Maciej Szymczak and
  contributors`, with `SPDX-License-Identifier: AGPL-3.0-only`.
- **Upstream files keep upstream's header**, modified or not: `Copyright (c) 2023-present Plane
  Software, Inc. and contributors`.
- **Files written for this fork** use `Copyright (c) 2026-present HobOps and contributors`, with the
  same SPDX line.
- **Commits say where the code comes from.** A cherry-pick keeps its original author and is made with
  `git cherry-pick -x`. A commit that copies code without its history names the Hangar commit in its
  message.
- **Changes are marked.** The license asks a modified version to say that it was modified and when
  (section 5a). Here that notice is this file, the ledger, the `Fork (see FORK.md)` comments and the
  pull request history.

Where Hangar's files mix worklogs with its other features (epics, issue types, SSO), only the worklog
parts are taken. Hangar's `apps/api/plane/ext/auth_urls.py`, an empty module for its SSO routes, is not
kept.

| Path in this repository | Origin in Hangar | Pull request |
| --- | --- | --- |
| `apps/api/plane/ext/__init__.py`, `apps.py`, `migrations/__init__.py`, `serializers/__init__.py` and `views/__init__.py` | Same paths. | [2](https://github.com/szymczag/hangar/pull/2) |
| `apps/api/plane/ext/models/__init__.py` and `apps/api/plane/ext/urls.py` | Same paths, with only the worklog entries. | [2](https://github.com/szymczag/hangar/pull/2), [12](https://github.com/szymczag/hangar/pull/12) |
| `apps/api/plane/ext/models/worklog.py`, `serializers/worklog.py` and `views/worklog.py` | Same paths. The fork adds `logged_at` and lowers the minimum to 0 minutes (#5). | [12](https://github.com/szymczag/hangar/pull/12) |
| `apps/api/plane/ext/migrations/0001_issue_worklog.py` | `apps/api/plane/ext/migrations/0003_issue_worklog.py`, without its dependency on Hangar's earlier `ext` migrations. The fork adds `logged_at` and the 0-minute minimum to it (#5), before any instance had applied it. | [12](https://github.com/szymczag/hangar/pull/12) |
| `apps/api/plane/tests/contract/app/test_worklog_app.py` | Same path. `test_duration_bounds` no longer treats 0 minutes as invalid, and the fork adds `TestWorklogCloudData` (#5). | [12](https://github.com/szymczag/hangar/pull/12) |
| `apps/web/ce/components/issues/worklog/`: `activity/root.tsx`, `activity/worklog-create-button.tsx`, `property/root.tsx` and `worklog-modal.tsx` | Same paths. The fork adds the date of the work and the 0-minute minimum, and moves the hardcoded English to the `worklog` i18n strings (#7). | [13](https://github.com/szymczag/hangar/pull/13) |
| `apps/web/ce/helpers/worklog.ts`, `apps/web/ce/hooks/use-worklogs.ts`, `apps/web/ce/services/worklog.service.ts` and `apps/web/ce/types/worklog.ts` | Same paths. The fork adds the work date helpers, `logged_at` and the 0-minute minimum (#7). | [13](https://github.com/szymczag/hangar/pull/13) |
| `apps/web/ce/components/projects/settings/features-list.tsx` | Same path. It wraps upstream's features list and adds the time tracking toggle, so it carries upstream's header, as in Hangar. A remark about Hangar's epics is removed from its opening comment, and its messages use the `worklog` i18n strings (#7). | [13](https://github.com/szymczag/hangar/pull/13) |

## Worklog API

The public API (`/api/v1/`, with an API key) serves worklogs with Plane Cloud's routes, fields and
responses, so a client written for Cloud, such as Plane's MCP server, only changes the host and the
key. Authentication and the per-key rate limit are upstream's. The contract tests in
`apps/api/plane/tests/contract/api/test_worklog_api.py` pin it.

| Route, under `/api/v1/workspaces/<slug>/projects/<project_id>/` | Methods |
| --- | --- |
| `issues/<issue_id>/worklogs/` and `work-items/<issue_id>/worklogs/` | `GET`: a list, newest first. `POST`: 201. |
| `issues/<issue_id>/worklogs/<id>/` and `work-items/<issue_id>/worklogs/<id>/` | `PATCH`: 200. `DELETE`: 204. |
| `total-worklogs/` | `GET`: a list of `issue_id` and `duration`, one per work item with worklogs, sorted by `issue_id`. |

An entry has Cloud's fields in Cloud's order: `id`, `created_at`, `updated_at`, `description`,
`duration`, `logged_at`, `created_by`, `updated_by`, `project_id`, `workspace_id` and `logged_by`.
As in Cloud:

- A `POST` without `logged_at` gets the day at 12:00 UTC, and one without `duration` gets 0 minutes.
- A negative duration is a 400, a project without time tracking a 404 and a work item that is not in
  the project a 403, with Cloud's messages.

Permissions are the session API's: project admins and members read and log time, guests and
non-members get a 403, and only the author or an admin changes or deletes an entry.

One difference from Cloud is deliberate: an entry cannot exceed 1,440 minutes, while Cloud accepts
longer ones. No Cloud entry is longer than 844 minutes.

## Traces and metrics (OpenTelemetry)

`plane/ext/otel.py`, called from `ExtConfig.ready()`. Off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set;
the rest are the standard OpenTelemetry variables. With it on:

- The API (gunicorn with uvicorn workers) exports a span and the `http.server.duration` histogram per
  request, with the Django route as `http.route`, plus a span per database query.
- The Celery workers export a span per task, set up in each child of the prefork pool
  (`worker_process_init`): exporter threads do not survive a fork.
- `service.name` is `OTEL_SERVICE_NAME` (default `plane`) plus the role: `plane-api`, `plane-worker`.
  Beat, migrations and `manage.py` export nothing.

HobOps sets, in the API's environment Secret:

```
OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy.alloy.svc.cluster.local:4318
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_PYTHON_DJANGO_EXCLUDED_URLS=^https?://[^/]+/$
```

The excluded URL is the readiness probe (`GET /` every 10 seconds). `/auth/` URLs are recorded without
their query and tokens. This is separate from upstream's
instance telemetry (`OTLP_ENDPOINT`, to telemetry.plane.so), which builds its own providers.

## OpenID Connect login

A generic OpenID Connect provider next to upstream's Google, GitHub, GitLab and Gitea, for one identity
provider per instance (HobOps and DAE use Authentik). It follows the Gitea provider's shape:
`provider/oauth/oidc.py`, `views/app/oidc.py`, `views/space/oidc.py`.

- Endpoints come from `<issuer>/.well-known/openid-configuration`, cached for an hour; the document must
  name the same issuer.
- Authorization code flow with PKCE (S256), a confidential client and upstream's one-time `state`. The
  user comes from the userinfo endpoint, called with the access token obtained over TLS from the token
  endpoint, so the id_token signature is not needed (OpenID Connect Core 3.1.3.7).
- The account is keyed on `sub`: a changed email at the provider does not move the login to another
  Plane account, and an account linked to one identity refuses another. The email links the first login
  only. It must come with `email_verified: true` unless
  `OIDC_REQUIRE_VERIFIED_EMAIL` is `0`. Only switch that off for a provider whose emails you trust: the
  login takes over the Plane account with the same email.
- One redirect URI for the app and the space app, `https://<host>/auth/oidc/callback/`. As with
  upstream's providers, the callback returns to the app or the space by the host kept in the session.

Settings, in the admin (Authentication, OpenID Connect) or in the environment, which seeds them on the
first start:

| Setting | Default | |
| --- | --- | --- |
| `IS_OIDC_ENABLED` | `0` | The switch. |
| `OIDC_PROVIDER_NAME` | `SSO` | The button reads "Continue with <name>". |
| `OIDC_ISSUER` | | In Authentik, `https://<authentik>/application/o/<application slug>/`. |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | | The provider's confidential client. The secret is stored encrypted. |
| `OIDC_SCOPES` | `openid email profile` | `openid` is added if missing. |
| `ENABLE_OIDC_SYNC` | `0` | Update name and avatar from the provider on every login. |
| `OIDC_REQUIRE_VERIFIED_EMAIL` | `1` | Environment or database only, not in the admin page. |

To leave SSO as the only way in, switch off "Passwords" and "Unique codes" in the same admin page.
Sign-up follows upstream's `ENABLE_SIGNUP` and workspace invitations.

## Source code offer

Plane is licensed under AGPL-3.0-only. Section 13 of the license requires that the users of a modified
version that runs on a network are offered its source code.

- **This public repository is that offer.** Every build that runs on the HobOps instance is built from
  a `v<upstream>-hobops.N` tag of this repository.
- **The instance points here.** The web app's GitHub link
  (`apps/web/app/(all)/[workspaceSlug]/(projects)/star-us-link.tsx`) points to this repository, and
  `images.yml` labels every image with the repository URL and the commit it was built from
  (`org.opencontainers.image.source` and `org.opencontainers.image.revision`). The workflow checks
  both the labels and the link before it finishes.
- Until the first fork release is deployed, the instance runs upstream's images, unmodified.

## GitHub Actions

Upstream's workflows come with the code (10 of them in v1.5.0) and are written for upstream's branches,
registries and infrastructure. None of them may run here:

- **Removed from the work branch**, with their ledger entry. Check again on every version bump: a new
  upstream release can bring new workflows, and they go before the bump is merged.
- **Not kept on any other branch.** The `preview` branch left over from creating the fork still carried
  them, so it was deleted on 2026-11-07; it was identical to upstream's `preview` at `618d0eb`. They
  had been disabled one by one before Actions was enabled, but GitHub forgets that setting once a
  workflow file leaves the default branch.
- **Blocked by the Actions settings.** Only GitHub's actions and `docker/*` are allowed, and only
  pinned to a commit. Upstream's workflows pin their actions to tags.

The fork's own workflows run on GitHub-hosted runners; HobOps' self-hosted runners are for private
repositories only. The default `GITHUB_TOKEN` is read-only, a job that needs more asks for it, and
every action is pinned to a commit.

| Workflow | Runs on | What it does |
| --- | --- | --- |
| `ci.yml` | Pull requests to `hobops/*` and pushes to them | `api`: ruff on the Python files the fork adds or changes, the migrations check (models and lockfile), `migrate` on an empty database and the whole backend suite, with Postgres, Valkey and RabbitMQ as services. `web`: lint and format of `web` and its packages, types of the four apps and the production build of `web`. The ruleset requires both jobs. |
| `images.yml` | Tags `v*-hobops.*`, or by hand | Builds the five images, `plane-backend`, `plane-frontend`, `plane-space`, `plane-admin` and `plane-live`, from the commit and pushes them to HobOps' private registry, `registry.hobops.io/hobops` (Harbor, with the `HARBOR_USERNAME` and `HARBOR_PASSWORD` repository secrets), all with the same tag and with the labels of the [source code offer](#source-code-offer). A tag publishes that release; a run by hand publishes `sha-<commit>`. |

### Building the images without GitHub Actions

Since 2026-11 Actions does not run on this repository, so `images.yml` cannot publish. The same five
images are built by hand with BuildKit, straight from a pushed commit, so nothing local goes in:

```sh
buildctl build --frontend dockerfile.v0 \
  --opt context=https://github.com/HobOps/plane.git#<full commit sha> \
  --opt filename=apps/web/Dockerfile.web --opt platform=linux/amd64 \
  --opt label:org.opencontainers.image.source=https://github.com/HobOps/plane \
  --opt label:org.opencontainers.image.revision=<full commit sha> \
  --opt label:org.opencontainers.image.version=<tag> \
  --opt label:org.opencontainers.image.licenses=AGPL-3.0-only \
  --opt label:org.opencontainers.image.title=plane-frontend \
  --output type=image,name=registry.hobops.io/hobops/plane-frontend:<tag>,push=true
```

- One build per row of the matrix in `images.yml`. `plane-backend` takes the subdirectory as context
  (`...#<sha>:apps/api`, `filename=Dockerfile.api`); the other four take the repository root.
- The tag follows `images.yml`: the release tag, or `sha-<first 7 of the commit>` for anything else.
- It runs unprivileged: the `moby/buildkit` rootless image with `buildctl-daemonless.sh` and
  `BUILDKITD_FLAGS=--oci-worker-no-process-sandbox`, as a Kubernetes Job with seccomp and AppArmor
  unconfined, and the registry credentials mounted as `~/.docker/config.json`. Each build needs about
  2 CPUs and takes 5 to 15 minutes.
- Without CI nothing checks a commit before it is built. Run by hand what `ci.yml` runs, and try the
  images on a scratch instance before deploying them.

## Conventions

- Commits are conventional commits (`type(scope): message`), in English.
- One logical change per pull request, with its ledger and provenance rows in the same pull request.
- Squash single changes. Use rebase when the individual commits must survive: ports that keep the
  original authorship, and version bumps.

## License

AGPL-3.0-only, the same as upstream (see `LICENSE.txt`). Changes made in this fork are published under
the same license.

HobOps adopted this policy on 2026-11-05 (internal ADR 0025).
