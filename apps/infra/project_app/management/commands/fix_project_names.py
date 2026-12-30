"""List projects whose name breaks the repository-name rule, and fix them.

A project name is the identifier (``owner/name``, GitHub repository-name rules,
``scitex_hub.project.validate_project_name``). Rows created before the rule may hold free
text such as a paper title. For each such row this command proposes a valid
name and moves the free text into ``title``:

- the proposed name is the project's slug when the slug is a valid name and
  no other project of the same owner already uses it, otherwise a name made
  from the old text, made unique with ``-2``, ``-3``, ...;
- the old name goes into ``title`` unless the row already has a title.

Dry run by default: it only prints. ``--apply`` writes, row by row, with a
queryset update (no signals: the slug, the repository and the files do not
move, because none of them is derived from the name).

Usage::

    python manage.py fix_project_names                 # list + proposals
    python manage.py fix_project_names --count         # just the number
    python manage.py fix_project_names --owner ywatanabe --slug clew-paper --apply
"""

from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from scitex_hub.project import suggest_project_name, validate_project_name


def _taken(Project, owner_id, name, exclude_id):
    return (
        Project.objects.filter(owner_id=owner_id, name=name)
        .exclude(id=exclude_id)
        .exists()
    )


def propose_fix(Project, project) -> tuple[str, str]:
    """Return ``(new_name, new_title)`` for a project with an invalid name."""
    title = project.title or project.name
    candidates = []
    if validate_project_name(project.slug)[0]:
        candidates.append(project.slug)
    candidates.append(suggest_project_name(project.name, fallback=project.slug))
    for base in candidates:
        if validate_project_name(base)[0] and not _taken(
            Project, project.owner_id, base, project.id
        ):
            return base, title
    base = candidates[-1]
    n = 2
    while _taken(Project, project.owner_id, f"{base}-{n}", project.id):
        n += 1
    return f"{base}-{n}", title


class Command(BaseCommand):
    help = (
        "List projects whose name is not a valid repository name and propose "
        "a fix (dry run); --apply moves the free text into title."
    )

    def add_arguments(self, parser):
        parser.add_argument("--owner", help="Only this owner's projects.")
        parser.add_argument("--slug", help="Only the project with this slug.")
        parser.add_argument(
            "--count", action="store_true", help="Print only the number."
        )
        parser.add_argument(
            "--apply", action="store_true", help="Write the proposed fixes."
        )

    def handle(self, *args, **options):
        from apps.infra.project_app.models import Project

        rows = Project.objects.select_related("owner").order_by("id")
        if options["owner"]:
            rows = rows.filter(owner__username=options["owner"])
        if options["slug"]:
            rows = rows.filter(slug=options["slug"])
        total = rows.count()
        invalid = [p for p in rows if not validate_project_name(p.name)[0]]

        if options["count"]:
            self.stdout.write(f"{len(invalid)} of {total} projects")
            return

        mode = "APPLY" if options["apply"] else "DRY RUN"
        self.stdout.write(f"{mode}: {len(invalid)} of {total} project names invalid")
        for project in invalid:
            new_name, new_title = propose_fix(Project, project)
            self.stdout.write(
                f"  id={project.id} {project.owner.username}/{project.slug}: "
                f"name {project.name!r} -> {new_name!r}; title -> {new_title!r}"
            )
            if options["apply"]:
                with transaction.atomic():
                    Project.objects.filter(id=project.id).update(
                        name=new_name, title=new_title
                    )
        if not options["apply"] and invalid:
            self.stdout.write("Nothing written. Re-run with --apply to write.")
