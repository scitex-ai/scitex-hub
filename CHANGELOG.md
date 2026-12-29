# Changelog

All notable changes to SciTeX Hub (formerly `scitex-cloud`, renamed in
v0.18.0) will be documented in this file. Pre-v0.18.0 entries below
intentionally retain the historical "SciTeX Cloud" / `scitex_cloud`
names — they describe real releases under that name and are preserved
verbatim. See [ADR-0001](docs/adr/0001-rename-scitex-cloud-to-scitex-hub.md).

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Alt+F no longer leaves the page while you type in a field, code editor or terminal. The shortcut help
  now lists the pane keys, Ctrl+U and Ctrl+K, and no longer lists Alt+C or Alt+T to Tools, which did nothing.

### Changed

- `deployment/docker/docker-compose.yml` has no database password of its own. Without
  `SCITEX_HUB_POSTGRES_PASSWORD` in the settings file nothing starts, and Compose says what to set.
- Production refuses to start with a password or key from an example or a default
  (`config/settings/_known_passwords.py`, hashes only).
- The documentation and the sample configuration use example names and addresses. Notes on single
  servers live with their operators. `docs/DEV_VS_NAS.md` is `docs/DEV_VS_PRODUCTION.md` now, and the
  SLURM cluster files are examples (`*.example`).
- `make stop-all` stops a staging instance too. It reported it as stopped without looking.
- The environment of user programs keeps the image's telemetry opt-out (`ORT_DISABLE_TELEMETRY=1`).

### Added

- `SCITEX_HUB_CONSOLE_ENABLED` decides whether a server offers terminals and SciTeX Workspaces. It is off unless
  a server's settings turn it on, whatever images or schedulers are there; the development settings turn it on. A
  self-hosted server with terminals must set it to `true` for the web process and the terminal broker.
- `SCITEX_HUB_REMOTE_TERMINALS_ENABLED` does the same for terminals on people's own computers over ssh: off unless
  set to `true`. That ssh now has no escape character and no forwarding, whatever its version allows.
- A terminal or Workspace starts only under the person's own compute account on a server that several people use.
- The page of a person's app is shown in a frame of its own, as data: `{{ name }}` becomes the value the app's
  program returned, template tags are not run. The program runs in its author's workspace, for its author
  only. A published app shows the page of its approved commit. Belongs together with the `scitex-sdk` version
  whose starter writes such a page: with an older one a new app shows a sentence instead of its page.
- Skills to read and to take along (`/docs/skills/`): the packages, the pages of the chosen package, and the
  text of the chosen page beside them, also for pages inside folders. A whole skill or all skills come as
  one file, every page also as plain text (`.md` in place of the last slash). No account is needed. Only
  packages named in the setting `PUBLIC_SKILL_PACKAGES` are shown.
- For people and AI agents who meet SciTeX for the first time: a page "Start here", every page of the
  documentation as text (`/docs/index.md`, `/docs/<name>.md`), and `/llms.txt` says first what SciTeX is
  and what to read. The head of every page names `/llms.txt`, and the sitemap lists the documentation.
- When the month's computing time is used up, the message says since when, until which day and what still
  works, in the reader's language and by plan: a person on the free plan was told to raise a cap that the free
  plan does not have. A program gets the day as `starts_again` and need not ask again before it.
- At that point files inside the included storage can still be saved: only new sessions and runs wait. Text
  that somebody was writing could not be saved before.
- Administrators of a site, and the accounts named in `SCITEX_HUB_SPEND_NEVER_STOPPED_ACCOUNTS`, are counted
  but never stopped by its monthly limits. Their Spend controls page says so.
- On the free plan the warnings come at 50 and 80 % of the free computing time, not only when it is used up.
- When somebody else's plan stops a run, the hint names what lifts it on that plan, and when.
- A service or a job whose end was never recorded no longer counts on until the end of the month.
- The chat says where a question goes for every listed AI that runs outside the Hub, not only for free
  messages, and a free message says that an outside company answers it. The label beside an AI is about
  files now ("may get public files only"): the bare "[public]" read as if the chat were public.
- The status page says how many days were measured and how much of that time the site could be reached,
  and no longer claims that no incidents were reported: nobody kept such a list.
- A large AI in the chat gets a few tools, the same in every message, and `find_tools` for the others: it
  says what it wants to do and reads the 3 to 8 tools that fit, then runs one with `use_tool`. It was sent 57 to
  96 descriptions before, another choice for every message, so nothing of a request could be cached.
  Permissions, confirmations and the log are those of the real tool. An AI with a small limit keeps its four
  steps. `SCITEX_HUB_ASSISTANT_FIND_TOOLS=false` brings the old choice back.
- The same for AI assistants over MCP, at `/api/v1/mcp/few`: a few tools, `find_tools`, `use_reading_tool`
  (it refuses a tool that changes something) and `use_tool`. `/api/v1/mcp` lists every tool as before.
- An assistant that signs in with OAuth gets the short list of tools too, at `/api/v1/mcp/few/auth`.
- The chat keeps how much of each request the AI provider read from its prompt cache, where the provider
  says so; `hub.assistant-months.get` sums it (`cached_tokens` of `cache_known_for_tokens`).
- Every operation says what it is about, what it needs and makes (claim, file, run, script, figure ...: the
  words of Clew's graph), whom a change reaches, whether it can be undone and what it costs: in
  `catalog.json`, `/llms.txt` and the API reference. The search reads the same facts.
- The landing page can open as one story, in one of two orders. `SCITEX_HUB_LANDING_STORY=why-first`:
  why a number needs its data, how Clew leads back to them (the labyrinth), a real screen of the
  example paper, the tools as one cloth, where it runs, and how to start. `labyrinth` opens with the
  labyrinth. Off by default. Prices, legal texts and the footer stay as they are.
- The page of an organisation lists the organisation's projects and those of its members that the viewer
  can open. The page of starred projects and the numbers of projects beside people's names follow the same
  rule (`Project.objects.for_user`), and so does starring.
  `SCITEX_HUB_LANDING_FILM_JA` and `SCITEX_HUB_LANDING_FILM_EN` name a short film for the first order.
- An app is told what the person is in the project (view, comment, edit, manage or owner) and whether
  the account is a guest. An app can show guests less than members, for example no drafts. Who may
  write is decided as before.
- A first piece of research works with the free AI in the chat, asked in a person's own words: compare the
  groups of a table (with the figure), write the results into the paper, make the PDF, ask where a number
  comes from. The Hub calculates (scitex-stats, FigRecipe) in a recorded run and writes the answer from the
  result, so every number is a calculated one. The paragraph in the paper is made of registered numbers
  only, and one sentence takes it out again. This works with the free messages (one message per request,
  whatever happens inside) and with a listed AI that has a small limit. A clear order needs no AI, so nothing
  is sent to one, and it works while the AI service is busy.
- The results paragraph is Japanese for a person who writes Japanese, and 「段落を英語にして」 or
  「日本語に直して」 rewrites it. 「rt_ms は反応時間（ミリ秒）にして」 or 「control は通常睡眠」 changes the name
  shown in the paragraph, the figure and later answers. The data file and the registered numbers stay.
  Both work in one message with another order, and without an AI.
- Title and authors of the paper are set by one sentence (「タイトルは…。著者は…（所属）」), and as long as
  they are the sample, the answer after a PDF says so. Only words the person wrote are used.
- The origin of a number is said in the person's words first (which table, group and rows), with a link to
  its place in the paper and the time on his clock; the paths stand below.
- The conversation goes along when the assistant opens a page of a project. Before, it was empty there. A
  file added a second time with the paper clip keeps its name.
- A comparison always says which rows it did not use and why, and which rows have a remark, in the
  answer, in the results file and in the paragraph. The results are also saved as a table for Excel,
  and Japanese names are readable in the results file. Means get one more digit when a reader who
  subtracts them would not get the difference that stands there.
- A question about a result (which rows, which test and why, is it significant) is answered from the
  result, without calculating again. Digits in the name of a sample, a date or 「5 % 水準」 are no longer
  taken for a number to trace, and 「図は PNG か PDF で」 no longer opens the paper.
- 「戻して」 brings the results paragraph back after it was removed or changed, and the answer to a removal
  says so. When a sentence changed nothing, or a wish could not be met, the answer says that instead of
  "I wrote this paragraph".
- Every number of that paragraph is linked with its source in the PDF and in Live Paper. Before, the
  digits were typed, and Live Paper found none of them. A paragraph written before is linked once it is
  written again.
- An AI without tools for the page is no longer told to call one, and an answer refused for that or for
  the provider's limit is asked for once more by itself. A page without a project means the last one used.
- A file added with the paper clip becomes a file of the project (`data/`). Without an open project the
  only or last one is used, or a private one is made. Numbers typed or pasted into the message are read as
  a table.
- The person's own files do not go to an AI that may not receive them, and neither do the results: the
  person reads the answer, the AI is told only that it was shown.
- The role "Manage" does what its name says: whoever has it opens the project settings, invites and
  removes people, changes roles, publishes, hides and deletes the project, with the same checks and
  confirmations as the owner. Never the owner's place: the owner, and others who manage, are changed
  only by the owner. Guests cannot manage. Renaming, copying, the link to GitHub, compute and
  everything of the owner's account stay with the owner. Members who had this role before get these
  rights.
- The owner gets a mail when somebody else publishes, hides or deletes the project, and each such act
  is recorded with who did it.
- Members can be removed, and can leave, in the project settings. An open invitation can be cancelled
  there; the button did nothing before. Deleting there asks for the typed name on the server too.
- An AI connected over MCP reads a small text file: `hub.files.get` answers its text (up to 64 KiB)
  in `content`, or says in `content_note` why there is none. Addresses of files, uploads and exports
  are complete now, with the site's name.
- The form for an API key offers three ready choices, read only, assistant and everything. The single
  permissions are one more choice, with names that say what they are.
  The words for the assistant say nothing about money: such a key may calculate, which uses credit.
- The other language is one press away in the header of every page, signed in or not.
- An API that no app of this site ships can be kept to an audience by the name of its package
  (`manage.py app_audience grant <package>`).
- An API call or MCP tool that fails says whose fault it was (`fault`: `server` or `caller`). When it
  was ours, nothing is charged and `message` is a sentence to pass on. `charged` says for every error,
  and for every finished compute job, whether it cost something, and `charged_usd` how much. A PDF
  compile over its time and one over its size have a code each. A waiting
  time is given only where it is known. An exception answers this way too, never as an HTML page.
- Nothing is charged or counted for what a fault of ours ended: a call that ends in a 5xx, a compute
  job whose node or record was lost, a notebook that never started, and a PDF compile whose worker
  stopped (its price is given back, for callers who do not ask again too).
- A paused or expired API key is told apart from a wrong one (`api.key_paused`, `api.key_expired`).
- `/llms.txt` and the API guide say how to withdraw a key and how to make an empty project.
- Files and whole folders are added where the file list is: "Add files" and "Add a folder" above the
  list and in its right-click menu, by dropping them on the list, in the "Add file" menu of the
  repository view and on the "Upload files" page. Names that are taken are asked about, as before.
- Text files are edited and saved in the file viewer by whoever may change the project. A file that
  changed meanwhile is not saved over, and unsaved changes are not dropped without a question. Files
  that are no text say that they can be downloaded or replaced, and offer both.
- "Download ZIP" of a public project needs no account (`SCITEX_HUB_QUOTA_PUBLIC_ARCHIVE_GB`, 1 by
  default). A large project says its size first, and where there is no ZIP the page says why.
- The new-project page says that an existing paper can be brought in. `/new/bring/` leads there, in
  one place, and the project's first page offers it, too.
- The public example paper compares two groups with a statistical test: made-up seedlings under two
  lamps, Welch's t test, the difference with its confidence interval, and a figure. A reader can
  follow the p-value from the text to the table and to the script that made the table up.
  `/demo/` now says that the highlighted numbers are registered, not that every number is.
  Run `manage.py create_showcase_project` once to bring the project up to date.
- A role between viewing and editing: comment. It may open issues, comment on issues, pull requests
  and the Live Paper, and write in a review. It changes no files, runs no apps and gets no AI. It is
  offered in the project settings, for members and for guests. Viewing alone no longer includes
  writing comments. Members (and open invitations to members) with reading rights become comment
  members, so nobody who could comment loses it. Public projects take comments from everybody
  signed in, as before.
- The owner of a project changes the role of a member or a guest in the project settings: view,
  comment, edit or manage (guests: up to edit). It is saved at once, and the page says what each role
  may do. Until now the menu next to a member changed nothing. A guest's end date stays as it is.
- Pasting files into a project and setting up its SciTeX folders ask for the right to edit.
- Somebody invited to a project with reading rights can open the pages of an app there, not only its
  files: looking only, in that project, for as long as the invitation lasts. An app has to declare it
  (`"look_only": true` in its manifest) and the deployment to name it (`SCITEX_HUB_LOOK_ONLY_APPS`,
  empty by default).
- The AI works in a project from the right to edit on. For somebody who may only view it, the chat
  says so and offers no steps there; until now it could read the project's files for them.
- Signed-out visitors can ask the AI on `/demo/`: 3 questions a day for one address and 200 for
  all of them, out of the money and caps of the free messages. The address itself is not stored.
  Off by default (`SCITEX_VISITOR_QUESTIONS_ENABLED`).
- A deployment can offer its own model to named users while everybody else keeps asking with their
  own key (`SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE`).
- Production can reach our own model on another host through one ssh forward that only the Hub's
  containers see (compose profile `model-path`).
- The public Live Paper and `/demo/` have limits of their own: 300 and 60 requests a
  minute for one address (`SCITEX_HUB_RATE_PUBLIC_LIVE_PAPER_REQUESTS`,
  `SCITEX_HUB_RATE_PUBLIC_GUIDED_DEMO_REQUESTS`) instead of 30, which three visitors
  behind one address used up. Over the limit the page says when to try again;
  `Retry-After` is the real wait now, no longer 0.
- `manage.py create_showcase_project` makes the public example paper that `/demo/`
  shows, under the deployment's own account (`scitex/example-paper`, the new default of
  `SCITEX_HUB_SHOWCASE_PROJECT`). Its files ship with the Hub; nothing is computed.
- Uploads do not replace a file without asking. The page asks once for all files:
  Replace, Keep both or Cancel. The API answers 409 with the names and takes
  `on_conflict` (`refuse`, `replace`, `keep_both`). `/api/v1/hub/uploads` and
  FileVault take it too; there `replace` stays the default. The file API changes
  nothing inside `.git`.
- "Start over, keep my sources" in a project's file pane: takes away what the apps
  made and keeps everything else. The dialog names what goes and what stays;
  published things go only when ticked. It can be brought back for 30 days and does
  not count as storage meanwhile. Off by default
  (`SCITEX_HUB_PROJECT_START_OVER_ENABLED`).
- Errors in plain words, in English and Japanese: when a commit, push, pull or
  another action fails, the page says what to do. Paths and addresses of the
  server, the text of an exception and what Git wrote go to the log only.
- Japanese everywhere: the texts that stayed English on Japanese pages (project
  settings, file pages, invitations, workspace, tools, API pages, chat pane and
  the messages after saving a setting) are translated, and a test stops a new text without
  Japanese. Legal and price texts wait for approval.
- Passkeys (fingerprint, face or screen lock): add, name and remove them in the
  settings, sign in without a user name and password, and use them as the
  second step after a password.
- Keys (API tokens, private keys) do not get into public projects: a save, a commit
  or making a project public is stopped and says where the key stands. In a private
  project it is saved and the owner gets one mail.
- The same for `git push`: Gitea can ask the Hub about every push before it accepts
  it. One switch for development and production, `SCITEX_HUB_PUSH_CHECK_ENABLED`
  (off by default; `deployment/docker/common/docs/GITEA_SETUP.md`).
- Virus scan of project files with your own ClamAV server: new and changed files, a
  portion every ten minutes. A file with a finding opens only for the project's
  members, and the owner gets one mail. Off by default
  (`SCITEX_HUB_FILE_SCAN_ENABLED`, `SCITEX_SECURITY_CLAMD`).
- ClamAV as an optional service of the development and production compose files
  (`COMPOSE_PROFILES=clamav`; `deployment/docker/common/docs/FILE_SCAN_SETUP.md`).
