# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``track_page_version`` must record page versions.

It read ``page.description``, a field renamed to ``description_json`` (#8230):
every page edit raised AttributeError inside the task, which swallowed it, so no
PageVersion was ever created or updated.
"""

import json
from unittest import mock

import pytest

from plane.bgtasks import page_version_task
from plane.bgtasks.page_version_task import track_page_version
from plane.db.models import Page, PageVersion

DOC = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "hola"}]}]}


@pytest.fixture
def page(workspace, create_user):
    return Page.objects.create(
        name="Versioned",
        workspace=workspace,
        owned_by=create_user,
        description_json=DOC,
        description_html="<p>hola</p>",
    )


@pytest.mark.unit
@pytest.mark.django_db
def test_edit_creates_a_page_version(page, create_user):
    with mock.patch.object(page_version_task, "log_exception") as log_exception:
        track_page_version(page.id, json.dumps({"description_html": "<p></p>"}), create_user.id)

    log_exception.assert_not_called()
    version = PageVersion.objects.get(page=page)
    assert version.description_json == DOC
    assert version.description_html == "<p>hola</p>"
    assert version.owned_by_id == create_user.id


@pytest.mark.unit
@pytest.mark.django_db
def test_second_edit_updates_the_recent_version(page, create_user):
    track_page_version(page.id, json.dumps({"description_html": "<p></p>"}), create_user.id)

    new_doc = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "adios"}]}]}
    Page.objects.filter(id=page.id).update(description_json=new_doc, description_html="<p>adios</p>")

    with mock.patch.object(page_version_task, "log_exception") as log_exception:
        track_page_version(page.id, json.dumps({"description_html": "<p>hola</p>"}), create_user.id)

    log_exception.assert_not_called()
    version = PageVersion.objects.get(page=page)
    assert version.description_json == new_doc
    assert version.description_html == "<p>adios</p>"
