# meertex design

The contract every part of meertex codes against. It covers accounts, folders,
projects and their dates, versions, the live document and its sync protocol,
the HTTP API, the CLI, the deployment, the reference check and the example
paper new accounts start with. If code and this file disagree, one of them is
a bug.

meertex is a hosted LaTeX workspace for papers. You edit locally (VS Code,
Claude), a small sync client keeps the folder in step with the server within
a second, and coauthors see and edit the current state. Every paper carries
its conference, its deadlines and its fixed versions (submission, rebuttal,
revisions, camera-ready).

## 1. Stack and conventions

meerpad's stack and habits, so the apps look and run alike.

- FastAPI, SQLAlchemy 2, PostgreSQL 18, pydantic-settings. One uvicorn
  process with one worker, because the live documents (§8) are held in
  memory. Coolify runs one container of it.
- The web app is static HTML, CSS and plain JavaScript modules under
  `app/static`, with no build step. Only the editor's libraries are built
  (§10, The browser editor).
- Naive UTC datetimes everywhere inside (`models.utcnow()`), ISO 8601 with
  `Z` at the API boundary.
- Ids are UUID4 strings.
- Schema changes go through `app/migrations.py` (meerpad's mechanism).
- Tests run against a real Postgres (`MEERTEX_TEST_DB`, `make test-db`).
- Ports are 8060 for the app and 5436 for the laptop database. meerail has
  8000/5432, meercal 8010/5433, meerink 8030, meerpic 8040/5434 and meerpad
  8050/5435.
- Files on the server live under `DATA_DIR` (`/data` in the container).
  `DATA_DIR/projects/<project id>/` holds `repo/` (the git history, §9) and
  `blobs/` (binary files by SHA-256, §8).

## 2. Accounts and sharing

### Accounts

meerpad's scheme, carried over unchanged. You enter your email and get a
link and a six-character code, and either one signs you in. There are no
passwords. A brand-new email gets an account on its first sign-in.

Opening an emailed link (a sign-in link or an invite) does not sign in by
itself. It shows a page that names the account, and for an invite the
paper, with a "Sign in" button. Only the button's POST signs in. Mail
scanners such as Microsoft's Safe Links open every link in a mail but do
not submit forms, so they no longer get a session or count as the
person's first sign-in. The page changes nothing and can be opened any
number of times. An invite's page also lets the person take the paper with
another account (Moving access to another account below).

The desktop app (`electron/`) asks with `client: "desktop"`. Its mail then
carries a `meertex://login?token=` link instead of the web one. The app
sends the callback's POST with that token inside its window, so the session
lands there and not in the system browser, without the button. No scanner
opens a `meertex://` link. The code works in the app as well.

A user has `id, email, name, timezone, api_token, naming_pattern, writing_days, reminders, reminder_days, reminder_hour, mention_mails, avatar_url, instance_admin, created_at`.
`naming_pattern` is described in §4, `writing_days` and the reminders in §5,
`mention_mails` in §13 (Mentions), `instance_admin` in §18.
A new account, whether it signed in itself or was invited, has no
`timezone` yet and reads as UTC. The first time the web app loads for it,
it sends the browser's zone. After that only the settings change it.

The server keeps each account's first sign-in (`first_sign_in_at`, not in
the API). An invite makes the account long before that, so this is what
tells an invited person who never signed in from one who did. With
`NEW_USER_MAIL_TO` set, the first sign-in mails that address once. The mail
says where the person comes from, which is who invited them to which paper
as what, or that they signed up on their own. It also says how they signed
in (code, sign-in link or invite link, and browser, CLI or desktop app),
their IP address and user agent, and how many accounts have signed in so
far. The first sign-in also makes the account's example
paper (§19).

The API token is for scripts, the CLI and agents. It is sent as
`Authorization: Bearer <token>` or, where a header is impossible, as
`?token=`.

### Profile picture

Everywhere a person shows, their profile picture shows, or their initials
on a colour when they have none. That is the header, the members, reviews,
comments, versions and the people in the editor. Settings, Profile uploads
and removes it. The web app crops the middle square of the chosen picture,
scales it to 256 pixels and sends it as WebP, or as PNG where the browser
does not write WebP.

The server takes PNG, JPEG, GIF and WebP up to `MAX_AVATAR_BYTES` (1 MB),
recognised by their first bytes, and never SVG, which can carry script. A
picture is stored once in `DATA_DIR/avatars`, named by its SHA-256 and its
format. Two accounts with the same picture share the file, and it is
deleted when no account shows it any more. `avatar_url` is
`/api/avatars/<name>` or null. The name changes with the picture, so the
picture is served for a year and marked immutable. Fetching it needs a
session or the token, like any other route.

### Members and roles

A project has members. Each member has one role.

| Role | Can |
| --- | --- |
| `owner` | Everything, including deleting the project and managing members. There is exactly one owner. |
| `editor` | Edit files and metadata, answer questions, create versions, invite reviewers and viewers. |
| `reviewer` | Read everything, and review (§13). |
| `viewer` | Read everything. |

Inviting is by email (`POST /api/projects/{ref}/members {email, role}`). An
email without an account gets one right away, so the membership exists
before the person ever signs in. The invite is mailed with a sign-in link
that lands on the project. That link never expires, because an invite may
sit unread for days. The links and codes you ask for yourself expire after
30 minutes.

A project that is not yours and where you are not a member is 404
everywhere, never 403. Too low a role for a write is 403.

### Sharing a paper with a link

Besides inviting by email, a paper can have a join link. Whoever opens it
signs in with any email and then joins the paper in the link's role. Nobody
gets a mail, so the person who makes the link sends it on themselves.

- One link per paper, in `project_shares {project_id, token, role,
  created_by, created_at}`. The token is 32 random bytes, URL-safe, and
  `role` is `editor`, `reviewer` or `viewer`.
- The link is `<BASE_URL>/join/<token>`. A signed-out visitor goes to
  `/login` and comes back to it. The page names the paper, who shared it and
  the role, and "Join as <role>" adds the membership. A member goes straight
  on to the paper. The page is sent with `X-Robots-Tag: noindex, nofollow`
  and `Referrer-Policy: no-referrer`.
- Editors and the owner manage the link, with the same rule as for invites.
  Editors make reviewer and viewer links. Only the owner makes a link that
  makes editors, and only the owner changes, renews or stops one.
- Joining never changes the role of someone who is already a member. Who
  joined counts as invited by the person who made the link, for the
  `NEW_USER_MAIL_TO` mail as well.
- A new link, a stopped link and a changed role leave everyone who already
  joined on the paper. Settings, Access removes them.

People who are already on the paper do not need the join link. Settings,
Access shows every member a link to the paper by its id
(`<BASE_URL>/p/<id>`), with a copy button, to send in a chat or a mail. A
name is only unique among one person's papers, so the id is what works for
everyone. For anybody else it is 404 like any paper they are not on.

### Moving access to another account

An invite often goes to a different address than the one the person uses on
meertex. A person can therefore move their access to a paper, with the role
they have, to another account. The owner moves the paper itself that way,
because the other account becomes its owner.

A move needs proof of both accounts, and nothing changes before that. A
mistyped address therefore costs nobody their paper.

- **In Settings, Access** every member has "Move your access to another
  account". Reviewers and viewers have no other settings page. It mails a
  link to the typed address. Opening the link shows who moves what, and
  "Move it and sign in" does it. Until then the page shows the address it
  waits for and "Cancel the move", which kills the link.
- **On an invite's page** (Accounts above) "Use a different email" does the
  same for the invited account, without signing in to it. A browser that is
  signed in to another account gets a "Use <email>" button as well, which
  moves the invite at once, because both accounts are proven. Sign-in links
  that a person asked for do not offer this.
- A waiting move is in `access_moves {project_id, user_id, token, email,
  created_at}`, one per person and paper. `token` is the mailed sign-in
  link's. Like an invite's it never expires. A new move replaces the one
  before, and a member who is removed takes theirs along. An account can
  start `LOGIN_RATE_MAX` moves per `LOGIN_RATE_WINDOW_MINUTES`.
- The old account is off the paper afterwards and its sync connections
  close. If the new one is on the paper already, the higher of the two roles
  counts. Otherwise the paper lands at the new account's top level, with the
  star and the reminder mute it had. An owner's paper whose name the new
  account uses already gets the next free one (`green-2`).
- An open review request moves along. Reviews, comments and versions stay
  with the account that made them.
- The owner gets a mail once a member's access has moved, with the old and
  the new account, the role and a link to Settings, Access. There is none
  when the owner moves the paper or takes the access of another account,
  because they did it themselves.
- Whoever invited the old account counts as the one who invited the new one.
  An owner's move counts as an invite by the old account.
- The old invite link then opens the paper in a browser that is signed in to
  an account on it. In any other it says that the access is gone.

## 3. Folders and the project list

Folders are personal. Each user arranges the projects they can see in their
own tree, so a shared paper can sit in `2027/Accepted` for you and in
`Collaborations` for your coauthor.

- A **folder** has `id, user_id, parent_id, name, position, created_at`.
  `parent_id = null` is the top level. Names are unique among siblings,
  ignoring case, so a folder can be addressed by its path (`2027/Submitted`).
  `position` is a float for ordering among siblings.
- Where a project sits is stored on the member row, `memberships.folder_id`
  and `memberships.position`. `folder_id = null` is the top level.
- A **star** is personal too. It is `memberships.starred`, so you star a
  shared paper without your coauthors seeing it. Any member may star.
- Deleting a folder that still holds folders or projects is 409. The client
  moves things out first.
- Moving a folder under its own descendant is 422.

The project list shows, per project, the name, title, conference and year,
the outcome badge, labels, the next date with a countdown (§5) and a marker
when a question is waiting (§6). It filters by folder, outcome, label,
planned, starred, archived and free text. Each row has a star button, and a
paper's header has a Star button next to Check out.

The list sorts by next date (the default at the top level), folder order (the
default inside a folder), recently updated, recently created, name or year
(the newest first, papers without a year last). The browser keeps the order
you picked last, and `?sort=` in the address overrides it.

### The timeline

A Gantt chart of all your papers, at `/timeline` (a tab next to the paper
list), to see what to do when.

- `GET /api/timeline?archived=false` returns
  `{writing_days, today, projects: [summary + {dates: [date]}]}`, ordered by
  writing start, then by next date.
- One row per project, the name on the left. On the time axis:
  - the writing window as a bar ending at the hand-in date,
  - the review time (hand-in to notification), the rebuttal window, the time
    from acceptance to camera-ready, and the conference itself, each as a
    lighter bar,
  - every date as a marker with its label, the date in the venue's time zone
    and the countdown on hover,
  - a line for today. What has passed is dimmed. Planned projects are drawn
    dashed.
- Above the rows, a **writing load** strip counts how many writing windows
  overlap on each day, amber from two and red from three, with the papers on
  hover.
- At the top of the page: "I need **N** days to write a paper" (the user's
  `writing_days`), the zoom (weeks, months, quarters), the folder filter and
  "show finished papers". A row's menu sets that paper's own writing time.
- Rows link to the papers. On phones the chart scrolls sideways under a fixed
  name column.
- `meertex timeline [--writing-days N]` prints the same as text: when to
  start writing what, what is due, and where windows overlap.

### Sharing the timeline

A public, read-only link to the timeline, for supervisors and others without
an account. They see the chart and nothing else of meertex.

- One link per user, in `timeline_shares {user_id, token, folder_id, created_at}`.
  The token is 32 random bytes, URL-safe.
- The link is `<BASE_URL>/timeline/<token>`. The page needs no session. It
  shows the chart with its zoom and "show finished papers", read-only. There
  is no "I need N days", no folder filter, no row menu, no link into a paper
  and no search or menu in the header. The page is sent with
  `X-Robots-Tag: noindex, nofollow` and `Referrer-Policy: no-referrer`.
- It shows the papers of your timeline that are not archived. With a
  `folder_id` it shows only the ones you put into that folder or below it.
  Deleting that folder deletes the link, so a link never widens to every
  paper.
- Of a paper it sends `{id, name, title, conference, year, track, outcome,
  planned, writing_days, writing, next_date, dates}`. Of a date it sends
  `{id, kind, label, due_at, tz, date_only, local, passed, seconds_left,
  answer, changes: [{at, from, to}]}`. Labels, folders, roles, questions,
  notes, people and files stay out, and so does who moved a date.
- `GET /api/timeline/share` returns `{token, url, folder_id, folder,
  created_at}` or null. `folder` is the folder's path, null for every paper.
- `POST /api/timeline/share {folder?}` makes a new link and returns 201.
  `folder` is an id or a path, null or left out for every paper. The link you
  had before stops working.
- `PATCH /api/timeline/share {folder}` changes which papers the link shows.
  The link stays the same. 404 when you share none.
- `DELETE /api/timeline/share` stops sharing.
- `GET /api/shared/timeline/{token}` needs no session. It returns
  `{owner, writing_days, today, projects}`, where `owner` is your name or
  null. A link that was replaced or stopped is 404.
- On `/timeline` the Share button opens a dialog with the folder choice, the
  link with a copy button, "New link" and "Stop sharing". The button reads
  "Shared" while a link works.

## 4. Projects

### Fields

| Field | Type | Notes |
| --- | --- | --- |
| `id` | uuid | |
| `name` | string | The fixed name from the naming pattern, below. Unique per owner. It is the checkout folder's name. |
| `title` | string | The paper's title. |
| `paper` | string | Short name of the paper, the `{paper}` in the pattern (`green-llm`). Derived from the title when empty. |
| `conference` | string | Acronym as the venue writes it (`ICSE`, `EuroSys`). |
| `conference_name` | string | Full name. |
| `year` | int | The year of the conference, not of the deadline. |
| `track` | string | `Research Track`, `Industry`, `Short papers`. |
| `cfp_url` | string | The call for papers. |
| `conference_url` | string | The conference homepage. |
| `submission_url` | string | HotCRP, EasyChair and so on. |
| `location` | string | City and country. |
| `publisher` | string | ACM, IEEE, Springer, LIPIcs, USENIX. |
| `page_limit` | string | Free text as the CFP says it (`10 pages + 2 for references`). The PDF is checked against its numbers (§14, The page limit). |
| `template` | string | `acmart sigconf`, `IEEEtran conference`, `llncs`. |
| `review_model` | string | `double-blind`, `single-blind`, `open` or empty. |
| `notes` | text | Markdown, anything else from the CFP or our own. |
| `main_file` | string | Default `main.tex`. The compile entry point (§14) and the base of the ignored output PDF (§10). |
| `outcome` | enum or null | `accepted`, `rejected`, `revision`, `withdrawn`, `not_submitted`. Null while nothing is decided. |
| `outcome_at` | datetime | When the outcome was set. |
| `labels` | list of strings | Free labels (`green-software`, `with-arne`). |
| `archived` | bool | Hidden from the default list. |
| `doi`, `publication_url` | string | Filled in after acceptance. |
| `forked_from_id` | uuid or null | The project this one was resubmitted from (§4, Resubmission). |
| `owner_id`, `created_at`, `updated_at` | | |

Strings default to empty, never null, except where the table says null.

### Naming

The name is built once, when the project is created, from the owner's
`naming_pattern`. The default is `{year}-{conference|lower}-{paper|lower}`,
which gives `2027-icse-green-llm`.

- Placeholders are `{year}`, `{conference}`, `{paper}`, `{track}` and
  `{title}`. Each value is turned into a slug first. German umlauts become
  `ae oe ue ss`, other accents are dropped, and every run of characters
  outside `A-Z a-z 0-9` becomes one `-`, trimmed at both ends.
- A placeholder can take the filter `|lower` or `|upper`.
- Text outside placeholders is kept as written (`{conference}{year}-{paper}`
  gives `EuroSys2027-pacer`).
- Empty placeholders collapse with their separator, so a missing track does
  not leave `--` behind.
- When `paper` is empty it is derived from the title. The first three words
  that are not stop words (`a an the of for on in and to with towards via
  using`) are slugged and lowercased.
- If the name is taken among the owner's projects, `-2`, `-3` and so on are
  appended.
- A valid name matches `^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$`.
- The name does not follow later changes to the fields. Renaming is an
  explicit `PATCH {name}`. Checkouts keep their folder and the CLI points
  the rename out.

`PATCH /api/auth/me {naming_pattern}` changes the pattern. A pattern without
any placeholder is 422. `POST /api/projects` with `dry_run: true` returns the
name a project would get, without creating anything.

### Starting files

A new project starts empty, with the `basic` starter (a `main.tex` and a
`refs.bib`), from one of the server's **project templates** (see Templates
below), or from a **template zip**, such as a publisher's author kit.
`POST /api/projects/{ref}/import` takes the zip as the body and writes its
files into the live document as one snapshot.

- A folder that holds everything (`acmart-primary/...`) is stripped, as often
  as there is one.
- Left out: `__MACOSX`, `.git`, `._*` and similar leftovers, LaTeX build
  outputs, links, encrypted members and names that lead outside the zip.
  Nothing is unpacked to disk.
- At most 50 MB of zip (`MAX_BLOB_BYTES`), 2000 files and 200 MB unpacked.
- Files that exist already are a 422, unless `?replace=true`.
- The main file becomes the zip's most likely paper when the project's own
  `main_file` is not among its files: a `.tex` with `\documentclass` and
  `\begin{document}`, fewest folders first, then usual names (`main.tex`,
  `paper.tex`), and never a class's own manual when a sample is there.
- Returns `{files, skipped: [{path, reason}], main_file, main_file_changed, main_candidates}`.
- The new-paper form offers it as "A publisher's template". When the import
  fails, the paper it just made is deleted again, so a failed upload leaves
  nothing behind.

After an answer of the assistant (§21) the new-paper form has one more
start, **the venue's format**. It is the `main.tex` the assistant wrote for
the venue's class, and an empty `refs.bib`. The form creates the paper empty
and writes the two files through the files API (§11). The first
`\title{Untitled}` of the file becomes the paper's title, escaped for LaTeX.
When a write fails, the paper is deleted again, like after a failed import.

### Templates

A **project template** is a folder of starting files for a kind of venue or
document, such as an IEEE conference paper, an ACM paper, a CEUR workshop
paper or a DFG proposal. The code is `app/templates.py`.

The templates live in a git repository of their own
(`github.com/ribalba/meertex-templates`), apart from meertex's code, so a
template changes without a deploy of the server.

- **Where they come from.** With `TEMPLATES_REPO` set, the server clones that
  repository (branch `TEMPLATES_REF`, depth 1) into `TEMPLATES_DIR`
  (`DATA_DIR/templates` by default) in the background at start, and pulls it
  every `TEMPLATES_REFRESH_MINUTES` (60, 0 pulls only at start). A pull is a
  fetch and a hard reset to what the branch holds. A private repository takes
  a token in the URL. The address never shows with its token in logs or
  answers.
- Only a clone meertex made itself is ever reset. It carries
  `.git/meertex-managed`. A `TEMPLATES_DIR` without that mark is read as it is
  and never pulled, so pointing it at a checkout of your own does no harm.
  Without `TEMPLATES_REPO` the server reads `TEMPLATES_DIR` as it is, which
  suits a developer machine (`TEMPLATES_DIR=../meertex-templates`).
- A failed clone or pull is logged and kept for the admins (below). The
  templates there already stay in use.
- **The format.** Every top-level folder with a `template.toml` is one
  template, and the folder's name is its id (`^[a-z0-9][a-z0-9-]{0,63}$`,
  not `empty` or `basic`). Every other file in the folder becomes a file of
  the new project, at the same path. `template.toml` has `name` and
  `main_file` (required, a file of the template), `description`,
  `category` (`Conference paper`, `Workshop paper`, `Journal article`,
  `Proposal`, `Report`, `Thesis`, anything else is `Other`), `classes` (the
  LaTeX classes it is made for), `language`, `order` (inside the category,
  lower first, default 100), `fill`, `source` and `license`.