- The virus scan reads every project again with new signatures once in 30 days
  (`SCITEX_HUB_FILE_SCAN_AGAIN_DAYS`). The project page tells its members how many
  files were too large for it, and the mail about a finding tells the owner of a
  public project that the Git server still gives the file out, and what to do.
- AI chat: "Can act" / "Conversation only" in the pane's bar. It is the setting of
  AI Providers, stored in the account, so it holds on every device; also at
  `/api/v1/hub/assistant-settings/me`.
- AI chat: images can be pasted into every message box, and are shrunk in the browser
  to fit the request. The pane says why when an image cannot be attached or sent.
- Notifications on a device (Web Push, no store account): allow, test and
  remove them in the settings. First use: an administrator is told that a
  request waits on the keeper's approval page (off by default).

### Changed

- `/status/` and `/server-status/` lead to the status page that stands outside the Hub, in the reader's
  language. They measured something else and gave another figure for the same days. Administrators keep
  `/server-status/`. Another deployment names its own page with `SCITEX_HUB_STATUS_PAGE_URL`; without one
  it keeps the pages of the Hub.
- The first login in the terminal downloads nothing any more. It installed Node.js, Claude Code, Codex,
  Gemini and `agents` into the person's home. In a home made earlier the step is switched off, and nothing
  that was installed is removed. Whoever wants such a program installs it (documentation: Agents). A Hub
  can keep the old way with `SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS=true`.
- With an API key, who can see a project and which AI may receive a file are changed only by a key with full
  rights ("Everything"), or on the site. Other keys are told so. The same holds for submitting an app over
  `/api/apps/submit/` (a `publish` key still may). A key without the permission for keys revokes only itself.
  Scripts that publish a project, create a public one or set grades with a narrower key get 403
  `hub.full_rights_needed`: give them a key with full rights, or do this step on the site.
- The assistant in the chat asks before it creates a public project and before it changes a file's grade.
- A new paper is made from the template in the installed scitex-writer (2.60.0 or newer), so creating a
  "Minimal" project asks nothing of GitHub and always matches the engine. The Hub no longer keeps a copy of
  that template: `SCITEX_WRITER_TEMPLATE_MIRROR*` and `refresh_writer_template_mirror` are gone.
  `SCITEX_WRITER_TEMPLATE_BRANCH` has no default any more. Remove `SCITEX_WRITER_TEMPLATE_BRANCH=main` from
  an existing environment file: a branch named there is still cloned from GitHub for every new paper.
- The copy of the "Full" project template has settings of its own (`SCITEX_HUB_TEMPLATE_CACHE_DIR`,
  `_ENABLED`, `_REFRESH_SECONDS`, `_MAX_AGE_SECONDS`) and `manage.py refresh_template_cache`.
- AI chat with a model of our own: an answer that was only thinking is asked for once more, and the
  pane says so. If nothing comes again, the sentence no longer blames the length of the question.
- An answer of an assistant model of our own may be 16384 tokens long instead of 8192:
  of 624 answers to hard questions, 597 instead of 560 were right.
- The account pages have the usual menu at the top right; signing out is inside it, no longer
  a button at the top.
- A project made by the assistant or the API (`hub.projects.create`) is the same as one
  made on the page: folders, example files, repository. `template` (`minimal`, `research`,
  `blank`) and `samples` choose otherwise; `blank` is what the API made before. The answer
  names the address of the project in an app (`app_url_template`).
- The assistant knows the user's date, time and time zone.
- Pages no longer send the developers' HTML comments to visitors; the notes stay in
  the templates as Django comments.
- When the AI or a program in the workspace wants to press a button or fill in a field
  on a page, the page asks you first and names the button, or the field and the text.
  Fields for passwords, codes, payments and typed confirmations are left to you.
- Page steps open pages of the Hub only. `eval_js` (Python, `scitex-hub context eval`,
  the MCP tool `onsite_eval_js` and its address) is removed.
- **Self-hosted Hubs with their own plugin apps:** an installed package no longer
  appears as an app by itself. Add its `scitex.apps` name to
  `SCITEX_HUB_OFFERED_APPS` (comma-separated). The log names every app held back.
- The page that approves the keeper's requests has the look of the account pages and
  says which account is signed in and which code it asks for.
- AI chat beside an app: the text takes the whole width with the buttons below it, and
  the open conversation is a tab with its name and a delete button.
- AI chat: deleting a conversation asks first. While an answer is running, a new chat,
  a delete and a change of conversation do nothing.

### Fixed

- The filter field of the documentation is in the reader's language. The
  line numbers beside code on the skills pages have no table lines around them.
- The AI Setup page (`/ai-setup/skills/`, no account needed) listed the skills of every installed package. It
  shows what `/docs/skills/` shows now: only packages named in `PUBLIC_SKILL_PACKAGES`, without the hidden
  texts. A package that is new on the server stays unseen on both pages until it is named there.
- The page shown while the server restarts notices that it is back: it asked an address that does not
  exist. Its status link works during an outage, too.
- `/api/public-status/` says "no answer" or "slow or incomplete" for a check that failed; the details are in
  the server's log.
- The status readings say "not visible from here" for Docker where the Hub may not see it, not "down".
- An app's entry in the store belongs to its author and its project, whichever way the app is submitted.
  A name that is not available is said in one sentence.
- The paper on a project's page: the time of its PDF is the reader's own and was that of UTC, the PDF looks
  like a link, and a phone shows that line too.
- The terminal reads the person's own `~/proj/dotfiles` again (`bashrc`, `vimrc`, `gitconfig` ...). In a
  home made since 22 December it read none of them.
- The welcome of the terminal no longer tells to start AI programs that are not installed.
- A visitor gets "not found" for every address of a hidden file, also with `tree/` in it.
- A notebook, a terminal or a short program of a project starts only with the project folder that was
  checked for it. The host helper (`deployment/host-setup/jupyter-helper`) must be installed again on the
  machine for this; its settings stay as they are.
- Pages of a skill that lie in a folder answered "not found", although the list of skills linked to them.
- The file list of a folder is Japanese for a Japanese reader, also "No commit message".
- Opening any page of a project you work in (a mailed link to a file, a folder, the issues, the Live Paper)
  makes it the current project, so the next page is about the same one. It was the project chosen earlier. A
  second open tab, a frame, a download or a page that loads itself again changes nothing, and a public project
  you only visit does not become the current one.
- The chat's own page names the project a question is about, as the chat panel does, and works with it. Without
  a project in the address it worked with none.
- A person who opens an app with a project that is not available gets the site's page, also when the browser
  uses the site's service worker: it was a line of JSON.
- The test report of the example paper says that the interval is that of the difference of the means. It stood
  after Cohen's d, as if it were that of d. The analysis ran again with scitex-stats 1.4.2, all numbers are the same.
- The list of changed files names the first file in full. Its first letter was cut off.
- Committing without a message, or without staged files, says what is missing. It ended in an error.
- Files and folders whose name starts with a dot are for the members of a project, guests included, in every
  place: the file list, folder pages, the ZIP, comparisons, commits and histories. A visitor of a public
  project saw names in some of them that led nowhere. One line says that there are such files.
- A guest who may edit changes no hidden files, however it is done (saving, uploading, renaming, moving,
  copying, deleting, discarding), except the text, the references and the figures of the paper.
- The address of a file without `blob/`, as a link in a README has it, leads to the file. It ended in an
  error page.
- A project's page shows its paper at the top: the title, the last PDF of the whole with its date, said to
  be older than the text when it is, and "Open the manuscript". The members of the project see it, guests
  too, but a guest account without the way into Writer, which it does not open.
- A guest with the role "Edit" can save in the file editor; the button was refused. The role says what such
  a guest can change, and the sharing page says who is a collaborator and who is a guest.
- With a spending cap of $0, calls stopped at once on a plan billed by use, although the month's credit was
  not used up. They run while credit is left; then the answer names the cap. `charged_usd` counts what a call
  takes from the credit and, up to the cap, on top of it.
- The terminal starts again for a person whose `bashrc` holds a character that is not UTF-8.
- The monthly spending cap limits only what comes on top of the credit. On a plan billed by use, a cap of
  $0 stopped every call at once, although the month's credit was not used up. Calls now run while credit is
  left and then stop with a sentence that names the cap. A call that began with the last of the credit runs
  to its end; what it costs beyond credit and cap is not charged, and `charged_usd` no longer counts it.
- A tool group switched off on the MCP Tools page is off in the terminal's Claude Code too. It was left
  out of the configuration, which means on. The switch for plotting covers FigRecipe's tools.
- `cap_reached` is true only when the spending cap stops calls, no longer for every free account. New
  sentences about what calls cost and what the cap limits wait behind `SCITEX_HUB_MONEY_TEXTS_V2_ENABLED`
  (off); until then every page says what it said before.
- The API and MCP answer programs in the language of `Accept-Language`, in English without it. On a
  Japanese deployment plan names and descriptions came in Japanese to everybody.
- An MCP call without the id it needs names the missing argument instead of "not found". A mistyped key
  over MCP is told where keys are made.
- `hub.capabilities.get` says why it gives less text than was asked for, and leaves out only the topic that
  may not be shown. Lines are cut at a word.
- A search for papers of certain years answers no paper known to be of another year, whichever
  database found it.
- The answer about a claim holds no web address of a machine inside the service.
- What a `file_id` is, the second step of an upload (`PUT` the bytes) and which grade counts for a file in
  a folder are said where they are needed. The API guide has a statistics example that runs, and a BibTeX
  example that comes back with its abstract.
- Japanese: a claim of a paper is 「主張」 everywhere. Two places called it 「クレーム」, a complaint.
- A new project in an account that holds as many as it may: the form keeps what was typed, says in the
  reader's language what to do, and links to the list of projects.
- An app opened in a project that is still being made goes on as soon as the project is ready. The waiting
  page had the whole page of the app made only to ask, and waited for ever for an answer that did not come.
  After 20 seconds it says what is going on.
- The file list of a project names the last change of folders, of files with a Japanese name and of
  everything inside a folder. They said "No commit message". A file in no commit is said to be so, the date
  is in the reader's language, and a project without a history has no empty columns.
- A name in backticks in a README is shown as it is written: `analyze_sample_out` lost its underscores.
- A public project offers a visitor no tab that leads to the sign-in page: "Review" is for people with an
  account, "Settings" for those who manage the project. The marks that say which AI may receive a file are
  for the people who work in the project; to a visitor they looked like locks.
- Where files are chosen, the page says what becomes of a manuscript: Word files, LaTeX files and a ZIP
  cannot be read in yet, their text can be pasted into Writer, and a button leads there. The same is said
  beside a Word file that is there already. As soon as the installed Writer takes such files over
  (`scitex_writer.migration.PAPER_SUFFIXES`), the import is offered instead.
- A project's page has a button "Write a paper", also after files were added.
- The Hub asks for scitex-stats 1.4.2, and production names that version exactly instead of taking the newest of
  the day. Versions up to 1.3.0 gave some wrong p-values and stars: Tukey and Games-Howell after an ANOVA, the
  two-way ANOVA with groups of different size, the repeated-measures ANOVA with three or more conditions, and
  the normality test an AI can call.
- The chat said "PDF · done" when no PDF had been made. Now it counts as failed, with the first real
  error in one line. Opening a file whose text the AI may not get is no longer shown as done.
- The chat no longer says that a number was "confirmed" when no step read or calculated anything.
- When the AI service stops in the middle, the steps that ran stay on the screen, with what was made.
- People invited to a project see the papers an app made there: Live Paper opens them by folder and
  project, for guests too. The project menu names a guest's project, and the AI pane suggests steps
  only to who may run them.
- Signing up: the page for the code says to which address the mail went and from which sender, to
  look into the spam folder, and offers in one place to send it again, to correct the address (the
  rest of the sign-up stays), to go on with Google instead, and from the second code on to write to
  us with the reason filled in. When our mail server refuses mail, the page says so.
- One press sends one mail. A second press of the form or of "Send again" within a minute sent a
  second one, and its code made the first one useless. A code that still works is now sent again
  instead of being replaced, so every mail holds the right one (`SCITEX_HUB_RATE_SIGNUP_RESEND_WAIT`).
- The sign-up form refuses a domain that receives no mail (`SCITEX_HUB_SIGNUP_MAIL_DOMAIN_CHECK`,
  one DNS question of 2 seconds at most, and no refusal when DNS does not answer) and asks about near misses of the large
  providers: "Did you mean ...?". A user name that is taken is said on the form.
- Somebody who began to sign up by e-mail and then comes with Google and the same address, which
  Google has verified, is signed in to that one account. The password of the unfinished sign-up is
  dropped, since nobody had proven the address.
- No mail is sent to an address that cannot exist (`example.com`, `.invalid`, `.local` and the like):
  every mail goes through one backend of the Hub, which hands the others to
  `SCITEX_HUB_EMAIL_BACKEND`. It also writes the `Message-ID` with the sender's domain.
- The mail with a code is short, has the code in the subject, one link and a clean text part.
- The fields and buttons of the sign-up, sign-in, password and code pages stand in one line.
- Changing the address of an account: "Send again" sends the code. It did nothing.
- The buttons of a question in a dialog work: Replace, Keep both and Cancel for a name that is taken,
  and the display settings of the start page. Pressing them did nothing.
- The file list says what became of an upload, a rename or a delete. The message was sent nowhere.
- The dock no longer covers the end of a page on a wide screen: a page that scrolls has room after its
  last line, and FigRecipe ends above the dock.
- What a visitor without an account met on the public pages:
  - The history page of a file printed template code. Tags broken over two lines are joined in 19
    templates, and a test reads all of them as Django does.
  - A project without a Git history says so. History and Blame are offered only where there is one, and
    a Git command no longer answers about the Hub's own repository. Blame works for every project with
    a history, not only for some.
  - The Clone panel was a white block with an empty address below the first page. The address comes with
    the project now; a project without a repository says that there is nothing to clone.
  - Import / Export held eight entries that did nothing. Download ZIP stands in their place. Links to
    pages of branches and tags that never existed are gone, and "Add file" is for who may edit.
  - The last part of a file's path no longer leads to "None".
  - The provenance picture says why it is red, the demo shows the hash its data were recorded under,
    About and Open source no longer say that results are reproduced, Publications shows no numbers
    nobody can check, and Docs and API stand in the menu of the first page.
- Opening an app that needs a project without having one leads to the page for the first project,
  which says so in one line and opens that app afterwards. Until now Writer and FigRecipe answered
  an error and Clew and Live Paper stayed empty. With projects but none chosen, the list of
  projects comes first. A `?project=` that is not available is a 404 page for a person and JSON
  for a program. The app's manifest decides whether it needs a project.
- The API documents, the key form and the MCP tools list what the caller can use. Compute jobs are
  offered only where the deployment runs them, and an API kept to an audience is listed for that
  audience only and answers nobody else over MCP either, as over REST.
- The answers of a claim check name places inside the project only.
- The API guide and `/llms.txt` no longer ask every POST for an `Idempotency-Key`: only a call that
  changes something needs one.
- The documentation and the search no longer offer pages that have moved. One page, "Web API and
  MCP: connect your own AI", holds the steps with this site's own MCP address, and old links open it.
- The MCP settings say that their switches are for the Console and lead an outside AI to the API keys.
- The API key page shows its times in the reader's own time zone, and says when a key was deleted,
  paused or activated.
- The documentation of the hosted MCP server names the address that takes a user's API key
  (`/api/v1/mcp`, on the deployment the page is read on). It named `/mcp`, which is for operators
  only and refused every user's key. The Python example runs as written.
- The notice with a new API key can be read in light mode.
- A signed-in person whom an app refuses meets a page inside the site that says the app is not open
  for this account yet and leads back to Home, instead of a bare 403.
- Every page and call of an organisation's project opens under the organisation's address
  (`/<organisation>/<project>/`), the one that lists and links give: the settings, pull requests,
  commits and the editing of files answered "not found" there. Apps and the API take the same
  address in `?project=`, and an old name of a renamed project leads on from there, too. When two
  members use one name in an organisation, the older project has the address.
- Old addresses and the ones people type lead to the page: `/accounts/login/`, `/accounts/signup/`
  and `/login/`, `/signup/`, `/register/` to signing in and up, `/help/` to the documentation,
  `/support/` to the contact page. They answered "not found".
- The first page of the documentation begins with a researcher's way through the Hub; what is for
  programs, agents and developers comes after it.
