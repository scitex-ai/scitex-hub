"""URLconf: the workflow pages of ``views/actions``."""

from apps.infra.project_app.views import actions

from .workflow_routes import with_workflow_pages

urlpatterns = with_workflow_pages(actions.actions_list, actions)
