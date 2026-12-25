"""What the pages say about SSH is what the SSH gateway does.

The gateway takes a registered key and opens a shell. It refuses passwords,
remote commands and file transfer (ssh_gateway/server_interface.py).
"""

import pytest
from django.contrib.auth.models import User
from django.template.loader import render_to_string

from apps.infra.project_app.models import Project


@pytest.mark.django_db
@pytest.mark.parametrize(
    "refused", ["127.0.0.1", "ssh-copy-id", "SSH with password", "Remote-SSH", "TRAMP"]
)
def test_the_page_offers_nothing_the_gateway_refuses(client, refused):
    # Arrange
    address = "/apps/docs/content/ssh-access/"
    # Act
    page = client.get(address).content.decode()
    # Assert
    assert refused not in page


@pytest.mark.django_db
def test_a_member_signs_in_as_themselves_not_as_the_projects_owner():
    # Arrange
    owner = User.objects.create_user("ssh-owner")
    member = User(username="ssh-member")
    project = Project.objects.create(name="paper", slug="paper", owner=owner)
    context = {"user": member, "project": project}
    # Act
    html = render_to_string("project_app/partials/clone_button.html", context)
    # Assert
    assert "User ssh-member" in html
