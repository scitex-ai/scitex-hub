"""Views of the console app. Each URL module imports the view module it needs;
project_app imports ``project_code`` from here."""

from .project_views import project_code

__all__ = ["project_code"]