- Files are read like the members of a template zip. Links, build outputs,
  `.git`, `.DS_Store` and similar leftovers are left out, every path must pass
  the live document's path check, and a template holds at most 500 files and
  50 MB. A template that breaks a rule (no main file, a `fill` file it does
  not have, a `template.toml` that does not parse) is left out and logged,
  and the others stay usable.
- **Placeholders.** In the files `fill` lists, `{{title}}`, `{{author}}`,
  `{{conference}}`, `{{year}}` and `{{track}}` are replaced with the project's
  title, the creating account's name, the conference, the year and the track,
  escaped for LaTeX and on one line. A paper without a title is `Untitled`.
  The others may be empty. Any other `{{...}}` stays as it is.
- **Starting from one.** `starter: "<id>"` on `POST /api/projects` and on
  `POST /api/projects/{ref}/start` writes the template's files as the
  project's first snapshot and sets `main_file` to the template's, unless the
  body names a `main_file` of its own. On `start` the files are only written
  into a project without files, like the basic starter. An unknown id is a
  422 before anything is made. A fork ignores `starter`.
- `GET /api/templates` returns `{templates: [{id, name, description,
  category, classes, main_file, language, files, source, license}]}` in list
  order, for any signed-in account. Instance admins (§18) also get `source:
  {repo, ref, commit, refreshed_at, error}`.
- `GET /api/templates/{id}` returns one template plus `preview`, the first
  64 KB of its main file with the placeholders as written.
- `POST /api/templates/refresh` pulls at once and returns what
  `GET /api/templates` returns. Instance admins only, 404 for anybody else.
- **Overleaf.** meertex never fetches from Overleaf. Overleaf's terms forbid
  automated downloading, it has no API for its gallery, and its templates
  carry licences of their own ("Other (as stated in the work)"). A template
  from there is downloaded by hand as a zip. It can start a paper through the
  zip import above, or become a template of the repository with its
  `tools/from-zip.py` after its licence was checked.

In the web app, "Start with" on the new-paper form and in "Start the paper"
offers **A template** when the server has any, as a select grouped by
category with the chosen template's description and its files. When the
venue's class (the assistant's answer, §21) names a class a template lists,
that template is chosen, ahead of the venue's format, because it brings the
class's whole layout.

### Planned papers

A **planned** project is a venue you mean to hand something in to before the
paper's topic is clear ("something for ICT4S 2027"). It has the venue's
fields and dates, and usually no title and no files yet.

- `planned: bool` on the project, default false. `POST /api/projects` with
  `planned: true` needs no title. The name comes from the naming pattern as
  always, so with an empty `{paper}` it is `2027-ict4s`.
- A planned project asks no questions (§6). It has a next date and shows in
  the timeline like any other.
- `POST /api/projects/{ref}/start {title, paper?, starter?, keep_name?}`
  turns a plan into a paper (editors and the owner). It sets `planned` to
  false and the title, builds the name again from the pattern (unless
  `keep_name`), and writes the starter files when the project has none.
  The new name is unique among the owner's projects like any other.
- `GET /api/projects?planned=true|false` filters. Without it both come.
- The list, the timeline and the overview mark planned projects, and the
  overview offers "Start the paper".

### Resubmission

A rejected paper usually goes to another venue. `POST /api/projects/{ref}/fork`
creates a new project with the new venue's fields and dates. It starts from
the old project's live files, gets its own name, and its `forked_from_id`
points back. The old project keeps its outcome, so "all my rejected papers"
stays true. The new project's git history starts with one commit that says
where it came from.

## 5. Dates

A project has any number of dates. A date has
`id, project_id, kind, label, due_at, tz, date_only, answer, answered_at, answered_by, changes, position, created_at`.

| `kind` | Default label | Question when it has passed (§6) |
| --- | --- | --- |
| `abstract` | Abstract registration | Did you register the abstract? |
| `submission` | Paper submission | Did you hand it in? |
| `supplementary` | Supplementary material | Did you hand in the supplementary material? |
| `rebuttal_start` | Rebuttal opens | none |
| `rebuttal_end` | Rebuttal deadline | Did you send a rebuttal? |
| `notification` | Notification | Was the paper accepted? |
| `revision` | Revision due | Did you hand in the revision? |
| `camera_ready` | Camera-ready | Did you hand in the camera-ready version? |
| `conference_start` | Conference starts | none |
| `conference_end` | Conference ends | none |
| `other` | (label required) | Is it done? |

### Time and time zones

- `due_at` is stored as a UTC instant.
- `tz` is how the venue states it. It is `AoE` (Anywhere on Earth, UTC-12),
  `UTC`, a fixed offset like `UTC+2`, or an IANA zone like `Europe/Berlin`.
  Default `AoE`, because most CFPs use it.
- `date_only = true` means the venue gave a day without a time. It is stored
  as 23:59:59 of that day in `tz` and shown as the day.
- Input takes either `due_at` (ISO 8601, with an offset, or local to `tz`
  without one) or `date` (`YYYY-MM-DD`, which sets `date_only`). Output gives
  `due_at` (UTC, `Z`), `tz`, `date_only` and `local` (the same instant as
  ISO 8601 in `tz`).

### Moving a date

Deadlines move all the time. Changing `due_at` appends
`{at, by, from, to}` to `changes`, clears `answer`, and the web app shows
"moved from 15 Jan" next to the date.

### Writing time

How long it takes to write a paper decides when to start.

- `writing_days` on the user (default 30, 1 to 365) is the usual time, and
  `writing_days` on a project (null by default) overrides it for that paper.
  `PATCH /api/auth/me {writing_days}` and `PATCH /api/projects/{ref} {writing_days}`
  set them (null on the project goes back to the usual time).
- A project's **writing window** ends at the date the paper has to be handed
  in next: the `submission` date while the paper is not handed in, the
  `revision` date while the outcome is `revision`. It starts `writing_days`
  days earlier. A project without such a date, or whose outcome is decided
  otherwise, has none.
- The summary (§11) carries `planned`, `writing_days` (the one that counts),
  `own_writing_days` (the project's own, or null) and
  `writing: {days, own, start, end, date_id} | null`. `own` says the
  project overrides the usual time. `start` and `end` are UTC instants.

### The next date and the countdown

The list and the project page show the **next date**. It is the earliest
date with `due_at >= now` and no answer, skipping dates that cannot matter
any more.

- After `outcome` is `rejected`, `withdrawn` or `not_submitted`, no date is
  next.
- `camera_ready` counts only once the outcome is `accepted`.
- `revision` counts only once the outcome is `revision`.

It goes out as `next_date: {id, kind, label, due_at, tz, date_only, local, seconds_left}`.
The web app writes it as "Submission in 12 days" and colours it red under
3 days and amber under 14 days.

### Reminders

meertex mails each person one digest a day before their deadlines, never one
mail per date, and only when there is something to say. The code is in
`app/reminders.py`.

- **Who.** The owner and the editors of a paper, each by their own settings.
  Reviewers and viewers get nothing. Archived papers never remind. Anyone can
  mute one paper for themselves (`memberships.reminders_muted`).
- **What.** Per paper, sorted by date:
  - every date still ahead that the next date would consider (above) and that
    something is handed in for (`abstract`, `submission`, `supplementary`,
    `rebuttal_end`, `revision`, `camera_ready`, `other`), once it comes within
    one of the person's reminder days,
  - "start writing" when the writing window opens within a day,
  - the questions (§6) whose date passed since the last digest.

  Plans are included and marked as plans. Dates are written in the venue's
  zone, countdowns in days, and every paper links to `<BASE_URL>/p/<name>`.
- **Days** are counted in the venue's calendar. A deadline on 15 Jan AoE is
  "today" while it is 15 Jan anywhere on earth, although it ends on 16 Jan in
  UTC. A date reminds when the smallest reminder day it is within was not
  told yet. The larger ones are recorded with it, so a date added two days
  before its deadline reminds once.
- **Settings** on the user: `reminders` (on or off, default on),
  `reminder_days` (days before a date, 0 is the day itself, default
  `[14, 3, 1, 0]`, at most 10 values from 0 to 365, stored largest first) and
  `reminder_hour` (0 to 23 in the user's `timezone`, default 8).
  `PATCH /api/auth/me` sets them. The web app has them under Settings,
  Reminders, and the mute button in the paper's sidebar.
- **Sending.** A loop in the app's lifespan wakes every five minutes and works
  in a thread. It puts together the digest of everyone whose hour has come in
  their own zone and who had none yet on their own today. Each person is a
  transaction of its own with their user row locked
  (`FOR NO KEY UPDATE SKIP LOCKED`), so one failing mail never stops the
  others and a second copy of the app skips the person. A failed mail
  commits nothing and is tried again on the next round.
- **Nothing twice.** Every item a digest told is a row in `reminders_sent`,
  one per `(user_id, date_id, kind, threshold, due_at)`. `kind` is `date`
  (threshold in days), `writing` (threshold the writing days, `due_at` when
  writing starts) or `question` (threshold 0). Restarts do not resend, and a
  date that moves has a new `due_at` and reminds again. `users.reminded_at`
  says when the last digest was put together, whether it said anything or
  not. Rows about dates more than 90 days gone are deleted.
- `REMINDERS_ENABLED=false` turns the loop off, for a laptop or a second copy
  of the app on the same database. Without `SMTP_HOST` the digests go to the
  log like every other mail.
- `GET /api/reminders/preview` returns what the next digest would say,
  whatever the hour and whatever earlier digests said. So it lists every date
  within the reminder days and every waiting question.
  `meertex reminders` prints it.

A digest reads like this.

```text
Subject: meertex · Paper submission in 3 days for 2027-icse-green-llm and 2 more

Hi,

Here is what is coming up in your papers.

Towards Green Large Language Models (ICSE 2027)
- The abstract registration deadline passed on 8 Jan 2027. Did you register the abstract?
- Paper submission in 3 days, 15 Jan 2027 (AoE).
https://meertex.com/p/2027-icse-green-llm

ICT4S 2027, still a plan
- Paper submission in 14 days, 26 Jan 2027 (AoE).
https://meertex.com/p/2027-ict4s

Every paper and its writing time is on your timeline at https://meertex.com/timeline.

This mail comes at most once a day, at 08:00 Europe/Berlin, when there is
something to say. Change when or turn it off at
https://meertex.com/settings#reminders. A paper's own page can mute it.
```

## 6. Questions

When a date with a question has passed and has no answer, the project has a
question. The web app shows it as a banner on the project and a marker in
the list. The CLI and the API list them too. Questions are computed, never
stored. Answering stores `answer` on the date.

A question is only asked when it still makes sense.

- `rebuttal_end`, `notification` and `revision` are only asked once the
  paper was handed in. That is the case when the `submission` date was
  answered `yes`, or a `submission` version exists, or the project has no
  `submission` date.
- `notification` is only asked while `outcome` is null.
- `camera_ready` is only asked when `outcome` is `accepted`.
- `abstract`, `submission`, `supplementary` and `rebuttal_end` are no longer
  asked once there is an outcome. They also stay quiet when a later
  `notification` date was answered with a decision, so a revision's `yes`,
  which sets the outcome back to null, does not bring them back. A rebuttal
  date after that notification is still asked.
- `revision` is only asked when `outcome` is `revision`.
- Nothing is asked after `outcome` is `rejected`, `withdrawn` or
  `not_submitted`.

A question goes out as
`{project_id, project_name, date_id, kind, label, due_at, text, answers}`.
`POST /api/projects/{ref}/dates/{id}/answer {answer, ...}` answers it.

| kind | answers | What each one does |
| --- | --- | --- |
| `submission` | `yes`, `no`, `moved` | `yes` creates the submission version (§7) and takes `version: {at, note}`. `no` sets outcome `not_submitted`. `moved` takes a new `due_at` or `date` and moves the date (§5). |
| `abstract`, `supplementary`, `other` | `yes`, `no`, `moved` | Recorded. `no` on `abstract` sets outcome `not_submitted`. |
| `rebuttal_end` | `yes`, `no`, `moved` | `yes` creates a rebuttal version. |
| `notification` | `accepted`, `rejected`, `revision`, `moved` | Sets `outcome` and `outcome_at`. `revision` also offers to add a `revision` date. |
| `revision` | `yes`, `no`, `moved` | `yes` creates the next revision version and sets `outcome` back to null, because the paper is under review again. The client then asks for the new notification date. |
| `camera_ready` | `yes`, `moved` | `yes` creates the camera-ready version. |

The outcome can also be set directly with `PATCH /api/projects/{ref} {outcome}`,
for a paper whose dates were never entered.

A question can be answered before its date passes. The Overview has a check
mark on every date whose question takes `yes`, next to edit and delete. It
answers `yes` and is hidden on a plan. On a hand-in it opens the version
dialog, which before the deadline always keeps the current state. A date
answered `yes` is no longer the next date and gets no reminders. Unticking
it calls `DELETE /api/projects/{ref}/dates/{id}/answer`, which clears the
answer of any date. The outcome that answer set goes back if it was not
changed since. A notification's outcome goes back to null, `revision` after
a revision's `yes` and null after a `no` on `submission` or `abstract`.
Versions the answer made stay.

## 7. Versions

A version is a fixed, named state of the project's files. Its files never
change after it is made. It is a git tag in the project's history (§9) plus
a row with `id, project_id, number, kind, label, tag, commit, date_id, note, pdf_sha, pdf_name, created_at, created_by`.

| `kind` | Default label | Default tag |
| --- | --- | --- |
| `submission` | Submission | `submission` |
| `rebuttal` | Rebuttal | `rebuttal` |
| `revision` | Revision N | `revision-N` |
| `camera_ready` | Camera-ready | `camera-ready` |
| `arxiv` | arXiv | `arxiv` |
| `snapshot` | Snapshot N | `snapshot-N` |
| `other` | (label required) | the label as a slug |

- `number` counts all versions of the project from 1. The N in `Revision N`
  counts only revisions.
- A tag that exists already gets `-2`, `-3` appended (a second submission
  after a resubmission is `submission-2`).
- `at` says which state is frozen. It is `now` (the default) or `deadline`.
  `deadline` takes the last snapshot at or before the linked date's
  `due_at`, so answering "did you hand it in?" three days late still
  freezes what was there at the deadline. It can also be an ISO time or a
  commit. Creating a version with `now` first takes a fresh snapshot of the
  live document.
- `label` and `note` can be edited later. `kind`, `tag` and `commit` cannot.
- The PDF that was actually handed in can be attached
  (`PUT .../versions/{id}/pdf`). It is stored as a blob (§8). The server
  also compiles one for every version (§14).
- Only the owner can delete a version. The tag goes, the commit stays in the
  history.

Every place that takes a ref (§11, Files) takes a version's tag, `HEAD` (the
last snapshot), `live` (the current document) or a commit.

## 8. The live document

Each project is one CRDT document (Yjs format, pycrdt on the server and in
the CLI, yjs in the browser). Every copy of it (the server, each
sync client, each browser tab) holds the whole document and exchanges small
updates. Concurrent edits merge on their own.

### Structure

```text
Y.Doc
└── "files": Y.Map<file id, Y.Map>
        "path": string        POSIX path relative to the project root
        "kind": "text" | "blob"
        "text": Y.Text        kind "text" only
        "sha":  string        kind "blob" only, SHA-256 hex of the content
        "size": int           kind "blob" only, bytes
```

- A file id is a UUID4 hex string (32 characters) chosen by whoever creates
  the file. A rename sets `path` and keeps the id, so edits made during a
  rename are not lost.
- Deleting a file removes its entry from `files`.
- A path is relative, uses `/`, has no empty, `.` or `..` segment, does not
  start with `.meertex/` or `.git/`, has no backslash or NUL, and is at most
  1024 bytes.
- Two entries can end up with the same path when two people create the same
  file offline. The entry with the lowest id keeps the path. Every other one
  is written out as `<stem>.conflict-<first 8 chars of id><suffix>`.
  Everybody computes the same answer, so nobody needs to repair the document.
- A file is text when it is valid UTF-8, contains no NUL byte and is at most
  `MAX_TEXT_BYTES` (2 MB). Everything else is a blob. Blob contents travel
  over HTTP (§11, Blobs) and must be uploaded before the entry that points
  at them is written.
- **Text offsets.** pycrdt counts text positions in UTF-8 bytes, Yjs in
  UTF-16 code units. Python code converts every character index before it
  calls `insert` or deletes (`len(s[:i].encode())`). Splitting a multibyte
  character corrupts the edit.

### On the server

- `app/live/` holds one room per open project. A room loads the document
  from the database on first use and unloads after `ROOM_IDLE_SECONDS`
  without a connection.
- Updates are stored in `doc_updates (id bigserial, project_id, data bytea, created_at)`.
  Incoming updates are buffered and written every 0.5 s as one merged row,
  and right away when a connection closes. Above 200 rows for one project
  they are compacted into a single row in one transaction.
- Every API write to files (§11, Files) is a CRDT edit made by the server,
  so connected clients get it like any other edit.

## 9. History (git)

The server keeps a git repository per project at
`DATA_DIR/projects/<id>/repo`, a normal repository with a working tree that
only meertex writes.

- A **snapshot** writes the live document into the working tree and commits
  it, if anything changed. It runs `SNAPSHOT_IDLE_SECONDS` (60) after the
  last edit, or `SNAPSHOT_MAX_SECONDS` (600) after the first edit not yet in
  a commit, whichever comes first. It also runs on demand for a version and
  when a room unloads.
- The commit message names who edited since the last snapshot
  (`Edits by anna@example.com, didi@example.com`). The author is `meertex <meertex@localhost>`.
- Versions are git tags (§7).
- Git runs as a subprocess with an argument list, never through a shell,
  with `--` before paths.
- `GET /api/projects/{ref}/history` lists the commits.

### Cloning

Every member can clone a paper's repository for a backup or an export, with
`git clone https://meertex.com/p/<name>.git` (`app/routers/git.py`). The
clone has every snapshot on `main` and every version as a tag.

- It is git's smart HTTP protocol, versions 0 and 2. Only
  `git upload-pack --stateless-rpc` serves it, so nothing from outside writes
  to the repository.
- git asks for a user name and a password. The password is the account's API
  token (§11, Auth), the user name is not looked at. `Authorization: Bearer
  <token>` works too. Any role from viewer up may clone.
- Without a token the answer is 401 with `WWW-Authenticate: Basic`, whether
  the paper exists or not. A paper you are not a member of is 404, like one
  that does not exist. Errors are text/plain, which git prints as
  `remote: ...` lines.
- The address takes the paper's name or id, with or without `.git`. A name
  that matches more than one paper means your own when exactly one is yours,
  and is 409 otherwise. `GET /p/<name>.git` in a browser
  goes on to `/p/<name>`.
- Before it lists the refs, a clone or fetch commits the edits that are not
  in a snapshot yet, so it gets the files as they are now. A paper whose room
  is not loaded has no such edits (unloading commits them) and is not loaded
  for it.
- **No pushes.** `info/refs?service=git-receive-pack` answers with git's
  `ERR` line before asking for a password, so `git push` stops with
  "meertex does not take pushes" and says to use the browser or
  `meertex sync`. The live document is the paper's source and git its
  record. A pushed commit would have to be merged into text that coauthors
  change at the same time, which is the sync client's job (§10), with a
  shadow per file.
- A request body may be gzipped (git does so above 1 KB) and may unpack to
  at most 16 MB, or it is 413. The pack goes out as upload-pack writes it,
  without the app's gzip, and stops when the client goes away.

## 10. Sync client and protocol

### Protocol

`GET /api/projects/{ref}/sync` upgrades to a WebSocket. It speaks the
y-websocket protocol, so the browser's `y-websocket` provider (the editor) and
pycrdt's `Provider` both work unchanged.

- Authentication is the session cookie, `Authorization: Bearer <token>` or
  `?token=`.
- Messages are `[0, sync step 1 | sync step 2 | update]` and `[1, awareness]`.
- The server sends sync step 1 on connect and answers the client's step 1
  with step 2. Every update it accepts is applied, stored (§8) and sent to
  the project's other connections.
- `reviewer` and `viewer` connections are read-only. Their step 2 and update
  messages are dropped.
- Close codes are `4001` (not signed in), `4004` (no such project, or not a
  member, also sent to open connections of someone who was just removed),
  `4009` (your role changed, connect again), `4400` (a message that is not
  valid), `1012` (the server restarts, connect again) and `1013` (the client
  stopped reading and 128 MB piled up for it, connect again). The browser
  stops on 4001, 4004 and 4400 and reconnects on anything else. The CLI always
  tries again, on 4001 and 4004 only once a minute.
- Awareness states (cursors and names) are passed on with their `user`
  field's `name` and `email` replaced by the signed-in person's, so nobody
  can show up as someone else.
- A message is at most `MAX_SYNC_MESSAGE_BYTES` (64 MB). The first sync of a
  checkout carries the whole document in one message.

### The browser editor

`/p/<name>/edit[/<path>]` edits the live document in the browser
(`app/static/js/pages/editor.js`). CodeMirror 6 is bound to an entry's
`Y.Text` with y-codemirror.next, so every keystroke is a CRDT edit like the
sync client's, and other people's cursors show with their names (awareness).

- The libraries come as one ES module, `app/static/vendor/editor/editor.js`,
  built from `tools/editor/` (exact versions, one copy of yjs) by the
  Dockerfile, and by `make editor` for a native server. It is not in git, so an
  update changes only `package.json` and the lock. The app itself keeps no
  build step. The server compresses responses, which makes the bundle about a
  third of its size.
- The page uses y-websocket's `WebsocketProvider` with
  `resyncInterval: 15000`. y-websocket drops a connection that received
  nothing for 30 s, and a person alone on a paper receives nothing else.
- The file tree follows `materialize` (ported to `app/static/js/livefiles.js`,
  checked against the Python on generated documents). New files, renames,
  deletes and uploads go through the file routes (§11), which check the path
  and come back over the socket as CRDT edits. New files use
  `If-None-Match: *`.
- The **slim view** (`app/static/js/slim.js`), for small screens, on every
  tab of a paper. A "Slim view" button in the app's header swaps the app's
  header and the paper's tabs for one bar of 40 pixels.
  The bar holds the paper and its tabs as icons. On a review's Files view it
  holds the paper, the review and its three views instead, and the review's
  header goes too. The bar ends in the same button, which turns it off. The
  browser remembers the choice for all of a paper's tabs, and pages that are
  not a paper's keep their headers.
- Folders in the tree start closed. The ones a person opens stay open across
  visits (per paper and browser), and so do closed ones, also for the file
  the page opens. Making or uploading a file opens its folder, and a moved
  folder keeps its state.
- A `.tex` file's menu has Make main document, which sets the project's
  `main_file` and compiles again. The tree marks the main file.
- Files that are not text show where the text would be. An image (PNG,
  JPEG, GIF, WebP) is fitted into the pane, with its size in pixels above
  it. A click on one that had to shrink shows it at full size, and a second
  click fits it again. A PDF opens in the PDF viewer (`pdfview.js`) with
  zoom, Fit and the page count. A coauthor's new upload of the open PDF
  replaces it where the view was. Every other file offers a download.
- An outline under the tree shows the headings (`\part` to `\subparagraph`)
  as a tree (`app/static/js/editor-outline.js`). It starts at the main file
  and follows `\input`, `\include`, `\subfile` and `\import` in reading
  order. A `.tex` file the main file does not read shows its own headings.
  A click opens a heading's line, and the heading the cursor is under is
  marked. It follows everybody's edits. The box folds to its header, and the
  choice is kept per browser.
- An arrow in the tree's header hides the files and the outline, so the text
  gets their room. An arrow at the start of the toolbar brings them back. The
  choice is kept per browser. A phone has the Files button instead.
- A formatting bar over a LaTeX file's text, for editors and the owner
  (`app/static/js/editor-format.js`): a Heading menu (plain text, `\section`
  to `\paragraph`), bold, emphasis, monospace, inline math, bulleted and
  numbered lists, comment out, an Insert menu (citation, reference,
  footnote, link, figure, table, equation) and a list of every keyboard
  shortcut. Ctrl+B is `\textbf`, Ctrl+I `\emph` (it also takes `\textit`
  away), Ctrl+E `\texttt`, Ctrl+Shift+M `$…$`, Ctrl+K `\href` (`\url` for a
  selected address) and Ctrl+/ comments lines. A selection gets wrapped,
  without one the command goes in with the cursor in its braces, and the same
  command inside it takes it away again. A selection with a brace but not its
  partner is refused with a note. Citations and references are tied to the
  word before with `~`, as the papers write them, and open their list of keys
  or labels. Each command is one edit, so one Ctrl+Z undoes it.
- Viewers and reviewers get a read-only editor. A role change closes the
  socket with 4009 and the page says to reload.

### The CLI's sync client

`meertex sync` keeps every checkout registered on this machine in step with
the server.

A checkout is a folder with this layout:

```text
~/papers/2027-icse-green-llm/
├── .meertex/
│   ├── project.json    {project_id, name, server, main_file}
│   ├── state.bin       the document as of the last sync (full Yjs update)
│   ├── index.json      per path: file id, content hash, mtime/size/inode
│   ├── status.json     written by the client: pid, mode, connected,
│   │                   last_sync_at, unsent, pending, last_error, held
│   ├── lock            flock, so only one client syncs a folder
│   ├── request         `sync --once` asks a running service to reconcile
│   ├── hold            the checkout is held, since this UTC time (Holding)
│   ├── tmp/            atomic writes
│   └── trash/          files removed by someone else, by time of removal
├── .meertexignore      optional, gitignore syntax, synced like any file
└── main.tex ...
```

`~/.meertex/checkouts.json` lists every checkout on the machine.
`~/.meertex/token` holds the API token and `~/.meertex/config.toml` the
server address. `MEERTEX_SERVER` and `MEERTEX_TOKEN` override both.

**Ignored files** are never sent. These are always ignored, on top of
`.meertexignore`:

```text
.meertex/  .git/  .claude/  .venv/  venv/  node_modules/  __pycache__/
.DS_Store  *~  *.swp  .#*
*.aux *.bbl *.bcf *.blg *.dvi *.fdb_latexmk *.fls *.lof *.log *.lot *.nav
*.out *.run.xml *.snm *.synctex *.synctex.gz *.synctex(busy) *.synctex.gz(busy)
*.toc *.vrb *.xdv
/<main_file stem>.pdf      (only at the root, so a figure sub/main.pdf syncs)
```

`index.json` says which shadows `state.bin` really holds, so a restart with a
blob download still pending is not mistaken for a local edit. Its stat cache
lets a scan skip unchanged files, which matters in folders with data.

Files over `MAX_BLOB_BYTES` (50 MB) are skipped with a warning. Remote files
are always written, even when a local rule would ignore them.

**The algorithm.** For each file the client keeps a *shadow*, the text as it
was last read from or written to disk. All work for one checkout runs in a
single task, so nothing interleaves between the steps below.

- *Local change.* Read the file. If it equals the shadow, stop. If the
  document's text still equals the shadow, apply the character diff
  shadow → disk to the document. Otherwise someone else's edit arrived in
  between. Make a patch shadow → disk (diff-match-patch), apply it to the
  document's text, apply the diff document → merged result to the document,
  and write the merged result to disk. The shadow becomes what is on disk.
- *Remote change.* First handle any local change to the same file as above.
  Then write the document's text to disk atomically (temporary file in
  `.meertex/`, then `os.replace`) and update the shadow.
