"""``{% if project|may_reset:user %}``: offer 「初期状態に戻す」 only where it runs.

The same rule the operation enforces (``services.project_reset.may_reset``):
the deployment switch is on, and the user owns the project or is staff who
can edit it. With the switch off (production) the button is never rendered.
"""

from django import template

from apps.infra.project_app.services.project_reset import may_reset as _may_reset

register = template.Library()


@register.filter
def may_reset(project, user) -> bool:
    return _may_reset(user, project)
