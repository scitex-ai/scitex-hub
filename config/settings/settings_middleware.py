# -*- coding: utf-8 -*-
# File: config/settings/settings_middleware.py
"""The MIDDLEWARE stack, shared across all environments.

Split out of settings_shared.py (which imports it back under the same name, so
settings_dev.py's ``MIDDLEWARE += [...]`` is unchanged). Order matters: see the
comments on each entry.
"""

MIDDLEWARE = [
    # Plain-HTTP visitors (edge scheme "http") are redirected to https before
    # anything else runs. Internal callers carry no edge header and pass.
    "config.security_headers.EdgeHttpsRedirectMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Answers without Cache-Control are for the asking person's browser only.
    "config.security_headers.PrivateAnswersMiddleware",
    # Error answers (status >= 400) never show absolute server paths: a path
    # inside a user's project becomes project-relative, any other keeps only
    # its file name; the full text is logged. Outermost after the security
    # middleware, so it sees every error answer, including the pages built
    # below. See config/error_path_sanitiser.py.
    "config.error_path_sanitiser.ErrorPathSanitiserMiddleware",
    # Exposes the current request to the error store's logging handler, so
    # any ERROR logged during the view is stored with method, path (no query
    # string), user id and app. Early, so it wraps every later middleware.
    "apps.infra.errors_app.middleware.ErrorContextMiddleware",
    # With DEBUG on (the dev server, which outside users reach) visitors get
    # the hub's 500/404 pages, never Django's traceback or URL listing. Early,
    # so every later middleware and view is covered. See
    # config/plain_error_pages.py.
    "config.plain_error_pages.PlainErrorPagesMiddleware",
    # CSP (report-only by default) + Permissions-Policy on every response.
    "config.security_headers.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # i18n rails (F: tokushoho/commerce pages). Locale resolution must sit
    # after SessionMiddleware and before CommonMiddleware per Django docs.
    # English by default: pin anonymous visitors to English until they
    # explicitly choose a language (footer switcher sets the cookie). Runs
    # BEFORE LocaleMiddleware so it can strip the Accept-Language preference.
    "apps.infra.public_app.middlewares.EnglishDefaultLanguageMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Resolve Authorization: Bearer <jwt> → request.user for plain Django
    # views. Browser cookie-sessions short-circuit before this runs
    # (request.user already authenticated), so the middleware is a pure
    # addition that opens the JWT door to existing endpoints without
    # touching any view. See apps/infra/accounts_app/middleware.py.
    "apps.infra.accounts_app.middleware.JWTBearerToSessionMiddleware",
    "apps.infra.project_app.middleware.OnSiteAuthMiddleware",
    # Staff two-factor gate (apps/infra/auth_app/mfa_policy.py). FIRST gate after
    # the authentication sources, ahead of the signup funnel and every
    # staff-only surface: a staff browser session without an enrolled TOTP
    # device goes to enrolment, one that has not used a code or a passkey this
    # session goes to MFA re-authentication. Non-staff and non-session (bearer)
    # identities pass through untouched.
    "apps.infra.auth_app.mfa_policy.StaffMFAMiddleware",
    # The signup funnel's product gate (PR #934 review, blocker 1). Must sit
    # AFTER every authentication source so request.user is final: a
    # verified-but-unpaid account may reach its own settings, the payment step
    # and sign-out, and nothing else. See
    # apps/infra/accounts_app/middleware.OnboardingGateMiddleware.
    "apps.infra.accounts_app.middleware.OnboardingGateMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    # Admin URLs answer 404 unless request.user is active staff (and inside
    # ADMIN_ALLOWED_NETWORKS when set), and 403 to staff whose SESSION has not
    # completed MFA (allauth's authentication record). After every
    # authentication source.
    "config.security_headers.AdminAccessMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Guest accounts (one invited project, no compute/billing/keys/terminal):
    # a fail-closed allowlist plus per-request audit and lazy expiry. After
    # every authentication source so request.user is final,
    # and before any project-session or app middleware does work for it. See
    # apps/infra/project_app/services/guest_access.py.
    "apps.infra.project_app.middleware_guest.GuestAccessMiddleware",
    # A person who opens a page of a project they are a member of works in that
    # project from then on. The one place that stores it for every page.
    "apps.infra.project_app.middleware_opened_project.OpenedProjectMiddleware",
    # App pages of a project whose creation is still running answer a short
    # waiting "Preparing your project" page instead of a half-made
    # workspace. After Authentication (needs the final request.user).
    "apps.infra.project_app.middleware_preparing.ProjectPreparingMiddleware",
    # Who may not see a project gets the answer for one that does not exist,
    # from every view of the project app. After Authentication.
    "apps.infra.project_app.middleware_like_none.LikeNoneMiddleware",
    # A renamed project's old URL (/<owner>/<old-slug>/...) redirects to its
    # current one instead of 404, for viewers who may see it. Looks only at
    # 404 answers. After Authentication (can_view needs request.user).
    "apps.infra.project_app.middleware_slug_redirect.ProjectSlugRedirectMiddleware",
    # Desktop 90% content frame for leaf apps that render scitex-ui's own shell.
    "apps.infra.workspace_app.middleware_site_content_frame.SiteContentFrameMiddleware",
    # Per-app visibility: a restricted app (its manifest, or an admin-set
    # AppAudience record) answers 404 to anyone outside its audience. Before
    # the mount guard so a non-member gets no login redirect and no 403.
    "apps.workspace.apps_app.services.app_audience.AppAudienceMiddleware",
    # Generic mount-policy guard for plugin apps (scitex.apps): enforces each
    # leaf's own manifest mount_policy (audience, tenancy, query-seam
    # discard, write allowlist + CSRF re-arm) with zero app-specific code.
    # Must run AFTER Authentication so request.user is final; no-ops in one
    # prefix check for every non-plugin path.
    "apps.workspace.apps_app.services.plugin_guards.PluginMountGuardMiddleware",
    # Site-wide dock on leaf-app pages that do not extend global_base.html
    # (hub pages render it themselves; the data-site-dock marker prevents a
    # second copy). Operator 2026-09-14: the dock on EVERY page.
    "apps.infra.workspace_app.middleware_site_dock.SiteDockMiddleware",
    # Injects the Alt+I element inspector into HTML responses when
    # SCITEX_UI_ELEMENT_INSPECTOR is on (see settings_shared.py).
    # Async-capable as of scitex-ui 0.6.1 — do not downgrade below that pin.
    "scitex_ui.middleware.ElementInspectorMiddleware",
    # API contract v1, API-H003: legacy public API routes answer as before and
    # also carry Deprecation / Sunset / Link headers pointing at their v1
    # successor (families in config/api_surface.py LEGACY_DEPRECATIONS).
    "scitex_sdk.app.api_deprecation.LegacyApiDeprecationMiddleware",
    # Every /api/v1/ answer is `Cache-Control: no-store` unless it says
    # otherwise: an answer may hold a one-time value (a new token, a generated
    # password). See config/api_no_store.py.
    "config.api_no_store.ApiNoStoreMiddleware",
    # An agent's /api/v1/ (and hosted MCP) write that changed project files is
    # announced to that project's open Files panes as the AI's, so the tree
    # and the Recent feed mark it (operator, 2026-12-21). Innermost, so it
    # times only the view. See apps/infra/project_app/middleware_file_changes.py.
    "apps.infra.project_app.middleware_file_changes.AgentFileChangesMiddleware",
    # A writing request to an app or the API holds its project as being worked
    # on, so that "Start over" does not take files away under it. Does nothing
    # unless SCITEX_HUB_PROJECT_START_OVER_ENABLED.
    "apps.infra.project_app.middleware_project_work.ProjectWorkMiddleware",
]
