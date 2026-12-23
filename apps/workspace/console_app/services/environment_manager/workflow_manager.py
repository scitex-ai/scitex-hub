#!/usr/bin/env python3
"""
Workflow Manager - Manages reproducible research workflows
"""

import json
import uuid
from pathlib import Path
from typing import Dict, List, Any
import logging

from django.conf import settings
from django.utils import timezone
from django.contrib.auth.models import User


logger = logging.getLogger(__name__)


class WorkflowManager:
    """Manages reproducible research workflows."""

    def __init__(self, user: User):
        self.user = user

    def create_workflow(
        self, name: str, description: str, steps: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Create a reproducible research workflow."""
        workflow_id = str(uuid.uuid4())

        workflow = {
            "id": workflow_id,
            "name": name,
            "description": description,
            "created_by": self.user.username,
            "created_at": timezone.now().isoformat(),
            "steps": steps,
            "status": "draft",
        }

        # Save workflow
        workflows_dir = Path(settings.MEDIA_ROOT) / "workflows" / str(self.user.id)
        workflows_dir.mkdir(parents=True, exist_ok=True)

        workflow_file = workflows_dir / f"{workflow_id}.json"
        with open(workflow_file, "w") as f:
            json.dump(workflow, f, indent=2)

        logger.info(
            f"Created workflow '{name}' ({workflow_id}) for user {self.user.username}"
        )
        return workflow