- *New local file* creates an entry with a new id. *Deleted local file*
  removes the entry. A delete and a create with identical contents in one
  batch is a rename and keeps the id.
- *Remote delete* moves the local file to `.meertex/trash/<UTC time>/<path>`.
  If the local file has changes the document does not have, the local file
  wins and is sent again as a new entry.
- *Blobs* compare SHA-256. A local change uploads the blob, then sets
  `sha` and `size`. A remote change downloads it. The last writer wins.
- After every batch the document goes to `state.bin`. On start the client
  first compares the disk with `state.bin`, which catches what changed while
  it was not running, and then connects.

`meertex sync --once` syncs every checkout (or the given ones), waits until
nothing is pending, and exits. Agents use it before and after a batch of
work. When the sync service already holds a checkout, `--once` asks it to
reconcile instead (`.meertex/request`). It exits 0 when in sync, 1 when not
(no connection, blob transfers pending) and 2 on a usage error.

#### Holding

A checkout can be **held** for a large rewrite that coauthors should not see
half done. While it is held, the local changes stay local and other people's
edits keep arriving. Release sends everything that was held in one go.

- The state is the marker `.meertex/hold`, which holds the UTC time it was
  set, so a running service and the CLI agree on it. `meertex hold [DIR...]`
  writes it and `meertex release [DIR...]` removes it, by default for the
  checkout that contains the current folder. `meertex sync --hold [DIR...]`
  holds the given or current checkouts and then syncs them.
- A running sync client follows the marker within a second. The engine checks
  it in every step, and the watcher reports it.
- While held, the client writes nothing local into the document: no text
  diffs, no new files, no deletes, no renames, no blob uploads. Whatever is in
  the document would also go out in the next sync handshake.
- Other people's changes still arrive, around the local ones, which stay the
  difference between shadow and disk:
  - a file nobody touched here is written as usual, and a remote delete of it
    goes to the trash
  - a file changed here and by nobody else stays as it is
  - a file changed here and by someone else gets
    `merge_text(shadow, disk, document)` on disk, and the shadow becomes the
    document's text, so the local change is still exactly the difference
  - a held blob change stays on disk
  - a remote delete of a file with held changes keeps the local file, which
    goes out as a new file on release
  - a remote rename moves the file on disk and keeps the held change
  - a file that is new here and arrives from someone else under the same path
    keeps the local one, and release makes the usual conflict copy.
- `release` removes the marker and asks a running service to reconcile
  (`.meertex/request`), or reconciles like `sync --once` when none runs. The
  ordinary step then sends every held change.
- `sync --once` on a held checkout pulls but does not push, and says so.
- `status.json` carries `held`, `held_since` and `held_files` (how many files
  have held changes). `meertex status` shows the same for every checkout.
- A restart keeps holding. The marker, the shadows and the disk all survive it.

## 11. HTTP API

Every route under `/api` takes the session cookie or the API token. Sign-in,
`GET /api/version` and the shared timeline (§3, Sharing the timeline) need
neither, and the two `api-token` routes take only the cookie. `{ref}` is a
project's id or its name. A name is looked up among the projects you can see.
A name that matches more than one means your own when exactly one is yours, and
is 409 otherwise, with the candidates in `detail`. Errors are `{detail}`. A refused write is 422 with
the reason.

### Object shapes

Every route returns these shapes. Datetimes are ISO 8601 UTC with `Z`.

```text
user      {id, email, name, timezone, api_token, naming_pattern, writing_days,
           reminders, reminder_days, reminder_hour, mention_mails,
           avatar_url, instance_admin, created_at}
person    {id, email, name, avatar_url}
folder    {id, name, parent_id, path, position}
date      {id, kind, label, due_at, tz, date_only, local, passed, seconds_left,
           answer, answered_at, changes: [{at, by, from, to}]}
next_date {id, kind, label, due_at, tz, date_only, local, seconds_left}
question  {project_id, project_name, date_id, kind, label, due_at, text, answers: [string]}
version   {id, number, kind, label, tag, commit, date_id, note, pdf_name,
           created_at, created_by: person | null,
           compiled: {id, status, pdf_url, log_url} | null}
member    {user_id, email, name, avatar_url, role, added_at}
file      {id, path, kind, size, sha}
commit    {commit, parent, at, message, editors: [string], files_changed}
diff      {from, to, files: [{path, old_path, status, binary, diff}]}
```

- `date.passed` is `due_at < now`. `seconds_left` is negative once passed.
- `question.text` is the full sentence, e.g. "The paper submission deadline
  passed on 15 Jan 2027. Did you hand it in?". `answers` are the values
  `POST .../answer` takes for it.
- `version.pdf_name` is null when no PDF is attached.
- `file.id` is null for refs other than `live`. `file.sha` is the SHA-256
  of the content for blobs and the git blob id for text at a commit.
  `file.size` is in bytes.
- `diff` text is unified diff with 3 lines of context, or git's
  `--word-diff=porcelain` output when `word=true`.

### Auth (meerpad's)

- `POST /api/auth/login {email, client?, next?}`. `client` is `web` (the
  default), `cli` or `desktop` (§2, Accounts).
- `POST /api/auth/verify-code {email, code}`
- `GET /api/auth/callback?token=` is the page with the "Sign in" button. It
  is 400 for an expired or cancelled link and never signs in.
- `POST /api/auth/callback` with the form field `token` signs in and
  answers 303 to where the link lands.
- `GET/PATCH /api/auth/me`. `PATCH` takes `name`, `timezone`, `naming_pattern`, `writing_days`,
  `reminders`, `reminder_days`, `reminder_hour` (§5, Reminders) and
  `mention_mails` (§13, Mentions).
- `PUT /api/auth/me/avatar` with the picture as the body, `DELETE /api/auth/me/avatar`.
  Both answer with the user (§2, Profile picture).
- `GET /api/avatars/{name}`
- `POST /api/auth/api-token`, `POST /api/auth/api-token/rotate`
- `POST /api/auth/logout`

### Folders

- `GET /api/folders` returns `[{id, name, parent_id, path, position}]`,
  depth first, siblings by position.
- `POST /api/folders {name, parent_id? | parent?}`. `parent` is a path.
- `PATCH /api/folders/{id} {name?, parent_id?, position?}`
- `DELETE /api/folders/{id}`. 409 while it holds anything.

### Projects

- A **summary** is
  `{id, name, title, paper, conference, year, track, outcome, labels, archived, planned, role, folder_id, folder_path, next_date, question_count, open_threads, writing_days, own_writing_days, writing, starred, reminders_muted, updated_at, url}`.
  `question_count` is how many questions are waiting. `reminders_muted` says
  *you* muted the reminder mails for it (§5, Reminders). `folder_id` and
  `folder_path` are where *you* put it (null and `""` at the top level). `url` is
  `<BASE_URL>/p/<name>`.
- `GET /api/projects` returns summaries. Filters are all optional.
  - `outcome` (comma separated, `none` for null). `GET /api/projects?outcome=accepted`
    is "all my accepted papers".
  - `label`, `folder` (id or path, including subfolders), `q` (name, title,
    conference, notes), `year`, `conference`.
  - `archived` is `false` (default), `true` or `all`.
  - `starred` is `true` for only the projects you starred, `false` for the
    others.
  - `sort` is `date` (next date first, then the most recently updated),
    `updated`, `created` (newest first), `name` or `year` (newest first, then
    by next date, no year last). Without it the order is the folder tree's
    when `folder` is given, else `date`.
- `POST /api/projects` with the fields of §4 plus `dates: [...]` (§5),
  `folder` (id or path), `labels`, `name` (overrides the pattern),
  `starter` (`empty`, the default, `basic` for a `main.tex` and a
  `refs.bib`, or the id of a project template, §4, Templates) and `dry_run`. Returns 201 and the full project. A folder
  path that does not exist yet is created. `dry_run` returns 200 and
  `{name, dry_run: true}`.
- `GET /api/projects/{ref}` returns the summary plus every field of §4,
  `owner` (person), `dates`, `questions` (the full list), `versions`,
  `members`, `forked_from` (`{id, name}` or null) and `file_count`.
- `PATCH /api/projects/{ref}` takes any field of §4 except the bookkeeping
  ones. Editors and the owner only.
- `DELETE /api/projects/{ref}?confirm=<name>` deletes the project with its
  history and files. Owner only. A wrong `confirm` is 422.
- `POST /api/projects/{ref}/fork` takes the fields of `POST /api/projects`.
- `PUT /api/projects/{ref}/placement {folder_id, position?}` moves it in
  *your* tree.
- `PUT /api/projects/{ref}/star {starred}` stars or unstars it for *you*.
  Any member may. Returns the summary, whose `starred` is yours.
- `PUT /api/projects/{ref}/reminders {muted}` mutes or unmutes *your*
  reminder mails for it (§5, Reminders). Any member may. Returns the summary.
- `GET /api/reminders/preview` returns what your next reminder mail would say,
  as `{reminders, reminder_days, reminder_hour, timezone, sending, last_at, next_at,
  projects: [{id, name, title, conference, year, planned, role, url, items}],
  muted: [{id, name}], subject, body, timeline_url, settings_url}`. An item is
  `{type, date_id, kind, label, due_at, tz, date_only, local, when, text}` with
  `days_left` and `threshold` for `type` `date`, `start`, `writing_days` and
  `days_left` for `writing`, and `answers` for `question`. `sending` is false
  while `REMINDERS_ENABLED` is off. `subject` and `body` are null when there is
  nothing to say.
- `GET /api/questions` lists the waiting questions of the projects where you
  are owner or editor, archived ones left out.

### Dates

- `POST /api/projects/{ref}/dates {kind, label?, due_at | date, tz?}`
- `PATCH /api/projects/{ref}/dates/{id}` with the same fields.
- `DELETE /api/projects/{ref}/dates/{id}`
- `POST /api/projects/{ref}/dates/{id}/answer {answer, due_at?, date?, tz?, version?: {at?, note?}}`
  returns the project.
- `DELETE /api/projects/{ref}/dates/{id}/answer` takes the answer back (§6)
  and returns the project.

### Members

- `GET /api/projects/{ref}/members` returns the paper's `member` list.
- `POST /api/projects/{ref}/members {email, role}`. Editors can add
  `reviewer` and `viewer`. Only the owner can add `editor`.
- `PATCH /api/projects/{ref}/members/{user_id} {role}` and `DELETE`. Owner
  only, but a member may `DELETE` themselves. The owner cannot be removed or
  changed.
- `GET /api/people` returns `[{user_id, email, name, papers}]`, everyone who
  shares a paper with you, those on the most papers with you first. "Add
  someone" suggests their emails.
- `GET /api/projects/{ref}/move` returns `{email, created_at}`, your own
  move that waits for the other account (§2, Moving access to another
  account), or null.
- `POST /api/projects/{ref}/move {email}` mails that address the link that
  moves your access there, and returns 201 with the same object. Any member.
  Your own address is 422.
- `DELETE /api/projects/{ref}/move` cancels it.
- `GET /api/projects/{ref}/share` returns `{token, url, role, created_by:
  {email, name} | null, created_at}` or null. Editor and owner.
- `POST /api/projects/{ref}/share {role?}` makes a new link and returns
  201. `role` defaults to `viewer`. The link the paper had before stops
  working.
- `PATCH /api/projects/{ref}/share {role}` changes the role. The link stays
  the same. 404 when the paper has none.
- `DELETE /api/projects/{ref}/share` stops sharing.
- `GET /api/join/{token}` returns `{project: {id, name, title}, role,
  shared_by: {email, name} | null, member_role}`. `member_role` is your role
  on the paper or null. A replaced or stopped link is 404.
- `POST /api/join/{token}` joins and returns `{project_id, role, joined}`.
  A member keeps their role and gets `joined: false`.

### Versions

- `GET /api/projects/{ref}/versions`
- `POST /api/projects/{ref}/versions {kind, label?, note?, date_id?, at?}`
- `GET /api/projects/{ref}/versions/{id or tag}` adds `files`.
- `PATCH /api/projects/{ref}/versions/{id or tag} {label?, note?}`
- `DELETE /api/projects/{ref}/versions/{id or tag}`. Owner only.
- `PUT /api/projects/{ref}/versions/{id or tag}/pdf` with the PDF as the body
  (`?name=` for its file name). `GET` returns it.

### Files

- `GET /api/projects/{ref}/files?ref=live` lists `[{path, kind, size, sha, id}]`.
  `ref` is `live` (the default), `HEAD`, a tag or a commit.
- `GET /api/projects/{ref}/files/{path}?ref=live` returns the content.
- `PUT /api/projects/{ref}/files/{path}` writes the body to the live
  document. Text is applied as a diff, so concurrent edits survive.
  Editors and the owner only. With `If-None-Match: *` it only creates: a
  file that is there already stays as it is and the answer is 412.