- The settings menu calls the billing page "Billing", as the page itself does.
- The list of projects and the page of a project say whether it is private or public (a lock or a
  globe beside the name).
- Markdown files of a project read like on any other page: lines that were only wrapped in the
  source are one paragraph, list item or quote again. Each line stood as a paragraph of its own.
- The documentation about SSH says what the SSH login does: a registered key opens a shell. It
  described passwords, `ssh-copy-id`, file copies and editor connections, which are refused, and an
  address that means the reader's own computer. The "Code" menu of a project shows a member their
  own name to sign in with, not the owner's.
- The Hub says when the code the assistant writes is not checked: at the start (log, `manage.py check`)
  when the packages' lint rules do not load together, and in the log when a Workspace cannot run it.
- The charts of the AI usage page wait for their turn to draw: matplotlib keeps its settings once per
  process, and two people's figures could have mixed.
- Who is at work in a manuscript is shown between the members of the project, also when it is public.
- The production image holds exactly the versions of our packages that a release was tested with; an
  upgrade step could lift them. FigRecipe 0.56.4 and scitex-sdk 0.5.36.
- Somebody who may only read a project no longer writes a file into it by looking at its Clew
  records. A project that no run has touched yet is set up by somebody who may edit it.
- AI chat: a step that breaks off with an internal error tells the AI the kind of error and that
  part of the work may be done, so it says so instead of just repeating the step.
- "New file" in the console with a name that is taken leaves the file that is there as it is and says
  so. It saved an empty text under that name.
- The contact and services forms tell people from programs that fill in every form: a field nobody
  sees and a signed note of when the page was opened. No puzzle, and nobody else is asked. What looks
  automated is kept and marked in the admin list, without a mail; the text stays in the form. The mail
  about an inquiry no longer carries the address of the admin pages.
- Live Paper opens the papers that apps registered, the newest first, for readers of the project
  who may open the app that made them. Public pages and guests still get only a placed paper.
- The AI that opens a small text file gets its text, after the file's grade is checked, instead of a
  signed address it cannot follow.
- The AI knows with the next question which files and settings its earlier steps in the project
  worked with, so "the bars of that figure in red" is drawn from the same table. Names only, out of
  the Hub's own record, and only for an AI whose clearance allows it.
- The note at the chat input (answers may contain errors; where a free message goes) can be read:
  the welcome view has it too, and the dock keeps off the whole input block.
- A question to our own model that meets a change of its engine (502 or 503) waits for it within
  `wait_through_gap_seconds`; an answer cut by the change is asked for once more. Same model only.
- A free message the provider refuses for too many requests costs nothing: the question is given
  back and no money is booked. The message says so plainly and leads to the own key.
- The model names offered with an own key work: `litellm>=1.115.0`, older ones do not know them.
- After the last free AI message of a day the pane and the chat page lead to the own API key and say
  in how many hours there are new ones. No plan is offered there: none includes messages.
- The AI setup page offers current models of each provider.
- A project somebody may not see is answered like one that does not exist, by every page and API of
  a project (one rule, `LikeNoneMiddleware`; one test asks every address).
- Every access check counts a time-limited membership until it ends (`Project.has_member`).
- Answers without a `Cache-Control` of their own are `private, no-cache`, from Django and from the
  production nginx.
- Beside a project's own pages (files, issues, reviews), the assistant works in that project
  and no longer in the one used last.
- Lists and checks all count a time-limited membership of a project until it expires, and no
  longer (one shared rule, `member_of_q`).
- Adding an authenticator app on an iPhone can be finished: the page says what to press in the
  Passwords app, the password is not asked again when it takes more than five minutes, and
  a code that has just changed still counts.
- A review ticket is resolved or reopened by whoever opened it, or by the project's owner
  signed in themselves; the paper's authors reply and mark it addressed. The ordinary
  issue page and its calls follow the same rule, and only the reviewer edits the text of
  a finding. Needs scitex-agentic-journal 0.5.0.
- Sixteen texts of Scholar and Writer that were in English on Japanese pages are in Japanese.
- An assistant model of our own can have a limit for its thinking (`"thinking_tokens"` of its
  entry), so that the thinking never uses up the whole answer.
- The review page of a project opens with all tickets, is in Japanese on Japanese pages, and
  a ticket shows who marked it addressed, resolved it or opened it again, and when.
- An issue's page shows its history: who closed or reopened it, changed its title, label,
  milestone or assignee, and when. It is in Japanese on Japanese pages.
- The issue pages and calls answer 404 to everybody without access to the project, and
  an issue's author can edit it only while they have access.
- Saving a label or a milestone no longer ends on an error page.
- Two issues created at the same moment get two numbers; one of them failed.
- The buttons that promise a paper that verifies itself do so only when the deployment
  has one to show; otherwise they lead to the demo videos and say so.
- A public example paper compares its source files with their recorded hashes for
  signed-out readers too.
- The steps beside the example paper on `/demo/` are in Japanese on the Japanese site.
- The MCP tool `project_switch` sends its page step in the right form.
- File names, titles and messages are shown as text on every page. Addresses that come
  from a terminal, the chat or a file open when they are web addresses or pages of
  this site; other kinds are shown as text.
- Discarding a change, an app's files and a project's environment record stay inside
  the project's folder.
- An authenticator app on the same phone can be set up with one tap; the setup key
  can be copied and stays the same when the page loads again. Fields for
  6 digits show six boxes.
- A new project's manuscript has its main file again: the server's git could not
  finish a partial clone, so folders arrived and the files beside them not.
- The assistant's steps have plain names instead of tool names, it calls the button
  that waits for a yes by its text, and a guest's invitation is in Japanese too.
- A half-written message in the chat survives a reload of the page, and the page
  of a project being set up no longer reloads every three seconds.
- A project's header no longer says "0 Branches, 0 Tags" where it does not know
  the numbers.
- The Git server no longer refuses visitors and clones while crawlers walk every
  file of every old commit: old versions of files need sign-in, the current code
  stays open.
- AI chat: a reply that gives values as read from a material, when nothing was read,
  is no longer shown as an answer. The AI is asked once to read the material; if the
  values still stand nowhere, the pane says that they were not read from it.
- AI chat with one's own AI key, and the free chat: the same check. The reply is
  replaced at once, without a second request to the AI; with one's own key, single
  numbers without a source are named under it.
- AI chat: a rough number somewhere in the instructions ("1") no longer passes as the
  source of an exact one (1.35), and values read from an attached image are left alone.
- The Hub's containers switch off the usage reports that onnxruntime sends to
  Microsoft by default (`ORT_DISABLE_TELEMETRY=1`).
- Development containers clean up finished processes (`init: true`).
- The AI finds a file it asks for by name: listing the path of one file returns that
  file instead of "not found".
- The file tree's menu and the ends of the AI's steps are in the page's language.
- The loading screen is light on a light page.
- After an update, a page no longer shows an old style sheet or script from the
  browser's cache.
- Review tickets and their replies show formatted text (headings, quotes, lists)
  instead of the Markdown marks, through the sanitising renderer of user content.
- Bind the mounted Scholar library to Hub's persistent per-user directory for
  both reads and imports. Reuse the existing library service's path policy
  without initializing storage during listing; retain login gating and reject
  unsafe owner path components before resolving a directory.
- On a phone the AI chat is closed on every page until you open it, and its button
  stands beside the dock's instead of over the text. What you chose on a wide screen
  stays as it was.
- Review tickets are listed in the order they were opened, their lists show bullets and
  numbers, and the date of the review reads the same in every language.
- Project pages on a phone: no empty space between the project's name, the buttons and
  the tabs.
- `/search/` answers again, for everybody: it asked for fields that no longer exist. It
  shows only people whose profile is public. In the header's search, Enter opens the
  highlighted result.
- The documentation overview links only to package pages and skills that are there, and
  no longer shows notes meant for developers.
- `/apps/clew/` leads a visitor to the sign-in page like the other apps.
- The guide videos no longer show their captions twice.
- `/security/` shows no "last verified" date, which was set by hand, and its cards are in
  Japanese on the Japanese page.
- `/releases/` shows the versions installed on the server and marks the notes up to
  February 2026 as an archive. Numbers without a source are gone.
- The contact page uses the same address as every other page. The About page shows its
  philosophy once. The demo page links to the repository of the Writer.
- Old addresses of the console no longer end in a server error: `editor/` leads to the
  console, `pricing/` to the prices. A test opens every address of the Hub that needs no
  argument, signed in and signed out, and accepts no server error.
- `/api-keys/` leads to the API keys in the account settings. The address of a sign-in
  provider that is not set up answers 404.

### Removed

- Unused modules of the console, the public pages and the app platform that nothing
  imported. A test keeps `apps` and `config` free of undefined names (ruff F821).
- The console's old pages for jobs, notebooks, environments, workflows, analysis,
  visualizations, templates and features. Their addresses say that the page no longer
  exists and lead to the console.

## [0.22.0b1] - 2026-12-17

First beta-numbered release (production release 14). The production image runs
Python 3.12 with Django 6.0.11 and pins scitex-writer 2.53.1, scitex-hpc
0.10.2, scitex-template 0.7.13 and scitex-session 0.8.1. The entries below,
down to 0.22.0a8, ship in this release.

### Added

