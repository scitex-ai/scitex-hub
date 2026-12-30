"""URLconf: the workflow pages of ``views/workflows``."""

from apps.infra.project_app.views import workflows
from apps.infra.project_app.views.actions import actions_list

from .workflow_routes import with_workflow_pages

urlpatterns = with_workflow_pages(actions_list, workflows)
