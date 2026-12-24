#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Git history and diff operations API.

Provides endpoints for:
- View commit history
- View diff
"""

from __future__ import annotations

import logging

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services import project_git

from ....services.failed_answer import FILE_NOT_FOUND, failed_json
from ....services.git_ref_validation import END_OF_OPTIONS, is_valid_git_ref
from ....services.git_words import git_failed, git_words
from ....services.hidden_files import closed_to, git_paths_left_out, hidden_left_out
from .file_ops_utils import err_json, get_project_context
from .git_utils import run_git_command

logger = logging.getLogger(__name__)

# Backwards-compatible alias. A git revision (``from``/``to``) is placed in a
# git argv position that PRECEDES the ``--`` path separator, so ``--`` cannot
# protect it — a value beginning with ``-`` is parsed by git as an OPTION, not
# a ref. That is argument injection even though the argv is a list and
# shell=False: e.g. ``?from=--output=/path`` makes ``git diff`` write to an
# attacker-chosen file. This endpoint is reachable UNAUTHENTICATED for any
# public project (permissions.check_project_read_access returns True for anon
# on visibility=="public"), so the ref must be validated, not merely quoted.
# The validator now lives in services.git_ref_validation and is shared across
# every git view; ``--end-of-options`` is inserted before the refs as well.
_is_valid_git_ref = is_valid_git_ref


def _why_not(stderr: str, project, what: str):
    """The answer to a read that failed; None for a project that is only files.

    Nothing is broken in a project without a commit, nor in one whose repository
    the Hub does not open, so these are no server error: the sentence says what
    to do.
    """
    if stderr.startswith(project_git.NO_REPOSITORY):
        return None
    known = (project_git.REFUSED, "does not have any commits")
    return JsonResponse(
        {"success": False, "error": git_failed(stderr, project, what=what)},
        status=409 if any(words in stderr for words in known) else 500,
    )


@require_http_methods(["GET"])
def api_git_history(request, username, slug):
    """Get git history for a file or directory."""
    try:
        project, project_path, error = get_project_context(
            request, username, slug, change=False
        )
        if error:
            return error

        path = request.GET.get("path", "")
        if closed_to(request.user, project, path):
            return JsonResponse(
                {"success": False, "error": FILE_NOT_FOUND}, status=404
            )
        limit = min(int(request.GET.get("limit", 20)), 100)

        # Build git log command
        # Format: hash|author|date|subject
        log_format = "%H|%an|%aI|%s"
        args = ["log", f"--format={log_format}", f"-{limit}"]

        if path:
            args.extend(["--", path, *hidden_left_out(request.user, project)])

        success, stdout, stderr = run_git_command(project_path, args)
        if not success and (answer := _why_not(stderr, project, "log")):
            return answer

        commits = []  # and none for a project that is only files
        for line in stdout.strip().split("\n"):
            if not line:
                continue
            parts = line.split("|", 3)
            if len(parts) == 4:
                commits.append(
                    {
                        "hash": parts[0],
                        "short_hash": parts[0][:8],
                        "author": parts[1],
                        "date": parts[2],
                        "subject": parts[3],
                    }
                )

        return JsonResponse(
            {
                "success": True,
                "path": path or "(project root)",
                "commits": commits,
                "total": len(commits),
            }
        )

    except ValueError:
        return err_json()
    except Exception:
        logger.exception("Error getting history")
        return failed_json()


@require_http_methods(["GET"])
def api_git_diff(request, username, slug):
    """Get diff for a file or between commits."""
    try:
        project, project_path, error = get_project_context(
            request, username, slug, change=False
        )
        if error:
            return error

        path = request.GET.get("path", "")
        commit1 = request.GET.get("from", "")  # e.g., "HEAD~1" or specific hash
        commit2 = request.GET.get("to", "")  # e.g., "HEAD" or specific hash
        staged = request.GET.get("staged", "false").lower() == "true"

        # Reject any ref that could be parsed by git as an option (see
        # _GIT_REF_RE). These land before the ``--`` separator, so validation
        # — not the terminator — is what closes the argument injection.
        for ref in (commit1, commit2):
            if ref and not _is_valid_git_ref(ref):
                return JsonResponse(
                    {
                        "success": False,
                        "error": git_words("bad revision"),
                    },
                    status=400,
                )

        # Build diff command. User-supplied revs are placed AFTER
        # ``--end-of-options`` so git can never parse a ``-``-leading value as
        # an option (belt to the validation braces above).
        args = ["diff"]

        if staged:
            args.append("--cached")
        elif commit1 and commit2:
            args.extend([END_OF_OPTIONS, commit1, commit2])
        elif commit1:
            args.extend([END_OF_OPTIONS, commit1])
        # else: diff working tree vs index

        if path:
            args.extend(["--", path])
        if left_out := git_paths_left_out(request.user, project):
            args.extend([] if path else ["--"])
            args.extend(left_out)

        success, stdout, stderr = run_git_command(project_path, args, timeout=10)
        if not success and stderr:
            if answer := _why_not(stderr, project, "diff"):
                return answer

        # Parse diff to get stats
        stat_args = args.copy()
        stat_args.insert(1, "--stat")
        _, stat_out, _ = run_git_command(project_path, stat_args)

        return JsonResponse(
            {
                "success": True,
                "path": path or "(all files)",
                "from": commit1 or "working tree",
                "to": commit2 or ("staged" if staged else "index"),
                "diff": stdout,
                "stat": stat_out.strip(),
            }
        )

    except Exception:
        logger.exception("Error getting diff")
        return failed_json()


# EOF