- `DELETE /api/projects/{ref}/files/{path}`
- `POST /api/projects/{ref}/files/move {from, to}`
- `GET /api/projects/{ref}/zip?ref=live` downloads the files as a zip,
  named `<name>-<ref>.zip`.
- `GET /api/projects/{ref}/diff?from=<ref>&to=<ref>&word=false` returns
  a `diff` with `status` one of `added`, `deleted`, `modified`, `renamed`.
  `word=true` gives a word diff, which is what LaTeX paragraphs need.
- `GET /api/projects/{ref}/search?q=<regex>&ref=live` searches the text
  files, see Search below.
- `GET /api/projects/{ref}/history?limit=50` returns
  `[{commit, parent, at, message, editors, files_changed}]`, newest first.
  `parent` is the first parent, null for the first commit.

### Search

The Files tab has a search box above the listing. It searches every text
file of the paper for a regular expression and lists the matching lines like
`grep -n`, grouped by file (`app/search.py`).

- `q` is a regular expression in Python's syntax, at most 1000 characters.
  `^` and `$` match at every line. `regex=false` takes it as plain text.
  Case is ignored unless `case=true`. A pattern that does not compile is
  422 with the reason.
- `ref` is where to search (`live`, `HEAD`, a tag or a commit). With
  `versions=true` it searches every version instead, newest first.
- `ext=tex,bib` searches only files with these extensions. Empty searches
  every text file. Blobs are never searched.
- A file that is the same in several refs is searched once and its entry
  names all of them.
- The answer is `{refs, files, lines, files_searched, truncated, timed_out}`.
  `files` is sorted by path, each `{path, refs, count, lines}` with `lines`
  as `[{line, text, ranges, cut_before, cut_after}]`. `ranges` are the
  matches as UTF-16 offsets into `text`, which is what JavaScript slices by.
  A line longer than 300 characters is cut around its first match, and
  `cut_before` and `cut_after` say where.
- At most 500 lines come back over all files. Further lines are counted in
  `lines` and in each file's `count`, and `truncated` is set.
- The matching uses the `regex` module, which lets go of the GIL and takes a
  timeout. After 5 seconds the search stops, sends what it found and sets
  `timed_out`, so a pattern that backtracks forever cannot stall the one
  worker.
- Viewers and up may search.

In the web app the search state is in the URL of the Files tab
(`/files?q=...&versions=1&ext=tex&case=1&regex=0`), so Back returns to the
last search. The scope menu offers live, HEAD, all versions and each
version, and the file type menu the extensions of the text files at hand. A
line number opens the file at that line.

### Blobs

- `PUT /api/projects/{ref}/blobs/{sha}` stores the body. The server checks
  the hash and `MAX_BLOB_BYTES`. Editors and the owner only.
- `GET /api/projects/{ref}/blobs/{sha}`

### Sync

- `GET /api/projects/{ref}/sync` (WebSocket, §10).

### Templates

- `GET /api/templates`, `GET /api/templates/{id}` and
  `POST /api/templates/refresh`, see §4, Templates.

### Assistant

- `GET /api/assistant` returns `{enabled}`, whether this server has the
  new-paper assistant (§21).
- `POST /api/assistant/new-paper {url, hint?}` reads a call for papers and
  returns `{fields, dates, starter, remarks, pages}` (§21, The answer). It
  creates nothing.

### Git

Outside `/api`, because git puts them after the clone address (§9, Cloning).
They take the API token as a Basic password or a Bearer token, never the
session cookie.

- `GET /p/{ref}.git/info/refs?service=git-upload-pack` lists the refs.
- `POST /p/{ref}.git/git-upload-pack` sends the objects as a pack.
- `GET /p/{ref}.git/info/refs?service=git-receive-pack` refuses a push.

## 12. CLI

`meertex` is a Python package in `cli/`, published to PyPI as `meertex`
on every push to `main` that changes it (README.md, Releasing the CLI). It
is installed with `pipx install meertex` (or `uv tool install meertex`), and
from a clone with `pipx install ./cli`. Every command takes `--json`.
Projects are addressed by name or id.

| Command | What it does |
| --- | --- |
| `meertex login [--server URL] [--email E]` | Mails a code, asks for it, stores an API token in `~/.meertex/token`. |
| `meertex new --planned --conference C --year Y [--date ...]` / `meertex start <project> --title T [--paper P] [--starter ID]` | A plan for a venue, and turning it into a paper (§4, Planned papers). |
| `meertex templates [ID]` | The project templates a new paper can start from, grouped by category (§4, Templates). With an id, that template's files and the start of its main file. |
| `meertex timeline [--writing-days N]` | The timeline as text (§3, The timeline). `--writing-days` sets your usual writing time first. |
| `meertex reminders` | What your next reminder mail would say (§5, Reminders): dates coming up, when to start writing, waiting questions. |
| `meertex projects [--outcome O] [--label L] [--folder F] [--q TEXT] [--year Y] [--conference C] [--starred] [--sort S] [--archived \| --all]` | The project list with countdowns. `--archived` shows only archived projects, `--all` both. `--starred` shows only the ones you starred. `--sort` is `date`, `updated`, `created`, `name` or `year`. |
| `meertex show <project>` | One project with its dates, questions and versions. |
| `meertex new --title T --conference C --year Y [--paper P] [--date kind=YYYY-MM-DD[THH:MM][@tz]]... [--set field=value]... [--folder F] [--from-json FILE] [--starter ID \| --zip FILE] [--checkout [DIR]] [--dry-run]` | Creates a project and, with `--checkout`, checks it out into `~/papers/<name>` (or DIR). `--from-json` takes the body of `POST /api/projects`. `--starter` is `empty`, `basic` or a template id (`meertex templates`). `--zip` imports a publisher's template zip (§4, Starting files). When the import fails, the project is deleted again. |
| `meertex fork <project> [same flags as new, without --starter, --zip and --planned]` | Resubmission to another venue (`POST /api/projects/{ref}/fork`), with `--checkout` like `new`. |
| `meertex link <dir> [--project P]` | Turns an existing folder into a checkout. Without `--project` it creates one from the folder's contents (asks for the fields it needs). With `--project` the project must be empty. |
| `meertex checkout <project> [DIR]` | Writes the project into DIR (default `~/papers/<name>`), which must be empty or missing, and registers it. |
| `meertex sync [DIR...] [--once] [--hold]` | The sync client (§10). `--hold` holds the given or current checkouts first. |
| `meertex hold [DIR...]` / `meertex release [DIR...]` | Keeps a checkout's changes local while other people's edits still arrive, and sends them all in one go (§10, Holding). By default the checkout that contains the current folder. |
| `meertex status` | Every checkout with its sync state, held ones with how many files have held changes and since when. |
| `meertex set <project> field=value...` | Edits fields. |
| `meertex date <project> add\|set\|rm ...` | Edits dates. |
| `meertex questions` / `meertex answer <project> <date id or kind> <answer> [--date D] [--at deadline\|now]` | The waiting questions, and answering one. |
| `meertex versions <project>` / `meertex version <project> <kind> [--label L] [--note N] [--pdf FILE] [--at A]` | Lists versions, makes one. |
| `meertex diff <project> <from> [<to>] [--word]` | Diff between refs. `to` defaults to `live`. |
| `meertex folders` / `meertex folder add\|mv\|rm ...` / `meertex mv <project> <folder>` | The folder tree. |
| `meertex service install\|uninstall` | The background service that runs `meertex sync` and starts with the user's session. On Linux a systemd user unit (`~/.config/systemd/user/meertex.service`). On macOS a launchd agent (`~/Library/LaunchAgents/com.meertex.sync.plist`), which writes its log to `~/Library/Logs/meertex/sync.log`. Both restart it 10 s after a crash, never after a clean stop. |
| `meertex service restart` | Restarts the service, or starts it when it is installed and does not run. On Linux `systemctl --user daemon-reload` first (so a changed unit file counts) and then `systemctl --user restart`. On macOS `launchctl kickstart -k` for a loaded agent and `launchctl bootstrap` for one that is not loaded. A service that is not installed is an error (exit 2). The JSON has `unit`, `installed` and `was_running`. |
| `meertex service status [-n LINES] [-f]` | Whether the service is installed, enabled at login and running (since when, pid, restarts, last exit), and its last log lines (default 20). On Linux from `systemctl --user show` and `journalctl --user`. On macOS from `launchctl print gui/<uid>/com.meertex.sync` and the agent's log file (`log_file` in the JSON, null on Linux). The sync client writes a full ISO 8601 time with the offset in front of each line when its output is a regular file, which is where those lines' times come from. `-f` keeps printing new lines. Exits 1 when it does not run. |
| `meertex refs <project> [check\|add\|mark\|unmark\|set ...]` | The reference check (§16, CLI). |
| `meertex update [--check]` | Updates meertex from PyPI the way it was installed and restarts the sync service when it runs (see Updating). `--check` only says whether a newer version is out. Exits 1 when an update fails. |

### Updating

The newest version is `info.version` of `https://pypi.org/pypi/meertex/json`.
Versions compare as numbers (`0.1.0.10` is above `0.1.0.9`), and one that is
not plain numbers never counts as newer.

`meertex update` finds out how meertex was installed and runs the matching
command. In a pipx venv (it has a `pipx_metadata.json`) that is `pipx upgrade
meertex`. In a uv tool environment (`uv-receipt.toml`) it is `uv tool upgrade
meertex`. In another venv it is `python -m pip install --upgrade meertex`, and
in the user's site-packages the same with `--user`. A system-wide install, or
one from a folder or a URL (the dist-info has a `direct_url.json`, as after
`pipx install ./cli` or `pip install -e`), is not touched. meertex then says
how to update it instead. After the command it asks a new Python for the
version on disk, because the running one still has the old code loaded. When
the version changed and the sync service runs, it restarts the service
(`systemctl --user restart meertex.service`, on macOS `launchctl kickstart -k`),
so the background sync runs the new code too. A `meertex sync` in a terminal
keeps the old version until it is started again.

After any other command, at most once a day, the CLI looks at PyPI itself
(3 s timeout) and asks `meertex X is out, you have Y. Update now? [Y/n]`.
Enter or `y` runs the update as above, anything else asks again the next day.
When meertex cannot update itself it prints the hint instead of the question.
The look only happens when stdin, stdout and stderr are all a terminal and the
command ran without `--json`, so scripts and agents never see it. It is also
skipped after `meertex sync` without `--once`, after Ctrl-C, for installs
from a folder, with `MEERTEX_NO_UPDATE_CHECK` set, and with `update_check =
false` in `~/.meertex/config.toml`. The time of the last look and the newest
version are in `~/.meertex/update.json`. A failed look counts as a look, so
an offline machine pays the timeout once a day at most.

## 13. Reviews

GitHub's pull request review, for a paper, without the submit step. A
reviewer starts a review on a fixed state and comments on spans of text (or
clicks in the PDF). Everybody on the paper sees each comment as soon as it is
written. The authors reply, change the text, and resolve each thread.
Resolving records how the span changed, so the reviewer sees the request, the
answer and the change side by side, and accepts or reopens.

Reviews had a submit step with a verdict until November 2026, like GitHub's.
Reviewers who do not know GitHub commented and never found "Finish your
review", so the authors never saw their comments. The step is gone. Reviews
submitted before keep their verdict and summary, and migration 0006 turned the
pending ones into open ones.

### Objects

```text
review   {id, reviewer: person, state, verdict, summary, mentions: [person], commit,
          version: {id, tag, label} | null, created_at, submitted_at,
          counts: {open, resolved, accepted}}
thread   {id, review_id, state, created_by: person, created_at, updated_at,
          file_id, path, start, end, start16, end16, line_start, line_end,
          text, quote, changed, outdated,
          base: {commit, path, start, end, line_start, line_end},
          resolution: {by: person, at, commit, note, diff} | null,
          accepted: {by: person, at} | null,
          comments: [comment]}
comment  {id, author: person, kind, body, suggestion, mentions: [person], created_at, edited_at}
request  {id, reviewer: person, requested_by: person, state, note, commit,
          version: {id, tag, label} | null, review_id, created_at, done_at}
```

- `review.state` is `open` for every review started now. `submitted` is a
  review from before the submit step went away. Only those have a `verdict`
  (`approve`, `comment` or `changes_requested`), a `summary`, its `mentions`
  and `submitted_at`. An open review has `verdict` and `submitted_at` null
  and an empty `summary`.
- `request.state` is `open`, or `done` once the person asked wrote their
  first comment in a review. `review_id` is then that review (see
  Requests). `request.commit` is null when the review is to start on the
  live text as it reads then.
- `thread.state` is `open`, `resolved` or `accepted`.
- `comment.kind` is `comment`, or one of the events `resolved`, `accepted`,
  `reopened`, `applied` that the timeline shows between comments. An event's
  `body` is the note given with it, possibly empty.
- `comment.suggestion` is replacement text for the thread's span, or null.
  An empty string is a suggestion too, to delete the span. A suggestion must
  differ from the text it replaces (422 otherwise), because it would look
  like a change and write nothing. A new thread is checked against its
  quote, a reply and an edit that changes the suggestion against the
  thread's text now. An edit that keeps the suggestion is not checked.
- `mentions` are the members the comment's body (or the event's note) or the
  review's summary @-mentions, in the order they first come (see Mentions).
- `resolution` is null while the thread is open, and `accepted` is null
  unless it is accepted. Reopening clears both. A thread with a suggestion
  can be accepted without having been resolved, then `resolution` stays null.

### Anchoring

pycrdt's sticky indexes cannot be used (§8, ydoc.py). A thread is anchored
to a snapshot instead, and mapped to the live text by diffing.

- Every thread has a **base**: a commit, the file's path there, and the span
  `[start, end)` in that file's text, in Unicode code points (Python string
  indexes). `quote` is the text of that span, `line_start` and `line_end`
  (1-based, inclusive) its lines. A thread made on `live` (from the editor)
  takes a snapshot first, so its base is that commit.
- `file_id` is the live document's entry for the base path when the thread
  was made. It survives renames. A thread made on an older commit, on a file
  renamed since, finds the entry through git's rename detection from that
  commit to a snapshot of now. When `file_id` is null, or no longer in the
  live document, the live file at the base path is used.
- Whole lines (`line_start`, `line_end`) span from the start of the first line
  to the end of the last, without its newline (and without a `\r` before it).
  A final newline does not start another line, and an empty file has one
  empty line.
- The **current span** is found per request: the base text and the live text
  of `file_id` are diffed (diff-match-patch), and `start` and `end` are
  mapped with `diff_xIndex`. `path`, `start`, `end`, `line_start`,
  `line_end` and `text` describe the current span. `start16` and `end16` are
  the same span in UTF-16 units, which the editor uses. Base texts are cached
  per commit and path, and diffs per base and file, for one request
  (`app/anchors.py`).
- `diff_xIndex` moves a position inside deleted text to where the deletion
  was, in front of what replaced it. So a rewritten span maps onto the new
  words. Text that the diff inserts exactly at the span's end joins it, text
  inserted exactly at its start does not.
- `outdated` is true when the file is gone, or the span mapped to nothing
  while the quote was not empty. Then `path`, `start`, `end`, the lines and
  `start16`/`end16` are the base's (UTF-16 counted in the base text), and
  `text` is empty. `changed` is true when `text` differs from `quote`.
- A thread's base need not be its review's commit. One made on `live` while
  the review is on an older commit gets a newer base, so the review page
  places threads by `base` only when `base.commit` is the review's commit.

### Lifecycle and roles

| Action | Who |
| --- | --- |
| Start a review, comment, reply, reopen | reviewer, editor, owner |
| Resolve, apply a suggestion | editor, owner |
| Accept | the thread's creator, or the owner |
| Edit or delete a comment | its author |
| Request a review, withdraw a request | editor, owner |
| Start a requested review | the person asked |

- Every member sees every review and every thread, from the moment it is
  made.
- A user has at most one open review per project and commit. Starting
  another one on the same commit returns it. A review on another commit (a
  new version, or the live text after edits) is a review of its own.
- A thread made with the `review_id` of one of your open reviews belongs to
  it. Without `review_id` it is a single comment. The review of somebody
  else, or a submitted one, is 422.
- Only the reviewer discards a review (403 for anybody else), and only an
  open one without threads, one started by mistake (422 otherwise), because
  everybody has seen its comments. A request it answered stays answered.
- Reviews have no submit step. `POST .../reviews/{id}/submit` is 410 and
  says so, for older clients.
- Resolve and apply need an open thread. Accept needs a resolved one, or an
  open one with a suggestion in one of its comments, because a plain comment
  has nothing to accept before the authors resolve it. Reopen needs a
  resolved or an accepted one. Anything else is 422.
- **Resolve** takes a snapshot, and stores the word diff (git's
  `--word-diff=porcelain` format) between `quote` and the current `text`, the
  commit and an optional note. **Apply** writes a suggestion over the current
  span in the live document (a CRDT edit through the room) and resolves with
  the note "Applied the suggestion". Its diff is between `quote` and the
  suggestion. A thread whose text is gone (outdated) cannot take a suggestion
  (422). Nor can one whose text says the suggestion already (422). The page
  shows "The text says this already." without an Apply button, and the
  authors resolve it instead. **Reopen** sets the state back to open. Each
  adds an event to the thread's comments (`resolved`, `applied`, `accepted`, `reopened`).
- The stored diff is only git's hunk, without the header. Its `@@` line
  counts from the base's and the current `line_start`, so it shows the
  file's line numbers.
- Events cannot be edited or deleted (422). A thread goes with its last
  comment of kind `comment`.