- Writer compiles Japanese manuscripts in both Hub images.
  `deployment/docker/writer-compile-tools.apt` adds `latex-cjk-common` and
  `latex-cjk-japanese-wadalab` (pdfLaTeX + CJKutf8), `fonts-noto-cjk`
  (XeLaTeX with the Noto CJK JP fonts Writer's article layouts name), and
  `texlive-lang-cjk`, `texlive-lang-chinese` and `fonts-ipaexfont` (XeLaTeX +
  xeCJK). The dev and prod smoke tests compile a Japanese document each way,
  so an image that cannot do it fails the build.

- Clew claims through the API (scitex-clew 0.62.0): `clew.claims.list`,
  `clew.claims.get`, `clew.claims.create` and `clew.claims.validate` (Clew's
  verify, with each claim's outcome, exit code and evidence state), at
  `/api/v1/clew/claims` and as MCP tools `clew_claims_*`. Added to the
  operation allowlist; the Hub imports nothing from Clew.

### Fixed

- Clearing the cache no longer signs every user out. Sessions lived only in
  the default Redis cache, and Django's `cache.clear()` empties the whole
  Redis database, so one `cache.clear()` in a script signed everyone out (it
  happened on dev). Sessions now persist in the database
  (`SESSION_ENGINE = cached_db`); Redis only speeds up reads, under its own
  `sessions` cache alias on Redis database 3 (override with
  `SCITEX_HUB_REDIS_SESSIONS_URL`). Without Redis the hub keeps the plain
  database engine. Expired session rows are deleted daily at 03:00 JST by
  the `clear-expired-sessions` beat task (`manage.py clearsessions`). A test
  now fails when application code calls `clear()` on the default cache.

  **Deploy note:** the switch signs every user out once, because existing
  sessions exist only in the old cache and are not read by the new engine.
  Announce it with the release. No migration is needed (`django_session`
  already exists; `django.contrib.sessions` was always installed).

- A new project's starter analysis no longer stalls on a busy server. Every
  `@stx.session` run synced the whole machine's disks when it started
  (scitex-session before 0.8.1), so the starter run could pass its 180 s
  limit and the project opened without its sample figure and claims. The Hub
  now requires scitex-session 0.8.1.
- A stopped workspace stays stopped. Opening any Hub page after the idle
  stop, Stop or "Delete workspace" restarted the (billed) workspace: the Hub
  shell reconnects its terminal on every page, and a terminal that connected
  started the environment. A terminal now only attaches to a running
  workspace; on a stopped one it says so and offers Start (project terminal:
  a Start button; AI panel console: press Enter). Only the user's Start, the
  stopped terminal's Start, Restart after a session ended, or an SSH login
  start it. A session that ended by itself (time limit, node failure) is no
  longer restarted automatically; the terminal offers Restart.
- Settings > API keys offers every admitted operation's scope, grouped by
  package, so a key can get exactly the access a tool needs (e.g.
  `hub:spend-caps:write`, `clew:claims:write`) instead of full access. The
  checkboxes and the server's allowlist are one list derived from the
  admitted-operation catalogue (the source of `/llms.txt`): the page offered
  `scholar:bibtex-entries:write` while the server refused it as unknown. The
  operator-only `mcp` grant is offered to, and accepted from, staff only; a
  crafted POST of it by any other account is refused.
- Every API operation that takes a project accepts each identifier
  `hub.projects.create` returns: `id` (`owner~slug`), `uid` (`prj_<hex>`) and
  `handle` (`owner/slug`). Before, `?project=` on hub files, uploads,
  artifact openers and live-paper operations accepted only the handle. One
  parser (`project_scope.project_lookup`) serves them all; access is
  unchanged. `DELETE /api/v1/hub/projects/{id}` takes any of the three as
  `confirm`. An unknown project, or another user's private one, is 404
  `api.unknown_project` (RFC 9457) naming the parameter and the accepted
  forms, instead of `api.not_found` "not found".

### Added

- The Hub opts in each leaf API operation it serves:
  `SCITEX_API_ENABLED_OPERATIONS` (config/settings/settings_api_tier.py)
  lists the exact operation ids (datasets, figrecipe, Live Paper, Scholar
  search and BibTeX enrichment, the SDK skills index, statistics, Writer
  compile). Default deny (scitex-sdk >= 0.5.24): an operation a leaf
  declares but the list does not name is a 404 on `/api/v1/`, is not a
  hosted MCP tool and is not in the catalogue, so a new leaf release never
  widens the public API by itself. A deployment may add ids with
  `SCITEX_HUB_API_ENABLED_OPERATIONS` (comma-separated). The Hub's own
  `hub.*` operations are not affected.

- Tenant Clew stores follow Clew schema upgrades at deploy time.
  `manage.py migrate_tenant_stores` adds newly declared fields to every
  tenant store as the store owner (scitex-dev `migrate_stores`, now
  required at >= 0.72.0). Every dev and prod entrypoint runs it after
  `manage.py migrate` and before serving; a store it cannot migrate stops
  the boot. Before this, Clew 0.55's `claims_rows.source_references` broke
  the Writer compile on existing projects until the column was added by
  hand.

- Project copy: the owner of a project can give an account (or themselves,
  as `<name>-copy`) a private copy from Settings → Copy to…. The copy has
  every branch and tag, every working-tree file (uncommitted edits,
  `data/`, Live Paper bundles) and no collaborators; the source is only
  read. The target's project and storage quotas are checked against the
  full size first; symlinks leaving the project and nested repository data
  are left out and listed. Progress shows on a status page; each copy is
  recorded (`ProjectCopy`).

- Dock favorites: the dock is a 4-column grid, and apps a user pins
  (Add to Favorites in an app's menu on Home) fill a second row above the
  dock apps, up to four, saved per user on the server. A long-press or
  right-click on a favorite in the dock unpins it.
- Account switching from the header menu between accounts a person has
  linked on the new Linked accounts page (`/auth/accounts/`). Linking needs
  both accounts' passwords (and a second factor when an account has one); a
  password change ends the link; switching is a CSRF-protected POST that
  rotates the session and is written to an audit log
  (`AccountSwitchEvent`); staff and superuser accounts are never entered
  without their password.

### Changed

- The dock holds four apps per row (was five).

- Review tickets (Agentic Journal) now run on `scitex-agentic-journal`'s
  `open_review` domain (>=0.4.0): ticket types, statuses, who may open,
  reply, address and resolve, claim checks, agent/human attribution and
  submissions are decided there. The hub keeps the screens, the API and the
  storage on its issue tables (`HubReviewStore`); endpoints and answers are
  unchanged. The hub checks open-review contract 1.0 at startup and refuses
  to start against a leaf that does not offer it.

### Security

- Staff and superuser accounts must use TOTP two-factor authentication
  (`allauth.mfa`: TOTP and recovery codes). A staff session with no device is
  sent to enrolment before it can reach any other page. Once enrolled, the
  hub's sign-in page asks for the code before the session is logged in. The
  Django admin refuses (403) any staff session that has not completed MFA in
  that session. 2FA stays optional for other accounts, and once they enable it
  sign-in asks for the code. Deploy: install the `django-allauth[mfa]` extra
  and run `migrate` (allauth's `mfa_authenticator` table). See
  [docs/security/staff-two-factor.md](docs/security/staff-two-factor.md).

### Fixed

- The `scitex-hub` client talks to the v1 API. `project list/get/create/
  update/delete` (CLI, Python API and local MCP tools) call
  `/api/v1/hub/projects` with the API key as a Bearer token, an
  `Idempotency-Key` on writes and cursor pagination; they used
  `/api/v1/projects/`, which answers 404. A refusal prints the server's
  problem (`HTTP 401 api.unauthenticated: ...`). `account whoami` reads
  `/api/v1/hub/users/me` and shows the email. Projects created through the
  API can be app projects (`is_app`, `app_category`). A test holds every
  operation the client calls against the server's descriptor.
- One default server for every command: `https://scitex.ai`, overridable by
  `--url`/`--server`, `SCITEX_HUB_URL` or the config key `hub.url`.
  `workspace`, `app list/submit` and `sdk` defaulted to `localhost:8000` or
  `127.0.0.1:8000`, and the config example to `scitex-hub.com`.

- A new "SciTeX Minimal" project's sample claim traces back to its data.
  The starter is now scitex-template's starter pipeline: `data/sample.csv`,
  its config and `scripts/analyze_sample.py`, one `@stx.session` run that
  draws the figure, saves a summary and registers the abstract's two numbers
  as claims. At creation the Hub runs it once, as a normal Python run in the
  project bound to the project's own Clew store (minimal environment: the
  store DSN and scope, no Hub settings). In the Live Paper the numbers
  (`\vclaim`) are then "Supported by evidence", with the graph
  data/sample.csv -> run -> results/sample_summary.json. Without a project
  store nothing runs and the abstract keeps plain numbers. The static
  figure and abstract payloads are gone; the figure comes from the run.

- The Recommended "SciTeX Minimal" template creates the project again
  (#1273). Gitea's post_save clone seeded the generic Writer structure into
  the new project's path, and the template step then refused that path as
  "already exists"; only the research template was exempt. Every template
  creation now flags the clone as the template's, the scaffold is written into
  it and published to the repository, like the research template.
- A failed creation leaves nothing behind (#1274): the row, its Gitea
  repository and the working tree are removed on every failure path
  (unexpected exceptions included), and `/new/` comes back with the name,
  description, visibility and tab the user chose and the reason. A folder at
  the target path that no project owns is moved aside to
  `data/users/<owner>/.project-leftovers/` before creating, and the name check
  reports it (`"leftover": true`) instead of calling the name simply free.
- `/new/` shows a progress panel with elapsed seconds while the creation runs,
  says so when it runs long, and blocks a second submit; the git calls in the
  creation path are time-bounded.
- New CI workflow `project-create-every-template` creates a project from every
  tab `/new/` offers against a throwaway Gitea
  (`scripts/testing/start_test_gitea.sh`) and the released template packages,
  on every PR and nightly, so a template cannot silently break again.

### Changed

- Outgoing mail follows the per-purpose routing policy of 2026-11-27
  (docs/ops/mail-routing.md). Django error mail (`ADMINS`/`MANAGERS`) and the
  site-down, recovery and flood alarms go to `dev@scitex.ai` instead of the
  operator's personal inbox; override with `SCITEX_HUB_ADMINS`,
  `SCITEX_HUB_MANAGERS` and `SCITEX_HUB_HEALTH_NOTIFICATION_RECIPIENT`.
  `SERVER_EMAIL` and `DEFAULT_FROM_EMAIL` are explicit settings
  (`no-reply@scitex.ai`; `SCITEX_HUB_SERVER_EMAIL`,
  `SCITEX_HUB_DEFAULT_FROM_EMAIL`) rather than the SMTP login.
- The same error subject is mailed at most once per hour across all workers:
  the repeat window moved from per-process memory to the shared cache, ids in
  the message are folded, and the window defaults to 3600 s
  (`SCITEX_HUB_ADMIN_MAIL_REPEAT_WINDOW_SECONDS`).

### Added

- Spend controls at Settings > Spend controls (`apps/infra/spend_app`). Each account has a
  monthly usage cap in USD (default and maximum per plan from the price catalog's
  `spend_cap`), alerts at 50/80/100 % in-app and by email, and a hard stop at 100 %:
  new terminals, services and jobs are refused with a link to raise the cap, running
  work gets a grace window and is then stopped, and storage turns read-only (never
  deleted). Failed Stripe payments get a grace period with reminders, then the account
  is restricted (read-only, no new compute). Cancelling within 30 days bills actual
  usage only (Stripe test mode). Interactive terminals auto-stop after 30 idle
  minutes. Usage is read through a `UsageSource` interface that the usage ledger
  (#1232) will implement; until then every figure is labelled provisional.
  `spend_cap` is an enforcement-only catalog attribute: `pricing.py` validates its
  shape (`default_usd` <= `max_usd`, USD per billing cycle) and never prints it on
  /pricing/, /services/ or /tokushoho/. `public_app/pricing.py` is split into
  `pricing_format` / `pricing_attributes` / `pricing_metered` / `pricing_comparison`
  / `pricing_fx`, re-exported unchanged.
- The SLURM, storage and project quotas in `config/settings/quotas.py` (with
  per-user `UserQuota` overrides) are now enforced at job submission, uploads and
  project creation.

- Dataset app at `/apps/dataset/` (#1226): scitex-dataset[server] >= 0.15.0 is
  mounted through the generic `scitex.apps` plugin mount (no hub-side views).
  Project members list datasets with size and SHA-256, maintainers upload or
  register a path/URL, non-members get 404; provenance (which scripts read a
  dataset) comes from installed providers via the leaf's versioned contract.

### Fixed

- The site dock renders collapsed to its grip pill by default, so it no longer sits open
  over the middle of every page. A tap on the pill opens it, and that choice is remembered
  per device.

- Apply the selected research scaffold to new Full projects after the Gitea
  clone, retain its Git identity, and publish the populated project. Refuse
  existing research contents and report template failures instead of silently
  creating an empty project.

- Record issue events with the model's `user` field. Creating, editing,
  closing, reopening, assigning, labelling and milestoning an issue passed
  `actor=` to `IssueEvent` and answered HTTP 500 after the change was saved.
  Reopen now passes the acting user to `Issue.reopen`, and close/reopen no
  longer record a second event on top of the one the model method records.

## [0.22.0a8] - 2026-11-12

### Changed

- Adopt the qualified public Config 0.3.8, Dev 0.62.26, SDK 0.3.24,
  Cards 0.56.23 and FigRecipe 0.44.7 releases across the runtime and
  development profiles. FigRecipe includes the source-bound frontend and
  rendered-token CSRF handling needed with HttpOnly cookies.

### Fixed

- Keep the gateway SSH host identity in persistent private state across
  container starts. Refuse unsafe paths and preserve existing key ownership
  and permissions instead of replacing identity during startup.
- Upload browser console diagnostics only when Django advertises the
  DEBUG-only upload endpoint. Retain local console history without issuing
  requests to an unavailable production endpoint.


## [0.22.0a7] - 2026-11-09

### Changed

- Require the qualified public `scitex-dev` 0.62.20 and `scitex-scholar`
  1.29.2 releases. Preserve normal dependency resolution and the image's
  complete runtime-capability checks.

### Security

- Restrict the mobile settings selector to its original local destinations.
  Reject external URLs and changed or injected options, mount handlers once,
  and keep the ordinary settings links visible until the enhancement is ready.

- Use the shared API-key scope policy in Scholar authentication, accepting
  explicit wildcard keys while still requiring every requested permission.

- Confine Scholar bibliography saves to the selected project using directory
  descriptors and no-follow file opens. Sanitize citation-derived filenames and
  reject directory symlinks before bibliography/Writer-link initialization can
  write to their targets. Bound UTF-8 filename bytes so long Unicode metadata
  remains within filesystem limits.
- Reject Scholar API keys owned by disabled accounts and evaluate expiring keys
  with Django's timezone-aware clock instead of an invalid model-field call.

### Fixed

- Materialize the reviewed project vocabulary link as a private regular file
  during image construction. Keep the canonical source resource and the
  constructor's symbolic-link refusal; do not alter mounted runtime config.

- Refresh the shipped documentation from the selected source instead of
  retaining the 0.18.1 HTML. Validate its version and documented help routes,
  correct canonical CLI examples, and keep Sphinx build caches outside the
  distributed HTML tree. Track the public source-link and theme assets so
  a fresh Git build has the same inputs as the maintainer's working tree.

- Stop documentation qualification when its complete dependency installation
  fails. Keep the standalone audit corpus pinned to the declared Dev floor.

- Ship the existing Hub CLI vocabulary in its package namespace, so installed
  consumers can discover the same domain nouns and verbs used by source
  audits. Keep one canonical resource through the relative project link.

- Reconcile the stable/development histories without restoring retired app
  wrappers or visitor runtime. Retain host-label collision and startup-role
  regression coverage through the current metadata and tenancy contracts.

- Reject keys belonging to inactive accounts in the shared API-key validator.
  Apply expiry, account and scope checks to HTTP MCP authentication; the complete
  host MCP server requires an active platform operator with `mcp` or `*` scope.
  Report authentication-store failures as unavailable rather than invalid keys.
- Remove name-based anonymous execution grants from the generic MCP REST bridge.
  All generic tools require an active operator with `api` or `*` key scope;
  public metadata stays readable and advertises the execution requirements.
- Discover mounted MCP tools through protocol metadata and execute them through
  FastMCP's public client. REST calls retain schema validation, middleware and
  existing access/exclusion policies without requiring a private function handle.
- Build the documentation tool catalog from the same protocol schemas. Missing
  providers report errors rather than appearing as an empty inventory. Require
  FastMCP 2.14.5 or newer for the validated client/result interface.
- Exclude agent and container operations from the generic MCP REST bridge;
  host execution and lifecycle operations require dedicated control-plane
  authorization.

## [0.22.0a6] - 2026-11-06

### Changed

- Preserve the approved landing-page repository tabs and planned beta pricing
  heading in the release source.
- Require FigRecipe 0.44.4 (safe recipe-data links), SDK 0.3.23, Dev 0.62.16
  and logging 0.2.5 in the refreshed application dependency cohort.
- Run the tag publisher through the same full PostgreSQL, frontend and three
  Python-version matrix as pull requests, using the existing self-hosted pool.

### Fixed

- Defer development workspace npm installation until source peers are mounted,
  synchronize existing dependency directories and refuse failed installs or
  bundle builds, including when an earlier manifest remains. Supply
  npm 11 in the image and a source override for the legacy frontend peer.

- Keep blocked optional analytics scripts from triggering the application-load
  error banner. Required scripts, stylesheets and authentication resources
  continue to show recoverable errors.

- Remove global SLURM cleanup from development app startup. Starting web or
  worker roles no longer cancels completing jobs or resets scheduler node states.

- Render workspace module error labels as escaped text and keep template parser
  diagnostics out of browser responses. Authorized application HTML continues to
  render through Django's normal template engine.

## [0.22.0a5] - 2026-11-04

### Fixed

- Keep password-reset URLs out of application logs. Trailing slashes previously
  caused the URL redaction to retain the credential. Verify successful and failed
  delivery attempts with fake credentials and a mocked mail transport.

- Resolve header API documentation ownership for explicitly mounted views through
  the actual callable, installed file record and unique registered Docs provider;
  retain unknown/ambiguous states without adding launcher entries or endpoints.
- Label CLI documentation examples as Bash and keep API guidance and mobile
  controls readable in both themes.
- Measure parked Celery worker connections by their actual backend PIDs in
  regression tests, excluding unrelated session closures and retaining strict
  clean/leaky and receiver-disconnected controls.

## [0.22.0a4] - 2026-11-04

- Compose browser Docs and Web API reference pages from public Dev documentation
  providers and SDK inert Web declarations. Preserve ambiguous/missing states,
  normalize owner-filtered URLs, and stop advertising unverified legacy examples.
- Read installed leaf guidance through an exact owner/namespace/name, requiring
  Dev0.62.11 owner-scoped reads; preserve global ambiguity and refuse old-reader
  fallbacks. Share SDK export resolution between Vite and Vitest.
- Supply route-agnostic SDK header documentation URLs from registered GUI owners;
  fingerprint Writer's SDK header assets and retain leaf/project controls.
- Admit raw package documentation only for a unique registered provider (plus the
  existing explicit Hub bundled-docs alias), retaining artifact containment checks.

## [0.22.0a3] - 2026-11-03

### Fixed

- Prepare image-owned data, configuration and runtime defaults at build time,
  after package installation and import checks. Nested private mounts therefore
  retain an application-accessible parent without runtime ownership repair.
- Require constructor metadata checks and the complete root bootstrap against
  synthetic private tmpfs mounts during the image build, without network access.
  Preserve the runtime guard and private mounted ownership, modes and content.

## [0.22.0a2] - 2026-11-03

Unpublished candidate; its immutable tag is retained. Publication stopped before
package build when actual staging cold boot exposed an inaccessible image-owned
`/app/data` parent with a nested users mount. The build-time constructor correction
is included in `0.22.0a3`; the runtime privacy guard remains unchanged.

### Fixed

- Preserve existing user-data and configuration ownership and permissions during
  container startup. Create missing directories privately; initialize inaccessible
  empty root-owned mount roots without touching existing files. Require an
  explicit operator repair for inaccessible existing data.

## [0.22.0a1] - 2026-11-03

Unpublished candidate; its immutable tag is retained. Publication stopped before
package build when deployment admission exposed the startup permission issue
fixed in `0.22.0a2`.

### Fixed

- Require Scholar 1.29.1, whose SDK-owned favicon resolves correctly with the
  production static manifest, and refresh the image dependency-resolution input.
- Refuse debug mode for image-only baked deployments so native app pages use
  the qualified frontend instead of development-server scripts.
- Use the production health endpoint and measured staging readiness grace;
  document starting the web role before background roles to avoid migration races.
- Restrict PWA caching to explicitly public static assets and remove the legacy
  cache, preventing private page/API replies from being replayed across accounts.

## [0.22.0a0] - 2026-11-03

Alpha preview; the distribution and tag use the canonical PEP 440 spelling
`0.22.0a0` / `v0.22.0a0` (the product label is “0.22.0-alpha”).

### Added
- Current application screenshots with category/app tabs, captured-version
  labels, accessible keyboard navigation, and pausable gallery rotation.
- Guarded, explicit MNIST Writer sample preparation from the computed example
  provenance, preserving authored sections and bibliography.

### Changed
- Read the global header version and description from installed `scitex-hub`
  distribution metadata in both development and production.
- Declare the native GUI plugin dependency closure, including SDK 0.3.19,
  Cards 0.56.22, and FigRecipe 0.44.1; check the final image dependency graph.
- Bake the production frontend from installed-release Git tags and verified
  public SDK wheel inputs. Verify and publish the complete Vite closure after
  collectstatic without startup Git/npm activity or deleting older hashed chunks.
- Align mounted application headers, scope capabilities, theme controls, and
  viewport frames through shared SDK contracts.
- Show Cloud alpha status and a research-workflow landing page with installation
  instructions and verified screenshot provenance.
- Require the complete declared release test dependencies; reject mismatched
  tag/package versions before tests or builds. Alpha GitHub releases are marked
  prereleases. Post-publication branch synchronization opens an ordinary PR.

### Fixed

- Set explicit permissions on production startup scripts, utilities and policy
  inputs, and verify those protected paths alongside installed dependencies.
- Resolve the retained runtime capabilities into one compiled dependency closure,
  removing obsolete cache-only helpers while preserving scientific packages and
  verifying every retained capability before the final image checks.
- Refuse cyclic plugin home paths consistently on Python 3.13 while preserving
  owned workspaces that have not been created yet.
- Replace the shared build's exact Monaco-vendored sanitizer module with an
  isolated patched instance, preserving markdown hover and hook behavior.
- Keep chat diagrams in inert SVG images and sanitize interactive Clew diagrams
  without losing node selection or status colors. Use one patched DOMPurify
  release for bundled and legacy-global consumers, and render errors as text.

- Limit workspace sidebar overrides to the Hub-owned outer panes, preserving
  nested app sidebars such as Cards Details and keeping its Board visible.

- Preserve native submission for explicit GET forms, including read-only Storage
  calculations and move planning. Implicit-method legacy forms remain guarded,
  and JS-driven form owners can still cancel their own submissions.

- Move the minimized launcher pill away from overlapping focused controls, just
  like the expanded launcher, without reserving page space. Floating launchers
  keep their selected position. Before focus, the pill remains an overlay.

- Keep launcher focus avoidance scoped to actionable controls. When a tab switch
  leaves focus on the page body or a structural panel, clear the temporary shift
  so the launcher returns to its anchor instead of covering the graph.

## [0.20.0a2] - 2026-09-17

Second follow-up alpha for the signed-in-only SciTeX application platform.

### Added
- Added the staff-only internal demo catalog for persistent development videos.
- Added shared launcher overlay, app tour/help, and host-version UI contracts.

### Changed
- Updated the production leaf train to scitex-ui 0.23.0, FigRecipe 0.34.8,
  and SciTeX Writer 2.43.6.
- Made mobile panes gesture-safe by default and PDF fit-width content-aware.

### Fixed
- Removed active-DOM HTML parsing from AI-chat media rendering and isolated
  generated Mermaid/Graphviz SVG in inert image contexts.
- Reserved internal routes from username classification and restored environment
  settings coverage after the demo integration.
- Made FigRecipe report unfaithful recorder fallback, unknown style keys, and
  removed artists; made Writer PDF provenance name the code that compiled it.

## [0.20.0a1] - 2026-09-17

First follow-up alpha for the signed-in-only SciTeX application platform.

### Added
- Routed development Scholar searches to the NAS-03 local Crossref and OpenAlex
  corpora so local data remains the normal fast path.

### Changed
- Replaced screenshot visitor fixtures with provisioned registered-user projects
  and Writer workspaces.
- Preserved project links while canonicalizing installed application identities.

### Fixed
- Prevented the floating Chat panel from recursively embedding a second Hub shell
  when opening AI-provider settings; navigation is now same-origin, top-level,
  recoverable, and rejects untrusted frames.
- Reconciled deterministic test and UI baseline drift exposed by the
  signed-in-only migration.

### Removed
- Removed the visitor pool, guest/shared execution identities, anonymous storage
  migration, visitor workers, boot lifecycle, public surfaces, and remaining
  visitor-only tests.

## [0.20.0-alpha] - 2026-09-15

Alpha release train for the unified SciTeX application platform.

### Added
- Unified SciTeX SDK guidance for `scitex-app` and `scitex-ui` in the App Store.
- User-customizable launcher app names, icons, and colors with iPhone-style
  edit-mode uninstall controls.
- Canonical Hub version/date-time metadata and standardized browser tab titles.

### Changed
- Standardized the responsive header, hamburger menu, project-app identity,
  and launcher/dock interaction across desktop and mobile.
- Canonicalized My Projects and Public Projects internal identities and routes.
- Made My Projects the single user-facing entry to project files.

### Removed
- Retired the Slides app and removed Mail and Screen Recorder placeholders.
- Removed stale Discovery, Files, Tools, and retired app entries from user-facing
  launcher and App Store surfaces.

## [0.19.0] - 2026-07-17

Rolls up ~200 commits since v0.18.2. Headline: the visitor pool became a
self-healing system, the celery worker stall was root-caused and cured,
and the launcher/apps received their first product-polish wave.

### Added
- Visitor-slot probation: allocation grants a short provisional lease and
  the first heartbeat promotes it, so crawlers can no longer squat slots;
  sessions now extend on activity instead of hard-expiring mid-work (#380)
- End-to-end celery queue-liveness watchdog (beacon task + healthcheck on
  stamp freshness) plus a boot-persistent autoheal service that actually
  restarts unhealthy workers (#382, #386)
- Dedicated worker for the security-critical visitor re-clean queue (#378)
- iPhone-home launcher experience: curated tile order, long-press jiggle,
  drag-reorder with travel animation, horizontal paging clear of the dock,
  touch-enabled reorder on iOS (#352, #353, #354, #358, #360, #361, #365)
- Storage as a real plugin app with launcher tile (#359, #362)
- Managed openalex-local API service beside crossref (#375, #376)
- Environment-coloured favicons + unified tab titles (#357); dev preview
  stack that runs beside prod on one host (#356)
- JWT bearer middleware, API keys on DRF endpoints, /me token endpoint
  (#268, #271, #272, #273)
- Visitor banner names the visitor (#NNN) and states the honest
  activity-based lifetime from the live constants (#383)

### Fixed
- The visitor read-only saga, end to end: allocation starts the idle clock
  (#377), boot no longer swallows a dead SLURM (#373), `make status`
  reports the real allocatable gate (#374), re-cleans routed to their own
  queue (#348), broker DB mismatch (#337), wipe verified on recycle (#335)
- Celery prefork stall: root-caused to the pool's ack path; the vis worker
  now runs the threads pool, with tini restored as PID 1, fair dispatch,
  and the broker stack pinned below the 5.6 regression line
  (#379, #381, #384, #385)
- Content-hashed static URLs — devices no longer run month-old CSS against
  fresh JS (#366)
- Launcher sidebar: default pins seeded for real users (#371) but never
  for the shared visitor-pool accounts (#389); app tiles show the real
  installed package version via a single source of truth (#350, #363)
- Scholar and Storage desktop polish: restored per-app accent colours,
  dead login links, catalog drift, stale greens and a 502-line dead
  stylesheet (#387, #388)
- Prod deploy safety: compose aborts on missing secrets instead of
  building blank-password containers (#372); prod-scoped compose env
  sourcing (#334, #240)

### Security
- Visitor container instance + home wiped and verified on slot recycle
  (#335); read-only visitors default-deny writes (#333); prod secrets
  required at compose parse time (#372); world-writable env files
  hardened and the SCITEX_CLOUD_→SCITEX_HUB_ rename completed

## [0.18.1] - 2026-06-01

### Added
- Absorbed the umbrella cloud helpers, project `_mcp`, and skills into the
  package (umbrella-thinning Phase A, #181).
- [ADR-0002](docs/adr/0002-scitex-django-apps-and-config-standard.md): the
  SciTeX Django "apps and config" app-layout standard.

### Changed
- `scitex_cloud` -> `scitex_hub` rename with a deprecation shim so the old
  import path fails loudly with a pointer to the new package (Phase 1).
- Dependency pins follow ADR-0002 §5 `>=` floors for the umbrella peers
  (`scitex>=2.29.3`, `scitex-app>=0.2.8`, `scitex-config>=0.3.6`,
  `scitex-session>=0.1.6`, `scitex-dev>=0.15.0`); `scitex-session` is now
  declared directly to work around the 2.29.x umbrella session-extra gap.
- `SCITEX_CLOUD_*` environment variables are accepted as a back-compat
  alias of `SCITEX_HUB_*`.

### Fixed
- Headless release gate: browser/E2E flags dropped from the global pytest
  `addopts`; E2E tests are marked `@pytest.mark.e2e` and guarded by an
  autouse conftest fixture, so `pytest tests/ -x` runs headless by default
  (#184, #185).
- `writer_app` migration ordering and assorted gate-3 failures surfaced by
  the apps/config standardization (accounts, project, scholar, llm,
  apps/workspace, public-misc buckets).
- `APIKey.key_prefix` made high-entropy to stop UNIQUE-constraint
  collisions.
- Audit gate honors `skip_rules` for the PA / § backlog.
- CI installs `[all,dev]` (not the removed `[django]`/`[test]`/`[docs]`
  sub-extras) and includes `pytest-cov` so the Codecov matrix runs.

## [0.18.0] - 2026-05-23

### Renamed (BREAKING)
- **Project**: `scitex-cloud` → `scitex-hub` end-to-end. PyPI distribution
  (`pip install scitex-hub`), Python module (`import scitex_hub`), GitHub
  repository, display name ("SciTeX Hub"), Django sub-app
  (`hub_app` → `my_projects_app`), and runtime env var prefix
  (`SCITEX_CLOUD_*` → `SCITEX_HUB_*`). See
  [ADR-0001](docs/adr/0001-rename-scitex-cloud-to-scitex-hub.md) for the
  full rationale (cloud implies vendor-hosted, but this is a self-hostable
  research hub) and migration policy (hard cutover, no silent fallback).
- **Migration for deployments**: rename every `SCITEX_CLOUD_*` entry in
  your `.env`/`.env.dev`/`.env.prod` to `SCITEX_HUB_*` and restart. Old
  `pip install scitex-cloud` now installs a stub that raises
  `ImportError` at import time with a pointer to `scitex-hub`.
- **Migration for callers**: replace `import scitex_cloud` with
  `import scitex_hub`. There is no compat alias module.
- **Migration for tokens**: existing `scitex-cloud-campaign-*` API tokens
  remain valid as a back-compat alias and emit a `DeprecationWarning`
  on use. New tokens are issued under `scitex-hub-campaign-*`. Re-issue
  at your convenience.
- **Snapshot tag**: pre-rename HEAD is preserved as
  `pre-rename-cloud-to-hub` (== commit `379018c4`) so the entire rename
  is invertible by re-running `scitex-dev rename-symbols` with old/new
  swapped.

## [0.17.1-alpha] - 2026-04-21

### Fixed
- **Deploy**: rebuild step 6 (Apptainer sandbox perms) no longer hangs nor prints misleading "permissions fixed" on failure. Replaced silent host-side `chmod -R a+rX || echo warning` with `apptainer exec --fakeroot --writable --contain --no-home --no-mount home,tmp,cwd` running `find / -xdev -not -path /proc* -not -path /sys* -not -path /dev* -exec chmod a+rX {} +`. Fakeroot inside the sandbox owns the sub-UID files left by prior fakeroot sessions, so chmod succeeds without sudo; `--contain`/`--no-home` stops the walk from entering host `$HOME` (e.g. `~/.scitex/...`); `-xdev` + path exclusions skip kernel pseudo-filesystems. Step now completes in ~35s and exits 0.
- **CI**: install `scitex-writer` as a sibling checkout and gracefully skip v2 routes when the module is absent, unsticking CI on forks without the sibling repo.

### Added
- **Deploy preflight**: fail-fast check in `scripts/deploy/rebuild.sh` that aborts before the docker build if `apptainer` is missing or `/etc/subuid` has no entry for `$USER` (fakeroot requires the subuid map).
- **Writer app**: `apps/workspace/writer_app` now consumes `scitex_writer._django` as a thin wrapper (additive); v2 routes mount only when the module is installed, keeping the v1 path intact (fix #146).

## [0.16.1] - 2026-03-22

### Fixed
- **Workspace**: Client-side app switching — FigRecipe and Scholar now switch without full page reload
- **Workspace**: workspace-shell.ts dynamic module list from DOM (was hardcoded, missing figrecipe)
- **Workspace**: Content URL corrected to `/apps/workspace/content/`
- **Vite**: Name-based manifest reverse index for external packages (figrecipe bridge)
- **Terminal**: xterm cursor precision — remove padding on .xterm, normalize line-height
- **Visitor Pool**: Non-blocking init in prod entrypoint

### Added
- **Apptainer**: Nightly resource-limited build script with cgroup limits
- **Apptainer**: Post-boot systemd service for NAS recovery
- **Apps**: Installation infrastructure for CI/Docker (figrecipe, scitex-ui)
- **Shell**: Tab completion for scitex-cloud CLI
- **Vite**: CSS collection from transitive imports, @scitex/ui alias

## [0.15.3] - 2026-03-15

### Fixed
- **Docs**: All 15 ecosystem packages now show in docs sidebar (was 7)
- **Docs**: ECOSYSTEM dict as source of truth for package listing
- **Tests**: Terminal broker `_alloc_fail_info` rename in test mocks
- **Tests**: Scholar citation `generate_citation_key` rename in test imports
- **Tests**: Remove module-level `django.setup()` from db conftest (mock leakage)
- **Tests**: Resolve 4 stale vite_script entries with explicit overrides
- **Tests**: Exclude user data directories from vite template scanning

### Changed
- **Vite**: Add explicit entry overrides for non-conventional TS paths

## [0.15.2] - 2026-03-15

### Changed
- **README**: Mention scitex.ai as a live instance of this project

## [0.15.1] - 2026-03-15

### Changed
- **README**: Rewrite Problem/Solution as HTML table with 1:1 mapping, h4 titles, top-aligned cells
- **README**: Stack screenshots vertically for larger display
- **README**: Convert Part of SciTeX synergy section to table format
- **README**: Address external review feedback — subtitle, audience line, alpha warning placement

## [0.15.0] - 2026-03-14

### Added
- **scitex_container source**: Added scitex_container package as a tracked source
- **Sphinx docs inline**: Render Sphinx documentation inline per package in the sidebar with dark mode support
- **Audio mount**: Add scitex-audio volume mount with corrected entrypoint path in Docker configuration

### Changed
- **Docs ecosystem**: Remove RTD redirects; mount all ecosystem packages for inline docs rendering
- **Four Freedoms block**: Standardize with FSF attribution across documentation

### Fixed
- **Docs toctree**: Hide redundant toctree in body when sidebar TOC is already present
- **RTD links**: Replace remaining ReadTheDocs links with internal documentation URLs throughout templates
- **Docs app navigation**: Intercept all Sphinx `.html` links to prevent 404 navigation errors
- **Docs layout**: RTD-style two-column layout with responsive container queries in docs app
- **Docs CSS**: Move Sphinx CSS link from AJAX fragment to parent template to fix styling
- **Modal overlay**: Prevent modal overlay from darkening terminal when inactive
- **Hub unauthenticated**: Hide My and Settings tabs for unauthenticated visitors
- **Writer resizers**: Enable bidirectional collapse on both editor resizers
- **Scholar panel**: Improve scholar panel collapse and resizer visibility
- **CI figrecipe-bridge**: Skip figrecipe-bridge entry when figrecipe is not available

### Refactored
- **Docs app `_PKG_META`**: Replace hardcoded metadata with dynamic entry-point discovery
- **Docs app `DOC_PATHS`**: Replace hardcoded paths with `scitex_dev.docs` delegation
- **SDK**: Delegate to scitex-app package for backward compatibility
- **FigRecipe journal presets**: Migrate from ORM to figrecipe package
- **FigRecipe URL prefix**: Rename `/apps/vis/` to `/apps/figrecipe/` for clarity
- **Deploy layers**: Add Layer C for latest scitex/figrecipe in runtime stage; exclude scitex[all] from Layer C to avoid heavy deps; add figrecipe>=0.26.4 to prod Dockerfile

## [0.14.0] - 2026-03-10

### Fixed
- **Scholar two-column layout**: Search, BibTeX, and Graph tabs now properly split into left (main content) and right (controls/sidebar) columns with draggable resizers, matching the Library tab pattern

## [0.12.18] - 2026-03-08

### Added
- **Public Projects app**: Standalone workspace module at `/apps/public-projects/` with hub-consistent tab/card styling
- **Public Projects owner badges**: Avatar photos (or initial-letter circles) for repo owners and user cards
- **Hub Settings tab**: Inline AJAX settings (no full navigation), 2nd tab in mode switcher
- **Hub repo filter**: Fuzzy search on Your Repositories with Ctrl+K shortcut and `⌃K` kbd badge
- **Hub current-project label**: Shows slug only (e.g. `test-001-app`) instead of `Current Project (slug)`

### Changed
- **Hub sidebar**: Removed redundant account links card; renamed "Edit profile" → "Settings"
- **Public Projects queries**: `select_related("owner__profile")` to avoid N+1 on avatar lookups

### Fixed
- **Public Projects 404**: Added root URL handler (`/apps/public-projects/` → workspace shell with the Public Projects module)

## [0.12.10] - 2026-03-08

### Added
- **Consistent icon+badge system**: `{% module_icon %}` template tag and `buildModuleIconHtml()` TS utility as single source of truth for module icons with badge overlays
- **Version-based badges**: DEV text, Greek α (alpha), β (beta) as bare colored overlays with drop shadow
- **Private Apps**: Renamed "Dev Apps" to "My Private Apps" with purple lock icon overlay
- **Version info on cards**: All app cards show version string next to app name
- **Details & Star for private apps**: Private app cards now show Details link and Star button
- **scitex-apps org**: Auto-fork pipeline, org profile page, health check endpoint
- **Hub hash routing**: Groups tab, module cleanup

### Changed
- **Namespace**: First-come-first-served on module_name (unique constraint), no owner prefix in repo names
- **Badge system**: Replaced status-based badges (WIP/deprecated) with version-suffix-derived badges

## [0.12.7] - 2026-03-07

### Added
- **Writer/Scholar init instruction**: App projects without `scitex/writer` or `scitex/scholar` now show an "Initialize" card instead of auto-creating the workspace
- **Linter false-positive guidance**: STX-S001/S002 suggestions now explain `library_dirs` and `SCITEX_LINTER_LIBRARY_DIRS` for library code outside standard dirs

### Fixed
- **Dev cache busting**: HTML responses now include `Cache-Control: no-cache` in development, eliminating the need for Ctrl+Shift+R after template changes
- **Linter config/ recognition**: Added `config` to default `library_dirs` so Django config files aren't flagged as scripts

## [0.12.6-alpha] - 2026-03-07

### Changed
- **Docs sidebar reorder**: Grouped by logical audience — Getting Started → AI → App Maker → Developer Reference → Admin → Legal
- **App Maker Overview rewrite**: Now explains "Why" (tailored to project, unified environment, collaboration, community, plug-and-play, local deployment, AI-assisted development) and "What" before linking to detailed guides
- **App Maker Creators rewrite**: Replaced internal developer content (ModuleConfig, registry.py) with real examples from Pomodoro and EEG Visualizer apps — correct CSS variables, template patterns, views.py, testing
- **Docs cross-references**: AI Chat, Agent Tooling, and App Maker: Creators now link to each other
- **Shared partial**: Web-Based and AI-Assisted creation methods extracted into reusable `{% include %}` partial

## [0.12.5-alpha] - 2026-03-07

### Added
- **Resizer magnetic snap**: Physics-based snap at 20/25/33/50/67/75/80% positions with 32px radius and visual feedback
- **Resizer flex-basis fix**: Set both `flexBasis` and `width` during drag to prevent panel collapse when CSS uses `flex: 1 1 0%`
- **Writer dual resizers**: Both left (editor) and right (preview) sides of mode-selector are draggable
- **Resizer double-click toggle**: `data-dblclick-toggle` attribute enables collapse/expand on double-click
- **Resizer accordion mode**: `data-accordion` hides resizer when one panel collapses
- **PDF theme separation**: `data-pdf-theme` for PDF-specific styling independent of global theme (scrollbar follows global theme)
- **Docs resizer update**: Updated shared component docs with new attributes, programmatic API, magnetic snap, and gotchas

### Fixed
- **Panel collapse to 0px**: Editor/preview panels disappeared during drag due to CSS flex-basis priority conflict
- **PDF scrollbar theme**: Scrollbar now follows global light/dark theme, not PDF color mode
- **Resizer double-init**: Prevented re-initialization across Vite bundles via `data-resizer-initialized` attribute
- **Writer details resizer**: Details panel resizer and double-click toggle now work correctly

## [0.12.0-alpha] - 2026-03-04

### Added
- **Clew DAG auto-render**: Automatically renders `dag.mmd` from project root when clew DB has no runs
- **Clew drop target**: Drag files from file tree onto DAG pane to view companion `.mmd`/`.png` files
- **Clew companion files**: File selection looks for `{path}-clew.mmd` and `{path}-clew.png` companion files
- **Clew context menu**: Right-click any file in file tree to view its Clew verification chain
- **File tree 1s polling**: Reduced poll interval from 30s to 1s with hash-based change detection

### Fixed
- **Global CSS loading**: Workspace files tree CSS now loads globally for consistent icon hiding
- **Clew WIP badge**: Removed placeholder WIP badge from clew header

## [0.11.6-alpha] - 2026-03-03

### Fixed
- **Terminal shared allocation**: Fixed "no instance found" error by preserving HOME env for srun so apptainer finds instance database
- **1-job-per-user architecture**: Shared SLURM allocation now uses per-user key instead of per-project, preventing job accumulation
- **Allocation progress indicator**: Terminal shows "Starting SLURM allocation..." during first-time 30-60s allocation wait

### Changed
- **Refactored console event handlers**: Extracted file-drop and right-click handlers into `console-event-handlers.ts`

## [0.11.5-alpha] - 2026-03-02

### Added
- **AI panel redesign**: Consolidated 4 modes (Chat/Console/Jobs/Config) into 2 (Chat/Console) with gear config popovers
- **Multi-terminal tabs**: Console supports multiple terminal tabs (T1, T2, ...) with ConsoleTabManager
- **Chat session naming**: Chat sessions use C1, C2, ... naming with auto-create of C1, tooltip shows first message preview
- **Hub project about section**: Inline editable project about/description panel with API endpoints

### Changed
- **Flat tab styling**: Replaced rounded pill-shaped tabs (12px radius) with flat rectangular style (3px) for professional look
- **Project app views**: Improved browse header navigation and project detail views

### Fixed
- **Viewport height overflow**: Fixed workspace-three-col extending beyond viewport by using `height: 0` with flex containment instead of `height: auto`

## [0.11.4-alpha] - 2026-03-02

### Fixed
- **500 errors on all pages after restart**: Disabled `ATOMIC_REQUESTS` in production settings — incompatible with ASGI (Daphne) + PgBouncer transaction pooling. Middleware and views run in different threads under ASGI, causing dirty DB connections to cascade "transaction aborted" errors
- **npm EACCES crash loop on startup**: Moved node_modules ownership fix to `root-init.sh` (runs as root before dropping to scitex user)
- **Landing page dirty connection**: Added `@transaction.non_atomic_requests` and `connection.close()` as defense-in-depth for the landing view
- **Middleware DB connection reset**: Always close DB connection before passing to view in visitor middleware

## [0.11.2-alpha] - 2026-03-02

### Added
- **Centralized green indicator bar**: Expanded collapsible panel headers now show a green left-edge bar as a visual cue for collapsibility, following the unified resizer pattern
- **Vite auto-discovery entries**: Replaced manual entry point list with recursive auto-discovery via `generateEntries()`

### Fixed
- **Writer Details pane toggle/dblclick broken**: The `index.html` template was missing `data-external-toggle="details-toggle"` on its h-resizer, preventing toggle button and double-click collapse from working. The partial template had been updated but the full-page template was not.
- **Docs export**: Per-section and all-pages export buttons, project version in download filename, Markdown download and PDF print export

## [0.11.1-alpha] - 2026-03-02

### Added
- **Design rules documentation**: Migrated design partials to docs_app with collapsible sections, anchor deep-linking (#design-rules--sectionId), and syntax highlighting
- **Docs module accent color**: Added blue accent (#4a6a9a) for docs module in app selector and pane border

### Changed
- **Plugin -> App Maker rename**: Renamed plugin references to App Maker across license, docs, and marketplace terms
- **Bulk rename tool**: Added HTML, CSS, TS, JS, and other web file types to path_includes

### Fixed
- **Module accent colors broken**: Inline `--app-accent-color` was set to name identifiers (e.g., "writer") instead of CSS colors, overriding the CSS `[data-app-accent]` rules. Removed inline style; CSS attribute selectors now handle all default accents correctly

## [0.11.0-alpha] - 2026-03-01

### Added
- **App Maker Phases 3-6**: Dynamic app loading on approval, marketplace UI (license/fork/README), plugin license exception, CLI publish/list, dev preview mode
- **Global footer collapse**: Footer collapse/expand now works on all pages (landing + workspace) with button, smart slider, and double-click
- **Console pane default expanded**: AI console pane starts expanded for immediate access
- **Git context menu**: Right-click file tree shows git operations (stage, unstage, diff, revert)
- **Multi-select in file tree**: Shift/Ctrl click for selecting multiple files
- **Git remote API endpoint**: New API for managing git remotes
- **Repo monitor filter UI**: Enhanced event type and path filtering with vertical split

### Changed
- **Unified accent color system**: Single `--app-accent-color` CSS variable replaces three separate systems (`--tab-accent`, `--module-pane-accent`, `--app-accent-color`)
- **App tab indicator**: Active tab changed from bottom underline to right-side 4px border
- **Docs consolidation**: Removed redundant sidebar from App Maker docs, merged licensing page into creator docs

### Fixed
- **Panel resizer cascade**: Improved smart collapse propagation through adjacent panels
- **Repo monitor timestamps**: Converted to ISO 8601 format

## [0.10.13-alpha] - 2026-02-27

### Added
- **Shared SLURM allocation**: 1 sbatch job per (user, project) with N terminal shells via srun --overlap, reducing SLURM job count
- **Release Resources button**: Allow users to release shared SLURM allocation from terminal toolbar
- **BasePTY base class**: Common PTY lifecycle shared by TerminalSession and Shell (76% code reduction in Shell)

### Fixed
- **Terminal JSON leak**: Session state messages no longer appear as raw text (OSC escape protocol)
- **whoami identity**: Terminal now shows correct username instead of root (passwd remapping in writable-tmpfs overlay)
- **Auto-respawn**: Shell exit triggers proper respawn within shared allocation

### Changed
- Broker handlers split into legacy and shared modules with common utilities
- Terminal input handlers extracted to separate TypeScript module

## [0.10.8-alpha] - 2026-02-25

### Added
- **Domino collapse propagation**: Workspace panel resizers cascade collapse through adjacent panels like dominoes
- **Writer smart collapse**: Editor/preview split panels auto-collapse when dragged below 40px threshold
- **AI panel tabs**: Redesigned AI panel with Chat/Console/Jobs/Config tab navigation
- **Terminal spinner**: Connecting animation during WebSocket handshake
- **Terminal buffer copy**: Copy full terminal buffer contents to clipboard
- **Console ToolbarManager**: Extracted toolbar logic from workspace index for cleaner separation
- **Figrecipe embedded mode**: Vis editor supports embedded figrecipe iframe from recipe files

### Changed
- Writer panel labels: Editor → Editor (Writer), Preview → Preview+
- Section selector capped to content width for clickable collapse area
- Collapsed panel labels center-aligned across all workspace panes

## [0.10.7-alpha] - 2026-02-25

### Added
- **Terminal scrollbar**: Visible 8px dark-themed scrollbar for xterm.js terminals (PTY + AI pane)
- **Terminal scrollback**: Increased xterm.js scrollback buffer from 1000 to 10000 lines
- **Vis figrecipe route**: Added `/vis-react/` route for embedded figrecipe mode

## [0.10.6-alpha] - 2026-02-25

### Fixed
- **Writer section selector invisible**: Dropdown clipped by `overflow:hidden` on `.header-left` and `.collapsible-panel` ancestors — switched to `position:fixed` with JS-calculated coordinates
- **Writer section selector first-click**: Used `getComputedStyle()` instead of `style.display` to correctly detect CSS-hidden state
- **Terminal scroll**: Enabled tmux mouse mode for scroll support in AI pane

### Added
- **AI chat clickable error**: "No AI provider" error now links to Settings > AI Providers
- **Daily cost limit**: USD-based daily spending cap for LLM providers (model + settings UI + enforcement)
- **Docker cache busting**: BUILD_ID from git HEAD for CSS/JS versioning in production
- **Agent context**: Enriched SKILL.md and CLAUDE.md with web app structure for visitor agents

## [0.10.5-alpha] - 2026-02-24

### Fixed
- **PDF viewer "Failed to load"**: Applied fetch+eval pattern to PDF.js (same as xterm.js fix) to bypass Monaco's RequireJS AMD conflict
- **File URL encoding**: Encode path segments individually instead of entire path, preserving slashes for Django URL routing
- **Scholar PDF opens new window**: Removed custom `window.open` handler; use shared workspace-viewer (single source of truth)
- **Viewer event scope**: Listen for file-select on `document` instead of `#ws-worktree-tree`, catching events from all tree containers
- **Writer "Invalid section ID" for PDFs**: Early return for non-tex/bib files in FileTreeSetup

### Added
- Supported formats tooltip in viewer header (hover info icon)
- Test file fixtures for all viewer formats (14 files for E2E testing)

## [0.10.4-alpha] - 2026-02-24

### Fixed
- **xterm.js terminal not loading**: Replaced script-tag loading with fetch+eval approach to bypass RequireJS intercepting xterm.js UMD module — eliminates race conditions
- **Monaco editor invisible**: Changed `display: ""` to `display: "flex"` to override CSS `display: none` rule
- **Editor AMD conflicts**: Monaco loads first, then CodeMirror with AMD disabled; detect `window.monaco` alone

### Changed
- **Viewer tabs restyled**: Scholar-style horizontal tabs with bottom-border accent
- **AI panel mode toggle**: Added CSS for chat/console/agents mode switching
- **Scratch buffer**: Improved with Monaco loader integration
- **Console module removed from registry**: Terminal now lives in AI Agent panel

## [0.10.3-alpha] - 2026-02-24

### Fixed
- **Bashrc corruption**: Replaced fragile incremental patching with corruption detection and full regeneration from canonical template
- **Subtle install messages**: Changed AI CLI install messages from vivid cyan/green to subtle gray

## [0.10.2-alpha] - 2026-02-24

### Fixed
- **Visitor project duplicate structure**: Changed template from `research_minimal` to `scitex_minimal` — writer dirs now only exist inside `scitex/writer/`, not duplicated at project root
- **Removed redundant Writer clone**: Visitor pool no longer clones scitex-writer twice; `scitex_minimal` template handles writer workspace creation

## [0.10.1-alpha] - 2026-02-23

### Fixed
- **Django startup crash**: Removed invalid `field_name` kwarg from `AlterField` in
  `llm_app/migrations/0002_remove_default_rate_limits.py` that caused TypeError on startup

## [0.10.0-alpha] - 2026-02-23

### Added
- **Inline media rendering**: MCP tool results (images, CSV, PDF) rendered inline in AI chat
  messages. Backend emits `tool_result` SSE events with media metadata; frontend renders
  `<img>`, CSV table previews, and file download links (`media-renderer.ts`, `media_detect.py`)
- **Terminal media overlay**: xterm.js console mode intercepts OSC `\x1b]9998;media:` escapes
  to display floating image/file overlays above the terminal canvas (`console-mode.ts`)
- **Per-page AI skills registry**: Page-specific AI skill suggestions and LLM usage dashboard
- **Chat/Console mode switcher**: AI panel supports both chat and embedded terminal modes
- **Workspace UX improvements**: File tree URL fix, preview panel, header collapse, recent
  files sort, scholar CSS, writer compile, blob view layout

## [0.9.6-alpha] - 2026-02-22

### Added
- **Multi-DOI citation graph**: `/network/multi/` and `/network/query/` API endpoints
  for building citation networks from multiple seed DOIs or text queries
- **Auto-save to library**: Search results and bibtex enrichment auto-save to UserLibrary DB records
- **Library sync**: `_upsert_library_records()` keeps BibTeX file saves in sync with UserLibrary model

### Changed
- **Graph input simplified**: Removed DOI tab — Search handles DOI detection automatically
- **Save buttons removed**: All manual "Save to Project" buttons removed (search, bibtex enrichment)
  in favor of automatic saving
- **Django as thin wrapper**: Service/proxy layers delegate to `scitex.scholar.citation_graph`

## [0.9.5-alpha] - 2026-02-20

### Security
- **Project RBAC enforced (Plan B)**: All write endpoints now use `project.can_edit()` to enforce
  `ProjectMembership.permission_level`. Collaborators with `permission_level="read"` are correctly
  rejected from file save/create/delete and git commit operations.
  (`apps/console_app/workspace_api/`, `apps/project_app/views/repository/api/permissions.py`)
- **`api_git_commit` hardened**: Added `@login_required`; visitor sessions can no longer commit.
- **Security architecture doc updated**: Layer 4 promoted from PARTIAL to ENFORCED (v1.1).

## [0.9.4-alpha] - 2026-02-20

### Security
- **Per-user Linux UID isolation**: Each Django user gets a real Linux UID (100000 + user.pk).
  Bash exec commands run via `setpriv --reuid/--regid`, blocking cross-user filesystem reads at OS level.
  Data directories are `chmod 700` owned by the user's UID.
  (`apps/accounts_app/services/unix_user.py`, `sync_unix_users` management command)
- **Console workspace command exec hardened**: Added `@login_required` and replaced `shell=True` +
  bypassable blocklist with `setpriv` UID isolation — consistent with llm_app bash exec.
- **Bash exec CWD jail**: CWD validated with `validate_path_in_user_jail()` before execution.
- **Dockerfile**: Installs `util-linux` + `libcap2-bin`, sets `cap_setuid,cap_setgid+eip` on setpriv.
- **Container startup**: `sync_unix_users` runs on both dev and prod startup to backfill existing users.

### Added
- **Security tests**: 31 unit tests for UID isolation system and bash exec security
  (`tests/apps/accounts_app/services/test_unix_user.py`, `tests/apps/llm_app/views/test_bash.py`)
- **Security architecture doc**: `docs/MASTER/00_SECURITY_PERMISSION_ARCHITECTURE.md` —
  full 6-layer threat model, attack surface table, verification commands, roadmap.
- **UserProfile fields**: `unix_uid` and `unix_gid` fields added (migration 0008).

### Fixed
- **Writer PDF flash**: Eliminated PDF reload flash on page load (forceCompile flag, stable URL comparison).
- **Bash exec CWD**: Fixed CWD resolution to use active project directory inside Docker paths.
- **Bash exec 500**: Fixed ATOMIC_REQUESTS conflict with async bash view.
- **Template/MCP**: Mismatched URL quotes and pydantic Optional error.

## [0.9.0-alpha] - 2026-02-15

### Added
- **Event Bus API**: Async event bus for task notifications (HPC tests, job completion, webhooks)
  - POST/GET endpoints at `/api/events/` with authentication
  - Event schema with type, status, payload, source fields
- **CSV Upload**: File upload support for Plot and Stats API endpoints
- **Web API Docs**: New test category at `/dev/tests/` with lazy loading
- **Pre-commit**: pytest-testmon hook for incremental testing

### Changed
- **API Registry**: Extracted endpoint definitions into `api_endpoints/` modules
- **Landing Page**: Sleek outlined badges for hero section

### Fixed
- **CI**: Upgraded deprecated GitHub Actions (upload-artifact v3→v4, setup-python v4→v5, codeql-action v2→v3)

## [0.8.3-alpha] - 2026-02-14

### Added
- **Landing Page**: Python Documentation and Cloud API Documentation badges in hero
- **Landing Page**: GitHub issues links in alpha warning for scitex-python and scitex-cloud
- **Ecosystem**: Added scitex-dataset and scitex-linter to ecosystem packages table

### Changed
- **Landing Page**: Split alpha warning into two paragraphs (notice + contribution)

## [0.8.2-alpha] - 2026-02-14

### Added
- **figrecipe Integration**: Direct Python integration of figrecipe editor into Vis app
  - Django service wrapping FigureEditor (in-process cache, no Flask subprocess)
  - 19 API endpoint handlers mirroring Flask routes (preview, hitmap, style, labels, etc.)
  - Catch-all URL dispatcher with fetch override JS for URL routing
  - iframe embedding in editor.html with file tree click interception for `.yaml` files
- **WIP Badges**: Added WIP badges to Vis app data table and canvas toolbars
- **Landing Page**: Alpha release banner in hero with version, flask icon, and contribution notice
- **Landing Page**: Full Documentation badge linking to ReadTheDocs
- **Vis Workflows**: Documented 7 researcher workflows in GITIGNORED/VIS_APP.md

### Changed
- **Landing Page**: Moved alpha warning from standalone banner to compact hero-inline notice

## [0.8.1-alpha] - 2026-02-13

### Added
- **Stats API Documentation**: Full API docs for 8 stats endpoints at `/api-docs/stats-api/`
  - calculate, describe, recommend, effect-size, posthoc, power, correct, flowchart
  - Documented `plot: true` parameter for figure generation (base64 PNG)
- **Panel Tooltips**: Dynamic tooltips on collapsible panel headers ("Double-click to collapse" / "Click to expand")
  - MutationObserver-based state tracking across all apps
  - Fixed tooltip text inheriting `text-transform: uppercase` from panel headers

### Fixed
- **Tooltip Uppercase**: Added `text-transform: none` to tooltip CSS to prevent inheritance

## [0.8.0-alpha] - 2026-02-13

### Added
- **Tools Workspace Rebuild**: Rebuilt tools page into 3-column workspace layout with unified file tree sidebar
  - 24 tools with workspace dark theme and verb-XXX URL naming convention
  - Drag-drop support, embed mode, hash-based deep linking
- **Run Stats Calculator**: Full 3-column statistical calculator delegating to `scitex.stats`
  - Interactive decision flowchart (Mermaid.js) with clickable nodes
  - Flowchart zoom controls (Ctrl+/-, Ctrl+0, Ctrl+Scroll, toolbar buttons, 25-300% range, persisted)
  - Collapsible test categories, drag-resizable panels, APA-format results
  - Brunner-Munzel test added to test suite
- **Collapsible Panel UX**: Centralized CSS with click-to-expand, green hover feedback, opt-in title hiding
  - Hide toggle buttons when expanded; collapse via resizer drag or double-click header
  - `data-hide-title-expanded` attribute for self-explanatory panels (Editor, Preview, Terminal, Data)
- **Hub File Browser**: GitHub-style file browser on Hub page
- **Scholar Library Tab**: Library management tab with save-to-project for search results
- **Scholar + LLM Backend**: Scholar library migration/linking and LLM app backend
- **CSS Variable Migration**: Replaced hardcoded colors with CSS variables across all apps for dark/light mode
  - Standardized font sizes, toolbar heights (50px), and icon sizes across workspace modules
  - Toggleable green/white icon color schemes
- **Shared Tree Features**: Module filter toggle and hidden files toggle for Scholar, Vis, Writer
- **Build Cache Busting**: `build_id` parameter for static assets
- **Umami Analytics Filtering**: Traffic filtering for accurate metrics
- **E2E Tests**: Comprehensive E2E tests for auth, projects, visitors, signup; pltz property endpoint tests

### Fixed
- **Collapsed Panel Chevron Centering**: Override `flex: 1` on panel-title in collapsed column layout
- **Tools Label Regression**: Reverted merged panel-title/tools-nav-header-title spans
- **Writer**: PDF.js rendering quality, zoom controls, panel resizer; preview panel toggle; 1px header gap; editor-to-tree sync
- **Vis**: Binary toggle for data/canvas panes; inline SVG data URIs for canvas grid; double theme init; light grid visibility
- **Tree**: Dim file colors, search highlighting; auto-expand only on first load
- **Scholar**: Health check polling for local source LEDs; import errors; stale migration references

### Changed
- **Removed Tooltip System**: Replaced with visual green hover feedback
- **Panel CSS Consolidation**: Unified details/properties panel-title styling across Vis, Writer, Scholar, Hub, Clew
- **App Renames**: `verifier_app` → `clew_app` (VBP → Clew); `code_app` → `console_app`; `user_projects` → `project_app`
- **Writer**: Auto-initialize workspace (removed modal); doctype/section selectors moved from sidebar to editor toolbar
- **Template Delegation**: Removed research-master, delegated to `scitex.template`
- **Legacy JS Cleanup**: Removed legacy JS files superseded by TypeScript/Vite build

---

## [0.7.2-alpha] - 2026-02-07

### Added
- **MCP Server**: 23 tools with Python API for scitex-cloud
- **Gitea CLI**: Migrated gitea CLI commands from scitex-python
- **Versions API**: `/api/versions/` endpoint for ecosystem health dashboard
- **Health Check API**: `get_version()` and `health_check()` APIs for scitex_cloud

### Changed
- **Environment Rename**: Renamed `nas` environment to `prod` across entire project
- **Env Files Centralized**: Moved env files to `deployment/docker/envs/`
- **CrossRef Port Migration**: 3333 → 31291, added OpenAlex health check

### Fixed
- **Docker**: Production deployment fixes for nas→prod rename; conditional libfuse3-3 compat package
- **Status**: Include staging containers in status check

---

## [0.7.0-alpha] - 2026-02-05

### Added
- **API Test Monitoring Dashboard**: Real-time health check page at `/dev/tests/`
  - Sidebar navigation matching design system pattern
  - 16 tests across 5 categories (Core, Pages, Modules, Scholar API, Auth API)
  - Category filtering via URL (`/dev/tests/core/`, `/dev/tests/scholar-api/`, etc.)
  - Copy button for human/AI-readable test results
  - Pass/fail statistics per category
- **RESTful API Testing**: `make test-restful-apis` target for public API tests
- **Test user environment variables**: `init_test_user` command reads from `SECRET/.env.dev`

### Fixed
- **JWT Token Endpoints**: Added CSRF exemption for `/api/token/` and `/api/token/refresh/`
  - Enables curl/API access without session cookies

### Changed
- **Footer Reorganization**: 4-column layout with API Tests link in Developers section
  - Premium moved to Community
  - Bug Reports moved to Developers (two-column)
  - Support section consolidated

---

## [0.6.11-alpha] - 2026-02-02

### Added
- **Publication model**: Database-driven publications page with Django model
  - `Publication` model stores DOI, title, authors, journal, abstract, URLs
  - `abstract_display` property shows fallback: "Abstract not available in our database"
  - `sync_publications` management command syncs from YAML/CrossRef to database
  - Admin interface for managing publications

### Changed
- **Publications page**: Now reads from database instead of YAML/API calls
- **Footer**: Reorganized sections (Premium under Support, Publications under Community)

### Technical
- Feature requests created for scitex-python:
  - #141: Citation style management
  - #142: Strip HTML/JATS tags from CrossRef abstracts


## [0.6.5-alpha] - 2026-01-26

### Fixed
- **Signup Page**: Now accessible without authentication (was incorrectly redirecting)
- **Visitor Pool Full**: Fixed NoReverseMatch for 'landing', added cookie consent detection
- **Demos Page CSS**: Added cache-busting params for Cloudflare caching issues

### Changed
- **NAS Docker**: Pinned uv 0.4.0, pyproject.toml extras, scitex 2.15.1, improved Vite rebuild


## [0.6.0-alpha] - 2025-01-25

### Added
- **scitex-cloud pip package**: New CLI tool for deployment and management (v0.1.0)
  - `scitex-cloud status` - Check deployment status
  - `scitex-cloud deploy` - Deploy to environments
  - Installable via `pip install -e .[dev]`

### Changed
- **Env Var Standardization**: Unified naming convention with backward compatibility
  - `SCITEX_GOOGLE_*` → `SCITEX_SOCIAL_GOOGLE_*` (social auth credentials)
  - `SCITEX_QUOTA_SLURM_*` / `SCITEX_SLURM_*` → `SCITEX_CLOUD_SLURM_*`
  - `SCITEX_USER_DATA_ROOT` → `SCITEX_CLOUD_USER_DATA_ROOT`
  - `SCITEX_CITATION_GRAPH_PROXY_URL` → `SCITEX_SCHOLAR_CITATION_GRAPH_PROXY_URL`
  - `SCITEX_CODE_PATH` → `SCITEX_CLOUD_CODE_PATH`
  - `SCITEX_ENV` → `SCITEX_CLOUD_ENV`

- **Landing Page Tour**: Simplified to step-by-step format for better UX

- **Dependencies**: Moved to pyproject.toml extras for cleaner installation

### Fixed
- Audit fixes for scitex-cloud package structure


## [0.5.2-alpha] - 2025-12-17

### Added
- **App-Separated Logging**: Dedicated log files for each major app
  - `figrecipe_app.log`, `writer_app.log`, `scholar_app.log`, `console_app.log`, `project_app.log`
  - All use RotatingFileHandler (5MB, 3 backups) for automatic rotation
  - Improves debugging by isolating app-specific logs
  - Usage: `logger = logging.getLogger(__name__)` auto-routes to correct log

- **Browser Console Error Logs**: Separate error file for browser console
  - `console_error.log` captures WARNING+ level browser logs
  - `console.log` continues to capture all levels
  - Both use RotatingFileHandler to prevent unbounded growth

- **rename.sh Enhancements**: Improved bulk rename utility
  - New execution order for path integrity: Contents → Symlink targets → Symlink/file names → Directories (deepest first)
  - Config display at startup showing patterns, filters, and Django-safe mode status
  - Better logging with progress indicators
  - `update_symlink_targets()` function to update what symlinks point to
  - `rename_symlink_names()` function to rename symlink names
  - Directory renaming sorted by depth (deepest first) to prevent path breakage

### Changed
- **Vis Editor Refactoring**: Reduced VisEditor.ts from 1,869 to 1,722 lines (147-line reduction, 7.9%)
  - Extracted callback handlers to `EditorCallbackHandlers.ts`
  - Improved maintainability by separating callback logic from initialization

- **Component Rename**: Renamed Sigma → Vis across codebase
  - `SigmaEditor.ts` → `VisEditor.ts`
  - Updated all references in TypeScript, Python, HTML, CSS (37 files)
  - Removed obsolete backup files

- **PropertiesManager Refactoring**: Reduced from 2,086 to 1,706 lines (380-line reduction, 18.2%)
  - Created `ElementPropertiesBuilder.ts` for plot element properties
  - Created `CanvasObjectPropertiesBuilder.ts` for canvas object properties
  - Improved code organization and maintainability

### Fixed
- **Canvas Initialization Errors**: Removed obsolete method calls
  - Fixed `TypeError: this.setupHoverTooltip is not a function`
  - Fixed `TypeError: this.setupAltKeyTracking is not a function`
  - Canvas now initializes correctly and renders figures

### Infrastructure
- **Log Management**: Makefile already clears logs on start/restart/reload
  - Ensures fresh logs for each session
  - Includes rotated logs (`*.log.[0-9]*`)

## [0.5.1-alpha] - 2025-12-16

### Added
- **Element Inspector Enhancements**: Major debugging tool improvements
  - **Layer Picker Panel**: Visual stacked list of all elements at cursor position
    - Color-coded depth bars showing nesting level
    - Click any item to select, or scroll wheel to cycle
    - Auto-positioned near cursor with scrollable list
  - **Pagination System**: Load elements in batches for performance
    - Alt+I loads first 512 elements
    - Ctrl+I loads next 512 elements on demand
    - Notification shows progress: "512/2048 elements | Ctrl+I for more"
  - **Scroll Wheel Depth Cycling**: Navigate overlapped elements
    - Scroll down for deeper (child) elements
    - Scroll up for shallower (parent) elements
  - **Direct Element Highlighting**: Visual feedback for all elements
    - Elements not in current batch get direct outline highlight
    - Blue outline applied directly to DOM when no overlay box exists
  - **Scaled Borders**: Adaptive border widths based on element size
    - Large elements (>100k px²): 1px border
    - Medium elements (>10k px²): 1.5px border
    - Small elements: 2px border

- **Debug Snapshot Improvements**: Enhanced Ctrl+Shift+I capture
  - Sequential clipboard copying (screenshot first, then logs after 3s)
  - Notification guides: "📷 Screenshot copied - paste now!"
  - Console logs copied after delay: "📋 Console logs copied - paste now!"

### Performance
- **Element Scanner Optimization**: Faster inspector activation
  - DocumentFragment for batch DOM operations
  - Skip non-visual elements early (script, style, meta, etc.)
  - Viewport filtering to skip off-screen elements
  - Quick visibility check using offsetParent instead of getComputedStyle
  - Performance logging: "Rendered 512 elements in 45.2ms"

## [0.5.0-alpha] - 2025-12-12

### Added
- **Vis Layout Improvements**: Enhanced workspace organization
  - Convert Figure tabs to dropdown menu for horizontal space saving
  - Convert Data Table tabs to dropdown for consistency
  - Add ruler unit toggle button (mm/inch) in top-left corner
  - Add bidirectional transform sync between RulersManager and CanvasManager

- **Context Menu Actions**: Enhanced right-click functionality
  - Export as PNG/SVG/PDF
  - Save Figure, Toggle Light/Dark theme
  - Zoom to Fit, Reset View options

- **Gallery Feature**: Template gallery for plots
  - Gallery generator service for plot templates
  - Gallery categories with CSS and TypeScript components
  - Research-master gallery templates (46 plot types across 10 categories)
  - Area, categorical, contour, distribution, grid, line, scatter, special, statistical, vector plots

- **Stats Feature**: Statistical analysis integration
  - StatsManager for running statistical tests
  - Stats API endpoint
  - Stats CSS styling

- **Element Selection**: Multi-element selection capability
  - ElementSelectionManager for selecting plot elements
  - Element bounding boxes for plot renderer

- **API Enhancements**: New backend endpoints
  - Gallery API views for template management
  - Plots API for rendering and manipulation
  - Enhanced public API views

- **Tools**: New public tools
  - docx2tex tool template for document conversion

- **Maintenance Scripts**: Gallery regeneration tooling
  - Gallery worker script
  - Demo screenshot capture
  - Template gallery generator

### Changed
- Improved DataTable component with better rendering and selection
- Enhanced PropertiesManager with more property controls
- Updated docs app template and routing
- Improved split-view and status-bar CSS

### Fixed
- Ruler rendering robustness with validation and retry logic
- Column label font size matching ruler tick labels

## [0.4.9-alpha] - 2025-12-08

### Added
- **Zen Mode**: Distraction-free mode for all workspace apps (Writer, Code, Scholar, Vis)
  - F11 or Alt+Z to toggle through normal → zen → fullscreen → normal states
  - ESC to exit back to normal mode
  - Hides header and collapses sidebars for focused work
  - Notification banner shows current mode

- **Module Switcher Shortcuts**: Quick navigation between workspace modules
  - Alt+S → Scholar, Alt+C → Code, Alt+V → Vis, Alt+W → Writer
  - Smart detection to skip when typing in input fields
  - Works globally on all workspace pages

- **Unified Panel Resizing**: WorkspacePanelResizer component for all apps
  - Consistent drag-resize behavior across Writer, Code, Scholar, and Vis
  - Toggle buttons show expand/collapse icons based on panel state
  - Panel width persistence via localStorage
  - Collapsed panels display only the expand button

### Changed
- Removed duplicate zen mode initialization from individual apps
- Improved collapsed panel CSS with proper content hiding

## [0.4.8-alpha] - 2025-12-08

### Added
- **Scholar Search Refactoring**: Extracted inline CSS/JS to external modules
  - `search-main.ts` for search help popup, toolbar, and BibTeX export
  - `pdf-download.ts` for PDF download functionality
  - `search-main.css` and `results-header.css` for search styling
  - Ctrl+C keyboard shortcut to copy BibTeX for selected papers
  - Tooltip explaining search result count deduplication

- **API Documentation**: Enhanced API docs page with improved layout and styling
  - Added `api-docs.css` for dedicated styling

- **UI Improvements**: Header/footer styling updates
  - Updated badge components
  - Refreshed footer design

### Fixed
- **CrossRef Local Service**: Fixed Pydantic validation error for author fields
  - Added `_format_authors()` method to convert CrossRef author objects to strings
  - CrossRef stores authors as `{"family": "Smith", "given": "John"}` but Pydantic expects `List[str]`

### Infrastructure
- Updated Python dependencies in requirements.txt

## [0.4.7-alpha] - 2025-12-07

### Added
- **SciTeX Branding**: Complete visual identity update
  - Full logo in hero section of landing page
  - Navy inverted icon (40x40) in global header
  - Logo and icon assets in multiple formats (PNG, SVG, PDF, ICO)
  - Updated footer with SciTeX icon
  - Clean, minimal design with hover effects

- **Scholar App Improvements**: Unified tabbed interface
  - Single page with tabs: Search, BibTeX, Citation Graph
  - Panel toggle persistence with localStorage
  - Icon rotation animation for collapsed panels
  - Unified tab styling with workspace theme
  - Improved collapsed panel styling

- **File Tree Enhancements**: Keyboard shortcuts and drag-drop
  - Keyboard navigation shortcuts
  - Enhanced drag-and-drop functionality
  - Improved user experience for file management

- **Development Tools**: Asset tracking automation
  - `check-assets` make target for CI/CD integration
  - Automated checker for untracked CSS and TypeScript files
  - Reports untracked, unstaged, and staged files separately
  - Color-coded output for easy scanning

### Infrastructure
- Added 84 logo/icon asset files to git tracking
- Created `scripts/check_untracked_assets.sh` for asset verification
- Updated Makefile with ENV-independent targets list

## [0.4.3-alpha] - 2025-12-02

### Added
- **Pre-rendered Matplotlib Charts**: Server status page now uses pre-rendered PNG charts
  - Replace Chart.js with matplotlib for scientific-quality figures
  - 48 chart combinations: 8 metrics × 3 time ranges × 2 themes
  - Celery task for periodic chart generation (10s dev, 60s production)
  - scipy.signal.resample for smooth 60-point downsampling
  - Proper axis labels with units (%, MB/s, n) for scientific rigor
  - Instant theme switching (dark/light mode)
  - Parallel chart generation using Celery groups

### Infrastructure
- **Docker**: Added Microsoft TrueType core fonts (Arial) for scientific figures
  - ttf-mscorefonts-installer from Debian contrib repository
  - Font cache rebuild for matplotlib

## [0.4.2-alpha] - 2025-11-27

### Added
- **SLURM + Apptainer Terminal**: Fully functional container-based terminal via SLURM
  - Build SLURM from source in Docker to match host version exactly (munge auth)
  - Configurable SLURM version via `SCITEX_CLOUD_SLURM_VERSION` env variable
  - Host path configuration for SLURM jobs (`SCITEX_SLURM_CONTAINER_PATH`, `SCITEX_SLURM_USER_DATA_ROOT`)
  - PTY terminal connected via WebSocket → srun --pty → Apptainer shell
  - User dotfiles mounted (.bashrc, .bash_aliases, .inputrc) for personalized environment

### Fixed
- **SLURM Version Mismatch**: Docker container now builds SLURM from source to match host version
- **Terminal Connection Error**: Fixed path mapping for SLURM jobs running on compute nodes
- **Partition Time Limit**: Adjusted interactive terminal to respect express partition limits (59min)

### Infrastructure
- Docker Compose SLURM_VERSION build arg for all services
- Host-to-container path mapping for SLURM job execution
- Munge authentication working between Docker and host SLURM

## [0.4.1-alpha] - 2025-11-26

### Added
- **Workspace Files Tree - Symlink UI**: Ctrl+Drag to create cross-module symlinks
  - Backend API: POST `/api/create-symlink/` endpoint with relative path support
  - Frontend: Drag-and-drop UI with Ctrl/Cmd key detection
  - Visual feedback: Dragging opacity, drop target border, link cursor
  - Security: Owner/collaborator permissions, paths within project root
  - Module independence: Explicit symlinks for sharing (vis/exports → writer/figures)
  - Platform support: Windows (Ctrl), Mac (Cmd), portable relative paths
- **Celery Async Task Processing**: Fair-share resource allocation for I/O-bound tasks
  - 4 dedicated task queues (ai_queue, search_queue, compute_queue, vis_queue)
  - Per-task rate limiting (10/min AI, 30/min search)
  - Per-user rate limiting via token bucket algorithm
  - Flower monitoring dashboard (http://localhost:5555)
- **Three-Tier Resource Management**:
  - Django: Interactive requests (<1s)
  - Celery: Async I/O tasks (AI API, search, PDF processing)
  - SLURM: Heavy compute (user scripts, ML training)
- **SLURM + Apptainer Integration**: Container-based user code execution
  - SciTeX 2.3.0 pre-installed in containers
  - Fair-share job scheduling with partitions

### Refactoring
- **Workspace Files Tree**: Migrated from ModeFilters to FilteringCriteria
  - Standardized naming: ALLOW_*/DENY_*/PRESERVE_* convention
  - Single source of truth: FilteringCriteria.ts
  - Moved legacy ModeFilters.ts to legacy/ directory
  - Improved filtering priority documentation

### Infrastructure
- Added celery_worker, celery_beat, flower Docker services
- Redis as Celery broker (redis://redis:6379/1)
- django-celery-results for task result storage
- Comprehensive deployment documentation in `deployment/docs/`

### Documentation
- Created 8 organized deployment docs (00_INDEX to 07_OPERATIONS_GUIDE)
- Added RESOURCE_ALLOCATION_STRATEGY.md
- Added FAIR_RESOURCE_SYSTEM.md
- Added MODULE_INDEPENDENCE_SPEC.md for symlink-based cross-module references

## [0.3.3-alpha] - 2025-11-23

### Performance
- **Parallel Initialization**: Implemented parallel loading for Code and Writer apps
  - Code app: File tree, Monaco, and PTY terminal load in parallel (30-50% faster)
  - Writer app: 3-phase parallel initialization with 8+ components loading simultaneously
  - Significant improvement in page load times

### Code Quality & Enforcement
- **Inline Styles Enforcement**: Zero-tolerance policy for inline styles
  - Added ESLint v9 configuration with TypeScript support
  - Automated detection of `style="..."` in string and template literals
  - Fixed critical performance issue: DataTableManager (95% HTML size reduction, ~80% faster)
  - Fixed 4 inline style violations in scholar_app bibtex enrichment
  - See: `GITIGNORED/RULES/00_DJANGO_ORGANIZATION_FULLSTACK.md:34`

- **File Size Monitoring**: Systematic tracking of file sizes
  - New 300-line threshold for Python, TypeScript, CSS, HTML files
  - Automated warnings on `make status` command
  - Detailed reports with `make check-file-sizes`
  - Currently 264 files exceed threshold (3 CRITICAL >3000 lines)
  - See: `GITIGNORED/RULES/06_FILE_SIZE_LIMITS.md`

- **Makefile Safety Features**: Enhanced developer safety
  - New safe commands: `make lint`, `make lint-web` (read-only checking)
  - `make format-web` now requires explicit confirmation
  - Clear indicators: "SAFE - read-only" vs "⚠️ MODIFIES FILES"
  - Prevents accidental destructive changes

### Refactoring
- **Global CSS Organization**: Comprehensive CSS restructuring
  - Better component organization (header, footer, buttons, panels)
  - Improved utility classes and layouts
  - Added panel-resizer component CSS
  - 42 files updated for better maintainability

- **Template Cleanup**: Improved template structure
  - Better separation of concerns in partials
  - Cleaner console_app, writer_app, scholar_app templates
  - Enhanced global base templates

### Bug Fixes
- **figrecipe_app DataTableManager**: Critical performance fix
  - Before: 17KB HTML for 10x10 table with inline styles
  - After: ~850B HTML with CSS classes
  - 95% reduction in HTML size
  - ~80% faster rendering
  - Dynamic column widths via `<style>` tag pattern

### Developer Experience
- **ESLint Integration**: Modern linting setup
  - ESLint v9 flat config format
  - TypeScript parser and plugin
  - Custom rules for project standards
  - Helpful error messages with pattern references

- **Systematic Reminders**: Memory-friendly workflows
  - Automatic warnings on common commands
  - File size monitoring integrated into status checks
  - Safety confirmations for destructive operations
  - Perfect for developers who prefer systematic approaches

### Documentation
- Created comprehensive rules documentation
- Enhanced inline styles policy with performance metrics
- Added file size limits guidelines with refactoring strategies

## [0.3.2-alpha] - 2025-11-22

### Assets & Media
- **Static Assets**: Added comprehensive branding assets (74 files)
  - SciTeX logos in multiple formats (PNG, SVG, PDF)
  - Module-specific icons (Scholar, Writer, Code, Vis, Cloud, Explore)
  - Alignment tool icons (align, distribute)
  - Hero background, favicons, and design assets
- **Landing Page Videos**: Added demo videos for public landing page (~24MB total)
  - Scholar module demonstration (16MB)
  - Writer module demonstration (4.8MB)
  - Code module demonstration (1.4MB)
  - Cloud platform demonstration (1.4MB)
  - Visualization module demonstration (267KB)

### Infrastructure
- Updated .gitignore to track landing page demo videos while excluding user media
- Properly configured TypeScript build artifact exclusion

### Production Deployment
- CI/CD improvements for TypeScript builds
- Production infrastructure fixes
- User management commands and utilities

## [0.3.1-alpha] - 2025-11-22

### UI/UX Improvements
- **Header Logo**: Fixed logo visibility in header, now using standard scitex-logo.png
- **Icon Consistency**: Standardized all navigation icon colors with consistent warm yellowish tone
- **Layout Reorganization**: Moved project selector to prominent position after logo (GitHub-style)
- **Navigation Spacing**: Fixed spacing issues for Scholar, Code, and Vis navigation items
- **Icon Sizing**: Added min-width and flex-shrink properties to prevent icon shrinking
- **Explore Icon**: Changed from SVG to FontAwesome compass icon for better color consistency

### Bug Fixes
- Fixed cramped spacing allocation for IMG-based navigation icons
- Improved icon-to-text gap from 6px to 8px for better readability
- Ensured consistent min-width for all navigation items

## [0.3.0-alpha] - 2025-11-22

### Major Features
- **Vis Editor Integration**: Major refactor adding Vis editor for enhanced collaboration
- **Collaboration Features**: Real-time collaboration capabilities across the platform
- **Development Tools**: Enhanced development utilities and debugging tools
- **Hot Reload System**: Implemented django-browser-reload for Python/HTML hot reloading

### Writer Module
- Fixed compilation and section-specific previews
- Added panel resizer with theme-aware editor
- Improved Writer editor controls and UI
- Enhanced section loading and PDF display
- Hierarchical dropdown sections
- Font size adjustment and auto-preview features
- Theme-responsive scrollbars and draggable panel resizer

### Infrastructure & DevOps
- TypeScript build preventive measures
- Fixed visitor pool and Docker build issues
- Improved template creation and directory structure
- Enhanced SSH architecture and implementation
- Production SSL/HTTPS support
- Docker health check improvements
- Comprehensive logging infrastructure

### UI/UX Improvements
- Selection mode for Element Inspector
- Enhanced BibTeX diff display
- Alignment tools and collaboration styling
- Improved figure versioning
- Better landing page design
- Code block styling improvements with syntax highlighting
- Theme-aware components across all modules

### Bug Fixes
- Fixed CSRF token handling in Writer
- Resolved TypeScript compilation issues
- Fixed terminal newline rendering for script output
- Fixed landing page template rendering
- Improved public landing page to reflect Code and Vis availability
- Fixed project template creation

### Documentation
- Updated bulletin board and archived migration docs
- Added SSH architecture documentation
- Cleaned up obsolete documentation
- Updated project rules and organization

### Development Experience
- Implemented TypeScript watch mechanism
- Added preventive TypeScript build measures
- Improved git status API endpoint
- Enhanced Makefile for better development workflow
- Better hot-reload integration for frontend development

### Infrastructure
- Visitor pool system (visitor-001 to visitor-032)
- Demo project pool for visitor visitors
- Environment variable consolidation to SECRET/ directory
- Standardized SCITEX_CLOUD_ prefix for environment variables

### Removed
- Obsolete temporary files from project root
- Compiled TypeScript outputs cleaned from git tracking
- Old archive directories
- Redundant configuration files

## [0.2.0-alpha] - 2025-10-23
- Added README.md files for all 18 apps, optimized database queries
- Completed core_app → workspace_app migration

## [0.1.2-alpha] - 2025-10-23
- Initial release: Scholar, Writer, Code, Viz modules with Docker deployment

[0.8.0-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.7.2-alpha...v0.8.0-alpha
[0.7.2-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.7.0-alpha...v0.7.2-alpha
[0.7.0-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.6.11-alpha...v0.7.0-alpha
[0.6.11-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.6.5-alpha...v0.6.11-alpha
[0.6.5-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.6.0-alpha...v0.6.5-alpha
[0.6.0-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.5.2-alpha...v0.6.0-alpha
[0.5.2-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.5.1-alpha...v0.5.2-alpha
[0.5.1-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.5.0-alpha...v0.5.1-alpha
[0.5.0-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.4.9-alpha...v0.5.0-alpha
[0.4.9-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.4.8-alpha...v0.4.9-alpha
[0.4.8-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.4.7-alpha...v0.4.8-alpha
[0.4.7-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.4.3-alpha...v0.4.7-alpha
[0.4.3-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.4.2-alpha...v0.4.3-alpha
[0.4.2-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.4.1-alpha...v0.4.2-alpha
[0.4.1-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.3.3-alpha...v0.4.1-alpha
[0.3.3-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.3.2-alpha...v0.3.3-alpha
[0.3.2-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.3.1-alpha...v0.3.2-alpha
[0.3.1-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.3.0-alpha...v0.3.1-alpha
[0.3.0-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.2.0-alpha...v0.3.0-alpha
[0.2.0-alpha]: https://github.com/ywatanabe1989/scitex-cloud/compare/v0.1.2-alpha...v0.2.0-alpha
[0.1.2-alpha]: https://github.com/ywatanabe1989/scitex-cloud/releases/tag/v0.1.2-alpha
