"""``{% if project|managed_by:user %}``: offer what ``Project.can_manage`` allows."""

from django import template

register = template.Library()


@register.filter
def managed_by(project, user) -> bool:
    return project is not None and project.can_manage(user)