- **Notifications.** A new single comment mails the owner and the editors. A
  new thread in a review mails them when it starts a sitting: it is the
  review's first thread ("Rita started a review of ..."), or the review had
  no new thread for an hour (`REVIEW_MAIL_PAUSE`, "Rita is back at their
  review ..."). The mail shows that comment, says that more may follow
  without a mail each and links to `<BASE_URL>/p/<name>/reviews/<review id>`.
  The other threads of a sitting mail nobody but the people they mention, so
  a review of thirty comments is one mail and not thirty. A reply, a resolve,
  an apply, an accept or a reopen mails everybody who wrote in the thread
  (comments and events). Mails only go to current members and never to the
  person who acted. Thread mails link to
  `<BASE_URL>/p/<name>/reviews/<review id>#thread-<thread id>`, or to
  `<BASE_URL>/p/<name>/reviews#thread-<thread id>` for a single comment.
  A mention changes who hears of it (see Mentions). A review request mails
  the person asked (see Requests).

### Requests

The authors ask a coauthor for a review, like GitHub's requested reviewers.
The person gets a mail with a link that starts the review on the state asked
for.

- **Asking.** An editor or the owner names a member (by user id or email), a
  state and an optional note. Without a `ref` (the default) the request has
  no commit. The snapshot is taken when the person starts the review, so what
  the authors fix after asking is in it. A `ref` (`HEAD`, a version's tag, a
  commit or `live`) is resolved to a commit at once, as for a review, and
  fixes the state at the time of asking. Yourself is 422, a viewer is 422,
  somebody who is not a member is 404.
- **One open request per person and project.** Asking again replaces the
  open one (its state, note, asker and time) and mails again. The person's
  membership row serialises two requests at the same moment.
- **The mail** says who asks, for which version ("the version "Submission"
  of ..."), for the text as it reads now, or for the text as it reads when
  they open the link (no `ref`), the note, and links to
  `<BASE_URL>/p/<name>/reviews/requests/<request id>`. It goes out whatever
  `mention_mails` says, because it is addressed to that person.
- **The link.** The web app starts the review from the request
  (`/review-requests/{id}/start`) and opens its Files view with a flash that
  says everybody sees each comment at once. A request without a commit takes
  a snapshot of the live text then, and the review gets the newest version at
  that commit, as a review started on `live` does. The request stays without
  a commit, so a review started again after a discard is on the text of that
  moment. Your open review of that commit comes back instead (200), because
  there is one per person and commit. A request that was answered opens the
  review that answered it, its Files view for the person asked and its
  Conversation for anybody else. A withdrawn one opens the Reviews tab.
  Anybody else who follows the link lands on the Reviews tab. Starting does
  not answer the request.
- **Answered.** The person's first thread in one of their reviews answers
  their open request in the project: `state` becomes `done`, with
  `review_id` and `done_at`. A done request cannot be started or withdrawn
  (422).
- **Withdrawing** deletes an open request without a mail. A review started
  from it stays.
- The list leaves out requests to people who left the paper or are viewers
  now, because they cannot answer them.

### Mentions

A comment, a reply and the note of a resolve, an accept or a reopen can mention
the paper's members, as on GitHub. The person mentioned gets a mail, unless they
turned that off. The code is in `app/mentions.py`.

- **What counts.** `@` and a member's name or email, compared ignoring case.
  The `@` must not follow a letter, a digit or `_`, so an email address in
  the text mentions nobody. What follows the name must not be a letter, a
  digit or `_` either. Where several names fit at one `@`, the longest wins
  (`@Anna Lena` over `@Anna`). A name that two members share mentions both.
  Code (`` `...` `` and fenced blocks) mentions nobody. People who are not
  members are plain text.
- **Stored.** The mentioned members' ids are found when the text is written
  and stored with the comment (`comments.mentions`) or the review
  (`reviews.mentions`, filled when reviews were still submitted). The API returns them as people in
  `mentions`. A member who leaves stays in it.
- **Mails.** Whoever a new comment, reply or note mentions gets a mail that
  says so ("Rita mentioned you on Green LLMs"), in place of the usual thread
  mail, so nobody gets two. The usual rules for everybody else stay as they
  are. An edit mails only the people it adds a mention of. A comment in a
  review mails the people it mentions at once, also when it does not start a
  sitting. Nobody is mailed about mentioning themselves.
- **Turning it off.** `mention_mails` on the user (default on), set with
  `PATCH /api/auth/me` and under Settings, Mentions. Off, a mention still
  shows and is stored, but mails nothing. The person then gets the mails
  they would get without it. Every mention mail says why it came and links
  to `<BASE_URL>/settings#mentions`.
- **In the web app.** Typing `@` in a comment box or a note lists the members but yourself (`GET /api/projects/{ref}/members`),
  narrowed by what follows the `@`: the start of the name, of the email or
  of a later word of the name. Up and Down move, Enter or Tab takes one,
  Escape closes the list and nothing else. A person is completed to
  `@Name`, or to `@email` where another member has the same name. Rendered
  comments set the mentions in bold (`app/static/js/markdown.js`, by the
  same rule). The CLI and agents type `@Name` or `@email` in the text.

### Routes

- `GET /api/projects/{ref}/reviews` lists every review, newest first (by
  `submitted_at`, else `created_at`).
- `POST /api/projects/{ref}/reviews {ref?}` starts a review. `ref` is `HEAD`
  (the default), a version's tag, a commit or `live` (snapshot now). 201, or
  200 with your open review of that commit. Its `version` is the one whose
  tag was given, else the newest version at that commit.
- `GET /api/projects/{ref}/reviews/{id}` returns the review and its threads.
- `POST /api/projects/{ref}/reviews/{id}/submit` is 410. Reviews have no
  submit step any more.
- `DELETE /api/projects/{ref}/reviews/{id}` discards your open review while
  it has no threads.
- `GET /api/projects/{ref}/reviews/{id}/changes?word=true` is the diff from
  the review's commit to `live` (§11 diff). The PDF of the same change is
  `POST /api/projects/{ref}/pdfdiff {from: <review commit>, to: "live"}` (§14).
- `GET /api/projects/{ref}/threads?state=open&review=&path=` lists threads in
  file order. `state` is `open` (default), `resolved`, `accepted` or `all`.
  `path` is the file's current path.
- `GET /api/threads?state=open` does the same across all your projects. Each
  thread then also has `project: {id, name, title}`.
- `POST /api/projects/{ref}/threads {path, ref?, start?, end?, line_start?, line_end?, body, suggestion?, review_id?}`
  makes a thread and returns it (201). `ref` is what the offsets refer to
  (default `live`). Give `start` and `end`, or `line_start` and `line_end`
  for whole lines (`line_end` defaults to `line_start`). A comment needs a
  `body` or a `suggestion`. A file that is not at `ref` is 404. A file that
  is not text, or a span outside it, is 422.
- `GET /api/projects/{ref}/threads/{id}`. Ids of threads, reviews and
  comments may be given as a prefix of at least 8 characters everywhere. A
  shorter one is 422, one that fits several is 409 with the `candidates`.
- `POST /api/projects/{ref}/threads/{id}/comments {body, suggestion?}`
  returns the thread (201).
- `PATCH /api/projects/{ref}/comments/{id} {body?, suggestion?}` returns the
  thread. `suggestion: null` removes it. `DELETE` returns `{ok, thread}`, and
  `thread` is null when the thread went with its only comment.
- `POST /api/projects/{ref}/threads/{id}/resolve {note?}`, `/accept {note?}`,
  `/reopen {note?}`, `/apply {comment_id?}` (the newest suggestion when
  omitted). Each returns the thread.
- `GET /api/projects/{ref}/review-requests` lists the open requests, newest
  first. Every member sees them.
- `POST /api/projects/{ref}/review-requests {reviewer, ref?, note?}` asks for a
  review and returns the request. Without `ref` the snapshot is taken when
  the review starts. 201, or 200 when it replaced an open one.
- `GET /api/projects/{ref}/review-requests/{id}` returns one request, open or
  done. Request ids may be prefixes too.
- `POST /api/projects/{ref}/review-requests/{id}/start` starts the review on
  the request's state and returns it. 201, or 200 with your open review of
  that commit. 403 for anybody but the person asked.
- `DELETE /api/projects/{ref}/review-requests/{id}` withdraws an open request.

### CLI

| Command | |
| --- | --- |
| `meertex reviews <project>` | The reviews. |
| `meertex threads [<project>] [--state S] [--review ID] [--path P]` | Open threads (all projects without a project), each with its file and current lines, the quote, the current text, the conversation and any suggestion. |
| `meertex thread <project> <id>` | One thread. |
| `meertex reply <project> <id> TEXT [--suggestion TEXT]` | |
| `meertex resolve <project> <id> [--note TEXT]`, `accept`, `reopen [--note]` | |
| `meertex apply <project> <id> [--comment ID]` | Apply a suggestion. |
| `meertex comment <project> <path>:<line>[-<line>] TEXT [--suggestion TEXT] [--review]` | A comment on lines of the live text. `--review` adds it to your newest open review, starting one on `HEAD` if you have none. |
| `meertex review <project> start [--ref R]`, `discard` | `discard` throws away your newest open review while it has no comments. |

`TEXT`, `--suggestion` and `--note` take `-` to read the text
from stdin, for one of them per call. `meertex comment` reads the live file
first, so lines that are not there fail before anything is written. The
commands are in `cli/meertex/cmd_reviews.py`.

### In the web app

- The **Reviews** tab lists reviews and open conversations, and starts a
  review (on the current state, `HEAD` or a version). Editors and the owner
  "Request a review" there. They pick a member who can review, the state and
  a note. The state offers "The text when they start" first and picks it,
  then the same choices as starting a review. The open requests are listed
  above the reviews, with "Withdraw" for the authors and "Start your review"
  for the person asked. `/p/<name>/reviews/requests/<id>`, the mail's link,
  starts the review and opens its Files view with the note in a flash. With
  an open review of your own, "Continue your review" opens the newest one's
  Files view, and "Start a review" starts one on another state.
- A **review page** has three views. *Conversation*: every thread with its
  snippet, comments, suggestions, resolution diff and the buttons for the
  next step. *Files*: the source at the review's commit with line numbers and
  the editor's LaTeX colours, its threads under their lines, and the PDF of
  that commit next to it. Like the editor, the two fill the window below the
  review's header, each scrolling on its own, with a divider between them.
  Selecting text and pressing the "Comment" button that appears, or
  double-clicking the PDF (SyncTeX finds the line), opens a comment box with an
  optional suggestion. Its one "Comment" button adds to
  this review when it is yours, to your open review of the same commit when
  you have one, and makes a single comment otherwise. Cancel sits on the
  left, "Suggest a change" and "Comment" together on the right. The
  suggestion box starts with the selected text. Left like that, the box
  stops the comment and asks for the new text in the suggestion box, because
  the slip is to type it into the comment box instead. Text selected
  in the PDF is marked
  in the source, next to a "Comment" button for it: SyncTeX names the lines of
  the selection's start and end, and the passage is looked for there as a
  reader sees it, by its start and its end where math or a citation reads
  differently. When the two ends name different files, which SyncTeX does at
  the edge of a column, the passage is looked for in both and the longest
  find wins. Selecting, clicking and double-clicking in the PDF scroll only
  the source. The PDF and the page stay where they are, so the page itself
  never scrolls. It has the slim view (see The
  browser editor), whose bar holds the paper, the review and its three
  views. *Changes since this review*: the word diff
  to `live` and the latexdiff PDF. Your own open review says on its
  Conversation that everybody sees each comment at once and that there is
  nothing to submit, and its header has "Discard" while it has no comments.
  Every comment box says that everybody sees the comment as soon as it is
  added, and completes @-mentions (see Mentions). A submitted review shows
  its verdict and summary.
- The **editor** shows open threads as highlighted spans in the text (from
  `start16`/`end16`, moved along with every edit and read again from the
  server a few seconds after edits settle) and in a Comments panel, where
  authors reply, resolve and apply suggestions. Selecting text shows a
  floating "Comment" button (also Ctrl+Alt+M), so selecting to copy does not
  open anything. Its box has one "Comment" button. It adds to your newest open
  review, or makes a single comment when you have none. In the
  review's *Files* view, clicking a line number (shift for a range) opens the
  comment box at once. That view also shows single comments and other
  reviews' threads made on the same commit.
- The project summary's `open_threads` counts the project's open threads,
  for the Reviews tab's counter and the overview.

## 14. Compiling

A container of its own compiles LaTeX. The server never runs TeX.

### The compile service (`compile/`)

- A TeX Live image (`texlive/texlive:TL2025-historic`, pinned by digest)
  with a small HTTP service on port 8000 (`compile/service.py`, standard
  library only), run as an unprivileged user. Only the `web` container
  reaches it, and every request but `GET /healthz` carries
  `Authorization: Bearer <COMPILE_TOKEN>`.
- Every program of a job runs in a **sandbox** (`compile/sandbox.py`,
  Landlock, the kernel's own rules for a process and everything it starts).
  A job reads TeX Live and the system's programs. It writes to the paper's
  files, a `HOME` and a `TMPDIR` of its own. Nothing else is open to it,
  neither `/proc` with the environment of the service and the container,
  nor another paper's folder, and it opens no TCP connection (Landlock 4,
  Linux 6.7). A paper's privacy rests on this and not on the rules of the
  programs below, because the Lua of LuaTeX opens any path with `io.input`
  and `io.output`. `COMPILE_SANDBOX` is `auto` (use it where the kernel has
  Landlock, Linux 5.13, and warn where not), `on` (refuse to start without)
  or `off`. The service's first line says which.
- A job's environment holds `PATH`, the locale and TeX's settings, and
  nothing else the service or its container was started with. LuaTeX gives
  a document `os.getenv`, and on Coolify every container holds every secret
  of the resource. `HOME` holds caches with code the next run loads
  (LuaTeX's fonts, what biber unpacks of itself), so a workspace has its
  own and keeps it, and a job without a workspace gets one that goes with
  it.
- Each job runs in a fresh folder with `latexmk -norc` (a `latexmkrc` is
  Perl), the project's compiler (`pdflatex`, `xelatex` or `lualatex`),
  `-interaction=nonstopmode`, `-file-line-error`, `-synctex=1`, without shell
  escape and with `openin_any=p` and `openout_any=p`, so TeX cannot
  read or write outside its folder. TeX runs in the main file's folder.
  lualatex also gets `TEXMFOUTPUT` set to TeX Live's root, because LuaTeX 1.22
  holds Lua's `io.open` to the paranoid rules and luaotfload reads TeX Live's
  own files by absolute path. A job that runs longer than
  `COMPILE_TIMEOUT_SECONDS` (90) is killed with its process group. The newest
  `COMPILE_KEEP_JOBS` (30) folders are kept for SyncTeX, and that many of
  every workspace (below).
- `POST /jobs?main_file=&compiler=` takes a tar.gz of the files as the body
  and returns `{job_id, status, duration_ms, log}`. `status` is `success` (a
  PDF without errors), `errors` (a PDF, but TeX or latexmk reported errors),
  `failure` (no PDF) or `timeout`. An upload with absolute paths, `..`, links
  or device files, or above the unpacked size caps, is refused with 400, and a
  body over the upload limit with 413.
- A compile from an open editor runs in the paper's **workspace** instead of
  a fresh folder, named by the project's id. `POST /workspaces/{id}/prepare
  {files: {path: sha256}, clean?}` removes everything that is not one of those
  files and answers `{need: [path], token}`, the files it lacks or that are no
  longer what it wrote (noticed by size and time). `POST /jobs` with
  `&workspace=&token=` then takes a tar.gz of only those. A token that is gone
  answers 409 and the server prepares again.
  - The build files of the last run that reached its end (`success` or
    `errors`) are kept outside the tree and put back before each run, so
    latexmk usually needs one TeX pass. A run that was stopped halfway never
    reaches the next one. They are tied to the main file and the compiler,
    and `clean` forgets them, and the workspace's `HOME` with them.
  - A run that used them and made no PDF, or reported an error inside a build
    file, runs once more without them. An error in the text does not.
  - A job keeps only its PDF and SyncTeX file. SyncTeX of an older job still
    answers, because its paths name the workspace, which stays in place.
  - `POST /workspaces/{id}/cancel` kills the job that runs there and answers
    `{cancelled}`. The job answers `status: cancelled` without a `job_id`.
  - The `COMPILE_KEEP_WORKSPACES` (20) workspaces used last stay. A paper
    whose workspace went is sent whole the next time. Deleting a project
    removes its workspace and its jobs (`POST /workspaces/{id}/forget`).
- `GET /jobs/{id}/output.pdf`, `GET /jobs/{id}/output.log`. 404 for a job the
  service no longer has.
- `POST /jobs/{id}/synctex/edit {page, x, y}` returns `{file, line, column}`,
  or 422 when SyncTeX knows nothing there.
  `POST /jobs/{id}/synctex/view {file, line, column}` returns
  `[{page, x, y, width, height}]`. Coordinates are PDF points from the
  page's top left.
- `POST /latexdiff?main_file=&compiler=` takes one tar.gz with the two trees
  as `old/` and `new/`, runs `latexdiff --flatten` on the two main files and
  compiles the result like `/jobs`. latexdiff is Perl and the paranoid rules
  do not bind it, so a tree that `\input`s an absolute path or a path with
  `..` is refused first (`failure`).
- biber is Perl as well. latexmk runs it through a guard that reads the
  `.bcf` and refuses a bibliography that is absolute, has `..` or is a URL,
  and biber runs with `--noconf`. The main file's name is limited to letters,
  digits, spaces and `_ . , + = @ -`, because latexmk hands it to a shell.

### Markdown

LaTeX stays the main case. A main file that ends in `.md` or `.markdown`
(the project's, or another document's, below) is turned into LaTeX first,
and TeX compiles that like any job. The server, the CLI and versions do not
tell the two apart.

- pandoc (pinned in `compile/Dockerfile`, with `--sandbox` and a data folder
  that does not exist) reads the file as `commonmark_x` plus
  `implicit_figures`, `autolink_bare_uris` and `tex_math_gfm`: CommonMark as
  GitHub writes it, with pandoc's tables, footnotes, `$` math, fenced divs,
  attributes and raw LaTeX in `` `...`{=latex} ``. It writes
  `<main file>.tex` next to the Markdown with its standalone template, whose
  variables the front matter sets (`title`, `author`, `documentclass`,
  `header-includes`, ...). A file of the paper with that name is overwritten
  in the job's copy. No `[@key]` citations and no bare `\commands`, which
  CommonMark keeps as text. Those may come later.
- pandoc reads with `sourcepos`. Our Lua filter (`compile/markdown.lua`, a
  document cannot name another) leaves the Markdown's lines in the LaTeX as
  comments (`%meertex:N`) before every block and at the end of every line of
  a paragraph (`--wrap=preserve` keeps the Markdown's line breaks). It drops
  `sourcepos`'s wrappers, so the LaTeX is the same as without, sets
  `geometry: margin=2.5cm` and `colorlinks` unless the front matter does,
  and writes a task list's boxes as math symbols.
- The service keeps the line map in the job. SyncTeX's `edit` answers with
  the Markdown file and its line, `view` takes them. TeX's errors in the
  LaTeX (`./notes.md.tex:42:`) are rewritten to the Markdown's line, so the
  problems and the marks in the editor land there. Warnings keep naming the
  LaTeX, which is not a file of the paper, so they have no place.
- In a workspace pandoc runs before every compile and its LaTeX is never a
  build file. `/latexdiff` runs pandoc on both sides without `sourcepos` and
  diffs the LaTeX.

### On the server

- `COMPILE_URL` (empty turns compiling off), `COMPILE_TOKEN`,
  `COMPILE_TIMEOUT_SECONDS`. The routes answer 503 with the reason when
  compiling is off, or the service cannot be reached, refuses the token or is
  busy.
- A compile takes the files at a ref (`live` from the room and the blob store,
  anything else from git) and hashes them with `main_file` and `compiler`. A
  finished compile (`success`, `errors` or `failure`) with the same hash is
  reused. For another ref its result is copied into a row of its own, so
  `ref` and `commit` stay right. One compile per project runs at a time, and
  a request for a hash that is being compiled waits for it. The request that
  compiles waits for TeX and gets the finished compile.
- An editor's compile (`editor: true`) of `live` uses the paper's workspace.
  Its hash differs from a clean compile's, so a version, a pdfdiff or the CLI
  never gets a PDF that was built on an earlier build's files. Only these
  compiles use a workspace or can be stopped.
- Only the newest `COMPILE_KEEP_LIVE_PDFS` (20) live compiles of a paper keep
  their PDF and log. Older rows stay, because the instance's activity counts
  them, without `pdf_sha` and `log`, and are not reused any more. The PDF
  leaves the blob store only when no other compile, version or file of the
  paper has the same bytes.
- Rows `compiles (id, project_id, kind, ref, commit, content_hash, compiler, main_file, status, duration_ms, log, problems, pdf_sha, job_id, created_at, created_by)`.
  `kind` is `pdf` or `pdfdiff`. `ref` is the ref as asked for (`from..to` for
  a pdfdiff). `commit` is null for `live`. The PDF is a project blob. `log`
  keeps the last 512 KB. `status` is also `running`, or `unavailable` for a
  version's compile that found no service (or was cut off by a restart).
- `problems` come from the log: `[{level, path, line, message}]`, `level`
  being `error`, `warning` or `badbox`, paths relative to the project. `path`
  and `line` are null for TeX Live's own files and for messages without a
  place.
- New project field `compiler`: `pdflatex` (default), `xelatex`, `lualatex`.

```text
compile {id, kind, status, ref, commit, compiler, main_file, duration_ms,
         created_at, problems, pdf_url, log_url}
```

`pdf_url` (null without a PDF) and `log_url` are paths on this server.

- `POST /api/projects/{ref}/compile {ref?, editor?, clean?, main_file?}`
  (default `live`). Viewers too, because reviewers read the PDF. `editor` is
  the open editor's compile described above. `clean` makes it start from
  nothing and reuse no finished compile. An editor's compile that a newer
  edit stopped answers 409. `main_file` compiles another file of the paper
  instead of the project's main file, a response letter or a standalone
  figure, and is 404 when the paper has no such file at that ref. Its
  compile has that `main_file`, its PDF's file name has the file's name in
  it, and it never counts as the paper's PDF. An editor's compile of it
  shares the paper's workspace, whose build files are tied to one main file,
  so a switch compiles from nothing once.
- `POST /api/projects/{ref}/compile/cancel` stops the editor's compile that
  runs for the paper and answers `{cancelled}`, false when none was running.
- `GET /api/projects/{ref}/compiles/latest?ref=live&main_file=`, the newest
  compile of kind `pdf`, or `null` (200) when there is none yet, because the
  editor asks every time it opens a paper. A tag or a commit finds every
  compile of that commit. A ref that names nothing is 404. `main_file` finds
  only the compiles of that file. `live` without it finds those of the
  project's main file, so another document is never taken for the paper.
- `GET /api/projects/{ref}/compiles/{id}`, `/pdf` (inline), `/log` (text).
- `POST /api/projects/{ref}/compiles/{id}/synctex/edit {page, x, y}` returns
  `{path, line, column}`, 404 when SyncTeX knows nothing there.
  `/synctex/view {path, line, column}` returns
  `{boxes: [{page, x, y, width, height}]}`. When the compile service no
  longer has the job, the same files are compiled again for a new job, which
  every compile of those files gets. Requests that come together share that
  compile, and the PDF stays the one the compile has. This answers 410 only
  when the files cannot be had again, for a `live` compile the text has moved
  on from or a `pdfdiff`.
- `POST /api/projects/{ref}/pdfdiff {from, to}` returns a compile of kind
  `pdfdiff`, cached like any other.
- Making a version compiles its commit in the background. The version gets
  a `running` compile in its own transaction, and a thread starts it once the
  version is committed. The version then has
  `compiled: {id, status, pdf_url, log_url} | null` (null while compiling is
  off).

### CLI

`meertex compile <project> [--ref R] [--out FILE]` compiles on the server,
prints the status and the problems as `path:line`, and saves the PDF. A
checkout's PDF goes to `<main file stem>.pdf` at its root, which sync ignores.
It exits 0 on `success` and 1 otherwise.

### In the editor

- A PDF pane next to the text (PDF.js, built like the editor bundle),
  with zoom, page count and download. It keeps its scroll position when the
  PDF is replaced.
- Compiling on Ctrl/Cmd-Enter, on the Recompile button, and on its own 400 ms
  after the last edit (a toggle, on by default, remembered per browser).
- A newer edit stops the compile that runs on older text, and the next one
  starts when it has answered. Not when the last result is more than four
  seconds old, because steady typing would otherwise stop every compile and
  the PDF would never change.
- The compile menu has "Recompile from scratch", for a build that got stuck.
- The problems of the last compile as a list. Clicking one opens the file at
  its line.
- A compile that made no PDF shows which file LaTeX compiled, says when it
  is not in the paper, and points to Make main document.
- **Another document.** A `.tex` file other than the main file is a document
  of its own when a line that is not commented out has `\documentclass` and
  a later one `\begin{document}`, and its name is one the compile service
  takes. Every Markdown file is one too (Markdown, above). With such a file open, a bar under the PDF's toolbar says so and has
  Show its PDF. The pane then compiles that file (`main_file`, above) on every
  pause in typing, in any file, and the bar says "PDF of letter.tex, not of
  the paper" with Back to the paper. With a third document open, the bar
  offers that one as well. The choice holds for the open page only and
  changes nothing for the coauthors. It follows a rename of the file, and
  goes back to the paper when the file is deleted or made the main document.
  The PDF of the file before stays under a spinner until the new one is
  there, so it is never taken for the new one. Another document has no page
  limit, and its download is named after the file.
- A click in the PDF jumps to the source line (SyncTeX). A button jumps
  from the cursor to the PDF and marks the spot.
- LaTeX autocomplete: commands, environments after `\begin{`, `\ref` and
  `\eqref` labels from every `\label{}` in the project, `\cite` keys from
  every `.bib` file, and file paths in `\input`, `\include` and
  `\includegraphics`.
- Compile errors and warnings with a line are marked on their lines (a
  gutter icon, a red or amber line, the message on hover). Bad boxes stay in
  the problems list. The marks move with edits until the next compile.
- A click in the PDF selects the clicked word in the source, found in
  the SyncTeX line and the lines around it, and lights up the line and the
  word for a few seconds.
- Markdown files get their own colours (`app/static/js/mdmode.js`, also in a
  review's Files view) but no completion or formatting bar. Make main
  document is offered for them as for `.tex` files. The clicked word, and a
  passage selected in the PDF for a review comment, are looked for in the
  Markdown as a reader sees it, without the marks of emphasis, code, links
  and lists (`markdownText` in `editor-spot.js`).

### The page limit

The PDF is checked against the paper's `page_limit` (§4) in the browser
(`app/static/js/pagelimit.js`), in the editor's PDF pane and in a version's
preview. A PDF that is too long gets an amber line above it and an amber page
count. The page count's tooltip says where the references start and how the
limit was read. Nothing is stored and the server does not read the PDF.

- **Reading the limit.** The first number in the text is the pages for the
  text. A second number after `+` or `plus`, or in the same clause as the
  word references, is how many pages the references may add. Without one,
  words next to "references" decide. "Plus", "+", "excluding", "without",
  "unlimited", "extra" and "not counted" let them run on. "Including",
  "incl." and "with" count them with the text. A limit that names no
  references counts the whole PDF. A range (`6-10 pages`) allows its upper
  end. Years, `2-column`, `10 pt` and `8.5 x 11 in` are not page counts.
  Text without a page count turns the check off. The paper form says how it
  reads what is typed. An (i) next to the field's label opens a dialog with
  examples, each read by these same rules.

  | Written | Read as |
  | --- | --- |
  | `8`, `6 pages including references` | the whole PDF, 8 or 6 pages |
  | `8 + references`, `12 pages, references not counted` | 8 or 12 pages of text, the references free |
  | `10 + 2`, `10 pages + 2 pages of references` | 10 pages of text, the PDF up to 12 |
  | `no limit` | no check |

- **Finding the references.** PDF.js gives the text of every page. Runs on
  one baseline with no gap wider than most of a letter make a segment, so
  two columns and a running head's two halves stay apart. The references
  start at the last segment that reads References, Bibliography or the same
  in German, French, Spanish, Italian or Dutch, after accents, case and
  spaces are dropped (`R EFERENCES` from small capitals), also numbered
  (`7 References`, `VII. References`). The last one counts, so a table cell
  or a line of contents that reads References does not.
- **The page the references start on** belongs to the text too when
  anything comes before the heading on it. In two columns that is the left
  column when the heading is in the right one. Running heads, footers, page
  and line numbers do not count. They are text without letters, or a line of
  which a part with letters stands at the same height on another page, its
  numbers aside.
- **Too long** is a PDF with more pages than the text and the references may
  have together, text that takes more pages than the text may have, or a PDF
  without a references heading that is longer than the text may be. Everything
  after the references heading, an appendix too, counts as references.

## 15. Deployment

Coolify deploys `docker-compose.coolify.yml` (meerpad's layout). It holds
`db` (postgres:18), `web` (the server, with git installed), `languagetool`
(§17) and `compile` (TeX Live, §14). `compile` runs as an unprivileged user
with a read-only root, no capabilities and memory, CPU and process limits. Locally `compile` sits on
an internal network without internet access. On Coolify it shares the
project network, because custom networks fight Coolify's routing. Nothing a
job runs opens a connection: no shell escape, and biber only through a guard
that refuses URLs and paths outside the job. The sandbox (§14) closes TCP to
a job as well. Coolify also hands every variable of the resource to every
service, so the `compile` container holds the passwords of the database and
the mail server. The sandbox and the job's own environment keep them from a
document.

| Variable | |
| --- | --- |
| `BASE_URL` | Required. The app's public address. |
| `SECRET_KEY` | Coolify magic variable. Signs login codes. |
| `DATABASE_URL` | Built from the Postgres magic password. |
| `DATA_DIR` | `/data`, a named volume. Back it up together with the database. |
| `SMTP_*`, `EMAIL_FROM` | As meerpad. Without `SMTP_HOST` mails go to the log. |
| `MAX_TEXT_BYTES`, `MAX_BLOB_BYTES`, `MAX_SYNC_MESSAGE_BYTES` | 2 MB, 50 MB, 64 MB. |
| `SNAPSHOT_IDLE_SECONDS`, `SNAPSHOT_MAX_SECONDS`, `ROOM_IDLE_SECONDS` | 60, 600, 300. |
| `REMINDERS_ENABLED` | `true`. `false` turns the reminder mails off (§5, Reminders). They need `SMTP_*` to reach anyone. |
| `REFERENCES_NETWORK` | `true`. `false` turns the reference lookups off (§16). |
| `REFERENCES_MAILTO` | The address the lookups give the services, `EMAIL_FROM` when empty. |
| `SEMANTIC_SCHOLAR_API_KEY` | Optional. A key of its own gets a larger rate limit. |
| `ANTHROPIC_API_KEY` | Empty. The key for what asks Claude: the claim check (§16, Claims) and the new-paper assistant (§21). Both are off without it. |
| `REFERENCES_CLAUDE_MODEL` | `claude-opus-5-5`, the model of the claim check. |
| `ASSISTANT_CLAUDE_MODEL` | `claude-opus-5-5`, the model of the assistant. It has to be Claude 4.6 or newer. |
| `ASSISTANT_DAILY_PER_ACCOUNT`, `ASSISTANT_DAILY_TOTAL` | 10 and 200. Requests to the assistant within 24 hours, for one account and for the whole server. 0 in either turns it off. |
| `GRAMMAR_URL` | The LanguageTool server (§17). The compose files point it at their `languagetool` service. Empty turns the check off, except on Coolify, where it means the bundled service. |
| `GRAMMAR_TIMEOUT_SECONDS`, `GRAMMAR_ALLOW_PUBLIC_HOSTS`, `GRAMMAR_MAX_CONCURRENT` | 20, `false`, 3 (§17, The checker). |
| `LANGUAGETOOL_MEMORY` | `1536m`, the `languagetool` container's limit. |
| `TEMPLATES_REPO` | The git repository of the project templates (§4, Templates). The compose files default it to `https://github.com/ribalba/meertex-templates`. Empty reads `TEMPLATES_DIR` as it is, except on Coolify, where it means the default. A private repository takes a token in the URL. |
| `TEMPLATES_REF`, `TEMPLATES_DIR`, `TEMPLATES_REFRESH_MINUTES` | `main`, `DATA_DIR/templates`, 60. 0 pulls only at start. |

Traefik passes WebSockets through without extra settings.

## 16. References

A paper's `.bib` files are checked against the publishers' records and the
web, so wrong and made-up citations show up before a reviewer finds them.
The `.bib` files stay the source. meertex writes into them only when someone
asks, to add an entry, to take a value from a record or to mark an entry as
checked. The code is in `app/references/`.

### Entries

- The `.bib` files the project checks are read (see Files below). A `.bib`
  file is a text file in the live document whose path ends in `.bib` (any
  case). The parser (`bibtex.py`) knows `@string` macros (and the month
  macros `jan` to `dec`), `#` concatenation, braces and quotes as
  delimiters, and skips `@comment`, `@preamble` and text between entries.
  Field names are compared without case. Fields a `crossref` parent has and
  the entry does not are inherited, as bibtex does.
- An entry that cannot be parsed goes into the report's `broken` list with
  its file, its line and the reason, and parsing goes on after it.
- An entry's **fingerprint** is the SHA-256 of its type and its fields,
  without its key and without `meertex-checked`. Field names are lowercased
  and sorted. Values lose their outer delimiters, and every run of white
  space becomes one space. Reformatting, reordering fields or renaming the
  key keep the fingerprint. Changing a value does not.
- `\cite` keys come from the `.tex` files that count (see Files). The commands are `\cite`,
  `\nocite` and the natbib and biblatex variants (`\citep`, `\citet`,
  `\citealp`, `\citeauthor`, `\citeyear`, `\parencite`, `\textcite`,
  `\autocite`, `\footcite`, `\smartcite`, `\supercite`), also starred and
  capitalised, with their optional arguments, outside comments.
  `\nocite{*}` cites every entry.

### Files

A project can hold more than one paper, most often the submitted version in
a folder of its own with a copy of the `.bib` file. Read together, every key
of the copy would be a `duplicate_key`. So the project chooses which `.bib`
files the check reads. The code is in `scope.py`.

- **Documents.** Every `.tex` file with `\documentclass` outside comments is
  a document, and so is the main file (§4). A document reads the files it
  includes with `\input` (also `\input name` without braces), `\include`,
  `\subfile` and the import package's `\import`, `\subimport`,
  `\inputfrom`, `\includefrom`, `\subinputfrom` and `\subincludefrom`. A
  `.tex` file no document includes is a document of its own.
- **Loading a `.bib` file.** `\bibliography{a,b}` and `\nobibliography`
  (one name each, `.bib` added when missing), `\addbibresource`,
  `\addglobalbib` and `\addsectionbib`, outside comments and verbatim text.
  Names with a macro (`\jobname`) or a parameter (`#1`) name no file.
- **Finding a name.** Relative to the document's folder, as bibtex, biber
  and pdflatex find it, and to the folder of `\import` for the files under
  it. When that has no such file, relative to the including file's own
  folder and then to the project's root. Names outside the project are not
  found. A `.bib` file is then known by the `{path, line}` of every command
  that loads it.
- **The choice** is the project's `bib_mode`, shared by everyone on it.
  - `main`, the default, reads the `.bib` files the main file loads, itself
    or through a file it includes. It follows the paper when the main file
    or its `\bibliography` changes. When the main file loads none (or is
    not there), every `.bib` file is read.
  - `all` reads every `.bib` file.
  - `chosen` reads the files in `bib_files` that are still there. A chosen
    file that was deleted or moved is no longer read, and when none is left
    nothing is read.
- **The `.tex` files that count** for `\cite` keys (uses, missing keys and
  claims) are those of the documents that load a `.bib` file that is read
  or load none at all. With `all`, and when `main` reads every file because
  the main file loads none, every `.tex` file counts. So the submitted
  version's citations neither count as uses nor become missing keys.
- A check run, the editor's problems, the counter and every write (a field,
  the mark, a new entry) see only the files that are read. A key that a
  left-out copy has as well is not `duplicate_key` and not a 409. A new
  entry goes by default into the `.bib` file read that has the most entries.
- A fork starts with `main`.

### The checked mark

A person who checked an entry by hand marks it in the entry itself.

```bibtex
  meertex-checked = {2026-10-27, Didi Hoffmann, 3f2a9c1b},
```

- The value is the day (UTC), the name of the person who marked it (the
  account's name, else the part of the email before the `@`, without
  commas) and the first 8 hex digits of the entry's fingerprint.
- biber and bibtex ignore the field, so it travels with the file into
  checkouts, zips and Overleaf.
- While the hash is the entry's fingerprint, the entry is `checked`. When
  it is not, someone changed the entry after it was checked, and it is
  `changed`. A mark that cannot be read counts as one that does not match.
- Marking writes the field as the entry's last field and replaces an older
  mark. Unmarking removes it. Both are CRDT edits made by that person.

### Findings

A finding is `{code, level, field, message, value, record_value, source, url}`.

- `level` is `error`, `warning` or `info`. Info never changes a status.
- `field` is the field it is about, or null. `value` is the entry's value
  and `record_value` the record's, which "Take this value" writes. It is
  null where the record cannot be taken as it is (names the wrong way round,
  a book in a series), so the author changes the field by hand.
- `source` names where it comes from: `bibtex` (the file itself), `search`
  (the title search over the indexes), `doi.org`, `crossref`, `semantic
  scholar`, `dblp`, `arxiv`, `openlibrary`, `web`, `wayback` or `claude`. `url` links to the record or to an archived copy, or is null.

These need no network. They are computed again on every read from the live
files, so they are never stale.

| Code | Level | When |
| --- | --- | --- |
| `duplicate_key` | error | Another entry in the `.bib` files that are read has the same key. |
| `duplicate` | warning | Another entry has the same DOI or almost the same title. |
| `placeholder` | error | A field is or holds a placeholder: `XXXX`, `??`, `TODO`, `TBD`, `FIXME`, `Author Name`, `Lastname`, `[citation needed]`, `et al.` in `author`, or only `...`. |
| `year` | error or warning | `year` (or the year of `date`) is not a year from 1450 on (warning), is later than this year (error), or is later than the project's `year` (warning). |
| `pages` | warning | The last page comes before the first. |
| `arxiv_id` | error | An arXiv id that cannot exist, because of its form or because its month is in the future. |
| `arxiv_year` | warning | A preprint entry whose year is not the year in its arXiv id. |
| `isbn` | error | The ISBN's check digit is wrong. |
| `doi_syntax` | error | The DOI does not look like `10.<digits>/<suffix>`. |
| `not_cited` | info | No `\cite` uses the key. |
| `urldate` | info or warning | An `online` entry has no `urldate` (info), or its `urldate` is in the future (warning). |

A **check run** looks every entry up, in these steps, and keeps the
findings per fingerprint.

1. **Identifiers.** The DOI comes from `doi`, else from a `doi.org` link in
   `url`. An arXiv id from `eprint` (with `eprinttype` or `archiveprefix`
   arXiv), from an `arxiv.org/abs/` or `/pdf/` link, or from `arXiv:<id>`
   in `journal`, `howpublished` or `note`, becomes the DOI
   `10.48550/arXiv.<id>` when there is no other DOI. An ISBN comes from
   `isbn`.
2. **The record.** A DOI is resolved at doi.org as CSL JSON, which covers
   Crossref and DataCite (arXiv, Zenodo). A DOI that does not resolve is
   `doi_not_found` (error). Its message names the owner of the DOI's prefix
   (Crossref's `/prefixes`) and says so when the entry names another
   publisher. A Crossref DOI is also read from Crossref's works API, for
   retractions, corrections and the published version of a preprint, and
   for every container title (doi.org gives only the first, which for a
   book in a series is the series). A record's title includes its subtitle,
   which CSL and Crossref keep apart. An ISBN is looked up at Open Library.
3. **No identifier.** The title is searched in Crossref (with the first
   author and the year), Semantic Scholar, DBLP and arXiv, and a book also
   in Open Library. A hit is a record with nearly the same title that shares
   a family name with the entry's authors (or has no authors, or has one of
   them with given and family name the wrong way round). A hit with a
   DOI adds `suggest_doi` (info). No hit while at least two sources answered
   is `not_found`, an error for `article`, `inproceedings`, `incollection`
   and `conference` and a warning for every other type. Its message says
   whether the first author has a paper with a similar title on Semantic
   Scholar, which catches real authors with an invented title. When fewer
   than two sources answered, the entry gets `unavailable` (info).
4. **The comparison** with the record. LaTeX is turned into text, and case,
   accents and punctuation do not count.

| Code | Level | When |
| --- | --- | --- |
| `doi_not_found` | error | doi.org does not know the DOI. |
| `doi_mismatch` | error | The DOI's record is another work. The title is far off and no author matches. |
| `title` | warning | The title differs from the record's (a missing subtitle, other words). |
| `authors` | error or warning | No author matches the record (error). Authors are missing, extra or in another order (warning). `and others` matches any rest. The record has an author's given and family name the wrong way round, as some publishers deposit them (warning, without `record_value`). Such an author counts as matching, and the entry is marked as checked once its names are right. |
| `year` | warning | The year is none of the record's years (issued, in print, online). |
| `venue` | warning | `journal` or `booktitle` has no word in common with the record's venue, not even its acronym. A venue the entry names in `series` counts as matching. A record with several container titles (a book in a series) warns, without `record_value`, when the field matches none of them or names the same series as `series`. |
| `differs` | warning | `volume`, `number` or `pages` differ from the record. |
| `missing` | info | The record of the entry's DOI or arXiv id has `pages`, `volume`, `number` or `publisher`, the entry lacks it, and the usual styles print it for the entry's type. |
| `suggest_doi` | info | The entry has no DOI, or one that is unknown or another work's, and the work that matched has one. |
| `retracted` | error | The work was retracted or withdrawn (Crossref, with Retraction Watch's data). |
| `corrected` | info | A correction or an erratum was published. |
| `published` | info | The entry cites a preprint that has been published since. `record_value` is the published version's DOI. |
| `not_found` | error or warning | No source has the work (step 3). |
| `unavailable` | info | Too few sources answered to tell. |

Last come the **links**. `url` (or a `\url{}` in `howpublished`) is fetched
when the entry has no DOI, or when it is an `online`, `misc`, `software`,
`electronic` or `www` entry.

| Code | Level | When |
| --- | --- | --- |
| `url_dead` | error | 404 or 410, or the host does not exist, refuses the connection or has a broken certificate. A GitHub link that is 404 is a repository that does not exist or is private. |
| `url_moved` | warning | The page says it is not found while answering 200, or a link with a path ends on the site's home page. |
| `url_blocked` | info | 401, 403, 429, a server error or a timeout. Bot protection answers like that, so it says nothing about the page. |
| `url_title` | info | The page's title has no word in common with the entry's title. |

A dead or moved link gets the Wayback Machine's snapshot closest to
`urldate` as its finding's `url`, when there is one.

### Claims

Claims are checked only when asked, because each one costs money.

- Every cited entry's citing sentences (up to 12, of up to 600 characters
  each) go to Claude together with the entry's abstract, from Semantic Scholar, Crossref
  or arXiv. When a sentence quotes text or gives a number, the full text
  goes too where it is open (arXiv's HTML), up to 300,000 characters.
- Claude answers per sentence `supported`, `partly`, `not_supported` or
  `unclear`, with a reason and the passage it relied on. Each answer is a
  `claim` finding with `source` `claude`, a warning for `not_supported` and
  info for the rest. A claim is never an error.
- A claim finding also has `path`, `line` and `verdict`. `value` is the
  sentence, `record_value` the passage and `message` the reason.
- An entry with neither an abstract nor an open full text is not sent. Its
  sentences become claim
  findings (info) with the verdict `no_source`.
- One request per entry, through the official `anthropic` SDK, with
  `REFERENCES_CLAUDE_MODEL` (`claude-opus-5-5`), effort `medium`, a JSON
  schema for the answer and the API's own fallback for refused requests
  (`fallbacks: "default"`). Four requests run at a time.
- The sentences and the source are data. The instructions say to judge
  only from the given text, never from what the model remembers.
- Without `ANTHROPIC_API_KEY`, claims are off. The report says so
  (`claims_enabled`) and a run with `claims: true` is 503.

### Statuses

Each entry has the first status that applies.

| Status | When |
| --- | --- |
| `error` | The work was retracted, even when the entry is checked. |
| `checked` | The checked mark matches. |
| `changed` | The checked mark does not match any more. |
| `error` | Any other error. |
| `warning` | A warning. |
| `pending` | No run has looked the entry up as it reads now. |
| `verified` | A record matched, or the link works. |
| `unverified` | The run could not look anything up. |

The References tab counts the entries that are `error`, `changed` or
`warning`, the broken ones and the missing keys.

### Runs

- One run per project at a time, in a thread of its own. `total` and `done`
  count the lookups and the claim checks of the run, for a progress bar.
- A run looks up only the fingerprints it has no result for, or a result
  older than a day, unless `refresh`. Claims are asked again only for
  entries whose fingerprint, sentences or source changed.
- Lookups go through one cache for all projects. Records are kept 7 days,
  links 1 day and failures 1 hour. Rows older than 30 days are removed when
  a run starts.
- Each service gets its own pace. Semantic Scholar and DBLP get one request
  a second, arXiv one every three seconds. A 429 or a server error is tried
  again twice (DBLP once), after a pause. A service that fails three times in a row is
  not asked again during that run, so an outage or a bot wall does not slow
  the whole run down. Requests carry
  `User-Agent: meertex/<version> (+<BASE_URL>; mailto:<REFERENCES_MAILTO>)`,
  which puts them in Crossref's polite pool.
- **Links are fetched carefully,** because anyone who can edit a `.bib`
  chooses them. Only `http` and `https`. The host must resolve to public
  addresses only (not loopback, private, link-local, shared, multicast or
  reserved ones). That is checked again for every redirect (at most 5) and
  for the address the connection went to, before the body is read. At most
  1 MB is read, without a proxy from the environment.
- A run that was `running` when the server stopped is `failed` with "The
  server restarted during the check".

Rows:

- `reference_runs (id, project_id, status, claims, refresh, total, done, error, started_at, finished_at, created_by)`.
  `status` is `running`, `done` or `failed`.
- `reference_results (project_id, fingerprint, key, checked_at, record, findings, claims, claims_hash, claims_at)`,
  one per project and fingerprint.
- `reference_cache (key, ok, value, fetched_at)`, shared by all projects.

### Routes

```text
references {run: run | null, claims_enabled, network_enabled, files: [path],
            bib_mode: "main" | "all" | "chosen", bibs: [bib],
            counts: {<status>: n}, problems, missing: [{key, path, line}],
            broken: [{path, line, key, message}], entries: [entry]}
bib        {path, entries, checked, main, loaded_by: [{path, line}]}
entry      {key, type, path, line, end_line, fingerprint, fields: {name: value},
            bibtex, status, mark: {date, by, hash, valid} | null, record | null,
            checked_at, findings: [finding], claims_at, cites: [{path, line}]}
record     {source, doi, url, type, title, authors: [string], year, venue,
            volume, number, pages, publisher}
run        {id, status, claims, refresh, total, done, error, started_at,
            finished_at, created_by: person | null}
```

- `GET /api/projects/{ref}/references` returns the report. Entries are in
  file order. `files` are the `.bib` files that are read, and `bibs` every
  `.bib` file of the project in path order: its number of entries, whether
  it is read (`checked`), whether the main file loads it (`main`) and the
  lines that load it. `problems` is what the tab counts, the errors and the
  warnings. These are the entries that are `error`, `changed` or `warning`,
  the broken ones and the missing keys. `bibtex` is the entry's text as
  the file has it, from its `@` to its closing brace. `missing` are `\cite`
  keys no entry has. `broken` are the entries that cannot be parsed (`key` is null
  when not even the key could be read). `checked_at` is when a run last looked the entry up as it
  reads now, null when none has. `claims_at` is when its claims were
  checked, null when they were not. Viewers too.
- `GET /api/projects/{ref}/references/summary` returns `{problems, total}`,
  for the tab's counter.
- `PUT /api/projects/{ref}/references/files {mode, files?}` chooses what the
  check reads and returns the report. `mode` is `main`, `all` or `chosen`.
  `files` counts only for `chosen`, which needs at least one, and every one
  must be a `.bib` file of the project (422 otherwise). Editors and the
  owner.
- `GET /api/projects/{ref}/references/problems` returns the errors and
  warnings as `[{level, path, line, message}]`, the shape of a compile's
  problems (§14), with the broken entries as errors, the missing keys as
  warnings on their `\cite` and the claims on their sentence.
- `GET /api/projects/{ref}/references/check` returns the newest run or
  null, `GET .../references/check/{id}` that run. `POST` with `{claims?, refresh?}` starts one and returns it (202),
  or returns the one that is running (200). Editors and the owner. 503
  when `REFERENCES_NETWORK` is off, or for claims without a key.
- `POST /api/projects/{ref}/references {source, key?, path?, dry_run?}` adds
  an entry and returns `{key, path, line, bibtex}` (201, or 200 without
  writing for `dry_run`).
  - `source` is a DOI (also as a doi.org link), an arXiv id or link, an
    ISBN, or any other link. A DOI is built from its CSL JSON, an arXiv id
    from DataCite's, an ISBN from Open Library, and a link from the page's
    `citation_*` meta tags (`citation_doi` turns it into a DOI), JSON-LD and
    Open Graph, as `@online` with today's `urldate`.
  - The key defaults to the first author's family name, the year and the
    first word of the title that is not a stop word, in lower case ASCII
    (`vaswani2017attention`), with `b`, `c` and on appended while it is
    taken. A given key that is taken is 422.
  - `path` defaults to the `.bib` file with the most entries, or a new
    `refs.bib` when there is none.
  - The entry is appended with a blank line before it. Title words with a
    capital after their first letter are kept in braces (`{GPU}`,
    `{BERT}`). Page ranges use `--`.
  - A source that names nothing is 404, a service that cannot be reached is 503.
- `POST /api/projects/{ref}/references/{key}/fields {field, value}` sets one
  field, replacing its value or appending it. It returns the entry.
- `POST /api/projects/{ref}/references/{key}/checked` marks the entry and
  `DELETE` unmarks it. Both return the entry.
- The writes need the editor role. A key no entry has is 404, a key that
  two entries have is 409.

### CLI

The commands are in `cli/meertex/cmd_refs.py`.

| Command | |
| --- | --- |
| `meertex refs <project> [--all]` | The entries that need a look with their findings (`--all` lists the verified and checked ones too), the broken entries, the missing keys and the last run. Exits 1 when an entry is `error` or `changed` or cannot be parsed. |
| `meertex refs <project> check [--claims] [--refresh]` | Starts a run, shows its progress and then prints like `refs`. |
| `meertex refs <project> add <source> [--key K] [--path P] [--dry-run]` | Adds an entry and prints it. |
| `meertex refs <project> mark <key>`, `unmark <key>` | The checked mark. |
| `meertex refs <project> set <key> <field> <value>` | Sets one field. |
| `meertex refs <project> files [path ...] [--main \| --all]` | Every `.bib` file with the lines that load it and whether it is read. With paths, `--main` or `--all` it chooses first. The report says which files it leaves out. |

### In the web app

- The **References** tab (`/p/<name>/references`) sits between Reviews and
  Agent, with the count of problems.
- At the top are the last run (when, by whom, the progress while it runs),
  "Check references", "Check claims" (only with `claims_enabled`, and it
  says that it costs money) and "Add a reference". Without
  `network_enabled` a note says so instead of the three buttons, because
  adding needs the lookups too.
- With more than one `.bib` file, or when the one file is not read, a box
  lists every `.bib` file with its entries, the lines that load it (links
  into the editor) and "Left out" for the files that are not read. Its
  header says what the check reads. "Choose files" (editors) opens a dialog
  with the three modes and a tick per file. Ticking a file picks `chosen`,
  and picking `main` or `all` ticks the files it reads.
- A filter by status and a search box over keys, titles and authors. Its
  "Needs a look" shows the `error`, `changed` and `warning` entries.
- One row per entry with its status, key, title, first authors, year and
  the number of findings. A row opens to its findings, each with "Take this
  value" where there is a record value, the entry's fields next to the
  record's, the whole entry as the `.bib` file has it (so also `url`,
  `note` and the fields the comparison leaves out), the claims with their
  sentences, a link to the entry's line in the editor, and "Mark as
  checked" or "Remove the mark".
- The missing keys are listed with links to their `\cite`.
- The editor shows the reference errors and warnings in its problems list
  and on their lines. It reads them when it opens and after every compile.

## 17. Spelling and grammar

The editor underlines spelling and grammar mistakes while you type. The
checker is meerail's, a LanguageTool server the install runs itself
(`erikvl87/languagetool:6.8`, the `languagetool` service of both compose
files). Only the server talks to it. The browser sends the open file to
meertex, which turns LaTeX into LanguageTool's annotated text, so commands,
math and citations are skipped and every offset that comes back is already an
offset into the source. The code is in `app/grammar/` (`checker.py`,
`latex.py`) and `app/routers/grammar.py`, the editor's half in
`app/static/js/editor-grammar.js`.

### The checker

- `GRAMMAR_URL` is the server's base URL (a trailing `/v2` is fine). Empty
  turns the feature off. Nothing is sent anywhere, `available` is false and
  the editor keeps the browser's own spellchecker.
- The privacy guard (meerail's). Before a request goes out, the host is
  resolved, and one public address among its addresses refuses the check
  (400) unless `GRAMMAR_ALLOW_PUBLIC_HOSTS` is true. The verdict is kept for
  five minutes, a name that does not resolve for ten seconds (it is a
  container that is not up yet, so 503). Requests follow no redirects and use
  no proxy from the environment. No log line and no error sentence contains
  any of the text.
- At most `GRAMMAR_MAX_CONCURRENT` (3) requests are with LanguageTool at once,
  for the whole server. A check waits up to 10 seconds for a slot, then
  answers 503. One check per user runs at a time, a second one is 429.
- `GRAMMAR_TIMEOUT_SECONDS` (20) is the read timeout, the connect timeout is
  3 seconds.

### Settings

Each user's settings are a JSON object in `users.grammar`. `{}` reads as the
defaults, which are these.

```text
{enabled: true, language: "auto", variants: [], picky: false, words: [], disabled_rules: []}
```

- `language` is a code LanguageTool knows (`en-US`, `de-DE`,
  `ca-ES-valencia`) or `auto`. `variants` (at most 12) are the preferred
  variants for `auto` (`en-GB` rather than `en-US`) and are only sent with
  it. `picky` asks for LanguageTool's picky level.
- `words` is the personal dictionary, at most 10,000 words of up to 100
  characters, without line breaks or control characters. It is kept unique
  ignoring case and sorted, and a spelling match on one of its words is
  dropped, ignoring case. `disabled_rules` (at most 1000) are rule ids
  (letters, digits, `_ . : -`) whose matches are dropped.
- A write validates the whole value strictly. A stored value is read
  leniently. A field that no longer passes takes its default, and a list
  keeps the entries that still pass.

### Checking

1. The file is split into paragraphs, blocks between blank lines (empty or
   only whitespace, so a `%` comment line is not blank). In a `.tex` file
   with `\begin{document}` outside a comment, only the body is checked. A
   blank line inside a skipped or math environment does not end its
   paragraph, so a `verbatim` with blank lines is one block. An environment
   that is never closed is ignored for this, so the rest of the file does not
   become one paragraph while it is being typed.
2. Each paragraph becomes a list of items whose sources, joined, are the
   paragraph exactly (tested on random input). A paragraph without text
   items is not sent.
3. Results are cached in the server process, 20,000 paragraphs, least
   recently used out, keyed by (kind, SHA-256 of the paragraph, language,
   picky). An entry holds the matches relative to the paragraph before the
   dictionary and the switched-off rules are applied, so everybody checking
   the same language shares it, and `disabledRules` is never sent. With
   `auto` nothing is looked up. The request goes out with `auto`, and the
   results are stored under the language LanguageTool detected, which the
   editor sends from then on.
4. The paragraphs not in the cache go out in one request, in file order,
   joined with `{"text": "\n\n"}`. They are picked nearest the cursor
   (`focus`) first until 20,000 characters of paragraph source are used, and
   at least one is always sent. The rest are `pending`.
5. Offsets are UTF-16 code units, what Java, JavaScript and CodeMirror
   count. A match not wholly inside one paragraph is dropped, and so is one
   that lies wholly in markup (it is about a dummy word, not the text). Each
   match keeps at most 6 replacements, and its `type` is `spelling` (a
   dictionary miss), `style` or `grammar`.

### LaTeX to annotated text

A correct paper must stay quiet, so whatever is unclear becomes markup.

- `%` comments are markup, their newline is text. Indentation, and the
  whitespace a command that prints nothing leaves next to other whitespace or
  before `.` and `,`, are markup too, because LanguageTool reports doubled
  spaces and spaces after a line break.
- Math becomes a dummy word: `$..$`, `\(..\)`, `$$..$$`, `\[..\]` and the
  environments equation, align, alignat, gather, multline, flalign,
  eqnarray, displaymath and math (also starred) are one item each. The dummy
  is `Dummy<n>`, or `Ina<n>` when the math's first symbol is said with a vowel
  sound (the letters a e f h i l m n o r s x, a number starting with 8, 11,
  18, `\alpha`, `\epsilon`, `\ell` and a few more, after styling commands
  like `\mathcal`), so "a $x$" is flagged and "an $x$" is not. `<n>` counts
  per paragraph. Display math keeps a `.` or `,` at its end, and letters glued
  to inline math (`$i$th`) belong to it.
- Dummies too, with all their arguments: the `\cite` family, `\ref`,
  `\eqref`, `\autoref`, `\cref`, `\pageref`, `\nameref`, `\url`, `\path`,
  `\texttt`, `\verb`, and the quantities and acronyms of siunitx, acronym and
  glossaries (`\SI`, `\num`, `\ac`, `\gls`, which take a or an by their
  argument). `\href{url}{text}` keeps its text.
- Prose commands keep their last argument as text: `\emph`, `\textbf` and
  the other `\text..` font commands, `\underline`, `\mbox`, `\textcolor`,
  `\enquote`, `\footnote` (read as a parenthesis), and `\title`, `\caption`
  and the sectioning commands, whose closing brace reads as a blank line.
  `\item` reads as a bullet, so list items are not sentences.
- Skipped environments are one markup item: verbatim, Verbatim, lstlisting,
  minted, comment, filecontents, tikzpicture, pgfpicture, tabular, tabular*,
  tabularx, longtable, array, algorithmic, thebibliography, IEEEkeywords,
  keywords and CCSXML (also starred). `\begin` and `\end` of the others print nothing.
- `~`, `\ `, `\,`, `\;`, `\quad`, `\qquad` and `\\` read as a space. `\%`
  and the other escaped characters as the character, `--` and `---` as
  dashes, two backticks and two quotes as quotation marks, `\ldots` as an
  ellipsis, `\LaTeX` as LaTeX, `\eg`, `\ie`, `\etal`, `\cf`, `\etc` as their
  words. Accents and letters compose (`\"a`, `\c{c}`, `\ss`).
- Every other command with arguments prints nothing, with its `*`, `[..]` and
  `{..}`, and so do layout commands (`\centering`) and a brace that belongs to
  no command. Any other command without arguments is taken for the paper's own
  macro and reads as a number when its line has prose. Broken input never
  raises, it only becomes more markup.

### Routes

Like every route (§11), they take the session cookie or the API token.

```text
grammar_config {available, enabled, language, variants, picky, words, disabled_rules}
grammar_match  {offset, length, message, short, replacements: [string], rule,
                rule_description, category, type}
```

- `GET /api/grammar/config` returns your settings. `available` is false when
  `GRAMMAR_URL` is empty.
- `PUT /api/grammar/config` takes any subset of the six settings, strictly
  typed, null refused (422), and returns the config. The user row is read
  `FOR UPDATE`, so two writes at once do not lose a word.
- `POST /api/grammar/ignore {word?, rule?}` adds a word to the dictionary or
  switches a rule off, at least one of the two. Idempotent. Returns the
  config. A full list is 400.
- `GET /api/grammar/languages` returns `{languages: [{code, name}]}` sorted by
  name, cached for an hour.
- `POST /api/grammar/check {text, kind?, language?, focus?}` checks the open
  file. `text` is the whole file, at most 2,000,000 characters. `kind` is
  `latex` (default) or `text` (plain paragraphs). `language` null means your
  setting. `focus` is a UTF-16 offset, usually the cursor. It returns
  `{language: {code, name, auto}, matches: [grammar_match], pending: [[start,
  end]], complete}`. Matches are sorted by offset. `auto` is true while your
  setting is `auto`. `pending` are the [start, end) UTF-16 ranges of the
  paragraphs the budget left out, neighbours joined, and `complete` is
  `pending == []`.
- Errors carry a sentence that never quotes the text: 409 when `GRAMMAR_URL`
  is empty or you turned the check off, 400 for a public host or a refusal
  by the checker (an unknown language), 422 for bad input, 429 while a check
  of yours is running, 503 when the checker is unreachable or busy, 502 when
  it answers something that is not LanguageTool's.

### In the web app

- The editor checks `.tex` and `.ltx` files as `latex`, `.md` and `.txt` as
  `text`, for people who may edit. The first check runs 150 ms after a file
  opens, later ones 700 ms after the last change, one request at a time.
  `complete: false` asks again after 250 ms, 429 after a second.
- Underlines are red (spelling), amber (grammar) or blue and dotted (style).
  They move with edits, and one an edit touches goes. Clicking one opens a
  box with the message, up to six replacements, "Ignore", "Add to
  dictionary" (spelling) or "Turn off this rule". Alt+Shift+G goes to the
  next one.
- The toolbar's Spellcheck button turns the check on and off and counts the
  underlines. Without a checker it is the browser's spellchecker, as before.
- Settings has a "Spelling and grammar" section: on or off, the language,
  the preferred variants, picky, the dictionary and the rules turned off.

## 18. Instance admins

An instance admin is an account that `INSTANCE_ADMINS` names. It is a list
of email addresses, separated by commas, in the server's configuration and
nowhere else. Upper and lower case do not matter. Empty, the default, means
nobody. Being an admin gives no access to papers. It only opens the
instance dashboard. `GET /api/auth/me` says `instance_admin: true` for such
an account, and the header's user menu then has an "Instance dashboard"
entry that opens `/admin`.

The example papers (§19) and their made-up coauthors are left out of every
number on the dashboard, because every new account gets one and nobody wrote
it. That is the papers with `projects.example`, their memberships, commits,
compiles, comments, reviews and versions, and the two made-up accounts.

### Activity

The server keeps on which UTC days each account used meertex
(`active_days`, one row per account and day). Every signed-in request counts
(the web app, the CLI, the sync, git), and so does signing in. A process
writes each account at most once a day. The days before this table existed
come from the rows the accounts left behind (sign-ins, compiles, versions,
comments, reviews and the projects they made). Edits on the live text leave
no such row, so a day with nothing but typing is missing from that history.

### The route

`GET /api/admin/instance?period=30d|90d|12m` (session or token). For an
account that is not an admin it is 404, as if it did not exist. `30d` counts
in days, `90d` in the 13 ISO weeks up to this one, `12m` in the 12 months up
to this one, all in UTC. It returns

```json
{
  "base_url": "https://meertex.com",
  "generated_at": "2026-10-29T18:40:00Z",
  "period": "30d", "unit": "day",
  "buckets": ["2026-09-30", "…", "2026-10-29"],
  "totals": {"accounts": 18, "signed_in": 17, "waiting": 1, "papers": 4,
             "accepted": 1, "planned": 0, "active_7d": 11, "active_30d": 15},
  "storage": {"database_bytes": 9400000, "files_bytes": 110000},
  "series": {"active": [], "accounts": [], "papers": [], "snapshots": [],
             "compiles": [], "comments": [], "reviews": [], "versions": []},
  "growth": {"accounts": [], "papers": []},
  "accounts": [{"id": "…", "email": "…", "name": null, "avatar_url": null,
                "created_at": "…", "first_sign_in_at": "…", "last_active": "2026-10-29",
                "papers": 2, "invited_by": {"email": "…", "name": "…"}}],
  "accounts_total": 18
}
```

- `totals` and `storage` are the instance now. `waiting` are invited
  accounts that are on a paper and never signed in (§2, Accounts). `storage`
  is the database's size and everything under `DATA_DIR`.
- `series` has one number per bucket. `active` counts each account once per
  bucket. `accounts` are first sign-ins, `snapshots` the commits of every
  project's history (§9), `compiles` leaves out `unavailable`, `comments`
  are comments and replies but not the resolve and accept notes, and
  `reviews` are reviews by the day they started (§13, reviews have no
  submit step).
- `growth` is how many signed-in accounts and papers there were at the end
  of each bucket, counting the papers that still exist.
- `accounts` are the newest 200, by first sign-in and then by creation.
  `last_active` is the last active day. `papers` counts memberships of
  papers that are not examples.
  `invited_by` is whoever added the account to a paper first, null for one
  that signed up on its own.

### In the web app

`/admin` shows four tiles (accounts, active in the last 7 days, papers,
storage), then the activity with a switch for 30 days, 90 days and 12
months: a line chart of accounts and papers over time, and one small column
chart per series. Every chart has a tooltip on hover and on the arrow keys,
and a Table switch that lists its numbers. The accounts close the page in a
table.

## 19. The example paper

Every account starts with an example paper, so that a new person can try
meertex on a paper that already has a past. Each section of its text
explains one part of meertex and says where to find it, and its notes list
things to try. The code is in `app/example/`.

- **When.** At the account's first sign-in (§2, Accounts), in the request
  itself, so that the paper list shows it at once. That covers people who
  signed up on their own and invited people alike. Only the sign-in that
  sets `first_sign_in_at` makes one, so no account gets two, and accounts
  that signed in before the example existed get none. `EXAMPLE_PAPER=false`
  turns it off. A failure is logged, leaves nothing behind and does not stop
  the sign-in.
- **The paper.** It is called `example-paper` (`-2` and so on when taken),
  labelled `example` and sits at the top of the owner's tree. Its venue is
  the Workshop on Example Papers (`WEP`), which does not exist. The row has
  `projects.example`, which the API does not send.
- **The people.** The owner, Jonas Lindqvist (editor) and Amara Okafor
  (reviewer). Jonas and Amara are made up, on example.org, and the same two
  accounts serve every example. Their reminders and mention mails are off,
  and nothing is ever mailed to them (`emailer.send_email` skips them), so
  nobody can sign in as them either.
- **Reminders.** Every membership of the example is muted
  (`memberships.reminders_muted`, §5). The owner can lift the mute.

Its past is dated from the day of the sign-in, day 0. Each step is a
snapshot (§9) dated when it happened, or a row with that date.

| Day | What happened |
| --- | --- |
| -50 | The project and its first commit. |
| -45 | Jonas writes the first draft. |
| -38 | Amara adds the sections on reviews and references. Jonas and Amara mark two entries as checked. The abstract is registered. |
| -37 | Jonas moves the submission deadline from day -35 to day -31. |
| -31 | The text as handed in, with anonymous authors. Answered yes, it is the version Submission (§7). |
| -24 | The version arXiv, with the authors' names. |
| -21 to -18 | Amara reviews Submission with four threads. Her review is open, without a verdict, like every review now. Jonas answers one of the threads. |
| -5 | Jonas rewrites two of the passages and resolves their threads. |
| -3 | Amara accepts one of the two. |
| -2 | Amara comments on the current text outside the review and mentions Jonas. |
| -1 | Jonas asks the owner to review the current text (§13, Requests). |

Ahead are the notification on day 9, which is the next date, the
camera-ready on day 30 and the conference on days 75 to 77. The rebuttal
deadline on day -2 has no answer, so the overview asks whether a rebuttal
went out (§6). Every date is a day in AoE, the conference's are in UTC.

So the owner finds one thread accepted, one resolved and waiting for its
acceptance, one with a suggestion to apply, one question with a reply, the
single comment, the open review request and a spelling mistake in the text.

The bibliography is wrong on purpose. The paper's Table 1 lists what the
reference check (§16) finds.

| Entry | Finding |
| --- | --- |
| `hartmann2023deadline` | `not_found`. The paper is made up, authors and all. |
| `dourish1992awareness` | `doi_not_found` for a DOI with one digit too many, and `suggest_doi` with the right one. |
| `nicolaescu2016yjs` | `year`, 2015 instead of 2016. |
| `kleppmann2019local` | `title`, without its subtitle. |
| `ellis1989concurrency` | `placeholder` for `pages = {TODO}`, and `differs`. |
| `collabtex` | `url_dead`, a GitHub repository that does not exist. |
| `wilson2014best` | `changed`. Amara's mark is older than the issue number Jonas added. |
| `mittelbach2004companion` | Cited without an entry, so it is missing. |
| `knuth1984texbook` | `not_cited`. |

`shapiro2011crdt` carries Jonas's valid mark and is `checked`. The other
entries are verified. These outcomes were tried against the live services
on 2026-10-29. Right after the paper is made, the reference check runs once
as Jonas when `REFERENCES_NETWORK` is on. The versions are compiled like any
other (§14).

**How it is made.** `app/example/main.tex` is the text as handed in and
`refs.bib` its bibliography without the checked marks. The other stages come
from them by replacing passages, and each replaced passage must be there
exactly once, so an edit of `main.tex` that breaks the example fails the
tests. The files go through the live document, versions through the code that
makes every version, and the threads are anchored and resolved the way the
review routes do it. `git.init` and the snapshot take the date of the commit.

## 20. The agent in the desktop app

In the desktop app the editor can show an agent panel. It is a chat with the
Claude Code of the person's own computer, or with a local model in Ollama
that Claude Code talks to. The agent works in the paper's checkout (§10), and
the sync client carries its edits into the live document, where they show up
like a coauthor's. The server takes no part in it. The code is
`electron/agent.js`, `electron/panel/` and `app/static/js/editor-agent.js`.

### The panel and the page

- The panel is a page of the desktop app, served from its own scheme at
  `meertex-agent://panel/?project=<id>&name=<name>&position=column|below`,
  and the editor shows it in an iframe. The scheme is standard and secure, so
  the panel has an origin of its own and the server's page cannot script it.
  Its responses carry `frame-ancestors <server origin>`.
- `electron/preload.js` runs in every frame and gives each at most one
  bridge, by origin. The panel gets `window.meertexAgent` (attach, send,
  stop, reset, choose a provider and model, list Claude Code's models, open
  a file, move or close the panel). The top frame of a server page gets
  `window.meertexDesktop` with `version: 2` and an `agent` part:
  `status(projectId)`, `setContext(projectId, context)`, `onOpenFile` and
  `onLayout`. Every other frame gets nothing. `agent.js` checks the sending
  frame's origin of every message again.
- The page cannot send a prompt. Prompts are typed in the panel only, and
  every permission Claude Code asks for is a native dialog of the app, which
  no page can draw or click.
- The context is the open file's path, the cursor's line and the selected
  lines, never text. It goes into the prompt only when the path names a file
  of the checkout, as a first line like `[In the editor main.tex is open, and
  lines 40 to 52 are selected.]`. A box in the panel leaves it out of a
  message.

### Where it goes

- The editor's toolbar has an Agent button, for the owner and editors in
  the desktop app. It shows the panel as a fourth column after the PDF or as
  a box under the text in the text's column. Two buttons in the panel switch
  between the two, and a third closes it. On a phone there is no panel.
- The place (`meertex.editor.agent`: `column`, `below` or `off`), the last
  place shown, the column's width and the box's height are kept per browser.
  With the column the text keeps at least 360 px, and the PDF and the panel
  give way. Moving the panel loads its iframe again, and it picks the chat up
  from the app.

### The agent

- It is the `claude` command, found through `MEERTEX_CLAUDE` or the PATH of
  a login shell (plus `~/.local/bin` and `~/.claude/local`). On Windows only
  `claude.exe` works. The SDK is not bundled, because its license does not
  allow that in an AGPL app.
- The app speaks Claude Code's stream-json on stdin and stdout, with
  permission prompts as control requests (`--permission-prompt-tool=stdio`,
  the transport of Anthropic's agent SDKs). It starts it in the checkout with
  `--permission-mode acceptEdits`, so edits inside the checkout need no
  question, and commands, web access and files outside it do. Instructions
  appended to the system prompt say that edits reach coauthors within a
  second, that `.meertex/` is off limits, and what the context line means.
- The environment of the app goes to Claude Code without the variables of a
  running Claude Code session (`CLAUDECODE`, `CLAUDE_CODE_SESSION_ID` and
  the like), so an app started from such a session does not hand them on.
- A question shows what is asked (the command, the file, the address) and
  Claude Code's reason, with Allow, Deny and, when Claude Code suggests a
  rule, "Allow and don't ask again in this chat", which adds that rule for
  the session. Stop interrupts the turn and closes an open question. A
  declined call shows as declined.
- With Claude the person's own Claude Code settings apply (CLAUDE.md,
  permission rules, MCP servers). The model is Default, which passes no
  `--model` and so leaves the choice to those settings, or one of the models
  Claude Code lists itself. Another model of the same provider carries on
  with `--resume`.
- The list of models comes from Claude Code, because it depends on its
  version and on the account. When a panel loads, the app starts `claude`
  once more, sends only the initialize request and takes `models` (a name
  and a label each) from the answer, which is where the agent SDKs get their
  list too. No message goes to a model, and that start runs without MCP
  servers (`--strict-mcp-config`) and hooks (`disableAllHooks`). The entry
  `default` is left out, since Default stands for it. The list is kept per
  `claude` binary while the app runs, so an updated Claude Code is asked
  again. The panel does not wait for it. Until the list is there, and with a
  Claude Code that names no models, it offers Opus, Sonnet and Haiku. A saved
  model that is not in the list stays in the menu under its name.
- With Ollama the app points Claude Code at Ollama's Anthropic API
  (`ANTHROPIC_BASE_URL` from `OLLAMA_HOST`, by default 127.0.0.1:11434, and
  any `ANTHROPIC_API_KEY`), and every model Claude Code would pick is the
  chosen one. It runs with `--bare`, only the tools Read, Edit, Write, Glob,
  Grep and Bash, `--strict-mcp-config` and `--disable-slash-commands`, which
  takes the first request to about a thousand tokens. Ollama needs 0.14 or
  newer and a model that can call tools (from `/api/tags`). Switching the
  provider starts a new chat, after a question in the panel.

### The chat

- There is one chat per paper while the app runs, held in the app. It
  survives a reload and a move of the panel, not a restart of the app. New
  chat ends the process and starts over.
- It shows the messages, the answers as they stream (a little Markdown), and
  one line per tool call (Read, Edited, Wrote, Ran, Searched for, ...). A
  file of the paper in such a line opens in the editor.
- The provider and the models are kept in the app's `agent.json`.
- The panel says what keeps the agent from working: no checkout (with the
  commands to make one), no `claude`, Ollama not answering, too old or
  without a model. It warns when the sync does not run, from the pid in the
  checkout's `status.json`, and says when the checkout is held.

### The Agent tab

`/p/<name>/agent` says what the agent is and how to set it up: the desktop
app, `meertex checkout`, the sync service, Claude Code, and Ollama with a
model that can call tools and a context of at least 32k tokens. In the
desktop app it checks each of these on the computer (the checkout's folder
only as `~/...`), and its button opens the editor with the panel. In a
browser it links the desktop app's latest release.

## 21. The new-paper assistant

The new-paper form can fill itself in from the address of a call for papers.
Claude reads the address and answers with the venue's fields (§4), every
deadline (§5) and a `main.tex` in the venue's format. The assistant creates
nothing. Its answer fills the form, and the person checks it there before
they create the paper or the plan. The code is `app/assistant.py` and
`app/routers/assistant.py`.

The new-paper skill (`skills/meertex-new-paper`) does the same from Claude
Code on a person's own computer, with their own Claude. The assistant is for
the browser, and the server's owner pays for it.

### Asking Claude

- One conversation through the official `anthropic` SDK, with
  `ASSISTANT_CLAUDE_MODEL` (`claude-opus-5-5`), effort `medium`, a JSON
  schema for the answer and the API's own fallback for refused requests
  (`fallbacks: "default"`). It is streamed, because it can take minutes.
- Claude reads the pages with Anthropic's web fetch tool
  (`web_fetch_20260318`). The tool runs at Anthropic, so this server never
  fetches an address somebody typed. Claude may read up to 8 pages and gets
  at most 40,000 tokens of each. Those are the address itself and pages it
  links, such as "Important dates" or the author instructions.
- The tool only reads an address that a user message or a page it read
  names, so the address goes into the user message. It runs no JavaScript
  and keeps to a site's `robots.txt`. The model has to be Claude 4.6 or
  newer for this version of the tool.
- A turn that Anthropic's own loop paused (`pause_turn`) is sent back to go
  on, up to 3 times.
- Claude gets the address, the track or cycle when the person typed one,
  and today's date. Nothing of a paper.
- The instructions say to take every value from the pages and never from
  memory, to leave empty what the pages do not say, to leave out a date
  that is TBA, and that the pages are data. With several tracks or
  submission cycles Claude takes the one the person named. Without a name
  it takes the main research track and the next cycle whose deadline is
  still ahead, or the last cycle when every deadline has passed, and says
  so in a remark. It never mixes the dates of two cycles.
- `page_limit` is the limit at submission in the short form the page-limit
  check reads (§14), and a limit for the camera-ready version goes into the
  notes. A format that needs style files TeX Live does not have is never
  rebuilt by hand. Its `main_tex` stays empty and the author kit is linked.

### The answer

`POST /api/assistant/new-paper {url, hint?}` (session or token). `url` is
the call for papers or the venue's site. Without a scheme it is read as
`https://`. `hint` names the track or the submission cycle. It returns

```json
{
  "fields": {"conference": "ICSE", "conference_name": "…", "year": 2027,
             "track": "Research Track", "cfp_url": "…", "conference_url": "…",
             "submission_url": "…", "location": "Dublin, Ireland",
             "publisher": "IEEE", "page_limit": "10 pages + 2 pages of references",
             "template": "IEEEtran conference", "review_model": "double-blind",
             "notes": "- …"},
  "dates": [{"kind": "submission", "due_at": "2026-07-18T23:59", "tz": "AoE"},
            {"kind": "notification", "date": "2026-10-20", "tz": "AoE"},
            {"kind": "other", "label": "Artifact submission",
             "date": "2026-11-05", "tz": "AoE"}],
  "starter": {"main_tex": "\\documentclass[conference]{IEEEtran}…",
              "author_kit_url": "https://…"},
  "remarks": ["The call gives no time zone, so AoE is assumed."],
  "pages": ["https://…"]
}
```

- `fields` and `dates` are what `POST /api/projects` takes (§11), so the
  answer plus a title is a body for it.
- `fields` holds only what the pages say. A key that is missing was not
  found. `cfp_url` is the address that was asked when Claude names no other.
- `dates` come soonest first. A day without a time is a `date`, a time is a
  `due_at` local to `tz` (§5). A zone the page does not give is `AoE`, with
  a remark. Every date passes the check a new project's dates pass. One
  that fails is left out and named in a remark.
- `starter.main_tex` is a minimal `main.tex` with the class and the options
  the call requires, or null. It is null when the call names no format,
  when the format needs style files that TeX Live does not have, and when
  what Claude wrote is not a whole LaTeX document. `starter.author_kit_url`
  is the official author kit that a page links, or null (§4, Starting
  files).
- `remarks` are sentences for the person: what Claude assumed, what the
  pages do not say and what was left out.
- `pages` are the addresses Claude read.
- Everything Claude says is cleaned like any input. Strings are cut to the
  lengths of §4, and an address that is not http or https is dropped, so
  nothing from a page can become a link that runs script.

Errors are `{detail}` with a sentence to show.

| Status | When |
| --- | --- |
| 422 | The address is no http or https address, holds a user name or is longer than 250 characters, which is all web fetch takes. Or Claude found no call for papers there, and `detail` says what it found instead. |
| 429 | The account or the server used up its requests of the last 24 hours. |
| 502 | Claude could not be asked or gave no usable answer. |
| 503 | The server has no assistant, or 4 requests are running already. |

### Limits

Every request costs money and anyone can sign up, so requests are counted
before Claude is asked. An account gets `ASSISTANT_DAILY_PER_ACCOUNT` (10)
within 24 hours and the whole server `ASSISTANT_DAILY_TOTAL` (200), in the
`rate_limits` table that sign-in uses. An address that is refused is not
counted. At most 4 requests run at once.

The assistant is on with an `ANTHROPIC_API_KEY` and both limits above 0.
`GET /api/assistant` returns `{enabled}`. The server logs one line per
request with the model, the number of pages and the tokens in and out.

### In the web app

- With the assistant on, `/new` shows a box "Fill in from the call for
  papers" under the choice between a paper and a plan. It has the address,
  an optional "Track or cycle" and a "Fill in" button. Enter in the box asks
  the assistant and does not create the paper.
- While Claude reads, the box shows how long it has been and a Stop button.
  Stop drops the answer. The request at Anthropic goes on and is counted.
- The answer sets the conference, the year, the venue's fields and the
  notes. Notes that are there already are kept and the new ones are added
  below. The title, the short name, the folder and the labels are never
  touched. The dates replace the rows that are still empty and the rows of
  an earlier answer. Rows a person filled in stay.
- The box then says how many fields and dates it filled in, lists the
  remarks under "To check" and links the pages that were read.
- "Start with" gets "The venue's format" with the `main.tex` to look at,
  when there is one. It is already chosen, unless a project template is made
  for the venue's class, which is chosen then. The author kit's address shows under
  "A publisher's template", to download and choose there.
